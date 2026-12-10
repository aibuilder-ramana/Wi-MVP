"use client";
// The expert's Calendar, in memory and always from the server. The Calendar
// tab, the availability screen and the past list read the same slices; a
// consultation_changed event refetches whatever is already loaded.
import { useSyncExternalStore } from "react";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/calendar";
import type {
  Availability,
  AvailabilityIn,
  AvailabilityResponse,
  CalendarData,
  Consultation,
  TimeOff,
  TimeOffIn,
} from "./types";

type Status = "idle" | "loading" | "ready" | "error";

export interface CalendarState {
  availability: AvailabilityResponse | null;
  availabilityStatus: Status;
  calendar: CalendarData | null;
  calendarStatus: Status;
  past: Consultation[];
  pastCursor: string | null;
  pastStatus: Status;
  consultation: Consultation | null;
  consultationStatus: Status;
  error: string | null;
  saving: boolean;
  savedNotice: string;
}

const initialState: CalendarState = {
  availability: null,
  availabilityStatus: "idle",
  calendar: null,
  calendarStatus: "idle",
  past: [],
  pastCursor: null,
  pastStatus: "idle",
  consultation: null,
  consultationStatus: "idle",
  error: null,
  saving: false,
  savedNotice: "",
};

let state: CalendarState = initialState;
const listeners = new Set<() => void>();

function setState(update: (current: CalendarState) => CalendarState) {
  const next = update(state);
  if (next === state) return;
  state = next;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function message(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}

export function resetCalendarState() {
  setState(() => initialState);
}

export async function loadAvailability(): Promise<void> {
  setState((s) => ({ ...s, availabilityStatus: s.availability ? s.availabilityStatus : "loading", error: null }));
  try {
    const availability = await api.getAvailability();
    setState((s) => ({ ...s, availability, availabilityStatus: "ready" }));
  } catch (error) {
    setState((s) => ({
      ...s,
      availabilityStatus: s.availability ? "ready" : "error",
      error: message(error),
    }));
  }
}

export async function saveAvailability(body: AvailabilityIn): Promise<boolean> {
  setState((s) => ({ ...s, saving: true, error: null, savedNotice: "" }));
  try {
    const availability = await api.putAvailability(body);
    setState((s) => ({
      ...s,
      availability: {
        availability,
        time_off: s.availability?.time_off ?? [],
        timezone: availability.timezone,
      },
      availabilityStatus: "ready",
      saving: false,
      savedNotice: "Saved. Wi will only offer these times.",
    }));
    return true;
  } catch (error) {
    setState((s) => ({ ...s, saving: false, error: message(error) }));
    return false;
  }
}

export async function addTimeOff(body: TimeOffIn): Promise<boolean> {
  setState((s) => ({ ...s, saving: true, error: null }));
  try {
    const row = await api.addTimeOff(body);
    setState((s) => {
      if (!s.availability) return { ...s, saving: false };
      const timeOff = [...s.availability.time_off, row].sort((a, b) => a.starts_on.localeCompare(b.starts_on));
      return { ...s, availability: { ...s.availability, time_off: timeOff }, saving: false };
    });
    return true;
  } catch (error) {
    setState((s) => ({ ...s, saving: false, error: message(error) }));
    return false;
  }
}

export async function deleteTimeOff(id: string): Promise<void> {
  setState((s) => ({ ...s, saving: true, error: null }));
  try {
    await api.deleteTimeOff(id);
    setState((s) => ({
      ...s,
      saving: false,
      availability: s.availability
        ? { ...s.availability, time_off: s.availability.time_off.filter((row) => row.id !== id) }
        : null,
    }));
  } catch (error) {
    setState((s) => ({ ...s, saving: false, error: message(error) }));
  }
}

export async function loadCalendar(from?: string): Promise<void> {
  setState((s) => ({
    ...s,
    calendarStatus: s.calendar ? s.calendarStatus : "loading",
    error: null,
  }));
  try {
    const calendar = await api.getCalendar(from);
    setState((s) => ({ ...s, calendar, calendarStatus: "ready" }));
  } catch (error) {
    setState((s) => ({
      ...s,
      calendarStatus: s.calendar ? "ready" : "error",
      error: message(error),
    }));
  }
}

export async function loadPast(reset = false): Promise<void> {
  const current = state;
  if (current.pastStatus === "loading") return;
  if (!reset && current.pastCursor === null && current.past.length > 0) return;
  setState((s) => ({
    ...s,
    pastStatus: "loading",
    past: reset ? [] : s.past,
    pastCursor: reset ? null : s.pastCursor,
    error: null,
  }));
  try {
    const page = await api.getPastConsultations(reset ? undefined : current.pastCursor ?? undefined);
    setState((s) => ({
      ...s,
      past: reset ? page.consultations : [...s.past, ...page.consultations],
      pastCursor: page.next_cursor,
      pastStatus: "ready",
    }));
  } catch (error) {
    setState((s) => ({ ...s, pastStatus: "error", error: message(error) }));
  }
}

export async function loadConsultation(id: string): Promise<void> {
  setState((s) => ({
    ...s,
    consultationStatus: s.consultation?.id === id ? s.consultationStatus : "loading",
    error: null,
  }));
  try {
    const consultation = await api.getConsultation(id);
    setState((s) => ({ ...s, consultation, consultationStatus: "ready" }));
    if (consultation.seen_by_expert_at === null) {
      try {
        await api.markConsultationSeen(id);
        setState((s) => (
          s.consultation?.id === id
            ? { ...s, consultation: { ...s.consultation, seen_by_expert_at: new Date().toISOString() } }
            : s
        ));
      } catch {
        // The page still shows; the next open retries the mark (it is idempotent).
      }
    }
  } catch (error) {
    setState((s) => ({ ...s, consultationStatus: "error", error: message(error) }));
  }
}

export async function disconnectGoogle(): Promise<boolean> {
  setState((s) => ({ ...s, saving: true, error: null }));
  try {
    await api.disconnectGoogleCalendar();
    setState((s) => ({
      ...s,
      saving: false,
      calendar: s.calendar
        ? { ...s.calendar, google: { connected: false, email: null, error: null } }
        : s.calendar,
    }));
    await loadCalendar();
    return true;
  } catch (error) {
    setState((s) => ({ ...s, saving: false, error: message(error) }));
    return false;
  }
}

export async function cancelConsultation(id: string): Promise<Consultation | null> {
  setState((s) => ({ ...s, saving: true, error: null }));
  try {
    const consultation = await api.cancelConsultation(id);
    setState((s) => ({ ...s, consultation, saving: false }));
    return consultation;
  } catch (error) {
    setState((s) => ({ ...s, saving: false, error: message(error) }));
    return null;
  }
}

export function useCalendar(): CalendarState {
  return useSyncExternalStore(subscribe, () => state, () => initialState);
}

/** The time-off row a saved availability response should keep; used by tests/types. */
export type { Availability, TimeOff };
