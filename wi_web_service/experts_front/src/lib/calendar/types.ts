// The Calendar API's JSON (N05), exactly as it comes (snake_case). Source of
// truth: wi_expert/expert_calendar/schemas.py.

export interface Availability {
  weekdays: number;          // bitmask, Monday = 1 … Sunday = 64
  start_minute: number;      // minutes from local midnight
  end_minute: number;        // 1440 = midnight at the end of the day
  max_per_day: number | null;
  min_notice_minutes: number;
  timezone: string;
}

export interface TimeOff {
  id: string;
  starts_on: string;         // YYYY-MM-DD
  ends_on: string;
}

export interface AvailabilityResponse {
  availability: Availability | null;
  time_off: TimeOff[];
  /** The zone the screen shows before the first save (the expert user's, else UTC). */
  timezone: string;
}

export interface ClientAvatar {
  url: string | null;
  initials: string;
}

export type ConsultationStatus = "booked" | "canceled";
export type ConsultationStage = "before" | "now" | "after";
export type JoinState = "not_yet" | "open" | "closed" | "canceled";

/** The Meet room of one consultation, as the backend decides it (D41). */
export interface JoinData {
  state: JoinState;
  opens_at: string;
  closes_at: string;
  seconds_to_open: number;
  seconds_to_start: number;
  seconds_to_close: number;
  seconds_to_end: number;
  /** Only while `state === "open"`. */
  meet_url: string | null;
}

export interface Consultation {
  id: string;
  chat_id: string | null;
  client_name: string;
  client_avatar: ClientAvatar;
  topic: string | null;
  starts_at: string;
  ends_at: string;
  duration_minutes: number;
  price: string;
  price_minor: number;
  currency: string;
  simulated: boolean;
  /** The Google Meet room of the event (D37) and whether it can be entered now (D41). */
  join: JoinData | null;
  status: ConsultationStatus;
  stage: ConsultationStage;
  seen_by_expert_at: string | null;
  canceled_at: string | null;
  canceled_by: "expert" | "user" | null;
  timezone: string;
}

export interface CalendarDay {
  date: string;              // YYYY-MM-DD in the calendar's timezone
  consultations: Consultation[];
}

export interface GoogleCalendar {
  connected: boolean;
  email: string | null;
  error: string | null;
}

export interface CalendarData {
  timezone: string;
  availability: Availability | null;
  google: GoogleCalendar;
  next: Consultation | null;
  days: CalendarDay[];
  month: null;
}

export interface ConsultationsPage {
  consultations: Consultation[];
  next_cursor: string | null;
}

export interface AvailabilityIn {
  weekdays: number;
  start_minute: number;
  end_minute: number;
  max_per_day: number;
  min_notice_minutes: number;
  /** The device's zone (IANA): the hours above are in it. */
  timezone?: string;
}

export interface TimeOffIn {
  starts_on: string;
  ends_on: string;
}

export type ToTeachKind = "question" | "source" | "changed";

export interface ToTeachItem {
  id: string;
  kind: ToTeachKind;
  question: string | null;
  wrong_answer: string | null;
  first_name: string | null;
  chat_id: string | null;
  source_id: string | null;
  source_title: string | null;
  pending_points: number | null;
  test_run_id: string | null;
  example_id: string | null;
  approved_answer: string | null;
  answer: string | null;
  ran_at: string | null;
}

export interface ToTeachResponse {
  count: number;
  items: ToTeachItem[];
}
