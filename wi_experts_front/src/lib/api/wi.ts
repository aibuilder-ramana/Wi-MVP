// The user's conversation with Wi, read-only (D35). It belongs to the user app at the site root
// (wi_front, the same conversation as WhatsApp); this app only shows it in the Wi row.
// GET /api/chat/messages is wi_web_service/api/chat.py: the latest messages, oldest first, words only.
// 409 {"code": "no_whatsapp"}: the user has no WhatsApp number, so no conversation with Wi.
import { apiFetch } from "./client";

export type WiHistoryMessage = { role: "user" | "wi"; text: string; at: string | null };

export async function getWiHistory(): Promise<WiHistoryMessage[]> {
  const data = await apiFetch<{ messages: WiHistoryMessage[] }>("/api/chat/messages");
  return data.messages.filter((m) => (m.role === "user" || m.role === "wi") && typeof m.text === "string");
}
