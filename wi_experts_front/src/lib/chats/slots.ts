// The `meta` of a `slots` message (the simulated booking): three times, the zone they
// are written in and the one picked, if any. The server writes each label already formatted ("Tue 8 Dec, 10:00 AM")
// in the user's zone; the expert, who may live elsewhere (D7, D40), gets them rewritten in their own (`slotLabel`).
import type { Message } from "./types";

export interface SlotOption {
  id: string;
  label: string;
  /** The exact start (ISO with offset), when the server sent it. */
  starts_at?: string;
}

export interface SlotsMeta {
  options: SlotOption[];
  /** IANA name of the zone the labels are in ("Asia/Kolkata"). */
  timezone: string | null;
  /** The `id` of the picked option, or null while none is. */
  picked: string | null;
  /** The server replaced this proposal after a taken time: its options are no longer usable. */
  expired: boolean;
}

/** Reads `meta` defensively: anything unexpected is left out. */
export function readSlots(message: Message): SlotsMeta {
  const meta = message.meta;
  const raw = Array.isArray(meta.options) ? meta.options : [];
  const options: SlotOption[] = [];
  for (const item of raw) {
    const o = item as { id?: unknown; label?: unknown; starts_at?: unknown } | null;
    if (o && typeof o.id === "string" && typeof o.label === "string") {
      options.push({ id: o.id, label: o.label, ...(typeof o.starts_at === "string" ? { starts_at: o.starts_at } : {}) });
    }
  }
  return {
    options,
    timezone: typeof meta.timezone === "string" ? meta.timezone : null,
    picked: typeof meta.picked === "string" ? meta.picked : null,
    expired: meta.expired === true,
  };
}

/** This device's zone (IANA), or null if the browser doesn't say. */
export function deviceZone(): string | null {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
}

/** "Tue 8 Dec, 10:00 AM" for an ISO instant in `timeZone`, the server's label format; null if unreadable. */
export function slotLabel(iso: string, timeZone: string): string | null {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  try {
    const parts = Object.fromEntries(
      new Intl.DateTimeFormat("en-US", {
        timeZone, weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true,
      }).formatToParts(date).map((part) => [part.type, part.value]),
    );
    return `${parts.weekday} ${parts.day} ${parts.month}, ${parts.hour}:${parts.minute} ${parts.dayPeriod}`;
  } catch {
    return null;
  }
}

/** The same slots, labelled in `timeZone` (the expert's view). Options without a readable start keep their label. */
export function inZone(slots: SlotsMeta, timeZone: string | null): SlotsMeta {
  if (!timeZone) return slots;
  const options = slots.options.map((o) => ({ ...o, label: (o.starts_at && slotLabel(o.starts_at, timeZone)) || o.label }));
  return { ...slots, options, timezone: timeZone };
}

/** "Consultation booked: <time> (simulated …)" with the time in `timeZone`; null if `meta` has no start. */
export function bookedText(meta: Record<string, unknown>, timeZone: string | null): string | null {
  if (!timeZone || meta.event !== "booked" || typeof meta.starts_at !== "string") return null;
  const label = slotLabel(meta.starts_at, timeZone);
  return label ? `Consultation booked: ${label} (simulated — nothing is charged).` : null;
}
