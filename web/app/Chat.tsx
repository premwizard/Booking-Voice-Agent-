import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";
import Hole from "./Hole";
import { clock, longDay, type Booking, type Hold, type Info, type Offers, type Slot } from "./lib";
import Ticket from "./Ticket";
import Times from "./Times";

export type Turn = {
  id: number;
  from: "you" | "assistant";
  text: string;
  fault?: boolean;
  hold?: Hold | null;
  ticket?: Booking | null;
  offers?: Offers | null;
  ended?: boolean;
};

type Props = {
  info: Info;
  turns: Turn[];
  busy: boolean;
  text: string;
  box: RefObject<HTMLTextAreaElement | null>;
  hasBookings: boolean;
  step: number;
  day: string;
  slots: Slot[] | null;
  players: number;
  setText: (text: string) => void;
  send: (text: string) => void;
  retry: () => void;
  prefill: (text: string) => void;
  pick: (slot: Slot) => void;
  newChat: () => void;
  showBoard: () => void;
};

export default function Chat(p: Props) {
  const log = useRef<HTMLDivElement>(null);

  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [p.turns, p.busy]);

  useLayoutEffect(() => {
    const box = p.box.current;
    if (!box) return;
    box.style.height = "auto";
    box.style.height = `${box.scrollHeight}px`;
  }, [p.text, p.box]);

  const submit = () => {
    if (p.busy || !p.text.trim()) return;
    p.send(p.text);
    p.setText("");
  };
  const starters = [
    "Saturday morning for two",
    "What's open tomorrow afternoon?",
    ...(p.hasBookings ? ["Cancel my booking"] : []),
  ];

  return (
    <main className="chat">
      <header className="top">
        <h1>{p.info.course}</h1>
        <button className="link only-small" onClick={p.showBoard}>Tee times</button>
        <button className="link" onClick={p.newChat} disabled={p.busy}>New chat</button>
      </header>
      <Hole step={p.step} assistant={p.info.assistant} />

      <div className="log" ref={log} role="log" aria-label="Conversation" tabIndex={0}>
        <div className="turn first">
          <div className="who">{p.info.assistant}</div>
          <div className="said">{p.info.greeting}</div>
          {!p.turns.length && <Openings {...p} />}
        </div>
        {p.turns.map((turn, i) => (
          <div key={turn.id} className={`turn ${turn.from === "you" ? "you" : ""} ${turn.fault ? "fault" : ""}`}>
            <div className={turn.from === "you" ? "hidden" : "who"}>{turn.from === "you" ? "You" : p.info.assistant}</div>
            <div className="said">{turn.from === "you" ? turn.text : <Words text={turn.text} />}</div>
            {turn.ticket && <Ticket booking={turn.ticket} info={p.info} />}
            {i === p.turns.length - 1 && !p.busy && <NextStep turn={turn} {...p} />}
          </div>
        ))}
        {p.busy && (
          <div className="turn">
            <div className="who">{p.info.assistant}</div>
            <div className="wait" role="img" aria-label="Thinking"><i /><i /><i /><i /></div>
          </div>
        )}
      </div>

      <div className="foot">
        {!p.turns.length && (
          <div className="starters">
            {starters.map((s) => (
              <button key={s} className="link" onClick={() => p.send(s)}>{s}</button>
            ))}
          </div>
        )}
        <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <textarea
            ref={p.box}
            rows={1}
            maxLength={500}
            value={p.text}
            autoFocus
            aria-label="Your message"
            placeholder="A day, a time, how many players"
            onChange={(e) => p.setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                submit();
              }
            }}
          />
          <button className="send" disabled={p.busy}>Send</button>
        </form>
      </div>
    </main>
  );
}

/** A reply that arrives word by word, over about half a second at most. */
function Words({ text }: { text: string }) {
  const words = text.split(/(\s+)/);
  const gap = Math.min(28, 500 / words.length);
  return words.map((w, i) => (w.trim() ? <span key={i} className="word" style={{ animationDelay: `${i * gap}ms` }}>{w}</span> : w));
}

/** The buttons under the latest reply, when there is an obvious next step. */
function NextStep({ turn, send, retry, prefill, newChat, day, slots, info }: Props & { turn: Turn }) {
  if (turn.fault) {
    return <div className="under"><button className="link" onClick={retry}>Send it again</button></div>;
  }
  if (turn.ended) {
    return <div className="under"><button className="link" onClick={newChat}>Start a new chat</button></div>;
  }
  if (turn.hold?.kind === "book") {
    return (
      <div className="under">
        <button className="act hold" onClick={() => send("Yes, book it.")}>Yes, book it</button>
        <button className="link" onClick={() => prefill("Actually, ")}>Change something</button>
      </div>
    );
  }
  if (turn.hold) {
    return (
      <div className="under">
        <button className="act drop" onClick={() => send("Yes, cancel it.")}>Yes, cancel it</button>
        <button className="link" onClick={() => send("No, keep the booking.")}>Keep it</button>
      </div>
    );
  }
  if (turn.offers) {
    const { day: offered, times } = turn.offers;
    // The board follows the conversation, so it has the details once it shows the same day.
    const open = offered === day ? (slots ?? []).filter((s) => times.includes(s.time)) : [];
    return <Times slots={open} currency={info.currency} choose={(s) => send(`${clock(s.time)}, please.`)} />;
  }
  return null;
}

/** Before the first message: an early, a midday and a late time that are open. */
function Openings({ day, slots, info, pick, players }: Props) {
  const open = (slots ?? []).filter((s) => !s.past && s.open >= players);
  const picks = [["08", "12"], ["12", "15"], ["15", "24"]].flatMap(
    ([from, to]) => open.find((s) => s.time >= from && s.time < to) ?? [],
  );
  return (
    <div className="openings">
      <p>{picks.length ? `Open for ${players} on ${longDay(day)}` : `Nothing open for ${players} on ${longDay(day)}. Try another day.`}</p>
      <Times key={day + players} slots={picks} currency={info.currency} choose={pick} />
    </div>
  );
}
