import type { TickStatus } from "@/components/ui";
import type { Tick } from "./types";

// How the chat list writes a time (00-producto.md §5.1): today `HH:mm`, yesterday `Yesterday`,
// before that a short date (`3 Dec`, with the year when it is not this one).
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const pad = (n: number) => String(n).padStart(2, "0");
const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

export function formatListTime(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "";
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "";
  const days = Math.round((startOfDay(now) - startOfDay(at)) / 86_400_000);
  if (days <= 0) return `${pad(at.getHours())}:${pad(at.getMinutes())}`;
  if (days === 1) return "Yesterday";
  const date = `${at.getDate()} ${MONTHS[at.getMonth()]}`;
  return at.getFullYear() === now.getFullYear() ? date : `${date} ${at.getFullYear()}`;
}

/** The time inside a message bubble: `HH:mm` (24 h, like the list). */
export function formatBubbleTime(iso: string): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "";
  return `${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

const TICK_STATUS: Record<Tick, TickStatus> = {
  sent: "sent",
  delivered: "delivered",
  read_ai: "read-ai",
  read_human: "read-human",
};

/** The API's tick name -> the design system's `Ticks` status. */
export function tickStatus(tick: Tick | null | undefined): TickStatus | undefined {
  return tick ? TICK_STATUS[tick] : undefined;
}
