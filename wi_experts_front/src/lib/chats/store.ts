"use client";
// The one place where the chats area keeps its state.
// Fed by the REST API (this file's actions) and the SSE stream (use-events.ts);
// screens only read it through the hooks at the bottom and call the actions.
//
//   list       my chat rows, in display order (null until the first GET /api/chats)
//   threads    per chat: the server's messages ordered by seq (unique ids), plus my
//              outbox (optimistic messages not confirmed yet)
//   marks      per chat: the last delivered / read marks (`ticks` event)
//   typing     per chat: who is typing, hidden ~5 s after the last `on`
//   wi         the chat with the Wi agent (`/chat?c=wi`, E19): its own shape (no seq, no ticks)
//   connection the stream's state (use-events.ts writes it)
//
// The state is immutable: every change makes new objects along the changed path,
// so useSyncExternalStore selectors can return slices as they are.
import { useSyncExternalStore } from "react";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/chats";
import { maxTick, messageTicks, ticksFromMarks } from "./ticks";
import type {
  ChatDetail,
  ChatEvent,
  ChatSummary,
  ExpertProfile,
  Message,
  MessageEvent,
  TickMarks,
  TicksEvent,
  TypingEvent,
  TypingWho,
  WiMessage,
} from "./types";

// ------------------------------------------------------------------ types

/** A message I wrote that the server hasn't confirmed: a clock (`pending`) or "Tap to retry" (`failed`). */
export interface OutboxItem {
  client_id: string;
  body: string;
  status: "pending" | "failed";
  /** Local ISO time it was written (only for display and for matching echoes). */
  created_at: string;
  /** Pending because the network was down: sent again when the stream reconnects. */
  queued: boolean;
}

export interface ChatThread {
  status: "loading" | "ready" | "not_found" | "error";
  error: string | null;
  /** The chat's header data (everything of ChatDetail but the messages). Null until loaded. */
  detail: Omit<ChatDetail, "messages" | "has_more"> | null;
  /** Server messages, ordered by seq. A twin `pending` is replaced by the final message with the same id. */
  messages: Message[];
  hasMore: boolean;
  loadingOlder: boolean;
  outbox: OutboxItem[];
  /** POST /arrive is in flight: the screen draws the twin's spinner bubble at once (before the real `pending` one exists). */
  arriving: boolean;
  /** Date.now() when the last full GET started: use-events.ts refetches what was loaded before it subscribed. */
  loadedAt: number;
}

export interface TypingState {
  who: TypingWho;
  /** Date.now() after which it is hidden (unless a new `on` arrives). */
  until: number;
}

export type ConnectionStatus = "idle" | "connecting" | "open" | "reconnecting" | "stopped";
export type StopReason = "too_many_streams" | "signed_out" | "unavailable";

export interface ConnectionState {
  status: ConnectionStatus;
  /** Why it stopped (no automatic retries): too many tabs (429), no session (401), chats off (404). */
  stopReason: StopReason | null;
  /** Date.now() of the last status change. */
  since: number;
  /** Failed attempts in a row (backoff). */
  attempts: number;
}

/** The expert's public profile as the user sees it (`GET /api/chats/{id}/expert`), per chat. */
export interface ProfileEntry {
  status: "loading" | "ready" | "not_found" | "error";
  error: string | null;
  /** Kept while it is refetched (the Consultations sheet reloads it every time it opens). */
  profile: ExpertProfile | null;
}

/** What I asked Wi: typed text, or a reply button I tapped. */
export type WiInput = { text: string } | { button_id: string; button_title: string };

/**
 * The chat with the Wi agent. Its messages have no seq: the order is the server's (oldest first), and what arrives
 * later goes at the end. My message is `pending` (id `web:{client_id}`) until the stream brings it back `done`
 * (its real id, same `client_id`) or `failed`.
 */
export interface WiThread {
  status: "idle" | "loading" | "ready" | "disabled" | "error";
  error: string | null;
  messages: WiMessage[];
  hasMore: boolean;
  /** The id to ask older messages before. */
  nextBefore: string | null;
  loadingOlder: boolean;
  /** Older than 30 days was summarized away: a line at the top once there is nothing older. */
  olderSummarized: boolean;
  /** How many messages older pages added at the top: the scroll keeps its place when it grows. */
  olderCount: number;
  loadedAt: number;
}

export interface ChatsState {
  list: ChatSummary[] | null;
  listStatus: "idle" | "loading" | "ready" | "error";
  listError: string | null;
  listLoadedAt: number;
  threads: Record<string, ChatThread>;
  marks: Record<string, TickMarks>;
  typing: Record<string, TypingState>;
  profiles: Record<string, ProfileEntry>;
  wi: WiThread;
  /** The chat on screen: refetched when the stream reconnects. */
  openChatId: string | null;
  connection: ConnectionState;
}

/** How long "typing…" stays after the last `on` (the server repeats it at most every 3 s). */
export const TYPING_TTL_MS = 5_000;

/** The chat id of the Wi agent (in the list, the URL and the stream). */
export const WI_CHAT_ID = "wi";

const initialWi: WiThread = {
  status: "idle",
  error: null,
  messages: [],
  hasMore: false,
  nextBefore: null,
  loadingOlder: false,
  olderSummarized: false,
  olderCount: 0,
  loadedAt: 0,
};

const initialState: ChatsState = {
  list: null,
  listStatus: "idle",
  listError: null,
  listLoadedAt: 0,
  threads: {},
  marks: {},
  typing: {},
  profiles: {},
  wi: initialWi,
  openChatId: null,
  connection: { status: "idle", stopReason: null, since: 0, attempts: 0 },
};

// ------------------------------------------------------------------ the store

let state: ChatsState = initialState;
const listeners = new Set<() => void>();

function setState(update: (current: ChatsState) => ChatsState) {
  const next = update(state);
  if (next === state) return;
  state = next;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getChatsState(): ChatsState {
  return state;
}

/** Sign-out or another person signed in: back to empty (the stream's state is use-events.ts's, it stays). */
export function resetChatsState() {
  clearTypingTimer();
  wiInputs.clear();
  setState((s) => (s === initialState ? s : { ...initialState, connection: s.connection }));
}

// ------------------------------------------------------------------ pure helpers

const emptyThread: ChatThread = {
  status: "loading",
  error: null,
  detail: null,
  messages: [],
  hasMore: false,
  loadingOlder: false,
  outbox: [],
  arriving: false,
  loadedAt: 0,
};

function withThread(s: ChatsState, chatId: string, update: (thread: ChatThread) => ChatThread): ChatsState {
  const current = s.threads[chatId] ?? emptyThread;
  const next = update(current);
  if (next === current) return s;
  return { ...s, threads: { ...s.threads, [chatId]: next } };
}

/** Same order as the server (wi_web_service/expert_chats/views.py::_order_key): pinned first (latest pin on top),
 * then the newest last message; a row without messages goes last among the unpinned; the id breaks ties. */
export function sortChats(rows: ChatSummary[]): ChatSummary[] {
  const key = (row: ChatSummary): [number, number, string] => {
    if (row.pinned_at) return [0, -Date.parse(row.pinned_at), row.id];
    const at = row.last_message?.at;
    return [1, at ? -Date.parse(at) : Number.POSITIVE_INFINITY, row.id];
  };
  return [...rows].sort((a, b) => {
    const [ga, ta, ia] = key(a);
    const [gb, tb, ib] = key(b);
    if (ga !== gb) return ga - gb;
    if (ta !== tb) return ta - tb;
    return ia < ib ? -1 : ia > ib ? 1 : 0;
  });
}

function upsertRows(list: ChatSummary[] | null, rows: ChatSummary[], marks: Record<string, TickMarks>): ChatSummary[] | null {
  if (list === null) return null;
  const byId = new Map(list.map((row) => [row.id, row]));
  for (const row of rows) byId.set(row.id, rowWithMarks(row, marks[row.id]));
  return sortChats([...byId.values()]);
}

/** New chat rows from the server: into the list, and into the header data of the threads we hold (twin switch, unread). */
function withRows(s: ChatsState, rows: ChatSummary[]): ChatsState {
  let next: ChatsState = { ...s, list: upsertRows(s.list, rows, s.marks) };
  for (const row of rows) {
    if (next.threads[row.id]?.detail) {
      next = withThread(next, row.id, (t) => (t.detail ? { ...t, detail: { ...t.detail, chat: row } } : t));
    }
  }
  return next;
}

function rowWithMarks(row: ChatSummary, marks: TickMarks | undefined): ChatSummary {
  const last = row.last_message;
  if (!marks || !last || last.ticks === null || last.at === null) return row;
  const ticks = maxTick(last.ticks, ticksFromMarks(last.sender, last.at, marks));
  return ticks === last.ticks ? row : { ...row, last_message: { ...last, ticks } };
}

/** The better of two copies of the same message: a finished one beats a pending one; ticks only go up. */
function pickMessage(current: Message | undefined, incoming: Message, marks: TickMarks | undefined): Message {
  // A late copy (a GET that started before the stream said "done") must not bring the spinner back.
  const chosen = current && current.status !== "pending" && incoming.status === "pending" ? current : incoming;
  let ticks = messageTicks(chosen, marks);
  if (ticks !== null && current && current !== chosen) ticks = maxTick(ticks, current.ticks);
  return ticks === chosen.ticks ? chosen : { ...chosen, ticks };
}

/** The server's copy of something in my outbox: it carries the `client_id` I sent (only on my own messages). */
function isEchoOf(item: OutboxItem, message: Message): boolean {
  return message.mine && message.client_id === item.client_id;
}

function mergeMessages(thread: ChatThread, incoming: Message[], marks: TickMarks | undefined): ChatThread {
  if (incoming.length === 0) return thread;
  const byId = new Map(thread.messages.map((m) => [m.id, m]));
  let outbox = thread.outbox;
  for (const message of incoming) {
    const current = byId.get(message.id);
    if (!current && outbox.length) {
      // The server's copy of something I sent can arrive (stream, refetch) before the POST answers.
      const index = outbox.findIndex((item) => isEchoOf(item, message));
      if (index >= 0) outbox = outbox.filter((_, i) => i !== index);
    }
    byId.set(message.id, pickMessage(current, message, marks));
  }
  const messages = [...byId.values()].sort((a, b) => a.seq - b.seq);
  return { ...thread, messages, outbox };
}

function newClientId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}

// ------------------------------------------------------------------ REST actions

let listRequest = 0;

/** GET /api/chats. The latest request wins. */
export async function loadChatList(): Promise<void> {
  const mine = ++listRequest;
  const startedAt = Date.now();
  setState((s) => ({ ...s, listStatus: s.list ? s.listStatus : "loading", listError: null }));
  try {
    const { chats } = await api.getChats();
    if (mine !== listRequest) return;
    setState((s) => ({
      ...s,
      list: sortChats(chats.map((row) => rowWithMarks(row, s.marks[row.id]))),
      listStatus: "ready",
      listError: null,
      listLoadedAt: startedAt,
    }));
  } catch (error) {
    if (mine !== listRequest) return;
    setState((s) => ({ ...s, listStatus: "error", listError: errorText(error) }));
  }
}

const chatRequests = new Map<string, number>();

/** GET /api/chats/{id}: (re)load a chat. Keeps what's already in memory (older pages, outbox). */
export async function loadChat(chatId: string): Promise<void> {
  const mine = (chatRequests.get(chatId) ?? 0) + 1;
  chatRequests.set(chatId, mine);
  const startedAt = Date.now();
  setState((s) => withThread(s, chatId, (t) => (t.status === "ready" ? t : { ...t, status: "loading", error: null })));
  try {
    const { messages, has_more, ...detail } = await api.getChat(chatId);
    if (chatRequests.get(chatId) !== mine) return;
    setState((s) => {
      const marks = s.marks[chatId];
      const next = withThread(s, chatId, (t) => {
        const merged = mergeMessages(t, messages, marks);
        // has_more speaks for the window of the last 50: keep ours if we already paged further back.
        const keepOlder = t.messages.length > 0 && t.messages[0].seq < (messages[0]?.seq ?? Infinity);
        return {
          ...merged,
          status: "ready",
          error: null,
          detail,
          hasMore: keepOlder ? t.hasMore : has_more,
          loadedAt: startedAt,
        };
      });
      return { ...next, list: upsertRows(next.list, [detail.chat], next.marks) };
    });
    if (state.openChatId === chatId) void maybeArrive(chatId);
  } catch (error) {
    if (chatRequests.get(chatId) !== mine) return;
    const notFound = error instanceof ApiError && error.status === 404;
    setState((s) =>
      withThread(s, chatId, (t) => ({ ...t, status: notFound ? "not_found" : "error", error: errorText(error) })),
    );
  }
}

const arriveRequested = new Set<string>();

/**
 * The user's first arrival: in a chat of mine as the user, with the twin able to answer and
 * no twin message yet, ask the server to start its first reply. `arriving` is on from this very call, so the
 * screen shows the spinner bubble before the server answers; the answer brings the real `pending` message
 * (the same one the stream sends: one id, so it is never drawn twice). Once per chat per page load.
 */
async function maybeArrive(chatId: string): Promise<void> {
  const thread = state.threads[chatId];
  const detail = thread?.detail;
  if (!thread || !detail || arriveRequested.has(chatId)) return;
  const { chat, twin } = detail;
  if (chat.kind !== "expert" || chat.role !== "user" || !twin.effective) return;
  if (thread.messages.some((m) => m.sender === "twin")) return;
  arriveRequested.add(chatId);
  setState((s) => withThread(s, chatId, (t) => ({ ...t, arriving: true })));
  try {
    const { message } = await api.arrive(chatId);
    setState((s) =>
      withThread(s, chatId, (t) => ({ ...(message ? mergeMessages(t, [message], s.marks[chatId]) : t), arriving: false })),
    );
  } catch {
    // Try again the next time the chat loads (a reconnect, or opening it again).
    arriveRequested.delete(chatId);
    setState((s) => withThread(s, chatId, (t) => ({ ...t, arriving: false })));
  }
}

// ------------------------------------------------------------------ profile and consultations (E16)

const profileRequests = new Map<string, number>();

/** GET /api/chats/{id}/expert. The latest request wins; an older copy stays on screen while it reloads. */
export async function loadExpertProfile(chatId: string): Promise<void> {
  const mine = (profileRequests.get(chatId) ?? 0) + 1;
  profileRequests.set(chatId, mine);
  setState((s) => {
    const current = s.profiles[chatId];
    const entry: ProfileEntry = { status: current?.profile ? "ready" : "loading", error: null, profile: current?.profile ?? null };
    return { ...s, profiles: { ...s.profiles, [chatId]: entry } };
  });
  try {
    const profile = await api.getExpertProfile(chatId);
    if (profileRequests.get(chatId) !== mine) return;
    setState((s) => ({ ...s, profiles: { ...s.profiles, [chatId]: { status: "ready", error: null, profile } } }));
  } catch (error) {
    if (profileRequests.get(chatId) !== mine) return;
    // 404 (not my chat) and 403 (I am the expert of this chat): there is no profile to show.
    const gone = error instanceof ApiError && (error.status === 404 || error.status === 403);
    setState((s) => {
      const kept = s.profiles[chatId]?.profile ?? null;
      const entry: ProfileEntry = { status: gone ? "not_found" : kept ? "ready" : "error", error: errorText(error), profile: gone ? null : kept };
      return { ...s, profiles: { ...s.profiles, [chatId]: entry } };
    });
  }
}

export type BookResult = "ok" | "invalid_offering" | "error";

/**
 * "OK" in the Consultations sheet: starts the simulated coordination (signed by Wi). Its `pending` bubble enters the thread
 * with the answer (the same message comes by the stream: one id, never drawn twice).
 * `invalid_offering`: the expert no longer offers that duration, so the profile is refetched.
 */
export async function bookConsultation(chatId: string, durationMinutes: number): Promise<BookResult> {
  try {
    const { message } = await api.startConsultation(chatId, durationMinutes);
    setState((s) => withThread(s, chatId, (t) => mergeMessages(t, [message], s.marks[chatId])));
    return "ok";
  } catch (error) {
    if (error instanceof ApiError && error.code === "invalid_offering") {
      void loadExpertProfile(chatId);
      return "invalid_offering";
    }
    return "error";
  }
}

export type PickResult = "ok" | "already_picked" | "error";

/**
 * The user taps one of the three times. The answer brings the `slots` message (same id, now with `meta.picked`:
 * it replaces the one in the thread) and the "booked" line. `already_picked` (409): another tab got there first,
 * so the chat is reloaded to show what was picked.
 */
export async function pickSlot(chatId: string, messageId: string, optionId: string): Promise<PickResult> {
  try {
    const { slots, booked } = await api.pickSlotOption(chatId, messageId, optionId);
    setState((s) => withThread(s, chatId, (t) => mergeMessages(t, [slots, booked], s.marks[chatId])));
    return "ok";
  } catch (error) {
    if (error instanceof ApiError && error.code === "already_picked") {
      void loadChat(chatId);
      return "already_picked";
    }
    return "error";
  }
}

/** The chat on screen: load it and remember it so a reconnect refetches it. */
export function openChat(chatId: string): Promise<void> {
  setState((s) => (s.openChatId === chatId ? s : { ...s, openChatId: chatId }));
  return loadChat(chatId);
}

export function closeChat(chatId: string) {
  setState((s) => (s.openChatId === chatId ? { ...s, openChatId: null } : s));
}

/** Older messages (scrolling up). One page at a time. */
export async function loadOlderMessages(chatId: string): Promise<void> {
  const thread = state.threads[chatId];
  if (!thread || thread.loadingOlder || !thread.hasMore || thread.messages.length === 0) return;
  const before = thread.messages[0].seq;
  setState((s) => withThread(s, chatId, (t) => ({ ...t, loadingOlder: true })));
  try {
    const page = await api.getMessages(chatId, before);
    setState((s) =>
      withThread(s, chatId, (t) => ({ ...mergeMessages(t, page.messages, s.marks[chatId]), hasMore: page.has_more, loadingOlder: false })),
    );
  } catch (error) {
    setState((s) => withThread(s, chatId, (t) => ({ ...t, loadingOlder: false, error: errorText(error) })));
  }
}

async function postOutbox(chatId: string, item: OutboxItem): Promise<void> {
  try {
    const message = await api.sendMessage(chatId, item.body, item.client_id);
    setState((s) =>
      withThread(s, chatId, (t) => {
        const outbox = t.outbox.filter((o) => o.client_id !== item.client_id);
        const merged = mergeMessages({ ...t, outbox }, [message], s.marks[chatId]);
        return { ...merged, outbox };
      }),
    );
  } catch (error) {
    // While the stream is also down, a network failure (fetch throws, no status) or a 5xx (in development the
    // Next proxy answers 500 when the backend is gone) waits for the reconnect with its clock. Anything else
    // (a 4xx, or any failure while the stream says we're online) is "Tap to retry".
    const transient = !(error instanceof ApiError) || error.status >= 500;
    const offline = transient && state.connection.status !== "open";
    setState((s) =>
      withThread(s, chatId, (t) => ({
        ...t,
        outbox: t.outbox.map((o) =>
          o.client_id === item.client_id ? { ...o, status: offline ? "pending" : "failed", queued: offline } : o,
        ),
      })),
    );
  }
}

/** Optimistic send: shows the message at once (pending) and replaces it with the server's. */
export function sendChatMessage(chatId: string, body: string): string {
  const item: OutboxItem = {
    client_id: newClientId(),
    body,
    status: "pending",
    created_at: new Date().toISOString(),
    queued: false,
  };
  setState((s) => withThread(s, chatId, (t) => ({ ...t, outbox: [...t.outbox, item] })));
  void postOutbox(chatId, item);
  return item.client_id;
}

/** "Tap to retry": the same client_id, so a message the server did save is not saved twice. */
export function retryChatMessage(chatId: string, clientId: string) {
  const item = state.threads[chatId]?.outbox.find((o) => o.client_id === clientId);
  if (!item || (item.status === "pending" && !item.queued)) return;
  const retry = { ...item, status: "pending" as const, queued: false };
  setState((s) =>
    withThread(s, chatId, (t) => ({ ...t, outbox: t.outbox.map((o) => (o.client_id === clientId ? retry : o)) })),
  );
  void postOutbox(chatId, retry);
}

/** The stream is back: send what waited for the network. */
export function flushQueuedMessages() {
  for (const [chatId, thread] of Object.entries(state.threads)) {
    for (const item of thread.outbox) if (item.queued) retryChatMessage(chatId, item.client_id);
  }
}

/** I read up to the newest message I have. */
export async function markChatRead(chatId: string): Promise<void> {
  const messages = state.threads[chatId]?.messages;
  const last = messages?.[messages.length - 1];
  if (!last) return;
  try {
    const row = await api.markRead(chatId, last.seq);
    setState((s) => withRows(s, [row]));
  } catch {
    // The row stays as it is; the next list load fixes it.
  }
}

export async function pinChatRows(ids: string[], pinned: boolean): Promise<void> {
  const { chats } = await api.pinChats(ids, pinned);
  setState((s) => withRows(s, chats));
}

export async function setChatTwinEnabled(chatId: string, enabled: boolean): Promise<void> {
  const { chat, message } = await api.setChatTwin(chatId, enabled);
  setState((s) => {
    let next = withRows(s, [chat]);
    if (message) next = withThread(next, chatId, (t) => mergeMessages(t, [message], s.marks[chatId]));
    return next;
  });
}

/** After POST /api/chats/twin (the Twin screen): the rows whose switch or state changed. */
export function applyChatRows(rows: ChatSummary[]) {
  setState((s) => withRows(s, rows));
}

const typingSentAt = new Map<string, number>();

/** Call on every keystroke: sends `on` at most every 2.5 s (the server allows one per 3 s anyway). */
export function notifyTyping(chatId: string) {
  const now = Date.now();
  if (now - (typingSentAt.get(chatId) ?? 0) < 2_500) return;
  typingSentAt.set(chatId, now);
  void api.sendTyping(chatId, true).catch(() => {});
}

/** Sent or cleared the box: `off`, only if an `on` went out recently. */
export function stopTyping(chatId: string) {
  const sent = typingSentAt.get(chatId);
  if (!sent || Date.now() - sent > TYPING_TTL_MS) return;
  typingSentAt.delete(chatId);
  void api.sendTyping(chatId, false).catch(() => {});
}

// ------------------------------------------------------------------ the chat with the Wi agent (E19)

/** My message still `pending` after this long is shown as failed (the server's turn takes ~4 min at most). */
const WI_PENDING_MS = 5 * 60_000;

/** What each of my messages asked (by client_id), so "Tap to retry" can ask it again. */
const wiInputs = new Map<string, WiInput>();
let wiExpiryTimer: ReturnType<typeof setTimeout> | null = null;

function withWi(s: ChatsState, update: (wi: WiThread) => WiThread): ChatsState {
  const next = update(s.wi);
  return next === s.wi ? s : { ...s, wi: next };
}

/** Same message? The same id, or my own message coming back (`web:{client_id}` becomes its real id). */
function sameWi(a: WiMessage, b: WiMessage): boolean {
  return a.id === b.id || (a.client_id !== null && a.client_id === b.client_id);
}

/** New copies replace the old ones in place (a late `pending` never undoes a `done` or `failed`); new ones go last. */
function mergeWi(messages: WiMessage[], incoming: WiMessage[]): WiMessage[] {
  let out = messages;
  for (const message of incoming) {
    const index = out.findIndex((m) => sameWi(m, message));
    if (index < 0) {
      out = [...out, message];
      continue;
    }
    const current = out[index];
    if (current.status !== "pending" && message.status === "pending") continue;
    // The server's copy of my message has no client_id once it is history: keep the one we matched it by.
    const merged = message.client_id === null && current.client_id !== null ? { ...message, client_id: current.client_id } : message;
    out = out.map((m, i) => (i === index ? merged : m));
  }
  return out;
}

/** Mine and still waiting too long: failed, so it can be asked again. Plans the next check. */
function expireWiPending() {
  if (wiExpiryTimer) clearTimeout(wiExpiryTimer);
  wiExpiryTimer = null;
  const now = Date.now();
  const sentAt = (m: WiMessage) => (m.at ? Date.parse(m.at) : now);
  setState((s) =>
    withWi(s, (wi) => {
      if (!wi.messages.some((m) => m.status === "pending" && now - sentAt(m) >= WI_PENDING_MS)) return wi;
      const messages = wi.messages.map((m) =>
        m.status === "pending" && now - sentAt(m) >= WI_PENDING_MS ? { ...m, status: "failed" as const, error: "failed" as const } : m,
      );
      return { ...wi, messages };
    }),
  );
  const next = Math.min(...state.wi.messages.filter((m) => m.status === "pending").map((m) => sentAt(m) + WI_PENDING_MS));
  if (Number.isFinite(next)) wiExpiryTimer = setTimeout(expireWiPending, Math.max(0, next - Date.now()) + 50);
}

/** Messages from the stream or an answer. Wi's reply ends its "typing…". */
export function applyWiMessages(incoming: WiMessage[]) {
  if (incoming.length === 0) return;
  setState((s) => {
    let next = s;
    if (incoming.some((m) => m.role === "wi") && s.typing[WI_CHAT_ID]) {
      const rest = { ...s.typing };
      delete rest[WI_CHAT_ID];
      next = { ...next, typing: rest };
    }
    // Only once the chat is open: before that, its first load brings everything.
    if (next.wi.status !== "ready") return next;
    return withWi(next, (wi) => ({ ...wi, messages: mergeWi(wi.messages, incoming) }));
  });
  expireWiPending();
}

let wiRequest = 0;

/**
 * GET /api/chats/wi/messages: the newest page. Keeps the older pages already loaded, and what this tab has that the
 * page can't have yet: my messages on their way, the ones shown once (`ephemeral`), anything newer than the page.
 */
export async function loadWiChat(): Promise<void> {
  const mine = ++wiRequest;
  const startedAt = Date.now();
  setState((s) => withWi(s, (wi) => (wi.status === "ready" ? wi : { ...wi, status: "loading", error: null })));
  try {
    const page = await api.getWiMessages();
    if (mine !== wiRequest) return;
    setState((s) =>
      withWi(s, (wi) => {
        const held = wi.messages;
        const ids = new Set(page.messages.map((m) => m.id));
        const first = page.messages[0];
        const firstAt = first ? held.findIndex((m) => m.id === first.id) : -1;
        const keepOlder = wi.olderCount > 0 && firstAt > 0;
        const older = keepOlder ? held.slice(0, firstAt) : [];
        // After the newest held message that the page also has: what came by the stream or is still on its way.
        let lastShared = -1;
        held.forEach((m, i) => {
          if (ids.has(m.id)) lastShared = i;
        });
        const after = held.slice(lastShared + 1).filter((m) => {
          if (ids.has(m.id)) return false;
          if (m.status !== "pending" || !m.at) return true;
          // My pending message whose `done` copy the stream missed: the page has it (same text, sent since).
          const at = Date.parse(m.at) - 60_000;
          return !page.messages.some((p) => p.role === "user" && p.text_md === m.text_md && p.at !== null && Date.parse(p.at) >= at);
        });
        return {
          ...wi,
          status: "ready",
          error: null,
          messages: mergeWi([...older, ...page.messages], after),
          hasMore: keepOlder ? wi.hasMore : page.has_more,
          nextBefore: keepOlder ? wi.nextBefore : page.next_before,
          olderSummarized: page.older_summarized,
          olderCount: keepOlder ? wi.olderCount : 0,
          loadedAt: startedAt,
        };
      }),
    );
    expireWiPending();
  } catch (error) {
    if (mine !== wiRequest) return;
    const disabled = error instanceof ApiError && error.status === 404;
    setState((s) =>
      withWi(s, (wi) =>
        wi.status === "ready" && !disabled ? wi : { ...wi, status: disabled ? "disabled" : "error", error: errorText(error) },
      ),
    );
  }
}

/** The Wi chat on screen: load it and remember it so a reconnect refetches it. */
export function openWiChat(): Promise<void> {
  setState((s) => (s.openChatId === WI_CHAT_ID ? s : { ...s, openChatId: WI_CHAT_ID }));
  return loadWiChat();
}

/** Older messages (scrolling up). One page at a time. */
export async function loadOlderWiMessages(): Promise<void> {
  const { wi } = state;
  if (wi.status !== "ready" || wi.loadingOlder || !wi.hasMore || !wi.nextBefore) return;
  const before = wi.nextBefore;
  setState((s) => withWi(s, (w) => ({ ...w, loadingOlder: true })));
  try {
    const page = await api.getWiMessages(before);
    setState((s) =>
      withWi(s, (w) => {
        const fresh = page.messages.filter((m) => !w.messages.some((held) => held.id === m.id));
        return {
          ...w,
          messages: [...fresh, ...w.messages],
          hasMore: page.has_more,
          nextBefore: page.next_before,
          olderSummarized: page.older_summarized,
          olderCount: w.olderCount + fresh.length,
          loadingOlder: false,
        };
      }),
    );
  } catch (error) {
    setState((s) => withWi(s, (w) => ({ ...w, loadingOlder: false, error: errorText(error) })));
  }
}

async function postWi(clientId: string, input: WiInput): Promise<void> {
  try {
    const message = await api.sendWiMessage({ client_id: clientId, ...input });
    applyWiMessages([message]);
  } catch (error) {
    if (error instanceof ApiError && error.code === "wi_agent_disabled") {
      setState((s) => withWi(s, (wi) => ({ ...wi, status: "disabled" })));
      return;
    }
    setState((s) =>
      withWi(s, (wi) => ({
        ...wi,
        messages: wi.messages.map((m) => (m.client_id === clientId && m.status === "pending" ? { ...m, status: "failed", error: "failed" } : m)),
      })),
    );
  }
}

/** Optimistic: my bubble shows at once (pending); the stream brings it back done, and then Wi's answer. */
export function sendWi(input: WiInput): string {
  const clientId = newClientId();
  wiInputs.set(clientId, input);
  const text = "text" in input ? input.text : input.button_title;
  const message: WiMessage = {
    id: `web:${clientId}`,
    role: "user",
    text_md: text,
    at: new Date().toISOString(),
    at_exact: true,
    source: "text" in input ? "typed" : "tap",
    buttons: [],
    cards: [],
    ephemeral: false,
    status: "pending",
    client_id: clientId,
    error: null,
  };
  setState((s) => withWi(s, (wi) => ({ ...wi, messages: [...wi.messages, message] })));
  expireWiPending();
  void postWi(clientId, input);
  return clientId;
}

/**
 * "Tap to retry" on a failed message of mine: asked again as a new message (a new client_id: the server already
 * remembers the old one), in place of the failed bubble.
 */
export function retryWi(message: WiMessage) {
  if (message.status !== "failed") return;
  const input: WiInput = (message.client_id && wiInputs.get(message.client_id)) || { text: message.text_md };
  setState((s) => withWi(s, (wi) => ({ ...wi, messages: wi.messages.filter((m) => m.id !== message.id) })));
  sendWi(input);
}

// ------------------------------------------------------------------ stream events (use-events.ts)

export function applyMessageEvent(event: MessageEvent) {
  if (event.chat_id === WI_CHAT_ID) {
    applyWiMessages([event.message as WiMessage]);
    return;
  }
  const { chat_id } = event;
  const message = event.message as Message;
  setState((s) => {
    let next = s;
    const typing = s.typing[chat_id];
    if (typing && typing.who === message.sender && message.status !== "pending") {
      const rest = { ...s.typing };
      delete rest[chat_id];
      next = { ...next, typing: rest };
    }
    // Only threads we hold: the list learns about other chats through `chat`.
    if (next.threads[chat_id]) {
      next = withThread(next, chat_id, (t) => mergeMessages(t, [message], s.marks[chat_id]));
    }
    return next;
  });
}

export function applyTicksEvent({ chat_id, ...marks }: TicksEvent) {
  setState((s) => {
    let next: ChatsState = { ...s, marks: { ...s.marks, [chat_id]: marks } };
    if (s.threads[chat_id]) {
      next = withThread(next, chat_id, (t) => {
        let changed = false;
        const messages = t.messages.map((m) => {
          const ticks = messageTicks(m, marks);
          if (ticks === m.ticks) return m;
          changed = true;
          return { ...m, ticks };
        });
        return changed ? { ...t, messages } : t;
      });
    }
    const row = s.list?.find((r) => r.id === chat_id);
    if (row && s.list) {
      const updated = rowWithMarks(row, marks);
      if (updated !== row) next = { ...next, list: s.list.map((r) => (r.id === chat_id ? updated : r)) };
    }
    return next;
  });
}

export function applyChatEvent({ chat }: ChatEvent) {
  setState((s) => {
    const next: ChatsState = { ...s, list: upsertRows(s.list, [chat], s.marks) };
    const thread = s.threads[chat.id];
    if (thread?.detail) {
      return withThread(next, chat.id, (t) => (t.detail ? { ...t, detail: { ...t.detail, chat } } : t));
    }
    return next;
  });
}

let typingTimer: ReturnType<typeof setTimeout> | null = null;

function clearTypingTimer() {
  if (typingTimer) clearTimeout(typingTimer);
  typingTimer = null;
}

/** Hide expired "typing…" and plan the next sweep. */
function sweepTyping() {
  clearTypingTimer();
  const now = Date.now();
  setState((s) => {
    const live = Object.entries(s.typing).filter(([, t]) => t.until > now);
    return live.length === Object.keys(s.typing).length ? s : { ...s, typing: Object.fromEntries(live) };
  });
  const next = Math.min(...Object.values(state.typing).map((t) => t.until));
  if (Number.isFinite(next)) typingTimer = setTimeout(sweepTyping, Math.max(0, next - Date.now()) + 50);
}

export function applyTypingEvent({ chat_id, who, on }: TypingEvent) {
  setState((s) => {
    const rest = { ...s.typing };
    if (on) rest[chat_id] = { who, until: Date.now() + TYPING_TTL_MS };
    else if (rest[chat_id]?.who === who) delete rest[chat_id];
    else return s;
    return { ...s, typing: rest };
  });
  sweepTyping();
}

export function setConnection(update: Partial<ConnectionState>) {
  setState((s) => {
    const merged = { ...s.connection, ...update };
    if (
      merged.status === s.connection.status &&
      merged.stopReason === s.connection.stopReason &&
      merged.attempts === s.connection.attempts
    ) {
      return s;
    }
    const since = merged.status === s.connection.status ? s.connection.since : Date.now();
    return { ...s, connection: { ...merged, since } };
  });
}

/** After the stream (re)opens: refetch what was loaded before it was listening (events may be missing). */
export function resyncSince(subscribedAt: number) {
  if (state.list !== null && state.listLoadedAt < subscribedAt) void loadChatList();
  const open = state.openChatId;
  if (open === WI_CHAT_ID) {
    if (state.wi.loadedAt < subscribedAt) void loadWiChat();
  } else if (open && (state.threads[open]?.loadedAt ?? 0) < subscribedAt) void loadChat(open);
  flushQueuedMessages();
}

// ------------------------------------------------------------------ hooks

/** Read a slice of the store. The selector must return a slice as it is (or a primitive), not build a new object. */
export function useChats<T>(selector: (s: ChatsState) => T): T {
  return useSyncExternalStore(
    subscribe,
    () => selector(state),
    () => selector(initialState),
  );
}

export const useChatList = () => useChats((s) => s.list);
export const useChatThread = (chatId: string | null) => useChats((s) => (chatId ? s.threads[chatId] : undefined));
export const useTyping = (chatId: string | null) => useChats((s) => (chatId ? s.typing[chatId] : undefined));
export const useExpertProfile = (chatId: string | null) => useChats((s) => (chatId ? s.profiles[chatId] : undefined));
export const useConnection = () => useChats((s) => s.connection);
export const useWiThread = () => useChats((s) => s.wi);
