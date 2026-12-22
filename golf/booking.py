"""The booking engine: plain Python and SQL, no AI. Every rule that matters lives here."""

import secrets
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import asyncpg

from golf.config import settings

MAX_PLAYERS = 4


class BookingError(Exception):
    """Something the caller should hear about, in words the agent can use."""


@dataclass(frozen=True)
class Slot:
    id: int
    starts_at: datetime  # course local time
    price_cents: int  # per player
    open_seats: int


@dataclass(frozen=True)
class Booking:
    code: str
    starts_at: datetime
    players: int
    total_cents: int
    name: str


_SLOTS = """
    SELECT t.id, t.starts_at, t.price_cents,
           t.capacity - t.sold_elsewhere - coalesce((
               SELECT sum(b.players) FROM bookings b
               WHERE b.tee_time_id = t.id AND b.status = 'confirmed'), 0)::int AS open_seats
    FROM tee_times t
"""
_BOOKINGS = """
    SELECT b.code, t.starts_at, b.players, b.total_cents, c.name
    FROM bookings b JOIN tee_times t ON t.id = b.tee_time_id
                    JOIN customers c ON c.id = b.customer_id
"""


def _slot(row) -> Slot:
    return Slot(**{**dict(row), "starts_at": row["starts_at"].astimezone(settings.tz)})


def _booking(row) -> Booking:
    return Booking(**{**dict(row), "starts_at": row["starts_at"].astimezone(settings.tz)})


def _check_players(players: int) -> None:
    if not 1 <= players <= MAX_PLAYERS:
        raise BookingError(f"A tee time takes 1 to {MAX_PLAYERS} players.")


class BookingEngine:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def search(
        self, day: date, players: int, around: time | None = None, limit: int = 3
    ) -> list[Slot]:
        """The open slots that day closest to the wanted time, in time order."""
        _check_players(players)
        start = datetime.combine(day, time(0), settings.tz)
        end = datetime.combine(day + timedelta(days=1), time(0), settings.tz)
        target = datetime.combine(day, around or time(0), settings.tz)
        rows = await self.pool.fetch(
            f"""SELECT * FROM ({_SLOTS} WHERE t.starts_at >= $1 AND t.starts_at < $2
                                         AND t.starts_at > now()) s
                WHERE open_seats >= $3
                ORDER BY abs(extract(epoch FROM starts_at - $4)), starts_at LIMIT $5""",
            start, end, players, target, limit,
        )
        return sorted((_slot(r) for r in rows), key=lambda s: s.starts_at)

    async def day(self, day: date) -> list[Slot]:
        """Every slot that day, including full and past ones."""
        start = datetime.combine(day, time(0), settings.tz)
        end = datetime.combine(day + timedelta(days=1), time(0), settings.tz)
        rows = await self.pool.fetch(
            f"{_SLOTS} WHERE t.starts_at >= $1 AND t.starts_at < $2 ORDER BY t.starts_at", start, end
        )
        return [_slot(r) for r in rows]

    async def openings(self, first: date, days: int, players: int) -> list[dict]:
        """For each day: how many slots there are, and how many still have room for `players`."""
        start = datetime.combine(first, time(0), settings.tz)
        end = datetime.combine(first + timedelta(days=days), time(0), settings.tz)
        rows = await self.pool.fetch(
            f"""SELECT (starts_at AT TIME ZONE $3)::date AS day, count(*) AS total,
                       count(*) FILTER (WHERE open_seats >= $4 AND starts_at > now()) AS open
                FROM ({_SLOTS} WHERE t.starts_at >= $1 AND t.starts_at < $2) s
                GROUP BY 1 ORDER BY 1""",
            start, end, settings.tz.key, players,
        )
        return [dict(r) for r in rows]

    async def get_open_slot(self, starts_at: datetime, players: int) -> Slot:
        """The slot at exactly this time, or a BookingError saying why not."""
        _check_players(players)
        row = await self.pool.fetchrow(f"{_SLOTS} WHERE t.starts_at = $1", starts_at)
        return self._require_open(row, players)

    @staticmethod
    def _require_open(row, players: int) -> Slot:
        if row is None:
            raise BookingError("There is no tee time at exactly that time.")
        slot = _slot(row)
        if slot.starts_at <= datetime.now(settings.tz):
            raise BookingError("That tee time has already passed.")
        if slot.open_seats < players:
            raise BookingError(f"That tee time only has {max(slot.open_seats, 0)} open spots.")
        return slot

    async def customer_name(self, phone: str) -> str | None:
        return await self.pool.fetchval("SELECT name FROM customers WHERE phone = $1", phone)

    async def book(
        self, slot_id: int, players: int, phone: str, name: str, call_id: int | None = None
    ) -> Booking:
        """Book the slot. The row lock makes overselling impossible, even with two calls at once."""
        _check_players(players)
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT 1 FROM tee_times WHERE id = $1 FOR UPDATE", slot_id)
            customer_id = await conn.fetchval(
                """INSERT INTO customers (phone, name) VALUES ($1, $2)
                   ON CONFLICT (phone) DO UPDATE SET name = excluded.name RETURNING id""",
                phone, name,
            )
            if await conn.fetchval(
                """SELECT 1 FROM bookings WHERE tee_time_id = $1 AND customer_id = $2
                   AND status = 'confirmed'""",
                slot_id, customer_id,
            ):
                raise BookingError("You already have a booking at that time.")
            slot = self._require_open(
                await conn.fetchrow(f"{_SLOTS} WHERE t.id = $1", slot_id), players
            )
            code = await self._new_code(conn)
            total = slot.price_cents * players
            await conn.execute(
                """INSERT INTO bookings (code, tee_time_id, customer_id, call_id, players, total_cents)
                   VALUES ($1, $2, $3, $4, $5, $6)""",
                code, slot_id, customer_id, call_id, players, total,
            )
        return Booking(code, slot.starts_at, players, total, name)

    @staticmethod
    async def _new_code(conn) -> str:
        while True:  # digits only: letters are easily misheard on a phone line
            code = f"{secrets.randbelow(90000) + 10000}"
            if not await conn.fetchval("SELECT 1 FROM bookings WHERE code = $1", code):
                return code

    async def upcoming(self, phone: str) -> list[Booking]:
        rows = await self.pool.fetch(
            f"""{_BOOKINGS} WHERE c.phone = $1 AND b.status = 'confirmed' AND t.starts_at > now()
                ORDER BY t.starts_at""",
            phone,
        )
        return [_booking(r) for r in rows]

    async def cancel(self, code: str, phone: str) -> Booking:
        """Cancel a caller's own upcoming booking."""
        row = await self.pool.fetchrow(
            """UPDATE bookings b SET status = 'cancelled', cancelled_at = now()
               FROM tee_times t, customers c
               WHERE t.id = b.tee_time_id AND c.id = b.customer_id
                 AND b.code = $1 AND c.phone = $2 AND b.status = 'confirmed' AND t.starts_at > now()
               RETURNING b.code, t.starts_at, b.players, b.total_cents, c.name""",
            code, phone,
        )
        if row is None:
            raise BookingError("No upcoming booking with that code under this phone number.")
        return _booking(row)
