// The `meta` of a `slots` message (the simulated booking): three times, the zone they
// are written in and the one picked, if any. The server writes each label already formatted ("Tue 8 Dec, 10:00 AM").
import type { Message } from "./types";

export interface SlotOption {
  id: string;
  label: string;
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
    const o = item as { id?: unknown; label?: unknown } | null;
    if (o && typeof o.id === "string" && typeof o.label === "string") options.push({ id: o.id, label: o.label });
  }
  return {
    options,
    timezone: typeof meta.timezone === "string" ? meta.timezone : null,
    picked: typeof meta.picked === "string" ? meta.picked : null,
    expired: meta.expired === true,
  };
}
