import asyncio
from datetime import datetime, time, timedelta

import pytest

from golf import db
from golf.booking import BookingError
from golf.config import settings

A, B = "+15550100", "+15550101"


def times(slots):
    return [s.starts_at.strftime("%H:%M") for s in slots]


async def slot_at(engine, day, at, players=1):
    return await engine.get_open_slot(datetime.combine(day, at, settings.tz), players)


async def test_search_returns_closest_open_slots(engine, day):
    assert times(await engine.search(day, 2, time(8, 20))) == ["08:00", "08:10", "14:00"]
    assert times(await engine.search(day, 1, time(8, 20), limit=1)) == ["08:20"]
    assert await engine.search(day + timedelta(days=1), 2) == []


async def test_book_list_cancel(engine, day):
    slot = await slot_at(engine, day, time(8), 3)
    booking = await engine.book(slot.id, 3, A, "Priya")
    assert booking.total_cents == 15000
    assert [b.code for b in await engine.upcoming(A)] == [booking.code]
    assert (await slot_at(engine, day, time(8))).open_seats == 1

    with pytest.raises(BookingError):  # someone else's booking
        await engine.cancel(booking.code, B)
    await engine.cancel(booking.code, A)
    assert await engine.upcoming(A) == []
    assert (await slot_at(engine, day, time(8))).open_seats == 4
    with pytest.raises(BookingError):  # already cancelled
        await engine.cancel(booking.code, A)


async def test_simultaneous_callers_cannot_oversell(engine, day):
    slot = await slot_at(engine, day, time(8), 3)
    results = await asyncio.gather(
        *(engine.book(slot.id, 3, f"+1555020{i}", f"Caller {i}") for i in range(5)),
        return_exceptions=True,
    )
    assert sum(not isinstance(r, Exception) for r in results) == 1
    assert sum(isinstance(r, BookingError) for r in results) == 4


async def test_same_caller_cannot_double_book(engine, day):
    slot = await slot_at(engine, day, time(8))
    results = await asyncio.gather(
        *(engine.book(slot.id, 1, A, "Priya") for _ in range(3)), return_exceptions=True
    )
    assert sum(not isinstance(r, Exception) for r in results) == 1


async def test_rejects_past_missing_and_oversized(engine, day):
    past = datetime.now(settings.tz) - timedelta(hours=1)
    await engine.pool.execute(
        "INSERT INTO tee_times (starts_at, price_cents) VALUES ($1, 100)", past
    )
    with pytest.raises(BookingError, match="passed"):
        await engine.get_open_slot(past, 1)
    with pytest.raises(BookingError, match="no tee time"):
        await slot_at(engine, day, time(8, 5))
    with pytest.raises(BookingError, match="only has 1"):
        await slot_at(engine, day, time(8, 20), 2)
    with pytest.raises(BookingError, match="1 to 4"):
        await engine.search(day, 5)


async def test_stocking_is_repeatable(pool):
    await db.stock_tee_times(pool, days=1)
    first = await pool.fetchval("SELECT count(*) FROM tee_times")
    await db.stock_tee_times(pool, days=1)
    assert first == await pool.fetchval("SELECT count(*) FROM tee_times") == 2 * 61
