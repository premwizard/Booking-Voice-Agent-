import base64
import dataclasses
import time

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from golf import server
from golf.server import app, normalize_phone


@pytest.fixture
async def client(monkeypatch):
    app.state.tokens, app.state.active = {}, 0
    monkeypatch.setattr(server, "settings", dataclasses.replace(server.settings, telnyx_public_key=""))
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="http://golf.ngrok.app") as c:
        yield c


async def test_incoming_call_gets_a_one_time_stream(client):
    reply = await client.post("/texml", data={"From": "+1 555 010 0100"})
    [(token, (phone, _))] = app.state.tokens.items()
    assert f'url="wss://golf.ngrok.app/ws/{token}"' in reply.text
    assert phone == "+15550100100"


async def test_busy_line(client):
    app.state.active = server.settings.max_calls
    assert "busy" in (await client.post("/texml", data={"From": "+15550100"})).text
    assert app.state.tokens == {}


async def test_signature_is_enforced_when_a_key_is_set(client, monkeypatch):
    key = Ed25519PrivateKey.generate()
    public = base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    monkeypatch.setattr(
        server, "settings", dataclasses.replace(server.settings, telnyx_public_key=public))

    async def post(body: bytes, signed: bytes, at: float) -> int:
        stamp = str(int(at))
        signature = base64.b64encode(key.sign(stamp.encode() + b"|" + signed)).decode()
        headers = {"telnyx-signature-ed25519": signature, "telnyx-timestamp": stamp}
        return (await client.post("/texml", content=body, headers=headers)).status_code

    assert await post(b"From=%2B15550100", b"From=%2B15550100", time.time()) == 200
    assert await post(b"From=%2B15550999", b"From=%2B15550100", time.time()) == 403
    assert await post(b"From=%2B15550100", b"From=%2B15550100", time.time() - 3600) == 403
    assert (await client.post("/texml", data={"From": "+15550100"})).status_code == 403


@pytest.mark.parametrize("raw, want", [
    ("+15550100", "+15550100"), ("sip:anonymous", None), ("Restricted", None), (None, None)])
def test_normalize_phone(raw, want):
    assert normalize_phone(raw) == want
