import { Fragment, useState } from "react";
import {
  clock, dateText, hour, longDay, money, people, shortDay,
  type Booking, type DayInfo, type Hold, type Info, type Slot,
} from "./lib";
import PlayerPicker from "./PlayerPicker";
import { Pips } from "./Times";

const MINUTES = ["00", "10", "20", "30", "40", "50"];
// The light through the day, shown beside each hour.
const SKY: Record<string, string> = {
  "07": "#eba36c", "08": "#f3cf97", "15": "#f0cf6a", "16": "#eda64a", "17": "#d9713a",
};

type Props = {
  info: Info;
  day: string;
  days: DayInfo[];
  slots: Slot[] | null; // null: they could not be loaded
  hold: Hold | null;
  picked: string | null; // the time in the message being written
  bookings: Booking[];
  justBooked: string | null;
  busy: boolean;
  players: number;
  setPlayers: (players: number) => void;
  showDay: (day: string) => void;
  prefill: (text: string) => void;
  pick: (slot: Slot) => void;
  send: (text: string) => void;
  hide: () => void;
};

export default function Board(p: Props) {
  const [look, setLook] = useState<Slot | null>(null); // the slot being pointed at
  const { days, currency } = p.info;
  const at = days.indexOf(p.day);

  // Hours that share a price sit together under it.
  const rates: { price: number; hours: string[] }[] = [];
  for (const s of p.slots ?? []) {
    const h = s.time.slice(0, 2);
    if (rates.at(-1)?.price !== s.price_cents) rates.push({ price: s.price_cents, hours: [] });
    if (!rates.at(-1)!.hours.includes(h)) rates.at(-1)!.hours.push(h);
  }
  const fits = p.slots?.filter((s) => !s.past && s.open >= p.players).length ?? 0;

  return (
    <aside className="board" aria-label="Tee times">
      <button className="link back" onClick={p.hide}>Back to chat</button>
      <div className="board-head">
        <h2 key={p.day}>{longDay(p.day)}</h2>
        <button className="step" aria-label="Previous day" disabled={at <= 0} onClick={() => p.showDay(days[at - 1])}>‹</button>
        <button className="step" aria-label="Next day" disabled={at >= days.length - 1} onClick={() => p.showDay(days[at + 1])}>›</button>
      </div>

      <div className="days">
        {days.map((d) => {
          const known = p.days.find((x) => x.day === d);
          const booked = p.bookings.some((b) => b.day === d);
          const weekend = ["Sat", "Sun"].includes(dateText(d, { weekday: "short" }));
          return (
            <button
              key={d}
              className={weekend ? "weekend" : ""}
              aria-label={`${longDay(d)}${known ? `, ${known.open} open times` : ""}${booked ? ", you have a booking" : ""}`}
              aria-pressed={d === p.day}
              onClick={() => p.showDay(d)}
            >
              {dateText(d, { weekday: "short" }).slice(0, 2)}
              <b>{dateText(d, { day: "numeric" })}</b>
              <span className="fill"><i style={{ transform: `scaleX(${known?.total ? known.open / known.total : 0})` }} /></span>
              {booked && <i className="booked" />}
            </button>
          );
        })}
      </div>

      <div className="tools">
        <span>Players</span>
        <PlayerPicker players={p.players} choose={p.setPlayers} />
        <p className="readout">
          {look ? (
            <><b>{clock(look.time)}</b> {look.open} open, {money(look.price_cents * p.players, currency)} for {p.players}</>
          ) : (
            <><b>{fits}</b> {fits === 1 ? "time" : "times"} with room for {p.players}</>
          )}
        </p>
      </div>

      {p.slots ? (
        <table key={p.day} onMouseLeave={() => setLook(null)}>
          <thead>
            <tr>
              <td className="corner" />
              {MINUTES.map((m) => <th key={m} scope="col" className={look?.time.endsWith(m) ? "on" : ""}>:{m}</th>)}
            </tr>
          </thead>
          <tbody>
            {rates.map(({ price, hours }, r) => (
              <Fragment key={hours[0]}>
                <tr className="rate">
                  <th colSpan={7} scope="rowgroup">
                    <span>{r > 0 ? "Twilight" : "Daytime"} <b>{money(price, currency)}</b> each</span>
                  </th>
                </tr>
                {hours.map((h) => (
                  <tr key={h} style={{ animationDelay: `${(+h - 7) * 28}ms` }}>
                    <th scope="row" className={look?.time.startsWith(h) ? "on" : ""} style={{ borderColor: SKY[h] ?? "#bfdbe0" }}>{hour(+h)}</th>
                    {MINUTES.map((m) => (
                      <td key={m}><Cell {...p} look={setLook} slot={p.slots!.find((s) => s.time === `${h}:${m}`)} /></td>
                    ))}
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      ) : (
        <p>Tee times couldn&apos;t be loaded. Pick a day to try again.</p>
      )}

      <div className="key">
        <span><i className="pip on" /> open spot</span>
        <span><i className="pip" /> taken</span>
        <span><i className="swatch pencil" /> waiting for your yes</span>
        <span><i className="swatch ink" /> yours</span>
      </div>

      <section className="mine-list">
        <h3>Your bookings</h3>
        {p.bookings.length ? (
          <ul>
            {p.bookings.map((b) => (
              <li key={b.code}>
                <button className="go" onClick={() => p.showDay(b.day)}>
                  {shortDay(b.day)}, {clock(b.time)} <small>{people(b.players)}</small>
                </button>
                <small>code {b.code}</small>
                <button
                  disabled={p.busy}
                  aria-label={`Cancel ${shortDay(b.day)} at ${clock(b.time)}`}
                  onClick={() => p.send(`Cancel my booking ${b.code}.`)}
                >
                  Cancel
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p>Nothing booked yet. Pick an open time above to start.</p>
        )}
      </section>
    </aside>
  );
}

function Cell(p: Props & { slot?: Slot; look: (slot: Slot | null) => void }) {
  const { slot } = p;
  if (!slot) return null;
  const isHere = (x: { day: string; time: string }) => x.day === p.day && x.time === slot.time;
  const time = clock(slot.time);

  if (p.hold && isHere(p.hold)) {
    const what = p.hold.kind === "book" ? "waiting for your yes" : "waiting for you to confirm cancelling";
    return <span className="held" role="img" aria-label={`${time}, ${what}`}>Held</span>;
  }
  const mine = p.bookings.find(isHere);
  if (mine) {
    return (
      <button
        className={`mine ${p.justBooked === mine.code ? "inked" : ""}`}
        aria-label={`${time}, your booking, ${people(mine.players)}`}
        onClick={() => p.prefill(`About my booking on ${longDay(p.day)} at ${time}: `)}
      >
        You
      </button>
    );
  }
  if (slot.past) {
    return <span className="shut" role="img" aria-label={`${time}, already gone`}><i className="past" /></span>;
  }
  if (slot.open < p.players) {
    const why = slot.open ? `only ${slot.open} open` : "full";
    return <span className="shut" role="img" aria-label={`${time}, ${why}`} onMouseEnter={() => p.look(null)}><Pips open={slot.open} /></span>;
  }
  return (
    <button
      className={p.picked === slot.time ? "picked" : ""}
      aria-label={`${time}, ${slot.open} open, ${money(slot.price_cents, p.info.currency)} per player`}
      onMouseEnter={() => p.look(slot)}
      onFocus={() => p.look(slot)}
      onBlur={() => p.look(null)}
      onClick={() => p.pick(slot)}
    >
      <Pips open={slot.open} />
    </button>
  );
}
