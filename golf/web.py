"""Chat with the assistant in a browser:  uv run python -m golf.web

The page is a Next.js app in web/. Build it once with:  cd web && npm install && npm run build

Same brain, tools and database as the phone. It runs apart from the phone server and only
answers this computer: ngrok makes the phone server public, and a public chat would let
strangers make bookings and use up the model quota.
"""

import asyncio
import secrets
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from loguru import logger
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from golf import calls, db
from golf.booking import MAX_PLAYERS, Booking, BookingEngine
from golf.chat import TextAgent
from golf.config import settings
from golf.llm import ModelChain, NoModelAvailable
from golf.tools import CallSession, count_turns

PHONE = "+15550100"  # the browser visitor, the same made-up caller as golf.chat
MAX_CHATS = 50
PAGE = Path(__file__).resolve().parent.parent / "web" / "out"


@dataclass
class Chat:
    agent: TextAgent
    call_id: int
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def greeting(name: str | None) -> str:
    hello = f"Hi {name.split()[0]}, I'm" if name else "Hi, I'm"
    return (f"{hello} {settings.assistant_name}, the AI assistant at {settings.course_name}. "
            "When would you like to play?")


def _booking(b: Booking) -> dict:
    return {"starts_at": b.starts_at.isoformat(), "code": b.code,
            "day": f"{b.starts_at:%Y-%m-%d}", "time": f"{b.starts_at:%H:%M}",
            "players": b.players, "total_cents": b.total_cents, "name": b.name}


def _hold(session: CallSession, turn: int) -> dict | None:
    """What is waiting for a yes, if it was prepared in this turn."""
    p = session.pending
    if p is None or p.turn != turn:
        return None
    at, players = (p.cancel.starts_at, p.cancel.players) if p.cancel else (p.slot.starts_at, p.players)
    return {"kind": "cancel" if p.cancel else "book", "day": f"{at:%Y-%m-%d}",
            "time": f"{at:%H:%M}", "players": players}


def _offers(tools: list[tuple[str, dict, dict]]) -> dict | None:
    """The open times the assistant just looked up, for the visitor to pick from."""
    if not tools or tools[-1][0] != "find_tee_times" or not tools[-1][2].get("open_times"):
        return None
    _, args, result = tools[-1]
    return {"day": args["date"], "times": [t["time"] for t in result["open_times"]]}


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.chain = ModelChain(max_wait_secs=15)  # a reader waits longer than a caller
    app.state.pool = await db.connect()
    app.state.chats = {}
    await db.stock_tee_times(app.state.pool)
    logger.info(f"Open http://localhost:{settings.web_port}")
    yield
    for chat in app.state.chats.values():
        await calls.end_call(app.state.pool, chat.call_id)
    await app.state.pool.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
# Stops other websites from reaching this server through a visitor's browser.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.get("/api/start")
async def start(request: Request) -> dict:
    engine = BookingEngine(request.app.state.pool)
    today = datetime.now(settings.tz).date()
    return {
        "assistant": settings.assistant_name,
        "course": settings.course_name,
        "currency": settings.currency,
        "greeting": greeting(await engine.customer_name(PHONE)),
        "days": [str(today + timedelta(days=i)) for i in range(db.DAYS_AHEAD + 1)],
        "bookings": [_booking(b) for b in await engine.upcoming(PHONE)],
    }


@app.get("/api/sheet")
async def sheet(request: Request, day: date) -> list[dict]:
    now = datetime.now(settings.tz)
    return [
        {"time": f"{s.starts_at:%H:%M}", "open": max(s.open_seats, 0),
         "price_cents": s.price_cents, "past": s.starts_at <= now}
        for s in await BookingEngine(request.app.state.pool).day(day)
    ]


@app.get("/api/days")
async def days(request: Request, players: int = Query(ge=1, le=MAX_PLAYERS)) -> list[dict]:
    today = datetime.now(settings.tz).date()
    return await BookingEngine(request.app.state.pool).openings(today, db.DAYS_AHEAD + 1, players)


class Message(BaseModel):
    chat: str | None = None
    text: str = Field(min_length=1, max_length=500)


async def _open_chat(state) -> str:
    if len(state.chats) >= MAX_CHATS:
        oldest = next(iter(state.chats))
        await calls.end_call(state.pool, state.chats.pop(oldest).call_id)
    engine = BookingEngine(state.pool)
    name = await engine.customer_name(PHONE)
    call_id = await calls.start_call(state.pool, "text", PHONE)
    agent = TextAgent(state.chain, CallSession(engine, PHONE, call_id), name)
    agent.messages[1]["content"] = greeting(name)
    chat_id = secrets.token_urlsafe(16)
    state.chats[chat_id] = Chat(agent, call_id)
    return chat_id


@app.post("/api/messages")
async def message(request: Request, body: Message) -> dict:
    state, text = request.app.state, body.text.strip()
    if not text:
        raise HTTPException(422)
    chat_id = body.chat or await _open_chat(state)
    chat = state.chats.get(chat_id)
    if chat is None:
        raise HTTPException(404, "This chat has ended.")

    async with chat.lock:
        agent = chat.agent
        before, seen = len(agent.messages), len(agent.tool_log)
        try:
            reply = await agent.reply(text)
        except NoModelAvailable:
            del agent.messages[before:]  # so that trying again does not repeat the message
            raise HTTPException(503, "Every AI model is busy.", {"X-Chat": chat_id}) from None

        await calls.log(state.pool, chat.call_id, "caller", text=text)
        day, booked = None, None
        for name, args, result in agent.tool_log[seen:]:
            await calls.log(state.pool, chat.call_id, "tool", name=name, args=args, result=result)
            day = args.get("date", day) if isinstance(args, dict) else day
            booked = result.get("code", booked)
        await calls.log(state.pool, chat.call_id, "agent", text=reply)

        bookings = [_booking(b) for b in await agent.session.engine.upcoming(PHONE)]
        ticket = next((b for b in bookings if b["code"] == booked), None)
        if ticket:  # the page shows the details, so skip the spoken version of the code
            reply = "You're booked. Is there anything else?"
        if agent.session.ended:
            state.chats.pop(chat_id, None)
            await calls.end_call(state.pool, chat.call_id)
        return {
            "chat": chat_id, "reply": reply, "ended": agent.session.ended, "day": day,
            "hold": _hold(agent.session, count_turns(agent.messages)),
            "ticket": ticket, "bookings": bookings, "offers": _offers(agent.tool_log[seen:]),
        }


# Last, so that it never hides the API.
app.mount("/", StaticFiles(directory=PAGE, html=True, check_dir=False))


if __name__ == "__main__":
    if not PAGE.exists():
        sys.exit("The page is not built yet. Run:  cd web && npm install && npm run build")
    uvicorn.run(app, host="127.0.0.1", port=settings.web_port, log_level="warning")
