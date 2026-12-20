// The redesigned availability screen's API. Source of truth:
// wi_expert/expert_calendar/schemas.py (snake_case, exactly as it comes).
import { apiFetch, apiJson } from "@/lib/api/client";

export type Range = [number, number];

export interface Settings {
  windows: Range[][];            // Monday first; minutes from local midnight
  max_per_day: number | null;    // null = no limit
  min_notice_minutes: number;
  gap_minutes: number;
  horizon_days: number;
  timezone: string;
}

export interface TimeOff { id: string; starts_on: string; ends_on: string }
export interface Opening { id: string; on_date: string; start_minute: number; end_minute: number }
export interface GoogleStatus { connected: boolean; email: string | null; error: string | null }

export interface Setup {
  saved: boolean;
  paused: boolean;
  settings: Settings;
  time_off: TimeOff[];
  openings: Opening[];
  offerings: { duration_minutes: number; price: string }[];
  google: GoogleStatus;
  public_url: string | null;
}

export interface Span { starts_at: string; ends_at: string }
export interface PreviewDay {
  date: string;
  slots: string[];
  reason: "paused" | "away" | "off" | "full" | "busy" | "closed" | null;
  busy: Span[];
  booked: Span[];
}
export interface Preview { duration_minutes: number; days: PreviewDay[]; google: GoogleStatus }

export interface Proposal {
  intent: "change_hours" | "close_dates" | "open_window" | "pause" | "resume" | "unclear";
  note: string;
  settings: Settings | null;
  date_from: string | null;
  date_to: string | null;
  start_minute: number | null;
  end_minute: number | null;
}

export interface CalendarAlert {
  id: string;
  kind: "conflict" | "event_moved" | "event_deleted";
  consultation_id: string;
  client_name: string;
  starts_at: string;
  timezone: string;
}

export const getSetup = () => apiFetch<Setup>("/api/me/availability/setup");
export const putSetup = (settings: Settings) => apiJson<Settings>("/api/me/availability/setup", "PUT", settings);
export const getPreview = (settings: Settings, duration_minutes?: number, signal?: AbortSignal) =>
  apiFetch<Preview>("/api/me/availability/preview", {
    method: "POST", signal, headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ settings, duration_minutes }),
  });
export const interpret = (text: string, settings: Settings) =>
  apiJson<Proposal>("/api/me/availability/interpret", "POST", { text, settings });
export const setPaused = (paused: boolean) => apiJson<void>("/api/me/availability/paused", "PUT", { paused });
export const addOpening = (body: Omit<Opening, "id">) => apiJson<Opening>("/api/me/openings", "POST", body);
export const deleteOpening = (id: string) => apiFetch<void>(`/api/me/openings/${id}`, { method: "DELETE" });
export const getAlerts = () => apiFetch<{ alerts: CalendarAlert[] }>("/api/me/calendar-alerts");
export const resolveAlert = (id: string, action: "keep" | "cancel" | "restore") =>
  apiJson<void>(`/api/me/calendar-alerts/${id}/resolve`, "POST", { action });
