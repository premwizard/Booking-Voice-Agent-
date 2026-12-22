import { clock, money, type Slot } from "./lib";

/** Four dots: filled for each open spot. */
export const Pips = ({ open }: { open: number }) =>
  [0, 1, 2, 3].map((i) => <i key={i} className={i < open ? "pip on" : "pip"} />);

/** Open tee times to pick from. */
export default function Times({ slots, currency, choose }: {
  slots: Slot[]; currency: string; choose: (slot: Slot) => void;
}) {
  return (
    <div className="times">
      {slots.map((s, i) => (
        <button
          key={s.time}
          style={{ animationDelay: `${i * 70}ms` }}
          aria-label={`${clock(s.time)}, ${s.open} open, ${money(s.price_cents, currency)} per player`}
          onClick={() => choose(s)}
        >
          <b>{clock(s.time)}</b>
          <span><Pips open={s.open} /></span>
          <small>{money(s.price_cents, currency)} each</small>
        </button>
      ))}
    </div>
  );
}
