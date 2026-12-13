"use client";
// The tab's one EventSource to GET /api/chats/events.
//
// - One per tab: screens call useChatEvents() (AppShell does it); the connection is
//   reference-counted and closes a few seconds after the last screen goes, so moving
//   between screens keeps the same stream.
// - Every event goes to the store (store.ts). After each (re)open the store refetches
//   the list and the open chat if they were loaded before the stream was listening,
//   and resends what waited for the network.
// - Network drops: the browser reconnects by itself (`retry: 3000` from the server).
//   An HTTP error closes the EventSource for good, and it can't tell us the status, so
//   one plain fetch of the same URL finds it out: 401 (signed out), 404 (chats off)
//   and 429 (more than 5 tabs) stop for good; anything else retries with backoff.
//   429 is never retried in a loop: only when the tab comes back to the foreground or
//   the network comes back.
// - Development: the Next rewrite passes the stream through unbuffered (verified in E12),
//   so the URL is the same in dev and production.
import { useEffect } from "react";
import { CHAT_EVENTS_PATH } from "@/lib/api/chats";
import { refreshSession } from "./session";
import {
  applyChatEvent,
  applyMessageEvent,
  applyTicksEvent,
  applyTypingEvent,
  getChatsState,
  loadChatList,
  resyncSince,
  setConnection,
  type StopReason,
} from "./store";
import type { ChatEvent, ConsultationChangedEvent, MessageEvent, TicksEvent, TypingEvent } from "./types";

const BACKOFF_MS = [1_000, 2_000, 4_000, 8_000, 16_000, 30_000];
/** Keep the stream this long after the last screen lets go (a navigation unmounts and mounts again). */
const RELEASE_GRACE_MS = 3_000;

let source: EventSource | null = null;
let users = 0;
let attempts = 0;
let subscribedAt = 0;
let retryTimer: ReturnType<typeof setTimeout> | null = null;
let releaseTimer: ReturnType<typeof setTimeout> | null = null;
let probe: AbortController | null = null;
let windowHooked = false;

function handler<T>(apply: (data: T) => void) {
  return (event: Event) => {
    try {
      apply(JSON.parse((event as globalThis.MessageEvent<string>).data) as T);
    } catch {
      // A frame we can't read: skip it (never log its content). A reconnect refetches anyway.
    }
  };
}

function clearTimers() {
  if (retryTimer) clearTimeout(retryTimer);
  retryTimer = null;
  probe?.abort();
  probe = null;
}

function connect() {
  clearTimers();
  if (source || users === 0) return;
  setConnection({ status: attempts === 0 ? "connecting" : "reconnecting", stopReason: null, attempts });
  const es = new EventSource(CHAT_EVENTS_PATH, { withCredentials: true });
  source = es;
  // Anything loaded before this moment may have missed events: refetched on open.
  subscribedAt = Date.now();
  es.addEventListener("open", () => {
    attempts = 0;
    setConnection({ status: "open", stopReason: null, attempts: 0 });
    resyncSince(subscribedAt);
  });
  es.addEventListener("message", handler<MessageEvent>(applyMessageEvent));
  es.addEventListener("ticks", handler<TicksEvent>(applyTicksEvent));
  es.addEventListener("typing", handler<TypingEvent>(applyTypingEvent));
  es.addEventListener("chat", handler<ChatEvent>(applyChatEvent));
  // A consultation changed (booked, seen, canceled): refresh the list so
  // "Needs you" follows, and let the Calendar screen (N06) refresh too.
  es.addEventListener("consultation_changed", (event) => {
    void loadChatList();
    try {
      const detail = JSON.parse((event as globalThis.MessageEvent<string>).data) as ConsultationChangedEvent;
      window.dispatchEvent(new CustomEvent("wi:consultation-changed", { detail }));
    } catch {
      // A frame we can't read: the list refetch still runs.
    }
  });
  // The training source reader lives outside the chat store: pass its event to
  // the screens that care without touching chat state.
  es.addEventListener("twin_source", (event) => {
    try {
      const detail = JSON.parse((event as globalThis.MessageEvent<string>).data) as { source_id?: string; status?: string };
      window.dispatchEvent(new CustomEvent("wi:twin-source", { detail }));
    } catch {
      // A frame we can't read: skip it; the source page refetches on open.
    }
  });
  es.addEventListener("error", () => {
    if (source !== es) return;
    if (es.readyState === EventSource.CONNECTING) {
      // Dropped (server restart, 30 min lifetime, network): the browser retries by itself.
      // The new `open` refetches whatever was loaded before it.
      subscribedAt = Date.now();
      setConnection({ status: "reconnecting" });
      return;
    }
    es.close();
    source = null;
    void findOutWhy();
  });
}

function stop(reason: StopReason) {
  clearTimers();
  setConnection({ status: "stopped", stopReason: reason, attempts });
  // The session store owns "signed out" / "chats off": the shell redirects or explains.
  if (reason !== "too_many_streams") void refreshSession();
}

function scheduleRetry() {
  if (users === 0) return;
  const base = BACKOFF_MS[Math.min(attempts, BACKOFF_MS.length - 1)];
  attempts += 1;
  setConnection({ status: "reconnecting", stopReason: null, attempts });
  retryTimer = setTimeout(connect, base + Math.random() * base * 0.2);
}

/** The EventSource closed on an HTTP error: ask the same URL once to learn the status. */
async function findOutWhy() {
  clearTimers();
  const controller = new AbortController();
  probe = controller;
  try {
    const response = await fetch(CHAT_EVENTS_PATH, { credentials: "same-origin", signal: controller.signal });
    // Never read the body: on a 200 this is a live stream (and a slot); let it go at once.
    controller.abort();
    if (probe !== controller) return;
    probe = null;
    if (response.status === 401) return stop("signed_out");
    if (response.status === 404) return stop("unavailable");
    if (response.status === 429) return stop("too_many_streams");
    if (response.ok) {
      // It works now (a slot freed up, the server came back): connect right away.
      connect();
      return;
    }
    scheduleRetry();
  } catch {
    if (probe !== controller) return; // aborted by us
    probe = null;
    scheduleRetry();
  }
}

function close() {
  clearTimers();
  source?.close();
  source = null;
  attempts = 0;
  setConnection({ status: "idle", stopReason: null, attempts: 0 });
}

/** Back to the foreground or back online: try now instead of waiting (and the only retry after a 429). */
function wakeUp() {
  if (users === 0 || source) return;
  if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
  const { status, stopReason } = getChatsState().connection;
  if (status === "reconnecting" || (status === "stopped" && stopReason === "too_many_streams")) connect();
}

function hookWindow() {
  if (windowHooked || typeof window === "undefined") return;
  windowHooked = true;
  window.addEventListener("online", wakeUp);
  document.addEventListener("visibilitychange", wakeUp);
}

/** Hold the tab's stream open while the caller is mounted. Returns the release function. */
export function acquireChatEvents(): () => void {
  users += 1;
  if (releaseTimer) clearTimeout(releaseTimer);
  releaseTimer = null;
  hookWindow();
  // After a 429 only wakeUp() tries again; after a 401/404 a new screen (signed in again) may.
  const { status, stopReason } = getChatsState().connection;
  const blocked = status === "stopped" && stopReason === "too_many_streams";
  if (!source && !retryTimer && !probe && !blocked) connect();
  let released = false;
  return () => {
    if (released) return;
    released = true;
    users -= 1;
    if (users === 0) releaseTimer = setTimeout(close, RELEASE_GRACE_MS);
  };
}

/** Mount the stream while `enabled` (signed in, chats on). */
export function useChatEvents(enabled: boolean) {
  useEffect(() => {
    if (!enabled) return;
    return acquireChatEvents();
  }, [enabled]);
}
