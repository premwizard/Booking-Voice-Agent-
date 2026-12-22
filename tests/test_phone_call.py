"""A whole phone call with real speech both ways. Only the hosted model is scripted."""

import asyncio
import dataclasses

import pytest

from golf import db, llm, server, voice
from golf.booking import BookingEngine
from tests.fake_llm import FakeLLM, serve, tool
from tests.phone_caller import PhoneCaller, load_voice

PHONE = "+15550100"


@pytest.fixture
async def line(engine, db_url, monkeypatch):
    """A running phone server on a private database."""
    fake = FakeLLM([])
    llm_server, llm_task, llm_port = await serve(fake.app)
    monkeypatch.setenv("CUSTOM_LLM_URL", f"http://127.0.0.1:{llm_port}/v1")
    test_settings = dataclasses.replace(
        server.settings, database_url=db_url, llm_models="custom:a",
        telnyx_public_key="", public_host="")
    for module in (db, llm, server, voice):
        monkeypatch.setattr(module, "settings", test_settings)
    monkeypatch.setattr(db, "stock_tee_times", lambda pool: asyncio.sleep(0))
    phone_server, phone_task, port = await serve(server.app)
    caller = PhoneCaller(port, load_voice())
    yield caller, fake
    await caller.hang_up()
    for s, t in ((phone_server, phone_task), (llm_server, llm_task)):
        s.should_exit = True
        await t


async def test_book_by_phone(line, engine: BookingEngine, day):
    caller, fake = line
    fake.script = [
        tool("find_tee_times", date=str(day), players=2, around="08:00"),
        "I have eight A M for fifty dollars each. What name is it under?",
        tool("prepare_booking", date=str(day), time="08:00", players=2, name="Priya"),
        tool("confirm"),
        tool("end_call"),
    ]
    await caller.dial(PHONE)
    assert "help" in (await caller.listen()).lower()

    await caller.say("Hi, I'd like a tee time for two players around eight in the morning.")
    assert "name" in (await caller.listen()).lower()
    await caller.say("It's under the name Priya.")
    assert "book" in (await caller.listen()).lower()
    assert await engine.upcoming(PHONE) == []

    await caller.say("Yes, please book it.")
    assert "booked" in (await caller.listen()).lower()
    [booking] = await engine.upcoming(PHONE)
    assert (booking.players, booking.name) == (2, "Priya")

    await caller.say("No thanks, that's everything.")
    assert "goodbye" in (await caller.listen()).lower().replace("-", "").replace("good bye", "goodbye")
    await asyncio.wait_for(caller.closed.wait(), 10)  # the agent hangs up

    rows = await engine.pool.fetch("SELECT kind, data FROM call_events ORDER BY id")
    for r in rows:
        print(r["kind"], r["data"])
    heard = " ".join(r["data"]["text"] for r in rows if r["kind"] == "caller").lower()
    assert "two players" in heard and "yes" in heard
    assert not [r for r in rows if r["kind"] == "error"]
    assert await engine.pool.fetchval("SELECT ended_at IS NOT NULL FROM calls")
    waits = [r["data"]["secs"] for r in rows if r["kind"] == "latency"]
    assert max(waits) < 2.5, waits


async def test_greeting_survives_noise_but_answers_can_be_interrupted(line, engine: BookingEngine):
    caller, fake = line
    fake.script = [
        "Well, our course has many lovely holes, and it is a very pretty walk by the lake, "
        "with tall old trees, wide open fairways, and a friendly cafe at the end of it all.",
        "Sure, what day?",
    ]
    await caller.dial(PHONE)
    await caller.interrupt("Bye.")  # what a real call's echo was heard as
    assert "help" in (await caller.listen()).lower()

    await caller.say("Tell me about the course.")
    await caller.interrupt("Sorry, I just want to book a tee time.")
    assert "what day" in (await caller.listen()).lower()

    rows = await engine.pool.fetch(
        "SELECT kind, data FROM call_events WHERE kind != 'latency' ORDER BY id")
    events = [(r["kind"], r["data"]) for r in rows]
    print(events)
    assert [k for k, _ in events] == ["agent", "caller", "agent", "caller", "agent"]
    assert [d["interrupted"] for k, d in events if k == "agent"] == [False, True, False]
    # The model remembers what was said before the cut, and only that
    memory = fake.requests[1]["messages"]
    assert memory[3]["content"].startswith("Well, our") and "cafe" not in memory[3]["content"]


async def test_apologises_and_hangs_up_when_models_are_down(line, engine: BookingEngine):
    caller, fake = line
    fake.fail = {"a": 500}
    await caller.dial(PHONE)
    await caller.listen()
    await caller.say("I'd like to book a tee time please.")
    assert "again" in (await caller.listen()).lower()
    await caller.say("I'd like to book a tee time please.")
    assert "trouble" in (await caller.listen()).lower()
    await asyncio.wait_for(caller.closed.wait(), 10)
