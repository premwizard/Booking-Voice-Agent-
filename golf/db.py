"""Create the database, apply the schema, and keep two weeks of tee times stocked.

Run it directly to set everything up:  uv run python -m golf.db
"""

import asyncio
import json
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg

from golf.config import settings

DAYS_AHEAD = 14
FIRST_TEE, LAST_TEE, EVERY = time(7, 0), time(17, 0), timedelta(minutes=10)


async def create_database(url: str) -> None:
    """Create the database if it does not exist yet."""
    parts = urlsplit(url)
    name = parts.path.lstrip("/")
    admin = await asyncpg.connect(urlunsplit(parts._replace(path="/postgres")))
    try:
        if not await admin.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name):
            await admin.execute('CREATE DATABASE "%s"' % name.replace('"', '""'))
    finally:
        await admin.close()


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec(
        "jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog"
    )


async def connect(url: str | None = None) -> asyncpg.Pool:
    """Open a pool on a ready-to-use database."""
    url = url or settings.database_url
    await create_database(url)
    pool = await asyncpg.create_pool(url, min_size=1, max_size=5, init=_init_connection)
    await pool.execute((Path(__file__).parent / "schema.sql").read_text())
    return pool


def _price_cents(start: datetime) -> int:
    if start.hour >= 15:
        return 3500  # twilight
    return 6500 if start.weekday() >= 5 else 5000


def _day_rows(day: date) -> list[tuple]:
    rng = random.Random(day.isoformat())  # same day, same fake demand
    rows, at = [], datetime.combine(day, FIRST_TEE, settings.tz)
    end = datetime.combine(day, LAST_TEE, settings.tz)
    while at <= end:
        rows.append((at, rng.choice([0, 0, 0, 1, 2, 4, 4]), _price_cents(at)))
        at += EVERY
    return rows


async def stock_tee_times(pool: asyncpg.Pool, days: int = DAYS_AHEAD) -> None:
    """Add any missing tee times. Safe to run as often as you like."""
    today = datetime.now(settings.tz).date()
    rows = [r for d in range(days + 1) for r in _day_rows(today + timedelta(days=d))]
    await pool.executemany(
        """INSERT INTO tee_times (starts_at, sold_elsewhere, price_cents)
           VALUES ($1, $2, $3) ON CONFLICT (starts_at) DO NOTHING""",
        rows,
    )


async def main() -> None:
    pool = await connect()
    await stock_tee_times(pool)
    count = await pool.fetchval("SELECT count(*) FROM tee_times WHERE starts_at > now()")
    print(f"Ready: {count} upcoming tee times in {urlsplit(settings.database_url).path[1:]}")
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
