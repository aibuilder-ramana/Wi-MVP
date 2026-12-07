// Typed calls to /api/chats (plan: 01-tecnica.md §5.2). One function per
// endpoint; no UI logic here. More endpoints are added by the stage that
// needs them (list E13, thread E14, ...).
import { apiFetch, apiJson } from "./client";
import type { ChatsList, ChatsMe, TwinGlobalOut } from "@/lib/chats/types";

/** Who I am, whether I'm an expert and my global twin switch. 404 when the chats flag is off. */
export async function getChatsMe(): Promise<ChatsMe> {
  return apiFetch<ChatsMe>("/api/chats/me");
}

/** The chat list, in display order (pinned first). Also marks my new messages as delivered. */
export async function getChats(): Promise<ChatsList> {
  return apiFetch<ChatsList>("/api/chats");
}

/** The expert's global twin pause. Turning it on also turns on every chat's own switch (P6). */
export async function setGlobalTwin(enabled: boolean): Promise<TwinGlobalOut> {
  return apiJson<TwinGlobalOut>("/api/chats/twin", "POST", { enabled });
}
