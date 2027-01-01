"""The route table of the expert gate (martin-docs plan-expert-server, S00/S02).

One row per method + path the Expert server owns, generated from the apps'
registered routes (not from the router prefixes: Calendar hangs off /api/me,
and onboarding and the twin share /api/me/expert). The gate forwards every
row to wi-expert, always (since S04 the expert code lives only there).

Who the caller is (`Auth`):
  USER           a signed-in browser: the gate resolves the session and sends
                 the user id; no session = the same 401 as today, nothing sent.
  OPTIONAL_USER  the route works with or without a session (Google's return
                 trip: it answers "failed" without one): the id goes only if
                 there is a session.
  SERVICE        another service (super-root, ops tooling) with its own
                 X-Service-Token: the gate passes the caller's token through
                 unchanged and sends no user.

Marks (`Mark`): SSE (an open event stream: no read timeout, never buffered),
UPLOAD (multipart: a bigger body limit and a longer timeout), COOKIES
(the OAuth state/PKCE cookies travel both ways), REDIRECT (the answer is a
redirect: it is returned as it is, never followed).

A test (wi_common/tests/test_expert_gate.py) compares this table with the
routes wi-expert serves: a new expert route that is not added here fails CI.
Not in the table, on purpose: GET /c/{token} (the gate's own session issuing,
links.py here), the /experts front and the demo of wi_web_service.experts.whatsapp_pages.
"""
from dataclasses import dataclass
from enum import StrEnum


class Auth(StrEnum):
    USER = "user"
    OPTIONAL_USER = "optional_user"
    SERVICE = "service"


class Mark(StrEnum):
    SSE = "sse"
    UPLOAD = "upload"
    COOKIES = "cookies"
    REDIRECT = "redirect"


SSE, UPLOAD, COOKIES, REDIRECT = Mark.SSE, Mark.UPLOAD, Mark.COOKIES, Mark.REDIRECT


@dataclass(frozen=True)
class GateRoute:
    method: str
    path: str
    package: str      # the package of wi_expert that serves it
    auth: Auth
    marks: tuple[Mark, ...] = ()

    @property
    def key(self) -> tuple[str, str]:
        return self.method, self.path


_ROWS: tuple[tuple[str, str, str, Auth, tuple[Mark, ...]], ...] = (
    ("GET", "/api/me/availability", "expert_calendar", Auth.USER, ()),
    ("GET", "/api/me/availability/setup", "expert_calendar", Auth.USER, ()),
    ("PUT", "/api/me/availability/setup", "expert_calendar", Auth.USER, ()),
    ("POST", "/api/me/availability/preview", "expert_calendar", Auth.USER, ()),
    ("POST", "/api/me/availability/interpret", "expert_calendar", Auth.USER, ()),
    ("PUT", "/api/me/availability/paused", "expert_calendar", Auth.USER, ()),
    ("POST", "/api/me/openings", "expert_calendar", Auth.USER, ()),
    ("DELETE", "/api/me/openings/{opening_id}", "expert_calendar", Auth.USER, ()),
    ("GET", "/api/me/calendar-alerts", "expert_calendar", Auth.USER, ()),
    ("POST", "/api/me/calendar-alerts/{alert_id}/resolve", "expert_calendar", Auth.USER, ()),
    ("POST", "/webhooks/expert-calendar", "expert_calendar", Auth.OPTIONAL_USER, ()),
    ("PUT", "/api/me/availability", "expert_calendar", Auth.USER, ()),
    ("GET", "/api/me/calendar", "expert_calendar", Auth.USER, ()),
    ("POST", "/api/me/calendar/google/disconnect", "expert_calendar", Auth.USER, ()),
    ("GET", "/api/me/expert/calendar/google/connect", "expert_calendar", Auth.USER, (COOKIES, REDIRECT)),
    ("GET", "/auth/expert-calendar/callback", "expert_calendar", Auth.OPTIONAL_USER, (COOKIES, REDIRECT)),
    ("GET", "/api/me/consultations", "expert_calendar", Auth.USER, ()),
    ("GET", "/api/me/consultations/{consultation_id}", "expert_calendar", Auth.USER, ()),
    ("POST", "/api/me/consultations/{consultation_id}/cancel", "expert_calendar", Auth.USER, ()),
    ("POST", "/api/me/consultations/{consultation_id}/seen", "expert_calendar", Auth.USER, ()),
    ("GET", "/api/me/expert/twin/to-teach", "expert_calendar", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/to-teach/{message_id}/dismiss", "expert_calendar", Auth.USER, ()),
    ("POST", "/api/me/time-off", "expert_calendar", Auth.USER, ()),
    ("DELETE", "/api/me/time-off/{time_off_id}", "expert_calendar", Auth.USER, ()),
    ("POST", "/internal/expert-chats/open", "expert_chats", Auth.SERVICE, ()),
    ("POST", "/internal/expert-chats/{chat_id}/link", "expert_chats", Auth.SERVICE, ()),
    ("GET", "/api/chats", "expert_chats", Auth.USER, ()),
    ("GET", "/api/chats/events", "expert_chats", Auth.USER, (SSE,)),
    ("GET", "/api/chats/me", "expert_chats", Auth.USER, ()),
    ("POST", "/api/chats/pin", "expert_chats", Auth.USER, ()),
    ("POST", "/api/chats/twin", "expert_chats", Auth.USER, ()),
    ("GET", "/api/chats/{chat_id}", "expert_chats", Auth.USER, ()),
    ("POST", "/api/chats/{chat_id}/arrive", "expert_chats", Auth.USER, ()),
    ("POST", "/api/chats/{chat_id}/consultation", "expert_chats", Auth.USER, ()),
    ("GET", "/api/chats/{chat_id}/consultations/{consultation_id}/join", "expert_chats", Auth.USER, ()),
    ("GET", "/api/chats/{chat_id}/expert", "expert_chats", Auth.USER, ()),
    ("GET", "/api/chats/{chat_id}/messages", "expert_chats", Auth.USER, ()),
    ("POST", "/api/chats/{chat_id}/messages", "expert_chats", Auth.USER, ()),
    ("POST", "/api/chats/{chat_id}/read", "expert_chats", Auth.USER, ()),
    ("POST", "/api/chats/{chat_id}/slots/{message_id}", "expert_chats", Auth.USER, ()),
    ("POST", "/api/chats/{chat_id}/twin", "expert_chats", Auth.USER, ()),
    ("POST", "/api/chats/{chat_id}/typing", "expert_chats", Auth.USER, ()),
    ("GET", "/api/me/expert/google/connect", "expert_onboarding", Auth.USER, (COOKIES,)),
    ("GET", "/auth/expert-google/callback", "expert_onboarding", Auth.OPTIONAL_USER, (COOKIES, REDIRECT)),
    ("POST", "/internal/experts/signin", "expert_onboarding", Auth.SERVICE, ()),
    ("GET", "/internal/experts/credentials/pending", "expert_onboarding", Auth.SERVICE, ()),
    ("POST", "/internal/experts/{expert_id}/expertises/{expertise}/credential", "expert_onboarding", Auth.SERVICE, ()),
    ("GET", "/internal/experts/{expert_id}/expertises/{expertise}/credential/file", "expert_onboarding", Auth.SERVICE, ()),
    ("GET", "/internal/taxonomy", "expert_onboarding", Auth.SERVICE, ()),
    ("PUT", "/internal/taxonomy/expertises/{expertise}", "expert_onboarding", Auth.SERVICE, ()),
    ("POST", "/internal/taxonomy/expertises/{expertise}/merge", "expert_onboarding", Auth.SERVICE, ()),
    ("DELETE", "/api/me/expert", "expert_onboarding", Auth.USER, ()),
    ("GET", "/api/me/expert", "expert_onboarding", Auth.USER, ()),
    ("PATCH", "/api/me/expert", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert", "expert_onboarding", Auth.USER, ()),
    ("PUT", "/api/me/expert/about-you", "expert_onboarding", Auth.USER, ()),
    ("PUT", "/api/me/expert/main-expertise", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/ai/expertises", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/ai/ideas", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/ai/profile", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/ai/transcribe", "expert_onboarding", Auth.USER, (UPLOAD,)),
    ("POST", "/api/me/expert/consents", "expert_onboarding", Auth.USER, ()),
    # v3, the sign-up canvas (expert_onboarding/v3.py)
    ("PUT", "/api/me/expert/linkedin", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/linkedin/guess", "expert_onboarding", Auth.USER, ()),
    ("PUT", "/api/me/expert/websites", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/about-you/enrich", "expert_onboarding", Auth.USER, ()),
    ("PUT", "/api/me/expert/about-you/enriched", "expert_onboarding", Auth.USER, ()),
    ("PUT", "/api/me/expert/identity", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/cv/skip", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/links/search", "expert_onboarding", Auth.USER, ()),
    ("PUT", "/api/me/expert/links", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/expertises", "expert_onboarding", Auth.USER, ()),
    ("PATCH", "/api/me/expert/expertises/{expertise}", "expert_onboarding", Auth.USER, ()),
    ("PUT", "/api/me/expert/source", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/source/resume", "expert_onboarding", Auth.USER, (UPLOAD,)),
    ("POST", "/api/me/expert/complete", "expert_onboarding", Auth.USER, ()),
    ("PUT", "/api/me/expert/expertises/{expertise}/credential", "expert_onboarding", Auth.USER, ()),
    ("POST", "/api/me/expert/expertises/{expertise}/credential/file", "expert_onboarding", Auth.USER, (UPLOAD,)),
    ("POST", "/api/me/expert/photo", "expert_onboarding", Auth.USER, (UPLOAD,)),
    ("POST", "/api/me/expert/identity-check", "expert_onboarding", Auth.USER, (UPLOAD,)),
    ("DELETE", "/api/me/expert/twin/knowledge", "twin_training", Auth.USER, ()),
    ("GET", "/api/me/expert/twin/knowledge", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/rules", "twin_training", Auth.USER, ()),
    ("DELETE", "/api/me/expert/twin/rules/{rule_id}", "twin_training", Auth.USER, ()),
    ("PATCH", "/api/me/expert/twin/rules/{rule_id}", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/sources", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/sources/file", "twin_training", Auth.USER, (UPLOAD,)),
    ("DELETE", "/api/me/expert/twin/sources/{source_id}", "twin_training", Auth.USER, ()),
    ("GET", "/api/me/expert/twin/sources/{source_id}", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/sources/{source_id}/retry", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/sources/{source_id}/review", "twin_training", Auth.USER, ()),
    ("GET", "/api/me/expert/twin/test", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/test/{run_id}/confirm", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/train/answers", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/train/challenge", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/train/correct", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/train/pick", "twin_training", Auth.USER, ()),
    ("GET", "/api/me/expert/twin/train/questions", "twin_training", Auth.USER, ()),
    ("POST", "/api/me/expert/twin/train/verdict", "twin_training", Auth.USER, ()),
    # The user app's experts (expert_chats/directory.py); the chat itself is /api/chats above.
    ("GET", "/api/experts", "expert_chats", Auth.USER, ()),
    ("GET", "/api/experts/{expert_id}/chat", "expert_chats", Auth.USER, ()),
    ("POST", "/api/experts/{expert_id}/chats", "expert_chats", Auth.USER, ()),
    # The booking sheet on Wi's expert card (expert_chats/booking.py).
    ("GET", "/api/experts/{expert_id}/booking-options", "expert_chats", Auth.USER, ()),
    ("POST", "/api/experts/{expert_id}/book", "expert_chats", Auth.USER, ()),
    # The expert's public page (expert_chats/public_profile.py): anyone with the link.
    ("GET", "/api/public/experts/{expert_id}", "expert_chats", Auth.OPTIONAL_USER, ()),
    ("GET", "/api/public/experts/{expert_id}/photo", "expert_chats", Auth.OPTIONAL_USER, ()),
    # Its QR code, drawn on each request (expert_chats/qr_code.py).
    ("GET", "/api/public/experts/{expert_id}/qr.png", "expert_chats", Auth.OPTIONAL_USER, ()),
    ("GET", "/api/public/experts/{expert_id}/qr.svg", "expert_chats", Auth.OPTIONAL_USER, ()),
)

ROUTES: tuple[GateRoute, ...] = tuple(GateRoute(*row) for row in _ROWS)


def match_order(route: GateRoute) -> tuple[int, ...]:
    """Sort key that puts a fixed path segment before a parameter at the same
    position (/api/chats/events before /api/chats/{chat_id}), so the first
    gate route to match a request is the most specific one, as in the apps."""
    return tuple(1 if segment.startswith("{") else 0 for segment in route.path.split("/"))
