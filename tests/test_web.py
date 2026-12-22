import httpx
import pytest

from golf.llm import ModelChain
from golf.web import app
from tests.fake_llm import FakeLLM, serve, tool


@pytest.fixture
async def web(engine, monkeypatch):
    """The chat page's API on a private database, with a scripted model."""
    fake = FakeLLM([])
    server, task, port = await serve(fake.app)
    monkeypatch.setenv("CUSTOM_LLM_URL", f"http://127.0.0.1:{port}/v1")
    app.state.chain, app.state.pool, app.state.chats = ModelChain("custom:a", 0), engine.pool, {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://localhost") as c:
        yield c, fake
    server.should_exit = True
    await task


async def say(client, text, chat=None):
    return await client.post("/api/messages", json={"text": text, "chat": chat})


async def test_book_and_cancel_from_the_page(web, day):
    client, fake = web
    fake.script = [
        tool("prepare_booking", date=str(day), time="08:00", players=2, name="Priya"),
        tool("confirm"),
    ]
    first = (await say(client, "Two at 8, I'm Priya")).json()
    assert first["hold"] == {"kind": "book", "day": str(day), "time": "08:00", "players": 2}
    assert first["bookings"] == [] and first["ticket"] is None

    second = (await say(client, "Yes", first["chat"])).json()
    assert second["hold"] is None
    assert second["ticket"]["players"] == 2 and second["ticket"] == second["bookings"][0]
    sheet = (await client.get("/api/sheet", params={"day": str(day)})).json()
    assert [(s["time"], s["open"]) for s in sheet] == [("08:00", 2), ("08:10", 4), ("08:20", 1), ("14:00", 4)]

    fake.script = [tool("prepare_cancellation", code=second["ticket"]["code"]), tool("confirm")]
    assert (await say(client, "Cancel it", first["chat"])).json()["hold"]["kind"] == "cancel"
    assert (await say(client, "Yes", first["chat"])).json()["bookings"] == []


async def test_a_hold_disappears_once_the_visitor_moves_on(web, day):
    client, fake = web
    fake.script = [
        tool("prepare_booking", date=str(day), time="08:00", players=2, name="Priya"), "No problem.",
    ]
    chat = (await say(client, "Two at 8, I'm Priya")).json()["chat"]
    assert (await say(client, "No, leave it", chat)).json()["hold"] is None


async def test_times_it_looked_up_are_offered_to_pick_from(web, day):
    client, fake = web
    fake.script = [tool("find_tee_times", date=str(day), players=2, around="08:00"), "8 or 8:10?", "Sure."]
    first = (await say(client, "Two around 8")).json()
    assert first["offers"] == {"day": str(day), "times": ["08:00", "08:10", "14:00"]}
    assert (await say(client, "Hmm", first["chat"])).json()["offers"] is None


async def test_day_strip_counts_times_with_room(web, day):
    client, _ = web
    for players, open_ in [(1, 4), (2, 3)]:  # 08:20 has one spot left
        reply = await client.get("/api/days", params={"players": players})
        assert reply.json() == [{"day": str(day), "open": open_, "total": 4}]
    assert (await client.get("/api/days", params={"players": 5})).status_code == 422


async def test_a_message_can_be_sent_again_when_models_are_busy(web):
    client, fake = web
    fake.fail = {"a": 429}
    failed = await say(client, "Hello")
    assert failed.status_code == 503
    fake.fail, app.state.chain.models[0].resting_until = {}, 0
    assert (await say(client, "Hello", failed.headers["x-chat"])).status_code == 200
    assert [m["content"] for m in fake.requests[-1]["messages"] if m["role"] == "user"] == ["Hello"]


async def test_refuses_other_sites_and_bad_messages(web):
    client, _ = web
    assert (await client.get("/api/start", headers={"host": "evil.example"})).status_code == 400
    assert (await say(client, "x" * 501)).status_code == 422
    assert (await say(client, "   ")).status_code == 422
    assert (await say(client, "hi", "no-such-chat")).status_code == 404
