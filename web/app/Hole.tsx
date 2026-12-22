/** The booking drawn as a golf hole: the ball gets closer to the flag as it gets closer to done. */

const FLIGHT = "M30 54 Q165 -14 300 46 Q500 -30 688 56 L742 52";
const STOPS = [0, 38.18, 92.61, 100]; // how far along FLIGHT each step is, in percent

export default function Hole({ step, assistant }: { step: number; assistant: string }) {
  const steps = [`Tell ${assistant} when`, "Pick a time", "Say yes", "Booked"];
  return (
    <div className="hole">
      <svg viewBox="0 0 784 96" aria-hidden="true">
        <g className="trees">
          <circle cx="118" cy="20" r="9" /><circle cx="134" cy="14" r="7" /><circle cx="392" cy="84" r="8" />
          <circle cx="407" cy="88" r="6" /><circle cx="548" cy="12" r="8" /><circle cx="564" cy="17" r="6" />
          <circle cx="216" cy="88" r="7" /><circle cx="646" cy="86" r="8" /><circle cx="662" cy="90" r="5" />
        </g>
        <path className="fairway" d="M74 58C120 26 190 34 262 28S390 34 452 48S580 66 640 50C668 42 672 66 644 76C574 96 494 84 424 70S300 62 232 68S104 88 80 78C66 72 66 64 74 58Z" />
        <path className="sand" d="M352 24C364 16 388 18 392 26S372 38 360 35S344 30 352 24Z" />
        <path className="sand" d="M668 24C680 18 696 20 694 28S674 38 666 34S660 28 668 24Z" />
        <path className="green" d="M690 44C704 28 758 26 770 44S758 76 728 76S678 62 690 44Z" />
        <rect className="tee" x="12" y="44" width="36" height="20" rx="2" />
        <ellipse className="cup" cx="742" cy="53" rx="5" ry="2.5" />
        <path className="pole" d="M742 53V10" />
        <path className={`flag ${step === 3 ? "wave" : ""}`} d="M743 10L766 17L743 25Z" />
        <circle className={`ball ${step === 3 ? "in" : ""}`} r="5" style={{ offsetPath: `path("${FLIGHT}")`, offsetDistance: `${STOPS[step]}%` }} />
      </svg>
      <ol>
        {steps.map((name, i) => (
          <li key={name} className={i < step ? "done" : ""} aria-current={i === step ? "step" : undefined}>{name}</li>
        ))}
      </ol>
    </div>
  );
}
