import asyncio
from datetime import datetime, time

import pytest

from golf.chat import TextAgent
from golf.config import settings
from golf.evals import spoken_digits
from golf.llm import ModelChain, NoModelAvailable
from golf.speech import clean, is_broken
from golf.tools import TOOLS, CallSession
from tests.fake_llm import FakeLLM, serve, tool

PHONE = "+15550100"


@pytest.fixture
async def make_agent(engine, monkeypatch):
    servers = []

    async def make(script, models="custom:a", **kw):
        fake = FakeLLM(script, **kw)
        server, task, port = await serve(fake.app)
        servers.append((server, task))
        monkeypatch.setenv("CUSTOM_LLM_URL", f"http://127.0.0.1:{port}/v1")
        return TextAgent(ModelChain(models), CallSession(engine, PHONE), None), fake

    yield make
    for server, task in servers:
        server.should_exit = True
        await task


def prepare(day, at="08:00", players=2):
    return tool("prepare_booking", date=str(day), time=at, players=players, name="Priya")


async def test_full_booking_conversation(make_agent, engine, day):
    agent, _ = await make_agent([
        tool("find_tee_times", date=str(day), players=2, around="08:00"),
        "I have 8 AM.", prepare(day), tool("confirm"),
        tool("end_call"),
    ])
    assert await agent.reply("Two players at eight") == "I have 8 AM."
    readback = await agent.reply("8 AM, Priya")
    assert "8:00 AM, for 2 players, 100 dollars" in readback and "Should I book it?" in readback
    assert await engine.upcoming(PHONE) == []
    booked = await agent.reply("Yes please")
    [booking] = await engine.upcoming(PHONE)
    assert (booking.players, booking.name) == (2, "Priya")
    assert spoken_digits(booked).endswith(booking.code * 2)  # said twice, from the database
    assert "Goodbye" in await agent.reply("No, that's all") and agent.session.ended


async def test_model_cannot_confirm_without_the_caller(make_agent, engine, day):
    """A model that rushes from prepare to confirm in one go is refused."""
    agent, fake = await make_agent([prepare(day), tool("confirm")])
    assert "Should I book it?" in await agent.reply("Book 8 AM for two, I'm Priya")
    assert len(fake.requests) == 1  # the read-back is ours; the model gets no second step
    args = {"date": str(day), "time": "08:00", "players": 2, "name": "Priya"}
    s = CallSession(engine, PHONE)
    await s.run("prepare_booking", args, 1)
    assert (await s.run("confirm", {}, 1))["status"] == "error"
    assert await engine.upcoming(PHONE) == []


async def test_a_broken_reply_is_never_spoken(make_agent):
    """From a real call: the model answered a booking with endless dots."""
    dots = "Your \u200b\u200b \u2026 ... \u2026 \u2026 The \u2026 ... Oops \u2026 ... \u2026 \u2026 \u2026 Sorry \u2026"
    agent, fake = await make_agent([dots, "What day?"], "custom:a,custom:b")
    assert await agent.reply("hi") == "What day?"
    assert [r["model"] for r in fake.requests] == ["a", "b"]


@pytest.mark.parametrize("raw, spoken", [
    ("Nice to meet you. Which day? Jackson. Got it. Which day are you", "Nice to meet you. Which day?"),
    ("It is **$50** each\u2014on December twenty\u2011eighth.", "It is 50 dollars each, on December twenty-eighth."),
])
def test_replies_are_tidied_for_speech(raw, spoken):
    assert clean(raw) == spoken


def test_spots_broken_replies():
    assert is_broken("") and is_broken("\u2026 \u2026 ... \u2026") and is_broken("we have a tee time " * 9)
    assert not is_broken("Yes.") and not is_broken("I have 1:50 PM and 2:10 PM, 50 dollars each. Which one?")
    long = clean("We have a lovely slot for you. " * 30)
    assert len(long) <= 280 and long.endswith(".")


async def test_sessions_tool_rules(engine, day):
    s = CallSession(engine, PHONE)
    args = {"date": str(day), "time": "08:00", "players": 2, "name": "Priya"}
    assert (await s.run("confirm", {}, 1))["status"] == "error"
    assert (await s.run("prepare_booking", args, 1))["total"].startswith("100 ")
    # A failed change must not leave the old one confirmable
    assert (await s.run("prepare_booking", {**args, "time": "08:05"}, 2))["status"] == "error"
    assert (await s.run("confirm", {}, 3))["status"] == "error"
    await s.run("prepare_booking", args, 3)
    code = (await s.run("confirm", {"": ""}, 4))["code"]  # invented arguments are ignored
    assert (await s.run("confirm", {}, 5))["status"] == "error"  # a second yes does nothing
    assert (await s.run("prepare_cancellation", {"code": " ".join(code)}, 5))["status"] == "ok"
    assert (await s.run("confirm", {}, 6))["cancelled"]
    assert (await s.run("list_my_bookings", {}, 7))["bookings"] == []


async def test_cannot_hang_up_before_giving_the_result(engine, day):
    s = CallSession(engine, PHONE)
    await s.run("prepare_booking",
                {"date": str(day), "time": "08:00", "players": 2, "name": "Priya"}, 1)
    await s.run("confirm", {}, 2)
    assert (await s.run("end_call", {}, 2))["status"] == "error" and not s.ended
    assert (await s.run("end_call", {}, 3))["status"] == "ok" and s.ended


async def test_a_misheard_bye_does_not_hang_up(engine):
    s = CallSession(engine, PHONE)
    for turn in (1, 1):  # asking twice in one turn does not help
        assert (await s.run("end_call", {}, turn))["status"] == "error" and not s.ended
    assert (await s.run("end_call", {}, 2))["status"] == "ok" and s.ended


async def test_bad_arguments_and_hidden_numbers_become_errors(engine, day):
    s = CallSession(engine, None)
    good = {"date": str(day), "players": 2}
    assert len((await s.run("find_tee_times", good, 1))["open_times"]) == 3
    booking = {**good, "time": "08:00", "name": "X"}
    assert "hidden" in (await s.run("prepare_booking", booking, 1))["message"]
    for name, args in [("nope", {}), ("find_tee_times", {}), ("find_tee_times", {"x": 1}),
                       ("find_tee_times", {"date": "Friday", "players": 2}),
                       ("find_tee_times", {"date": str(day), "players": None})]:
        assert (await s.run(name, args, 1))["status"] == "error"


async def test_falls_back_when_rate_limited(make_agent):
    agent, fake = await make_agent(["Hello!", "Again"], "custom:a,custom:b", fail_models={"a": 429})
    assert await agent.reply("hi") == "Hello!"
    assert await agent.reply("hi") == "Again"
    assert [r["model"] for r in fake.requests] == ["a", "b", "b"]  # "a" is rested, not retried


async def test_waits_out_a_short_rate_limit(make_agent):
    agent, fake = await make_agent(["Hello!"], fail_models={"a": 429}, retry_after=0.5)
    asyncio.get_running_loop().call_later(0.2, fake.fail.clear)
    assert await agent.reply("hi") == "Hello!"


async def test_reports_when_every_model_fails(make_agent):
    agent, _ = await make_agent([], fail_models={"a": 500})
    with pytest.raises(NoModelAvailable):
        await agent.reply("hi")


def test_every_tool_is_implemented():
    assert {t["function"]["name"] for t in TOOLS} == set(CallSession._HANDLERS)


def test_evals_understand_spoken_codes():
    assert spoken_digits("Your code is one, five, one, eight, four.") == "15184"
    assert spoken_digits("Code 7, 8, 5-1-7") == "78517"
    assert spoken_digits("Someone is done") == ""
