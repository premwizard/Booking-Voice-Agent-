"use client";

import { useEffect, useRef, useState } from "react";
import Board from "./Board";
import Chat, { type Turn } from "./Chat";
import { clock, longDay, people, type Booking, type DayInfo, type Hold, type Info, type Reply, type Slot } from "./lib";

async function loadSlots(day: string): Promise<Slot[] | null> {
  try {
    const res = await fetch(`/api/sheet?day=${day}`);
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

function explain(status?: number) {
  if (status === 404) return "The server restarted, so I lost our conversation. Your bookings are safe.";
  if (status === 503) return "All the free AI models are busy. Give it a minute.";
  if (status) return "Something went wrong on the server.";
  return "I can't reach the server. Check that golf.web is still running.";
}

export default function Page() {
  const [info, setInfo] = useState<Info | null>(null);
  const [failed, setFailed] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [day, setDay] = useState("");
  const [slots, setSlots] = useState<Slot[] | null>([]);
  const [hold, setHold] = useState<Hold | null>(null);
  const [bookings, setBookings] = useState<Booking[]>([]);
  const [justBooked, setJustBooked] = useState<string | null>(null);
  const [step, setStep] = useState(0); // how far along the hole, see Hole.tsx
  const [players, setPlayers] = useState(2);
  const [days, setDays] = useState<DayInfo[]>([]);
  const [picked, setPicked] = useState<{ day: string; time: string } | null>(null);
  const [boardOpen, setBoardOpen] = useState(false); // small screens only

  const chat = useRef<string | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const nextId = useRef(0);
  const wantedDay = useRef("");

  useEffect(() => {
    (async () => {
      try {
        const res = await fetch("/api/start");
        if (!res.ok) throw new Error();
        const start: Info = await res.json();
        let first = start.days[0];
        let open = await loadSlots(first);
        if (open?.every((s) => s.past)) {
          first = start.days[1];
          open = await loadSlots(first);
        }
        document.title = start.course;
        setBookings(start.bookings);
        setDay(first);
        setSlots(open);
        setInfo(start);
      } catch {
        setFailed(true);
      }
    })();
  }, []);

  useEffect(() => {
    let current = true;
    fetch(`/api/days?players=${players}`)
      .then((res) => (res.ok ? res.json() : []))
      .then((found) => current && setDays(found))
      .catch(() => {}); // the day strip still works without its bars
    return () => { current = false; };
  }, [players, bookings]);

  async function showDay(next: string) {
    wantedDay.current = next;
    const loaded = await loadSlots(next);
    if (wantedDay.current !== next) return; // another day was picked meanwhile
    setDay(next);
    setSlots(loaded);
  }

  const say = (turn: Omit<Turn, "id">) =>
    setTurns((all) => [...all, { id: nextId.current++, ...turn }]);

  function newChat() {
    chat.current = null;
    setTurns([]);
    setHold(null);
    setStep(0);
    box.current?.focus();
  }

  async function send(message: string) {
    const said = message.trim();
    if (!said || busy || !info) return;
    if (turns.at(-1)?.ended) newChat();
    say({ from: "you", text: said });
    setBusy(true);
    setPicked(null);
    setBoardOpen(false);

    let res: Response | undefined;
    let data: Reply | undefined;
    try {
      res = await fetch("/api/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat: chat.current, text: said }),
      });
      if (res.ok) data = await res.json();
    } catch {
      // No data: explained below.
    }

    if (!data) {
      if (res?.status === 503) chat.current = res.headers.get("X-Chat") ?? chat.current;
      if (res?.status === 404) chat.current = null;
      say({ from: "assistant", text: explain(res?.status), fault: true });
      setBusy(false);
      return;
    }

    chat.current = data.ended ? null : data.chat;
    say({ from: "assistant", text: data.reply, hold: data.hold, ticket: data.ticket, offers: data.offers, ended: data.ended });
    setStep((now) => (data.ticket ? 3 : data.hold?.kind === "book" ? 2 : data.offers ? 1 : now));
    setHold(data.hold);
    setBookings(data.bookings);
    setJustBooked(data.ticket?.code ?? null);
    setBusy(false);
    const about = data.ticket?.day ?? data.hold?.day ?? data.day;
    await showDay(about && info.days.includes(about) ? about : day);
  }

  function retry() {
    const last = turns.at(-2)?.text;
    setTurns((all) => all.slice(0, -2));
    if (last) send(last);
  }

  /** Put words in the message box for the visitor to finish. */
  function prefill(words: string, from = words.length, to = words.length) {
    setText(words);
    setBoardOpen(false);
    setTimeout(() => {
      box.current?.focus();
      box.current?.setSelectionRange(from, to);
    });
  }

  /** Start a message about an open time, with the number of players selected to type over. */
  function pick(slot: Slot) {
    setPicked({ day, time: slot.time });
    const start = `I'd like ${longDay(day)} at ${clock(slot.time)} for `;
    prefill(start + people(Math.min(players, slot.open)), start.length, start.length + 1);
  }

  if (failed) return <p className="blank">The page couldn&apos;t load. Check that golf.web is running, then refresh.</p>;
  if (!info) return null;
  return (
    <div className={`app ${boardOpen ? "show-board" : ""}`}>
      <Chat
        {...{ info, turns, busy, text, box, step, day, slots, players, setText, send, retry, prefill, pick, newChat }}
        hasBookings={bookings.length > 0}
        showBoard={() => setBoardOpen(true)}
      />
      <Board
        {...{ info, day, slots, hold, bookings, justBooked, busy, days, players, setPlayers, showDay, prefill, pick, send }}
        picked={picked?.day === day && text ? picked.time : null}
        hide={() => setBoardOpen(false)}
      />
    </div>
  );
}
