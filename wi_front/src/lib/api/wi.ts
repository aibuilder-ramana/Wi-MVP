// Typed calls for the Wi web app (src/app/wi): the chat with Wi
// (wi_web_service/api/chat.py), the account (/api/me) and the connectors
// (/api/workspace). One function per endpoint; no UI logic here.
import { apiFetch, apiJson } from "./client";

export type WiButton = { id: string; title: string; description?: string };
export type WiReplyMessage = { text: string; buttons: WiButton[] };
export type WiHistoryMessage = { role: "user" | "wi"; text: string; at: string | null };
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

/** Who is chatting: a signed-in member, a guest (free messages, then sign in with Google) or a visitor. */
export type ChatMe = {
  kind: "member" | "guest" | "visitor";
  name: string | null;
  free_left: number | null;
  has_whatsapp: boolean;
};

/** Where "Continue with Google" goes (wi_web_service/auth/google_signin.py). */
export const GOOGLE_SIGN_IN = "/auth/google";

export function getChatMe(): Promise<ChatMe> {
  return apiFetch<ChatMe>("/api/chat/me");
}

/** Sends a typed message, or a tapped button's id, and waits for Wi's answer (up to a few minutes).
 * For a guest, free_left is how many free messages remain. */
export function sendToWi(text: string): Promise<{ messages: WiReplyMessage[]; free_left?: number }> {
  return apiJson<{ messages: WiReplyMessage[]; free_left?: number }>("/api/chat/messages", "POST", { text });
}

/** Registering a WhatsApp number (wi_web_service/api/whatsapp_number.py). */
export function sendWhatsappCode(phoneNumber: string): Promise<{ status: string }> {
  return apiJson<{ status: string }>("/api/me/whatsapp/code", "POST", { phone_number: phoneNumber });
}

export function verifyWhatsappCode(phoneNumber: string, code: string): Promise<{ status: string; merged: boolean }> {
  return apiJson<{ status: string; merged: boolean }>("/api/me/whatsapp/verify", "POST", { phone_number: phoneNumber, code });
}

export async function getWiHistory(): Promise<WiHistoryMessage[]> {
  const data = await apiFetch<{ messages: WiHistoryMessage[] }>("/api/chat/messages");
  return data.messages;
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

/** A Google account on the user's Wi account (wi_web_service/api/google_accounts.py). */
export type WiGoogleAccount = {
  id: string | null; // null: the primary account is a sign-in only (no Gmail/Calendar access yet)
  email: string | null;
  primary: boolean;
  status: "connected" | "reconnect" | "sign_in_only";
  access: string[]; // "Gmail", "Calendar"
};

export async function getGoogleAccounts(): Promise<WiGoogleAccount[]> {
  return (await apiFetch<{ accounts: WiGoogleAccount[] }>("/api/google-accounts")).accounts;
}

export async function makeGooglePrimary(id: string): Promise<WiGoogleAccount[]> {
  return (await apiJson<{ accounts: WiGoogleAccount[] }>(`/api/google-accounts/${id}/primary`, "POST")).accounts;
}

export async function disconnectGoogleAccount(id: string): Promise<WiGoogleAccount[]> {
  return (await apiJson<{ accounts: WiGoogleAccount[] }>(`/api/google-accounts/${id}/disconnect`, "POST")).accounts;
}
