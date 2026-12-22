import { useState } from "react";
import { clock, money, people, shortDay, type Booking, type Info } from "./lib";

function saveToCalendar(b: Booking, course: string) {
  const stamp = (d: Date) => d.toISOString().replace(/[-:]|\.\d+/g, "");
  const escape = (s: string) => s.replace(/[\\;,]/g, "\\$&");
  const lines = [
    "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Tee Time Voice Agent//EN", "BEGIN:VEVENT",
    `UID:${b.code}@tee-time-voice-agent`, `DTSTAMP:${stamp(new Date())}`,
    `DTSTART:${stamp(new Date(b.starts_at))}`, `SUMMARY:${escape(`Golf at ${course}`)}`,
    `DESCRIPTION:${escape(`${people(b.players)}, booking code ${b.code}`)}`,
    "END:VEVENT", "END:VCALENDAR", "",
  ];
  const url = URL.createObjectURL(new Blob([lines.join("\r\n")], { type: "text/calendar" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `tee-time-${b.code}.ics`;
  link.click();
  URL.revokeObjectURL(url);
}

export default function Ticket({ booking: b, info }: { booking: Booking; info: Info }) {
  const [copied, setCopied] = useState<boolean | null>(null);
  async function copy() {
    try {
      await navigator.clipboard.writeText(b.code);
      setCopied(true);
    } catch {
      setCopied(false);
    }
    setTimeout(() => setCopied(null), 2000);
  }
  return (
    <div className="ticket-wrap">
      <div className="ticket">
        <div>
          <div className="slot">{shortDay(b.day)}, {clock(b.time)}</div>
          <div className="party">{b.name}, {people(b.players)}, {money(b.total_cents, info.currency)}</div>
        </div>
        <div className="code">
          <b aria-label={b.code}>
            {[...b.code].map((digit, i) => (
              <span key={i} style={{ animationDelay: `${350 + i * 80}ms` }}>{digit}</span>
            ))}
          </b>
          <small>booking code</small>
        </div>
      </div>
      <div className="ticket-links">
        <button className="link" onClick={copy}>
          {copied === null ? "Copy code" : copied ? "Copied" : "Couldn't copy"}
        </button>
        <button className="link" onClick={() => saveToCalendar(b, info.course)}>Add to calendar</button>
      </div>
    </div>
  );
}
