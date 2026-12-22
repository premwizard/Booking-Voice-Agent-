"""What the agent can do. The model picks a tool; this code decides whether it is allowed.

Booking and cancelling take two steps. The first step only prepares the change, and
`confirm` refuses to run until the caller has spoken again after hearing it. So the model
cannot book anything on its own, whatever it decides to do.

A result with "say" is spoken word for word, without going back to the model. So the details a
caller agrees to, and their booking code, always come from the database.
"""

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from golf.booking import Booking, BookingEngine, BookingError, Slot
from golf.config import settings


def _tool(name: str, description: str, required: list[str] | None = None, /, **properties) -> dict:
    parameters = {"type": "object", "properties": properties, "required": required or []}
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": parameters},
    }


_DATE = {"type": "string", "description": "YYYY-MM-DD"}
_TIME = {"type": "string", "description": "24-hour HH:MM"}
_PLAYERS = {"type": "integer", "description": "1 to 4"}

TOOLS = [
    _tool(
        "find_tee_times",
        "Find open tee times on a day the caller named. Leave out anything they have not said.",
        ["date"],
        date=_DATE, players=_PLAYERS, around=_TIME,
    ),
    _tool(
        "prepare_booking",
        "Prepare a booking for one exact time. Only use details the caller gave. "
        "Reads it back and asks the caller for a yes.",
        ["date", "time", "players", "name"],
        date=_DATE, time=_TIME, players=_PLAYERS,
        name={"type": "string", "description": "Name the caller gave, or their name on file"},
    ),
    _tool("list_my_bookings", "The caller's upcoming bookings."),
    _tool(
        "prepare_cancellation",
        "Prepare to cancel one of the caller's bookings. Asks the caller for a yes.",
        ["code"],
        code={"type": "string", "description": "5-digit booking code"},
    ),
    _tool("confirm", "Carry out the prepared booking or cancellation, after the caller says yes."),
    _tool("end_call", "Say goodbye and hang up, once the caller is finished."),
]


_ARGUMENTS = {t["function"]["name"]: t["function"]["parameters"]["properties"] for t in TOOLS}


def say_day(at: datetime | date) -> str:
    return f"{at:%A, %B} {at.day}"


def say_time(at: datetime) -> str:
    return f"{at.hour % 12 or 12}:{at:%M %p}"


def say_players(players: int) -> str:
    return "1 player" if players == 1 else f"{players} players"


def say_money(cents: int) -> str:
    amount = f"{cents // 100}" if cents % 100 == 0 else f"{cents / 100:.2f}"
    return f"{amount} {settings.currency}"


def _say_booking(b: Booking) -> dict:
    return {
        "code": b.code,
        "day": say_day(b.starts_at),
        "time": say_time(b.starts_at),
        "players": b.players,
        "total": say_money(b.total_cents),
    }


@dataclass
class _Pending:
    turn: int  # the caller turn it was prepared in
    slot: Slot | None = None
    players: int = 0
    name: str = ""
    cancel: Booking | None = None


class CallSession:
    """One caller's conversation: who they are and what is waiting for their yes."""

    def __init__(self, engine: BookingEngine, phone: str | None, call_id: int | None = None):
        self.engine = engine
        self.phone = phone
        self.call_id = call_id
        self.pending: _Pending | None = None
        self.completed_turn = 0  # the caller turn of the last booking or cancellation
        self.helped = False  # has any request been handled yet?
        self.goodbye_turn = 0  # the caller turn of a refused early goodbye
        self.ended = False

    async def run(self, name: str, args: dict[str, Any], turn: int) -> dict:
        """Run a tool. `turn` counts the caller's messages so far. Never raises on bad input."""
        handler = self._HANDLERS.get(name)
        if handler is None:
            return {"status": "error", "message": f"There is no tool called {name}."}
        known = _ARGUMENTS[name]  # models sometimes invent extra arguments; drop them
        args = {k: v for k, v in (args or {}).items() if k in known}
        try:
            result = {"status": "ok", **await handler(self, turn, **args)}
            self.helped = True
            return result
        except BookingError as e:
            return {"status": "error", "message": str(e)}
        except (TypeError, ValueError) as e:
            return {"status": "error", "message": f"Bad arguments: {e}"}

    def _require_phone(self) -> str:
        if not self.phone:
            raise BookingError(
                "The caller's number is hidden. They need to call back with caller ID on."
            )
        return self.phone

    async def _find(self, turn: int, date: str, players: int = 1, around: str | None = None) -> dict:
        day = datetime.strptime(date, "%Y-%m-%d").date()
        near = time.fromisoformat(around) if around else None
        slots = await self.engine.search(day, int(players), near)
        return {
            "day": say_day(day),
            "open_times": [
                {"time": f"{s.starts_at:%H:%M}", "say": say_time(s.starts_at),
                 "price_per_player": say_money(s.price_cents)}
                for s in slots
            ],
        }

    async def _prepare_booking(
        self, turn: int, date: str, time: str, players: int, name: str
    ) -> dict:
        self.pending = None
        self._require_phone()
        name = " ".join(name.split())[:80]
        if not name:
            raise BookingError("Ask for the caller's name first.")
        at = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M").replace(tzinfo=settings.tz)
        slot = await self.engine.get_open_slot(at, int(players))
        self.pending = _Pending(turn, slot=slot, players=int(players), name=name)
        total = say_money(slot.price_cents * int(players))
        return {
            "not_booked_yet": True,
            "total": total,
            "say": f"That's {say_day(slot.starts_at)} at {say_time(slot.starts_at)}, for "
            f"{say_players(int(players))}, {total} in total, under the name {name}. "
            "Should I book it?",
        }

    async def _list(self, turn: int) -> dict:
        return {"bookings": [_say_booking(b) for b in await self.engine.upcoming(self._require_phone())]}

    async def _prepare_cancellation(self, turn: int, code: str) -> dict:
        self.pending = None
        digits = "".join(c for c in str(code) if c.isdigit())
        for b in await self.engine.upcoming(self._require_phone()):
            if b.code == digits:
                self.pending = _Pending(turn, cancel=b)
                return {
                    "not_cancelled_yet": True,
                    "say": f"That's your booking on {say_day(b.starts_at)} at "
                    f"{say_time(b.starts_at)}, for {say_players(b.players)}. Should I cancel it?",
                }
        raise BookingError("No upcoming booking with that code under this phone number.")

    async def _confirm(self, turn: int) -> dict:
        p = self.pending
        if p is None:
            raise BookingError("Nothing is prepared. Prepare the booking or cancellation first.")
        if turn <= p.turn:
            raise BookingError("The caller has not answered yet. Read the details back and wait.")
        self.pending = None
        phone = self._require_phone()
        if p.cancel:
            booking = await self.engine.cancel(p.cancel.code, phone)
            self.completed_turn = turn
            return {
                "cancelled": True,
                "say": f"Your booking on {say_day(booking.starts_at)} at "
                f"{say_time(booking.starts_at)} is cancelled. Is there anything else?",
            }
        booking = await self.engine.book(p.slot.id, p.players, phone, p.name, self.call_id)
        self.completed_turn = turn
        code = ", ".join(booking.code)
        return {
            "booked": True,
            "code": booking.code,
            "say": f"You're booked for {say_day(booking.starts_at)} at "
            f"{say_time(booking.starts_at)}. Your booking code is {code}. "
            f"Again, that's {code}. Is there anything else?",
        }

    async def _end(self, turn: int) -> dict:
        if turn == self.completed_turn:
            raise BookingError(
                "The caller has not heard the result. Tell them it is done, with the code if booked."
            )
        # Line noise and echo are often transcribed as "Bye." Check once before hanging up on
        # someone who has not asked for anything yet.
        if not self.helped and self.goodbye_turn in (0, turn):
            self.goodbye_turn = turn
            raise BookingError(
                "The caller has not asked for anything yet, so this may be a mishearing. "
                "Ask if they would like to book a tee time."
            )
        self.ended = True
        return {}

    _HANDLERS = {
        "find_tee_times": _find,
        "prepare_booking": _prepare_booking,
        "list_my_bookings": _list,
        "prepare_cancellation": _prepare_cancellation,
        "confirm": _confirm,
        "end_call": _end,
    }


def count_turns(messages: list) -> int:
    """How many times the caller has spoken."""
    return sum(1 for m in messages if isinstance(m, dict) and m.get("role") == "user")
