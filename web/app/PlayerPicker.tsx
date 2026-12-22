/** How many are playing: filters the open times and goes into the messages written for the visitor. */
export default function PlayerPicker({ players, choose }: { players: number; choose: (n: number) => void }) {
  return (
    <div className="players" role="radiogroup" aria-label="Players">
      <i className="thumb" style={{ transform: `translateX(${(players - 1) * 100}%)` }} />
      {[1, 2, 3, 4].map((n) => (
        <label key={n}>
          <input type="radio" name="players" checked={n === players} onChange={() => choose(n)} />
          <span>{n}</span>
        </label>
      ))}
    </div>
  );
}
