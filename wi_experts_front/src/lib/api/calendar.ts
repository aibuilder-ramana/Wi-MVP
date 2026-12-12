// Typed calls to the expert's Calendar API (N05). One function per endpoint;
// no UI logic and no mapping here.
import { apiFetch, apiJson } from "./client";
import type {
  Availability,
  AvailabilityIn,
  AvailabilityResponse,
  CalendarData,
  Consultation,
  ConsultationsPage,
  JoinData,
  TimeOff,
  TimeOffIn,
  ToTeachResponse,
} from "@/lib/calendar/types";

export async function getAvailability(): Promise<AvailabilityResponse> {
  return apiFetch<AvailabilityResponse>("/api/me/availability");
}

export async function putAvailability(body: AvailabilityIn): Promise<Availability> {
  return apiJson<Availability>("/api/me/availability", "PUT", body);
}

export async function addTimeOff(body: TimeOffIn): Promise<TimeOff> {
  return apiJson<TimeOff>("/api/me/time-off", "POST", body);
}

export async function deleteTimeOff(id: string): Promise<void> {
  return apiFetch<void>(`/api/me/time-off/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export async function getCalendar(from?: string, days = 14): Promise<CalendarData> {
  const params = new URLSearchParams({ days: String(days) });
  if (from) params.set("from", from);
  return apiFetch<CalendarData>(`/api/me/calendar?${params.toString()}`);
}

export async function getPastConsultations(cursor?: string): Promise<ConsultationsPage> {
  const params = new URLSearchParams({ when: "past" });
  if (cursor) params.set("cursor", cursor);
  return apiFetch<ConsultationsPage>(`/api/me/consultations?${params.toString()}`);
}

export async function getConsultation(id: string): Promise<Consultation> {
  return apiFetch<Consultation>(`/api/me/consultations/${encodeURIComponent(id)}`);
}

/** GET /api/chats/{chat}/consultations/{id}/join: either side of the chat; 404 without Meet. */
export async function getJoin(chatId: string, consultationId: string): Promise<JoinData> {
  return apiFetch<JoinData>(
    `/api/chats/${encodeURIComponent(chatId)}/consultations/${encodeURIComponent(consultationId)}/join`,
  );
}

export async function markConsultationSeen(id: string): Promise<void> {
  return apiFetch<void>(`/api/me/consultations/${encodeURIComponent(id)}/seen`, { method: "POST" });
}

export async function cancelConsultation(id: string): Promise<Consultation> {
  return apiFetch<Consultation>(`/api/me/consultations/${encodeURIComponent(id)}/cancel`, { method: "POST" });
}

export async function disconnectGoogleCalendar(): Promise<void> {
  return apiFetch<void>("/api/me/calendar/google/disconnect", { method: "POST" });
}

export async function getToTeach(): Promise<ToTeachResponse> {
  return apiFetch<ToTeachResponse>("/api/me/expert/twin/to-teach");
}

export async function dismissToTeach(messageId: string): Promise<void> {
  return apiFetch<void>(`/api/me/expert/twin/to-teach/${encodeURIComponent(messageId)}/dismiss`, { method: "POST" });
}
