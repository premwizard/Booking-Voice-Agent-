export type Booking = {
  starts_at: string; code: string; day: string; time: string; players: number; total_cents: number; name: string;
};
export type Hold = { kind: "book" | "cancel"; day: string; time: string; players: number };
export type DayInfo = { day: string; open: number; total: number };
export type Offers = { day: string; times: string[] };
export type Slot = { time: string; open: number; price_cents: number; past: boolean };
export type Info = {
  assistant: string; course: string; currency: string; greeting: string; days: string[];
  bookings: Booking[];
};
export type Reply = {
  chat: string; reply: string; ended: boolean; day: string | null; hold: Hold | null;
  ticket: Booking | null; bookings: Booking[]; offers: Offers | null;
};

// Days are plain course-local strings, so the browser's own time zone never shifts them.
export const dateText = (day: string, options: Intl.DateTimeFormatOptions) =>
  new Date(day + "T12:00:00Z").toLocaleDateString("en-US", { timeZone: "UTC", ...options });
export const longDay = (day: string) =>
  dateText(day, { weekday: "long", month: "long", day: "numeric" });
export const shortDay = (day: string) =>
  dateText(day, { weekday: "short", month: "short", day: "numeric" });

export const hour = (h: number) => `${h % 12 || 12} ${h < 12 ? "AM" : "PM"}`;
export function clock(time: string) {
  const [h, m] = time.split(":");
  return `${+h % 12 || 12}:${m} ${+h < 12 ? "AM" : "PM"}`;
}
export const people = (n: number) => (n === 1 ? "1 player" : `${n} players`);
export const money = (cents: number, currency: string) =>
  (currency === "dollars" ? "$" : "") + (cents / 100).toLocaleString("en-US");
