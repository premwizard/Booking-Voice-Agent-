"""The phone server. Telnyx posts to /texml when a call comes in, then streams audio to /ws.

Run it:  uv run python -m golf.server
Or, to restart it by itself when the code changes:  uv run python -m golf.dev
"""

import asyncio
import base64
import re
import secrets
import sys
import time
from contextlib import asynccontextmanager
from urllib.parse import parse_qs
from xml.sax.saxutils import quoteattr

import uvicorn
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket
from loguru import logger
from pipecat.runner.utils import parse_telephony_websocket

from golf import db
from golf.config import settings
from golf.llm import ModelChain
from golf.voice import run_call, warm_up

TOKEN_SECS = 60
MAX_CLOCK_SKEW_SECS = 300


def verify_signature(public_key: str, signature: str, timestamp: str, body: bytes) -> bool:
    """Check that a webhook really came from Telnyx, and recently."""
    try:
        if abs(time.time() - int(timestamp)) > MAX_CLOCK_SKEW_SECS:
            return False
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key))
        key.verify(base64.b64decode(signature), timestamp.encode() + b"|" + body)
        return True
    except (InvalidSignature, ValueError):
        return False


def normalize_phone(raw: str | None) -> str | None:
    """'+1 (555) 010-0100' -> '+15550100100'; None for hidden callers."""
    digits = re.sub(r"\D", "", raw or "")
    return f"+{digits}" if len(digits) >= 7 else None


def _texml(body: str) -> Response:
    xml = f'<?xml version="1.0" encoding="UTF-8"?>\n<Response>{body}</Response>'
    return Response(xml, media_type="application/xml")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.chain = ModelChain()
    app.state.pool = await db.connect()
    app.state.tokens = {}  # one-time token -> (caller, expiry)
    app.state.active = 0

    async def keep_stocked():
        while True:
            await db.stock_tee_times(app.state.pool)
            await asyncio.sleep(6 * 3600)

    stocking = asyncio.create_task(keep_stocked())
    logger.info("Loading speech models (the first run downloads about 550 MB)...")
    await asyncio.to_thread(warm_up)
    if not settings.telnyx_public_key:
        logger.warning("TELNYX_PUBLIC_KEY is not set: anyone who finds the URL can start calls")
    logger.info("Ready for calls")
    yield
    stocking.cancel()
    await app.state.pool.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
async def health(request: Request):
    return {"ok": True, "active_calls": request.app.state.active}


@app.post("/texml")
async def incoming_call(request: Request) -> Response:
    """Tell Telnyx to stream this call to us, using a token that works once."""
    body = await request.body()
    if settings.telnyx_public_key and not verify_signature(
        settings.telnyx_public_key,
        request.headers.get("telnyx-signature-ed25519", ""),
        request.headers.get("telnyx-timestamp", ""),
        body,
    ):
        raise HTTPException(403)

    state = request.app.state
    if state.active >= settings.max_calls:
        return _texml("<Say>All our lines are busy. Please call back in a few minutes.</Say><Hangup/>")

    caller = parse_qs(body.decode(errors="replace")).get("From", [None])[0]
    now = time.monotonic()
    state.tokens = {t: v for t, v in state.tokens.items() if v[1] > now}
    token = secrets.token_urlsafe(24)
    state.tokens[token] = (normalize_phone(caller), now + TOKEN_SECS)

    host = settings.public_host or request.headers.get("host", "")
    url = quoteattr(f"wss://{host}/ws/{token}")
    return _texml(
        f'<Connect><Stream url={url} codec="PCMU" bidirectionalMode="rtp"'
        ' bidirectionalCodec="PCMU" enableReconnect="false"/></Connect><Hangup/>'
    )


@app.websocket("/ws/{token}")
async def call_audio(websocket: WebSocket, token: str) -> None:
    state = websocket.app.state
    phone, expires = state.tokens.pop(token, (None, 0))
    if expires < time.monotonic() or state.active >= settings.max_calls:
        await websocket.close(1008)
        return
    state.active += 1
    try:
        await websocket.accept()
        kind, call = await asyncio.wait_for(parse_telephony_websocket(websocket), 10)
        if kind != "telnyx":
            await websocket.close(1008)
            return
        await run_call(
            websocket, call["stream_id"], call["outbound_encoding"] or "PCMU",
            phone, state.pool, state.chain,
        )
    except Exception:
        logger.exception("Call failed")
    finally:
        state.active -= 1


if __name__ == "__main__":
    logger.remove()
    logger.add(sys.stderr, level="INFO")
    uvicorn.run(app, host="127.0.0.1", port=settings.port, log_level="info")
