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

/** Sends a typed message, or a tapped button's id, and waits for Wi's answer (up to a few minutes). */
export async function sendToWi(text: string): Promise<WiReplyMessage[]> {
  const data = await apiJson<{ messages: WiReplyMessage[] }>("/api/chat/messages", "POST", { text });
  return data.messages;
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
