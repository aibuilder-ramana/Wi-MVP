"use client";
// The Meet room state of one consultation (D41), kept live without trusting
// the device clock: the server says how many seconds are left to each
// boundary, so the next request is scheduled with those numbers. It also
// refetches when the tab comes back and when the consultation changes
// (booked or canceled): the user's JoinCard must flip to "canceled" too.
import { useEffect, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { getJoin } from "@/lib/api/calendar";
import type { JoinData } from "./types";

const MAX_TIMEOUT_MS = 60 * 60 * 1000;
const MIN_TIMEOUT_MS = 1_000;
const RETRY_MS = 30_000;

interface StoredJoin {
  key: string;
  join: JoinData | null;
}

export function useJoin(
  chatId: string | null | undefined,
  consultationId: string | null | undefined,
  initial: JoinData | null = null,
): JoinData | null {
  const key = `${chatId ?? ""}:${consultationId ?? ""}`;
  const [stored, setStored] = useState<StoredJoin>(() => ({ key, join: initial }));
  // A different chat/consultation starts from its own first paint; the effect
  // below then fetches the truth. No state is written synchronously in it.
  const join = stored.key === key ? stored.join : initial;

  useEffect(() => {
    if (!chatId || !consultationId) return;
    const chat = chatId;
    const consultation = consultationId;
    let cancelled = false;
    let timer: number | null = null;
    const store = (value: JoinData | null) => setStored({ key, join: value });
    const clear = () => {
      if (timer !== null) window.clearTimeout(timer);
      timer = null;
    };

    async function refresh() {
      try {
        const data = await getJoin(chat, consultation);
        if (cancelled) return;
        store(data);
        schedule(data);
      } catch (error) {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 404) {
          // No Meet for this consultation: nothing to join (yet).
          store(null);
          clear();
          return;
        }
        // A transient failure keeps the last state and retries; a success reschedules.
        clear();
        timer = window.setTimeout(() => void refresh(), RETRY_MS);
      }
    }

    function schedule(data: JoinData | null) {
      clear();
      if (cancelled || !data || data.state === "closed" || data.state === "canceled") return;
      const boundaries = [data.seconds_to_open, data.seconds_to_start, data.seconds_to_end, data.seconds_to_close]
        .filter((seconds) => seconds > 0);
      if (boundaries.length === 0) return;
      const delay = Math.min(Math.min(...boundaries) * 1_000, MAX_TIMEOUT_MS);
      timer = window.setTimeout(() => void refresh(), Math.max(delay, MIN_TIMEOUT_MS));
    }

    const changed = (event: Event) => {
      const detail = (event as CustomEvent<{ consultation_id?: string }>).detail;
      if (detail?.consultation_id === consultation) void refresh();
    };
    const visible = () => {
      if (document.visibilityState === "visible") void refresh();
    };

    void refresh();
    window.addEventListener("wi:consultation-changed", changed);
    document.addEventListener("visibilitychange", visible);
    return () => {
      cancelled = true;
      clear();
      window.removeEventListener("wi:consultation-changed", changed);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [chatId, consultationId, key]);

  return join;
}
