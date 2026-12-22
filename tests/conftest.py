import os
import uuid
from datetime import datetime, time, timedelta

import asyncpg
import pytest

from golf import db
from golf.booking import BookingEngine
from golf.config import settings

ADMIN_URL = os.getenv("TEST_ADMIN_URL", "postgresql://localhost:5432/postgres")


@pytest.fixture
def db_url():
    return f"{ADMIN_URL.rsplit('/', 1)[0]}/tee_time_test_{uuid.uuid4().hex[:12]}"


@pytest.fixture
async def pool(db_url):
    """A private throwaway database per test, so tests can run in parallel."""
    pool = await db.connect(db_url)
    yield pool
    await pool.close()
    admin = await asyncpg.connect(ADMIN_URL)
    name = db_url.rsplit("/", 1)[1]
    await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    await admin.close()


@pytest.fixture
def day():
    return datetime.now(settings.tz).date() + timedelta(days=3)


@pytest.fixture
async def engine(pool, day):
    """Slots at 8:00, 8:10, 8:20 (one seat left) and 14:00."""
    for at, sold in [(time(8), 0), (time(8, 10), 0), (time(8, 20), 3), (time(14), 0)]:
        await pool.execute(
            "INSERT INTO tee_times (starts_at, sold_elsewhere, price_cents) VALUES ($1, $2, 5000)",
            datetime.combine(day, at, settings.tz), sold,
        )
    return BookingEngine(pool)
