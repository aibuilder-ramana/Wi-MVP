// The user's conversation with Wi (D35, D39): the same conversation as WhatsApp and the user app at the
// site root (wi_web_service/user_front), run by wi-super-root. Both calls are wi_web_service/api/chat.py:
//   GET  /api/chat/messages  the latest messages, oldest first, words only
//   POST /api/chat/messages  a typed message, or a tapped button's id; waits for Wi's answer (up to ~3.5 min).
//        429: too many messages; 503: Wi couldn't answer (the detail is the text to show).
// 409 {"code": "no_whatsapp"}: the user has no WhatsApp number, so no conversation with Wi.
import { apiFetch, apiJson } from "./client";

export type WiButton = { id: string; title: string };
export type WiReplyMessage = { credits?: import("@/components/Credits").Receipt; text: string; buttons: WiButton[] };

/** Sends a typed message (or a tapped button's id) and returns Wi's answer: one or more messages. */
export async function sendToWi(text: string): Promise<WiReplyMessage[]> {
  const data = await apiJson<{ credits?: import("@/components/Credits").Receipt; messages?: unknown }>("/api/chat/messages", "POST", { text });
  const messages = Array.isArray(data.messages) ? data.messages : [];
  return messages.flatMap((raw, index): WiReplyMessage[] => {
    const m = raw as { text?: unknown; buttons?: unknown };
    if (typeof m.text !== "string") return [];
    const buttons = (Array.isArray(m.buttons) ? m.buttons : []).flatMap((b): WiButton[] => {
      const button = b as { id?: unknown; title?: unknown };
      return typeof button.id === "string" && typeof button.title === "string" ? [{ id: button.id, title: button.title }] : [];
    });
    return [{ text: m.text, buttons, credits: index === messages.length - 1 ? data.credits : undefined }];
  });
}

export type WiHistoryMessage = { credits?: import("@/components/Credits").Receipt; role: "user" | "wi"; text: string; at: string | null };

export async function getWiHistory(): Promise<WiHistoryMessage[]> {
  const data = await apiFetch<{ messages: WiHistoryMessage[] }>("/api/chat/messages");
  return data.messages.filter((m) => (m.role === "user" || m.role === "wi") && typeof m.text === "string");
}
