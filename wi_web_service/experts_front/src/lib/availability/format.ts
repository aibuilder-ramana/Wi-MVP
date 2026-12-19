// Times and sentences for the availability screens.
import type { Range, Settings } from "./api";

export const DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const PARTS = [
  { key: "m", label: "Morning", range: [480, 720] as Range },
  { key: "a", label: "Afternoon", range: [720, 1020] as Range },
  { key: "e", label: "Evening", range: [1020, 1260] as Range },
];

export function clock(minute: number): string {
  const hour = Math.floor(minute / 60) % 24;
  const rest = minute % 60;
  return `${hour % 12 || 12}${rest ? `:${String(rest).padStart(2, "0")}` : ""} ${hour >= 12 ? "PM" : "AM"}`;
}

export const span = (range: Range) => `${clock(range[0])} – ${clock(range[1])}`;

export function merge(ranges: Range[]): Range[] {
  const out: Range[] = [];
  for (const [start, end] of [...ranges].sort((a, b) => a[0] - b[0])) {
    const last = out[out.length - 1];
    if (last && start <= last[1]) last[1] = Math.max(last[1], end);
    else out.push([start, end]);
  }
  return out;
}

const dayNames = (days: number[]) => {
  if (days.length === 7) return "Every day";
  const run = days.every((day, i) => !i || day === days[i - 1] + 1);
  return run && days.length > 2
    ? `${DAY_SHORT[days[0]]} – ${DAY_SHORT[days[days.length - 1]]}`
    : days.map((day) => DAY_SHORT[day]).join(", ");
};

/** "Mon – Fri" / "5 PM – 9 PM" rows, days with the same hours together. */
export function hourRows(settings: Settings): { days: string; hours: string }[] {
  const groups = new Map<string, number[]>();
  settings.windows.forEach((ranges, day) => {
    if (!ranges.length) return;
    const key = JSON.stringify(ranges);
    groups.set(key, [...(groups.get(key) ?? []), day]);
  });
  return [...groups].map(([key, days]) => ({ days: dayNames(days), hours: (JSON.parse(key) as Range[]).map(span).join(", ") }));
}

export const limitText = (max: number | null) =>
  max === null ? "No daily limit" : max === 1 ? "One call a day" : `Up to ${max} calls a day`;

export const summary = (settings: Settings) =>
  `${hourRows(settings).map((row) => `${row.days} ${row.hours}`).join(", ")}. ${limitText(settings.max_per_day)}.`;

/** Minutes from midnight of an instant, on the wall clock of `zone`. */
export function minuteIn(iso: string, zone: string): number {
  const parts = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: zone })
    .formatToParts(new Date(iso));
  const value = (type: string) => Number(parts.find((p) => p.type === type)?.value ?? 0);
  return value("hour") * 60 + value("minute");
}

export const timeIn = (iso: string, zone: string) =>
  new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: zone }).format(new Date(iso));

/** "Mon, Dec 21" for a YYYY-MM-DD date. */
export const dateLabel = (day: string) =>
  new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" })
    .format(new Date(`${day}T12:00:00Z`));

export const whenLabel = (iso: string, zone: string) =>
  `${new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: zone }).format(new Date(iso))} at ${timeIn(iso, zone)}`;
