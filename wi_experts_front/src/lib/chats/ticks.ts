// Ticks on the client (plan: 01-tecnica.md §3, 00-producto.md §6.1).
//
// The server sends each message with its ticks at the moment it is read, and
// afterwards only the chat's marks (`ticks` event: delivered / read instants of
// each side). The client derives the new ticks from those marks.
//
// KEEP IN SYNC with wi_web_service/expert_chats/rules.py::ticks_for: the same
// rule must give the same tick on both sides. If one changes, change the other.
import type { Message, Tick, TickMarks } from "./types";

const RANK: Record<Tick, number> = { sent: 0, delivered: 1, read_ai: 2, read_human: 3 };

/** The stronger of two ticks (marks never move back, so a tick never goes down). */
export function maxTick(a: Tick | null, b: Tick | null): Tick | null {
  if (a === null) return b;
  if (b === null) return a;
  return RANK[a] >= RANK[b] ? a : b;
}

const ISO = /^(\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?)(?:\.(\d+))?(Z|[+-]\d\d:?\d\d)?$/;

/**
 * An ISO instant in microseconds since the epoch. The backend keeps microseconds and a
 * read mark is exactly a message's `created_at`, so millisecond `Date`s could call two
 * different messages "the same instant". Returns NaN for something that isn't an ISO date.
 */
export function instantMicros(iso: string): number {
  const match = ISO.exec(iso);
  if (!match) return Number.NaN;
  const [, main, fraction = "", zone = "Z"] = match;
  const millis = Date.parse(`${main}${zone}`);
  const micros = Number((fraction + "000000").slice(0, 6));
  return millis * 1000 + micros;
}

function reached(mark: string | null, createdAt: number): boolean {
  return mark !== null && instantMicros(mark) >= createdAt;
}

/** The tick the sender of a message sees, from the chat's marks. Null for system lines. */
export function ticksFromMarks(
  sender: Message["sender"] | "wi",
  createdAtIso: string,
  marks: TickMarks,
): Tick | null {
  const t = instantMicros(createdAtIso);
  if (Number.isNaN(t)) return null;
  if (sender === "user") {
    if (reached(marks.expert_read_at, t)) return "read_human";
    if (reached(marks.twin_read_at, t)) return "read_ai";
    return reached(marks.expert_delivered_at, t) ? "delivered" : "sent";
  }
  if (sender === "twin" || sender === "expert") {
    if (reached(marks.user_read_at, t)) return "read_human";
    return reached(marks.user_delivered_at, t) ? "delivered" : "sent";
  }
  return null;
}

/**
 * A message's ticks with the marks I know: only my finished messages have ticks; the
 * server's value and the marks' value are merged upwards (an event can be older than
 * the GET that brought the message, or the other way around).
 */
export function messageTicks(message: Message, marks: TickMarks | undefined): Tick | null {
  if (!message.mine || message.status !== "done" || message.kind === "system") return null;
  if (!marks) return message.ticks;
  return maxTick(message.ticks, ticksFromMarks(message.sender, message.created_at, marks));
}
