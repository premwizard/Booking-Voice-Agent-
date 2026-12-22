"""The call log. Show recent calls with:  uv run python -m golf.calls [call id]"""

import asyncio
import sys

import asyncpg

from golf.config import settings


async def start_call(pool: asyncpg.Pool, channel: str, phone: str | None) -> int:
    return await pool.fetchval(
        "INSERT INTO calls (channel, phone) VALUES ($1, $2) RETURNING id", channel, phone
    )


async def log(pool: asyncpg.Pool, call_id: int, kind: str, **data) -> None:
    await pool.execute(
        "INSERT INTO call_events (call_id, kind, data) VALUES ($1, $2, $3)", call_id, kind, data
    )


async def end_call(pool: asyncpg.Pool, call_id: int) -> None:
    await pool.execute("UPDATE calls SET ended_at = now() WHERE id = $1", call_id)


async def _show_recent(pool: asyncpg.Pool) -> None:
    rows = await pool.fetch(
        """SELECT c.*, (SELECT count(*) FROM bookings b WHERE b.call_id = c.id) AS booked,
                  (SELECT round(avg((data->>'secs')::numeric), 1) FROM call_events e
                   WHERE e.call_id = c.id AND kind = 'latency') AS reply_secs
           FROM calls c ORDER BY id DESC LIMIT 15"""
    )
    for r in rows:
        started = r["started_at"].astimezone(settings.tz)
        reply = f"avg reply {r['reply_secs']}s" if r["reply_secs"] is not None else ""
        print(f"#{r['id']:<4} {started:%b %d %H:%M}  {r['channel']:<5} {r['phone'] or 'hidden':<15}"
              f" bookings: {r['booked']}  {reply}")


async def _show_call(pool: asyncpg.Pool, call_id: int) -> None:
    rows = await pool.fetch("SELECT * FROM call_events WHERE call_id = $1 ORDER BY id", call_id)
    for r in rows:
        d = r["data"]
        text = d.get("text") or " ".join(f"{k}={v}" for k, v in d.items())
        print(f"{r['at'].astimezone(settings.tz):%H:%M:%S} {r['kind']:>8}  {text}")


async def main() -> None:
    from golf import db

    pool = await db.connect()
    if len(sys.argv) > 1:
        await _show_call(pool, int(sys.argv[1]))
    else:
        await _show_recent(pool)
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
