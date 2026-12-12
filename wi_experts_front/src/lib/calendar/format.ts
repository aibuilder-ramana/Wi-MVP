// Calendar dates and times: always in the zone the server says (the expert's
// saved availability zone), never the browser's. Dates without a time
// (YYYY-MM-DD) are handled as calendar dates at UTC noon, so a browser west
// of UTC never shifts them a day.
import type { Availability, Consultation, JoinData } from "./types";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;
const WEEKDAY_LETTERS = ["M", "T", "W", "T", "F", "S", "S"] as const;

export const dateFromKey = (key: string): Date => new Date(`${key}T12:00:00Z`);

export function addDays(key: string, days: number): string {
  const date = dateFromKey(key);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/** The date key (YYYY-MM-DD) of an instant in `timeZone`. */
export function dateKey(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
  }).format(new Date(iso));
}

export function todayKey(timeZone: string): string {
  return dateKey(new Date().toISOString(), timeZone);
}

export function formatTime(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-US", {
    timeZone, hour: "numeric", minute: "2-digit",
  }).format(new Date(iso));
}

/** "9:00 AM" from minutes from midnight (1440 = 12:00 AM). */
export function formatMinute(minute: number): string {
  const normalized = minute >= 1440 ? 0 : minute;
  const hour = Math.floor(normalized / 60);
  const rest = normalized % 60;
  const date = new Date(Date.UTC(2000, 0, 1, hour, rest));
  return new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "UTC" }).format(date);
}

/** "THURSDAY, DEC 10" (or "TODAY") for an agenda group. */
export function dayHeading(key: string, timeZone: string): string {
  if (key === todayKey(timeZone)) return "TODAY";
  return new Intl.DateTimeFormat("en-US", {
    weekday: "long", month: "short", day: "numeric", timeZone: "UTC",
  }).format(dateFromKey(key)).toUpperCase();
}

/** "Dec 10" for a compact date column. */
export function monthDay(key: string): string {
  return new Intl.DateTimeFormat("en-US", {
    month: "short", day: "numeric", timeZone: "UTC",
  }).format(dateFromKey(key));
}

/** "Thu, Dec 10" for the past list. */
export function shortDate(key: string): string {
  return new Intl.DateTimeFormat("en-US", {
    weekday: "short", month: "short", day: "numeric", timeZone: "UTC",
  }).format(dateFromKey(key));
}

/**
 * "NEXT · TODAY 4:00 PM", "NEXT · TOMORROW 10:00 AM", or the weekday.
 * With the server's Join state, "STARTING SOON" comes from its seconds, not
 * the device clock; without it (no Meet), the old local rule stays.
 */
export function nextOverline(
  consultation: Consultation,
  timeZone: string,
  join?: JoinData | null,
  now = new Date(),
): string {
  const start = new Date(consultation.starts_at);
  if (join?.state === "open" && join.seconds_to_start > 0) return "STARTING SOON";
  if (!join && start.getTime() - now.getTime() <= 10 * 60_000 && start.getTime() > now.getTime()) {
    return "STARTING SOON";
  }
  const key = dateKey(consultation.starts_at, timeZone);
  const today = todayKey(timeZone);
  const time = formatTime(consultation.starts_at, timeZone);
  if (key === today) return `NEXT · TODAY ${time}`;
  if (key === addDays(today, 1)) return `NEXT · TOMORROW ${time}`;
  const day = new Intl.DateTimeFormat("en-US", {
    weekday: "short", month: "short", day: "numeric", timeZone: "UTC",
  }).format(dateFromKey(key)).toUpperCase();
  return `NEXT · ${day} · ${time}`;
}

/** The seven Monday–Sunday days of the week that contains `key`. */
export function weekOf(key: string): Array<{ date: string; weekday: string; day: number }> {
  const date = dateFromKey(key);
  const mondayOffset = (date.getUTCDay() + 6) % 7;
  const monday = addDays(key, -mondayOffset);
  return Array.from({ length: 7 }, (_, index) => {
    const dayKey = addDays(monday, index);
    return { date: dayKey, weekday: WEEKDAY_LETTERS[index], day: dateFromKey(dayKey).getUTCDate() };
  });
}

/** "Mon–Fri" (or the list of the chosen days). */
export function weekdaysLabel(mask: number): string {
  const days = WEEKDAYS.filter((_, index) => mask & (1 << index));
  if (days.length === 0) return "No days";
  if (days.length === 7) return "Every day";
  if (mask === 31) return "Mon–Fri";
  if (mask === 96) return "Sat–Sun";
  return days.join(", ");
}

/** "Mon–Fri · 9:00 AM – 6:00 PM · up to 5 a day". */
export function scheduleLine(availability: Availability): string {
  return `${weekdaysLabel(availability.weekdays)} · ${formatMinute(availability.start_minute)} – `
    + `${formatMinute(availability.end_minute)} · up to ${availability.max_per_day} a day`;
}

/** "Dec 24 – Jan 2" for a time-off range. */
export function timeOffLabel(startsOn: string, endsOn: string): string {
  const format = (key: string) => new Intl.DateTimeFormat("en-US", {
    month: "short", day: "numeric", timeZone: "UTC",
  }).format(dateFromKey(key));
  return startsOn === endsOn ? format(startsOn) : `${format(startsOn)} – ${format(endsOn)}`;
}

/** "Today 4:00 PM", "Tomorrow 10:00 AM" or "Thu, Dec 10 at 4:00 PM". */
export function consultationWhen(consultation: Consultation, timeZone: string): string {
  const key = dateKey(consultation.starts_at, timeZone);
  const today = todayKey(timeZone);
  const time = formatTime(consultation.starts_at, timeZone);
  if (key === today) return `Today ${time}`;
  if (key === addDays(today, 1)) return `Tomorrow ${time}`;
  return `${shortDate(key)} at ${time}`;
}

/** Always the weekday and date, for the cancel confirmation. */
export function cancelWhen(consultation: Consultation, timeZone: string): string {
  return `${shortDate(dateKey(consultation.starts_at, timeZone))} at ${formatTime(consultation.starts_at, timeZone)}`;
}
