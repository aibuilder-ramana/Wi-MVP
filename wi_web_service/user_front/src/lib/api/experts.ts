// The experts a user can chat with and book (wi_expert/demo_experts, through the
// gate). For now one dummy expert with scripted replies and a demo payment; when
// the real experts arrive only the server changes, these calls stay the same.
import { apiFetch, apiJson } from "./client";

export type ExpertSlot = { id: string; starts_at: string; day: string; time: string };

export type Expert = {
  id: string;
  name: string;
  initials: string;
  headline: string;
  about: string;
  years: number;
  city: string;
  rating: number;
  reviews: number;
  price: number;
  currency: string;
  call_minutes: number;
  languages: string[];
  expertise: string[];
  link: string;
  demo: boolean;
  last_message: string;
  next_call: ExpertSlot | null;
};

export type ExpertMessage = {
  id: string;
  role: "user" | "expert" | "event";
  text: string;
  kind: "text" | "slots" | "booked";
  at: string;
  slots?: ExpertSlot[] | null;
};

export type ExpertBooking = {
  id: string;
  slot: ExpertSlot;
  price: number;
  minutes: number;
  payment: { method: string; status: string; charged: number };
  status: string;
};

export type PayWith = "upi" | "card" | "netbanking";

const base = (id: string) => `/api/experts/${encodeURIComponent(id)}`;

export async function getExperts(): Promise<Expert[]> {
  return (await apiFetch<{ experts: Expert[] }>("/api/experts")).experts;
}

export function getExpert(id: string): Promise<Expert> {
  return apiFetch<Expert>(base(id));
}

export async function getExpertMessages(id: string): Promise<ExpertMessage[]> {
  return (await apiFetch<{ messages: ExpertMessage[] }>(`${base(id)}/messages`)).messages;
}

/** Sends one message; the expert's reply comes back with it. */
export async function sendToExpert(id: string, text: string): Promise<ExpertMessage[]> {
  return (await apiJson<{ messages: ExpertMessage[] }>(`${base(id)}/messages`, "POST", { text })).messages;
}

export async function getExpertSlots(id: string): Promise<ExpertSlot[]> {
  return (await apiFetch<{ slots: ExpertSlot[] }>(`${base(id)}/slots`)).slots;
}

export function bookExpert(id: string, slotId: string, note: string, payWith: PayWith): Promise<ExpertBooking> {
  return apiJson<ExpertBooking>(`${base(id)}/bookings`, "POST", { slot_id: slotId, note, pay_with: payWith });
}

export const expertHref = (id: string) => `/expert-chat?id=${encodeURIComponent(id)}`;

export const rupees = (amount: number) => `₹${amount.toLocaleString("en-IN")}`;
