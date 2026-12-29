// Typed calls for the Wi web app (src/app/wi): the chat with Wi
// (wi_web_service/api/chat.py), the account (/api/me) and the connectors
// (/api/workspace). One function per endpoint; no UI logic here.
import { apiFetch, apiJson } from "./client";

/** `url`: a button that opens a page of this site (Connect Google) instead of answering. */
export type WiButton = { id: string; title: string; description?: string; url?: string };
/** One listed expert who fits the question, shown under Wi's answer (wi-expert decides). */
export type ExpertCard = {
  expert_id: string;
  name: string;
  first_name: string;
  headline: string | null;
  initials: string;
  reason: string;
  price: string | null;
  duration_minutes: number | null;
  chat_id: string | null;   // the user's chat with this expert, opened by the recommendation
  booked_starts_at?: string | null;
  suggestion_id?: string | null;   // this card's id: the booking sheet books from it   // a call booked from this card (the booking sheet): it still says Booked after a reload
};
/** no_expert: an important question no listed expert fits yet ("stay tuned"). */
export type WiReplyMessage = { text: string; buttons: WiButton[]; expert?: ExpertCard; no_expert?: string };
export type WiHistoryMessage = { role: "user" | "wi"; text: string; at: string | null; expert?: ExpertCard; no_expert?: string };
export type WiWaitingItem = { ref: string; kind: string; title: string; text: string; buttons: WiButton[] };

export type WiMe = {
  name: string | null;
  avatar_url: string | null;
  phone_number: string | null;
  reply_channel: string;
  preferences: Record<string, unknown>;
  timezone: string | null;
};

export type WiConnector = {
  key: string;
  name: string;
  connected: boolean;
  google_email: string | null;
  linkedin_url: string | null;
  is_demo: boolean;
};

export type WiWorkspace = {
  name: string | null;
  avatar_url: string | null;
  reply_channel: string;
  phone_number: string | null;
  wi_whatsapp_number: string;
  connectors: WiConnector[];
  connected_count: number;
};

/** Who is chatting: a signed-in member, a guest (free messages, then sign up with WhatsApp) or a visitor. */
export type ChatMe = {
  kind: "member" | "guest" | "visitor";
  name: string | null;
  free_left: number | null;
  has_whatsapp: boolean;
  /** Their Google photo, when Google gave one (owner, 2026-12-16). */
  avatar_url?: string | null;
  /** Colours the generated avatar when there is no photo. */
  avatar_seed?: string;
  /** Has an expert profile: the menu offers the Expert view (owner, 2026-12-16). */
  is_expert?: boolean;
};

export function getChatMe(): Promise<ChatMe> {
  return apiFetch<ChatMe>("/api/chat/me");
}

/** One web chat: one topic with its own conversation (the menu's Conversations). */
export type WebChat = {
  id: string;
  title: string;
  title_by_user: boolean;
  status: "understood" | "plan" | "in_progress" | "solved";
  plan: { text: string; done: boolean }[];
  last_message_at: string;
  solved_at: string | null;
};

/** Sends a typed message, or a tapped button's id, into `conversation` (none:
 * the user's latest web chat; `fresh`: always a new one) and waits for Wi's
 * answer (up to a few minutes). `chat` is the chat it went into: a message on a
 * different topic starts a new chat, and `left` names the one it left. For a
 * guest, free_left is how many free messages remain. */
export function sendToWi(
  text: string,
  conversation?: string | null,
  fresh = false,
): Promise<{ messages: WiReplyMessage[]; free_left?: number; chat?: WebChat; left?: { id: string; title: string } | null }> {
  return apiJson("/api/chat/messages", "POST", { text, conversation: conversation ?? null, new: fresh });
}

/** Back from connecting Google: the request that was waiting for it, run again (api/chat.py /replay). */
export function replayAfterConnect(): Promise<{ messages: WiReplyMessage[]; replayed: boolean; question?: string; chat?: WebChat }> {
  return apiJson("/api/chat/replay", "POST");
}

export async function getConversations(): Promise<WebChat[]> {
  return (await apiFetch<{ chats: WebChat[] }>("/api/chat/conversations")).chats;
}

export function renameConversation(id: string, title: string): Promise<WebChat> {
  return apiJson<WebChat>(`/api/chat/conversations/${encodeURIComponent(id)}`, "PATCH", { title });
}

/** Registering a WhatsApp number (wi_web_service/api/whatsapp_number.py). */
export function sendWhatsappCode(phoneNumber: string): Promise<{ status: string }> {
  return apiJson<{ status: string }>("/api/me/whatsapp/code", "POST", { phone_number: phoneNumber });
}

export function verifyWhatsappCode(phoneNumber: string, code: string): Promise<{ status: string; merged: boolean }> {
  return apiJson<{ status: string; merged: boolean }>("/api/me/whatsapp/verify", "POST", { phone_number: phoneNumber, code });
}

/** One web chat's latest messages (none named: the user's latest chat), and which chat it is. */
export async function getWiHistory(conversation?: string | null): Promise<{ chat?: WebChat; messages: WiHistoryMessage[] }> {
  const query = conversation ? `?conversation=${encodeURIComponent(conversation)}` : "";
  return apiFetch<{ chat?: WebChat; messages: WiHistoryMessage[] }>(`/api/chat/messages${query}`);
}

export async function getWaiting(): Promise<WiWaitingItem[]> {
  const data = await apiFetch<{ items: WiWaitingItem[] }>("/api/chat/waiting");
  return data.items;
}

export function getMe(): Promise<WiMe> {
  return apiFetch<WiMe>("/api/me");
}

export function updateMe(body: { timezone?: string; preferences?: Record<string, unknown> }): Promise<WiMe> {
  return apiJson<WiMe>("/api/me", "PATCH", body);
}

export function getWorkspace(): Promise<WiWorkspace> {
  return apiFetch<WiWorkspace>("/api/workspace");
}

export function disconnectGoogle(): Promise<WiWorkspace> {
  return apiJson<WiWorkspace>("/api/connectors/google/disconnect", "POST");
}

export function disconnectLinkedin(): Promise<WiWorkspace> {
  return apiJson<WiWorkspace>("/api/connectors/linkedin/disconnect", "POST");
}

export async function signOut(): Promise<void> {
  await fetch("/auth/logout", { method: "POST", credentials: "same-origin" });
}
