// Typed calls to /api/chats. One function per
// endpoint; no UI logic here (state lives in src/lib/chats/store.ts).
// The Wi agent's chat (E18) has its own two, at the end.
import { apiFetch, apiJson } from "./client";
import type {
  ArriveOut,
  ChatDetail,
  ChatsList,
  ChatsMe,
  ChatSummary,
  ConsultationOut,
  ExpertProfile,
  Message,
  MessagesPage,
  PickOut,
  TwinChatOut,
  TwinGlobalOut,
  WiMessage,
  WiMessagesPage,
  WiSendIn,
} from "@/lib/chats/types";

const enc = encodeURIComponent;

/** The SSE stream. Same origin: in development the Next rewrite proxies it unbuffered (verified in E12). */
export const CHAT_EVENTS_PATH = "/api/chats/events";

/** Who I am, whether I'm an expert and my global twin switch. 404 when the chats flag is off. */
export async function getChatsMe(): Promise<ChatsMe> {
  return apiFetch<ChatsMe>("/api/chats/me");
}

/** The chat list, in display order (pinned first). Also marks my new messages as delivered. */
export async function getChats(): Promise<ChatsList> {
  return apiFetch<ChatsList>("/api/chats");
}

/** One chat with its last 50 messages (oldest first). Marks that chat's messages as delivered. 404 if not mine. */
export async function getChat(chatId: string): Promise<ChatDetail> {
  return apiFetch<ChatDetail>(`/api/chats/${enc(chatId)}`);
}

/** Older messages: up to `limit` (max 50) before `beforeSeq`, oldest first. */
export async function getMessages(chatId: string, beforeSeq?: number, limit?: number): Promise<MessagesPage> {
  const query = new URLSearchParams();
  if (beforeSeq !== undefined) query.set("before_seq", String(beforeSeq));
  if (limit !== undefined) query.set("limit", String(limit));
  const qs = query.toString();
  return apiFetch<MessagesPage>(`/api/chats/${enc(chatId)}/messages${qs ? `?${qs}` : ""}`);
}

/** Send a text. Idempotent by `clientId`: repeating it returns the same message. */
export async function sendMessage(chatId: string, body: string, clientId: string): Promise<Message> {
  return apiJson<Message>(`/api/chats/${enc(chatId)}/messages`, "POST", { body, client_id: clientId });
}

/** I read up to `throughSeq` (never moves back). Returns my row with `unread` up to date. */
export async function markRead(chatId: string, throughSeq: number): Promise<ChatSummary> {
  return apiJson<ChatSummary>(`/api/chats/${enc(chatId)}/read`, "POST", { through_seq: throughSeq });
}

/** Pin or unpin my rows (accepts "wi"). All or nothing: one foreign id -> 404 and nothing changes. */
export async function pinChats(ids: string[], pinned: boolean): Promise<ChatsList> {
  return apiJson<ChatsList>("/api/chats/pin", "POST", { ids, pinned });
}

/** The expert's switch for one chat (403 `not_the_expert` for the chat's user). */
export async function setChatTwin(chatId: string, enabled: boolean): Promise<TwinChatOut> {
  return apiJson<TwinChatOut>(`/api/chats/${enc(chatId)}/twin`, "POST", { enabled });
}

/** The expert's global twin pause. Turning it on also turns on every chat's own switch (P6). */
export async function setGlobalTwin(enabled: boolean): Promise<TwinGlobalOut> {
  return apiJson<TwinGlobalOut>("/api/chats/twin", "POST", { enabled });
}

/** "I'm typing" (on) or "I stopped" (off) to the other side. Always 204 (the server throttles `on`). */
export async function sendTyping(chatId: string, on: boolean): Promise<void> {
  return apiJson<void>(`/api/chats/${enc(chatId)}/typing`, "POST", { on });
}

/**
 * The user's first arrival in a chat: starts the twin's first reply if there was none (E07).
 * Idempotent. The `pending` bubble comes back in `message`; the reply itself arrives through the stream.
 */
export async function arrive(chatId: string): Promise<ArriveOut> {
  return apiJson<ArriveOut>(`/api/chats/${enc(chatId)}/arrive`, "POST");
}

/** The expert's public profile and the consultations it offers. Only the chat's user (403 `not_the_user` for the expert). */
export async function getExpertProfile(chatId: string): Promise<ExpertProfile> {
  return apiFetch<ExpertProfile>(`/api/chats/${enc(chatId)}/expert`);
}

/**
 * Book a consultation (simulated): starts the twin's coordination. The `pending` bubble comes back here;
 * the fixed text and the three times arrive through the stream. 422 `invalid_offering` if the expert no longer offers it.
 */
export async function startConsultation(chatId: string, durationMinutes: number): Promise<ConsultationOut> {
  return apiJson<ConsultationOut>(`/api/chats/${enc(chatId)}/consultation`, "POST", { duration_minutes: durationMinutes });
}

/** Pick one of the three times of a `slots` message (simulated). 409 `already_picked` if one was picked already. */
export async function pickSlotOption(chatId: string, messageId: string, optionId: string): Promise<PickOut> {
  return apiJson<PickOut>(`/api/chats/${enc(chatId)}/slots/${enc(messageId)}`, "POST", { option_id: optionId });
}

/**
 * The chat with the Wi agent, oldest first: the last `limit` messages, or those before the id `before` (exclusive).
 * 404 `wi_agent_disabled` while the feature is off; 502 `agent_unavailable` when the agent can't be reached.
 */
export async function getWiMessages(before?: string, limit?: number): Promise<WiMessagesPage> {
  const query = new URLSearchParams();
  if (before !== undefined) query.set("before", before);
  if (limit !== undefined) query.set("limit", String(limit));
  const qs = query.toString();
  return apiFetch<WiMessagesPage>(`/api/chats/wi/messages${qs ? `?${qs}` : ""}`);
}

/**
 * A message (or a tapped button) to the Wi agent. Answers at once with my bubble, `pending`; the agent's turn runs in
 * the background and arrives through the stream (`typing`, then `message` with chat_id "wi"). Idempotent by `client_id`.
 * Nothing is sent on WhatsApp.
 */
export async function sendWiMessage(body: WiSendIn): Promise<WiMessage> {
  return apiJson<WiMessage>("/api/chats/wi/messages", "POST", body);
}
