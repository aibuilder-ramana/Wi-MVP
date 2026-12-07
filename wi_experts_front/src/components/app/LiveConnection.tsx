"use client";
// The chats area's "Connecting…" strip (00-producto.md §8), driven by the stream's state
// (src/lib/chats/use-events.ts). Shown after a short delay so a navigation or a quick
// reconnect doesn't flash it; shown at once when the stream stopped (too many tabs).
import { useEffect, useState } from "react";
import { ConnectionBanner } from "@/components/ui";
import { useConnection } from "@/lib/chats/store";

const SHOW_AFTER_MS = 1_500;

export function LiveConnection() {
  const { status, stopReason, since } = useConnection();
  const down = status === "connecting" || status === "reconnecting" || (status === "stopped" && stopReason === "too_many_streams");
  // The `since` whose delay has passed: the strip shows only for that same outage.
  const [elapsedFor, setElapsedFor] = useState<number | null>(null);

  useEffect(() => {
    if (!down) return;
    const timer = setTimeout(() => setElapsedFor(since), Math.max(0, since + SHOW_AFTER_MS - Date.now()));
    return () => clearTimeout(timer);
  }, [down, since]);

  const visible = down && (status === "stopped" || elapsedFor === since);
  return visible ? <ConnectionBanner /> : null;
}
