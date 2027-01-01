// The experts a user can talk to, and the real chat with them. Served by
// wi-expert through the gate: the list and the first question are
// /api/experts (expert_chats/directory.py); everything after is the expert
// chat itself, /api/chats/{id} (expert_chats/router.py): stored messages, the
// expert's own replies or the replies trained on them, and booking through the
// consultation flow (simulated: nothing is charged).
import { apiFetch, apiJson } from "./client";

export type Avatar = { url: string | null; initials: string };

export type ExpertOffering = { duration_minutes: number; price: string; price_minor: number; currency: string };

export type ExpertProfile = {
  /** The bare handle in the public page's address (/@<handle>); null before sign-up finished. */
  slug: string | null;
  first_name: string;
  name: string;
  headline: string | null;
  city: string | null;
  years_experience: number | null;
  about: string | null;
  avatar: Avatar;
  verified: boolean;
  expertises: { id: string; name: string }[];
  offerings: ExpertOffering[];
};

export type DirectoryExpert = { id: string; profile: ExpertProfile; chat_id: string | null };

export type SlotOption = { id: string; starts_at: string; label: string };

export type ChatMessage = {
  id: string;
  seq: number;
  sender: "user" | "twin" | "expert" | "system";
  kind: "text" | "system" | "slots";
  body: string;
  meta: {
    credits?: import("@/components/Credits").Receipt;
    options?: SlotOption[]; picked?: string | null; duration?: number; event?: string;
    // The expert's assistant: clarifying questions (asked above the message box), the
    // text before them, and the "Book a consultation" offer on its answer.
    questions?: { ask: string; options: string[] }[]; lead?: string; offer_one_to_one?: boolean;
    [key: string]: unknown;
  };
  status: "done" | "pending" | "failed";
  created_at: string;
  mine: boolean;
  client_id?: string | null;
};

export type ChatDetail = {
  chat: { id: string; title: string; unread: number };
  expert: { first_name: string; name: string; headline: string | null; avatar: Avatar };
  messages: ChatMessage[];
  has_more: boolean;
  /** Whether the expert's assistant answers here now (`effective`), and this chat's own switch. Never shown by name. */
  twin?: { effective: boolean; chat_enabled: boolean };
};

/** One of the user's chats with an expert (the menu's Experts): opened when Wi recommended them. */
export type ExpertChatSummary = {
  id: string;
  kind: "expert" | "wi";
  role: "user" | "expert";
  title: string;
  subtitle: string | null;
  avatar: Avatar;
  unread: number;
  last_message: { preview: string; at: string | null } | null;
};

export async function getExpertChats(): Promise<ExpertChatSummary[]> {
  const { chats } = await apiFetch<{ chats: ExpertChatSummary[] }>("/api/chats");
  return chats.filter((c) => c.kind === "expert" && c.role === "user");
}

/** Tells the menu to read the expert chats again (a recommendation may have opened one). */
export const EXPERT_CHATS_CHANGED = "wi:expert-chats-changed";

export async function getExperts(): Promise<DirectoryExpert[]> {
  return (await apiFetch<{ experts: DirectoryExpert[] }>("/api/experts")).experts;
}

/** Chat or Book a consultation from an expert's public page (id or page name): the expert,
 *  and this user's chat with them if one is open. Nothing is created until the first message. */
export async function getExpertForChat(address: string): Promise<DirectoryExpert> {
  return apiFetch<DirectoryExpert>(`/api/experts/${encodeURIComponent(address)}/chat`);
}

/** The expert's public page (the experts app, outside this app: a plain link). */
export const expertProfileHref = (slug: string) => `/@${encodeURIComponent(slug)}`;

/** The first question opens the chat (or joins the user's chat with this expert). */
export async function startExpertChat(expertId: string, question: string): Promise<string> {
  return (await apiJson<{ chat_id: string }>(`/api/experts/${encodeURIComponent(expertId)}/chats`, "POST", { question })).chat_id;
}

const chat = (id: string) => `/api/chats/${encodeURIComponent(id)}`;

export function getChat(chatId: string): Promise<ChatDetail> {
  return apiFetch<ChatDetail>(chat(chatId));
}

/** The user landed in the chat: the first time, the expert's first reply starts. */
export function arrive(chatId: string): Promise<{ started: boolean; message: ChatMessage | null }> {
  return apiJson(`${chat(chatId)}/arrive`, "POST");
}

/** Idempotent by clientId: a retry never sends twice. */
export function sendChatMessage(chatId: string, body: string, clientId: string): Promise<ChatMessage> {
  return apiJson<ChatMessage>(`${chat(chatId)}/messages`, "POST", { body, client_id: clientId });
}

export function markRead(chatId: string, throughSeq: number): Promise<unknown> {
  return apiJson(`${chat(chatId)}/read`, "POST", { through_seq: throughSeq });
}

export function getChatExpert(chatId: string): Promise<ExpertProfile> {
  return apiFetch<ExpertProfile>(`${chat(chatId)}/expert`);
}

/** Asks for a call of this length: a moment later the chat gets three times to pick from. */
export function startConsultation(chatId: string, durationMinutes: number): Promise<{ message: ChatMessage }> {
  return apiJson(`${chat(chatId)}/consultation`, "POST", { duration_minutes: durationMinutes });
}

/** Books one of the offered times (409 slot_taken: a fresh set of times follows in the chat). */
export function pickSlot(chatId: string, messageId: string, optionId: string): Promise<{ slots: ChatMessage; booked: ChatMessage }> {
  return apiJson(`${chat(chatId)}/slots/${encodeURIComponent(messageId)}`, "POST", { option_id: optionId });
}

/** The expert chat page (experts app, basePath /experts): a signed-in user goes straight there, no /c/ link. */
// The user's side of an expert chat is this app's page (owner, 2026-12-17: never the expert app).
export const expertChatHref = (chatId: string) => `/expert-chat?chat=${encodeURIComponent(chatId)}`;

// --- Booking straight from Wi's expert card (owner, 2026-12-19) ---------------------
// The sheet reads the expert's public page data (prices, next open times) and books
// in one step (wi-expert expert_chats/booking.py): the note is the user's message the
// expert sees; no twin reply.

/** Signed in: the expert's lengths and next free times, with their Google Calendar
 *  taken into account (the public page's times don't), so a time shown can be booked. */
export type BookingOptions = {
  offerings: ExpertOffering[];
  open_times_by_length: Record<string, { starts_at: string }[]>;
};

export async function getBookingOptions(expertId: string): Promise<BookingOptions> {
  return apiFetch<BookingOptions>(`/api/experts/${encodeURIComponent(expertId)}/booking-options`);
}

export type Booked = { chat_id: string; consultation_id: string | null; starts_at: string; duration_minutes: number };

/** `suggestionId`: the card it is booked from; `bookingKey`: one per sheet, so a retried
 *  request returns the booking already made (owner, 2026-12-20). */
export async function bookFromCard(expertId: string, minutes: number, startsAt: string, note: string,
                                   suggestionId: string | null, bookingKey: string): Promise<Booked> {
  return apiJson<Booked>(`/api/experts/${encodeURIComponent(expertId)}/book`, "POST",
    { duration_minutes: minutes, starts_at: startsAt, note, suggestion_id: suggestionId, booking_key: bookingKey });
}
