"""Request and response types of /api/me (Calendar, N05).

Everything the expert's Calendar, the consultation page and the Twin badge
need. Times come back as aware datetimes in UTC with `timezone` telling the
front which zone to format them in; money comes formatted and in minor units.
"""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ConsultationStatus = Literal["booked", "canceled"]
ConsultationStage = Literal["before", "now", "after"]
CanceledBy = Literal["expert", "user"]
JoinState = Literal["not_yet", "open", "closed", "canceled"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AvailabilityIn(_In):
    weekdays: int = Field(ge=1, le=127)
    start_minute: int = Field(ge=0, le=1_410)
    end_minute: int = Field(gt=0, le=1_440)
    max_per_day: int = Field(ge=1, le=10)
    min_notice_minutes: int = Field(ge=120, le=2_880)
    # The expert's device zone (IANA, e.g. "America/New_York"): the hours above are in it. An invalid or missing
    # one falls back to the expert's saved zone, then their market's (D40).
    timezone: str | None = Field(default=None, max_length=64)


class AvailabilityOut(BaseModel):
    weekdays: int
    start_minute: int
    end_minute: int
    max_per_day: int | None
    min_notice_minutes: int
    timezone: str


class TimeOffIn(_In):
    starts_on: date
    ends_on: date


class TimeOffOut(BaseModel):
    id: str
    starts_on: date
    ends_on: date


class AvailabilityResponse(BaseModel):
    availability: AvailabilityOut | None
    time_off: list[TimeOffOut]
    # The zone the screen shows before the first save (the expert user's, else UTC).
    timezone: str


class ClientAvatar(BaseModel):
    url: str | None
    initials: str


class JoinOut(BaseModel):
    """The Meet room of one consultation, as the front needs it to decide whether
    the Join button is available (D41). The link is handed out only while open."""

    state: JoinState
    opens_at: datetime
    closes_at: datetime
    seconds_to_open: int = Field(ge=0)
    seconds_to_start: int = Field(ge=0)
    seconds_to_close: int = Field(ge=0)
    seconds_to_end: int = Field(ge=0)
    meet_url: str | None = None


class ConsultationOut(BaseModel):
    id: str
    chat_id: str | None
    client_name: str
    client_avatar: ClientAvatar
    topic: str | None
    starts_at: datetime
    ends_at: datetime
    duration_minutes: int
    price: str
    price_minor: int
    currency: str
    simulated: bool
    # The Google Meet room of the event (D37) and whether it can be entered now (D41); null without Google.
    join: JoinOut | None = None
    status: ConsultationStatus
    stage: ConsultationStage
    seen_by_expert_at: datetime | None
    canceled_at: datetime | None
    canceled_by: CanceledBy | None
    timezone: str


class CalendarDayOut(BaseModel):
    date: date
    consultations: list[ConsultationOut]


class GoogleCalendarOut(BaseModel):
    connected: bool = False
    email: str | None = None
    error: str | None = None


class CalendarOut(BaseModel):
    timezone: str
    availability: AvailabilityOut | None
    google: GoogleCalendarOut
    next: ConsultationOut | None
    days: list[CalendarDayOut]
    # No earnings line while payments are simulated (D9/D22).
    month: None = None


class ConsultationsPageOut(BaseModel):
    consultations: list[ConsultationOut]
    next_cursor: str | None


class ToTeachItemOut(BaseModel):
    id: str
    kind: Literal["question", "source", "changed"]
    # question
    question: str | None = None
    wrong_answer: str | None = None
    first_name: str | None = None
    chat_id: str | None = None
    # source
    source_id: str | None = None
    source_title: str | None = None
    pending_points: int | None = None
    # changed answer
    test_run_id: str | None = None
    example_id: str | None = None
    approved_answer: str | None = None
    answer: str | None = None
    ran_at: str | None = None


class ToTeachOut(BaseModel):
    count: int
    items: list[ToTeachItemOut]


# --- the redesigned availability screen (setup.py) -------------------------

class Settings(_In):
    # Seven lists, Monday first, of [start_minute, end_minute] pairs.
    windows: list[list[list[int]]] = Field(min_length=7, max_length=7)
    max_per_day: int | None = Field(default=None, ge=1, le=10)
    min_notice_minutes: int
    gap_minutes: int
    horizon_days: int
    timezone: str = Field(max_length=64)


class OfferingBrief(BaseModel):
    duration_minutes: int
    price: str


class OpeningIn(_In):
    on_date: date
    start_minute: int = Field(ge=0, le=1_425)
    end_minute: int = Field(gt=0, le=1_440)


class OpeningOut(BaseModel):
    id: str
    on_date: date
    start_minute: int
    end_minute: int


class SetupOut(BaseModel):
    saved: bool
    paused: bool
    settings: Settings
    time_off: list[TimeOffOut]
    openings: list[OpeningOut]
    offerings: list[OfferingBrief]
    google: GoogleCalendarOut
    public_url: str | None


class PreviewIn(_In):
    settings: Settings
    duration_minutes: int | None = None


class Span(BaseModel):
    starts_at: datetime
    ends_at: datetime


class PreviewDay(BaseModel):
    date: date
    slots: list[datetime]
    reason: str | None
    busy: list[Span]
    booked: list[Span]


class PreviewOut(BaseModel):
    duration_minutes: int
    days: list[PreviewDay]
    google: GoogleCalendarOut


class InterpretIn(_In):
    text: str = Field(min_length=1, max_length=400)
    settings: Settings


class InterpretOut(BaseModel):
    intent: Literal["change_hours", "close_dates", "open_window", "pause", "resume", "unclear"]
    note: str = ""
    settings: Settings | None = None
    date_from: date | None = None
    date_to: date | None = None
    start_minute: int | None = None
    end_minute: int | None = None


class PausedIn(_In):
    paused: bool


class AlertOut(BaseModel):
    id: str
    kind: Literal["conflict", "event_moved", "event_deleted"]
    consultation_id: str
    client_name: str
    starts_at: datetime
    timezone: str


class AlertsOut(BaseModel):
    alerts: list[AlertOut]


class ResolveIn(_In):
    action: Literal["keep", "cancel", "restore"]
