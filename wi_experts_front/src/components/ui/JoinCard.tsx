"use client";
// design-system/components/JoinCard/README.md
// The Google Meet room of one consultation (D41). The backend decides the
// state; this only draws it: disabled before it opens (with a countdown, so no
// time zone is involved), the link while it is open, and the ended/canceled
// line afterwards.
import { useEffect, useState } from "react";
import { Button } from "./Button";

const TICK_MS = 10_000;

/** "Opens in 3 days" → "Opens in 23 hours" → "Opens in 59 minutes". Only a label: the server decides when it opens. */
export function opensInLabel(seconds: number): string {
  const plural = (n: number, unit: string) => `${n} ${unit}${n === 1 ? "" : "s"}`;
  if (seconds >= 86_400) return `Opens in ${plural(Math.floor(seconds / 86_400), "day")}`;
  if (seconds >= 3_600) return `Opens in ${plural(Math.floor(seconds / 3_600), "hour")}`;
  return `Opens in ${plural(Math.max(1, Math.ceil(seconds / 60)), "minute")}`;
}

type JoinCardState = "not_yet" | "open" | "closed" | "canceled";

export function JoinCard({
  state,
  opensAt,
  meetUrl,
  compact = false,
}: {
  state: JoinCardState;
  /** ISO instant when the room opens (drives the "Opens in …" countdown). */
  opensAt: string;
  /** The link; only used while `state === "open"`. */
  meetUrl: string | null;
  /** A shorter button, for inside a chat bubble. */
  compact?: boolean;
}) {
  const size = compact ? "compact" : "default";
  // Only the label reads the device clock; the switch to "open" comes from the server.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (state !== "not_yet") return;
    const timer = window.setInterval(() => setNow(Date.now()), TICK_MS);
    return () => window.clearInterval(timer);
  }, [state]);
  if (state === "not_yet") {
    const seconds = Math.max(0, Math.ceil((new Date(opensAt).getTime() - now) / 1_000));
    return (
      <Button variant="secondary" size={size} disabled hint={opensInLabel(seconds)}>
        Join Google Meet
      </Button>
    );
  }
  if (state === "open") {
    return meetUrl ? (
      <Button href={meetUrl} external size={size}>
        Join Google Meet
      </Button>
    ) : null;
  }
  return (
    <p className="caption m-0 text-text-secondary">
      {state === "closed" ? "This consultation has ended." : "This consultation was canceled."}
    </p>
  );
}
