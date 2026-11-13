"""Synthetic-data seeding for demo/test accounts. Moved here from
wi_connectors (2026-11-06) along with the other graph admin endpoints, so
wi_connectors has nothing to do with Graphiti. Two distinct things live
here:

- /admin/seed-sample-data + /admin/undo-seed-sample-data: write straight
  into this app's own knowledge graph (same add_episode call sync/steps.py's
  PushToGraph makes),
  skipping Gmail/Calendar entirely - what a demo account actually uses.
- /admin/seed-real-google-data: writes real content into a real connected
  Google account via the Gmail/Calendar/Contacts APIs - for manually
  populating a real test account, not used by any demo flow.

Meant to be reached only through wi_web_service's admin-token-gated
proxy (same no-auth, private-network convention as internal_api.py).
"""
import base64
import uuid
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Depends
from wi_common.security.service_auth import require_service_token
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.google import GoogleOAuthManager
from wi_rag.graph import get_graph_service
from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User
from wi_common.db.session import db_manager

from pydantic import BaseModel
from typing import Optional

router = APIRouter(prefix="/internal", dependencies=[Depends(require_service_token)])


class SeedSampleDataRequest(BaseModel):
    # Either identifies the user - user_id for callers that already know it,
    # email for admin/manual calls.
    email: Optional[str] = None
    user_id: Optional[str] = None


class SeedRealGoogleDataRequest(BaseModel):
    email: str


async def _resolve_user(session: AsyncSession, body: "SeedSampleDataRequest") -> User:
    if body.user_id:
        user = await session.get(User, uuid.UUID(body.user_id))
    elif body.email:
        result = await session.execute(select(User).where(User.email == body.email))
        user = result.scalars().first()
    else:
        raise HTTPException(status_code=400, detail="email or user_id is required")
    if user is None:
        raise HTTPException(status_code=404, detail=f"No user found for {body.user_id or body.email}")
    return user


# Each item's own real connector-type convention (see sync/steps.py's PushToGraph:
# source_description=f"{connector_type} via Wi ingestion", and
# processors/calendar.py: title=f"Calendar Event: {title}") - a demo
# account's whole point is to "look and behave exactly like a real,
# isolated account" (see seed_sample_data's docstring), but until 2026-09
# every sample item shared one made-up "synthetic sample data" tag and the
# calendar item used its own "Calendar: " prefix instead of the real
# "Calendar Event: " one. Both were invisible in a quick look (the free-
# text pipeline can still find anything by rough semantic match), but they
# silently broke every structured (code-computed count/date/attendee)
# domain built later, which all key off these exact real conventions -
# confirmed 2026-09: "what are my upcoming meetings" and a near-identical
# rephrasing gave different, partly-wrong answers because neither
# recognized this demo data as calendar content at all, and both silently
# fell back to the less precise free-text path instead.
def _sample_episodes(now: datetime) -> List[Dict[str, Any]]:
    return [
        {
            "name": "Flight confirmation - SFO to JFK",
            "connector_type": "gmail",
            "body": (
                "Subject: Your flight confirmation - Delta DL1421\n"
                "From: noreply@delta.com\n\n"
                "Hi, this confirms your upcoming flight.\n"
                "Delta DL1421, San Francisco (SFO) to New York (JFK).\n"
                "Departure: Oct 14, 2026, 8:05 AM. Arrival: 4:32 PM.\n"
                "Confirmation code: WZQXRT. Seat 14C, Economy.\n"
            ),
            "reference_time": now - timedelta(days=2),
        },
        {
            "name": "Invoice from Acme Corp",
            "connector_type": "gmail",
            "body": (
                "Subject: Invoice #4471 from Acme Corp - $2,400 due\n"
                "From: billing@acmecorp.com\n\n"
                "Invoice #4471 for consulting services rendered in September.\n"
                "Amount due: $2,400.00. Due date: October 5, 2026.\n"
                "Please remit payment to the account on file.\n"
            ),
            "reference_time": now - timedelta(days=5),
        },
        {
            "name": "Team meeting notes - Q3 planning",
            "connector_type": "gmail",
            "body": (
                "Subject: Notes - Q3 planning sync\n"
                "From: priya.sharma@company.com\n\n"
                "Recap from today's Q3 planning meeting with the team.\n"
                "Priya Sharma will own the roadmap doc. Launch target moved to "
                "Nov 3. Budget approved for two additional engineers.\n"
                "Next sync: same time next week.\n"
            ),
            "reference_time": now - timedelta(days=1),
        },
        {
            "name": "Dentist appointment reminder",
            "connector_type": "gmail",
            "body": (
                "Subject: Appointment reminder - Dr. Chen's office\n"
                "From: reminders@brightsmiledental.com\n\n"
                "This is a reminder of your upcoming dental cleaning "
                "appointment with Dr. Chen on October 3, 2026 at 2:00 PM.\n"
                "Location: Bright Smile Dental, 220 Market St.\n"
            ),
            "reference_time": now - timedelta(hours=6),
        },
        {
            "name": "Rent payment reminder",
            "connector_type": "gmail",
            "body": (
                "Subject: Rent due October 1st\n"
                "From: management@parkviewapartments.com\n\n"
                "This is a reminder that your rent of $1,850.00 is due "
                "October 1, 2026. Please pay through the tenant portal to "
                "avoid a late fee.\n"
            ),
            "reference_time": now - timedelta(days=3),
        },
        {
            "name": "Calendar Event: 1:1 with manager",
            "connector_type": "calendar",
            "body": (
                "Meeting: 1:1 with manager\n"
                "Organizer: you\n"
                "Attendees: Sarah Kim <sarah.kim@company.com>\n"
                "Start: 2026-10-06T10:00:00+00:00\n"
                "End: 2026-10-06T10:30:00+00:00\n\n"
                "Weekly one-on-one sync. Agenda: Q3 planning follow-up, "
                "performance review timeline, project blockers.\n"
            ),
            "reference_time": now - timedelta(hours=12),
        },
    ]


_SAMPLE_DATA_CONNECTOR_TYPES = ("gmail", "calendar")


@router.post("/admin/seed-sample-data")
async def seed_sample_data(body: SeedSampleDataRequest):
    """Injects a handful of synthetic emails/calendar-style episodes for an
    existing user, straight into the graph - the same add_episode call the
    real pipeline's PushToGraph step makes, just skipping the Gmail/Calendar API and
    the Postgres source-row mirror entirely (the query pipeline only ever
    reads the graph - see wi_super_root/query/steps - so that's all a demo
    account needs). Not reachable from outside Railway's private network;
    see wi_web_service's admin-token-gated proxy for the public path.
    """
    async with db_manager.session() as session:
        user = await _resolve_user(session, body)

    graph = get_graph_service()
    await graph.initialize()
    now = datetime.now(timezone.utc)
    seeded = 0
    for episode in _sample_episodes(now):
        await graph.add_episode(
            user_id=user.id,
            name=episode["name"],
            episode_body=episode["body"],
            source_description=f"{episode['connector_type']} via Wi ingestion",
            reference_time=episode["reference_time"],
        )
        seeded += 1
    return {"status": "seeded", "user_id": str(user.id), "episodes": seeded}


@router.post("/admin/undo-seed-sample-data")
async def undo_seed_sample_data(body: SeedSampleDataRequest):
    """Removes exactly what POST /admin/seed-sample-data added for this
    user (matched by source_description) and nothing else - real episodes
    from an actual Gmail/Calendar sync are untouched, including any
    entities/edges they share with the removed synthetic episodes (only
    entities orphaned by the removal are cleaned up).
    """
    async with db_manager.session() as session:
        user = await _resolve_user(session, body)

    graph = get_graph_service()
    await graph.initialize()
    # One call per connector type used in _sample_episodes (see its own
    # source_description convention) - a demo account never has any other
    # episodes in its graph at all (no real sync is ever triggered for
    # one), so deleting by these two real, shared conventions can never
    # touch anything besides exactly what this endpoint's own seeding added.
    totals: Dict[str, int] = {}
    for connector_type in _SAMPLE_DATA_CONNECTOR_TYPES:
        result = await graph.delete_episodes_by_source_description(
            user.id, f"{connector_type} via Wi ingestion",
        )
        for key, value in result.items():
            totals[key] = totals.get(key, 0) + value
    return {"status": "undone", "user_id": str(user.id), **totals}


_CONTACTS_SCOPE = "https://www.googleapis.com/auth/contacts"


def _sample_gmail_raw_messages() -> List[Dict[str, str]]:
    """(from, subject, body) for each synthetic message - kept as plain
    MIMEText, inserted via messages.insert (not .send), which just adds a
    fully-formed message straight into the mailbox with no outbound
    delivery, no real recipient, and no sender-verification requirement -
    the standard approach for mail-migration-style tools.
    """
    return [
        {
            "from": "noreply@delta.com", "subject": "Your flight confirmation - Delta DL1421",
            "body": (
                "This confirms your upcoming flight.\n\n"
                "Delta DL1421, San Francisco (SFO) to New York (JFK).\n"
                "Departure: Oct 14, 2026, 8:05 AM. Arrival: 4:32 PM.\n"
                "Confirmation code: WZQXRT. Seat 14C, Economy."
            ),
        },
        {
            "from": "billing@acmecorp.com", "subject": "Invoice #4471 from Acme Corp - $2,400 due",
            "body": (
                "Invoice #4471 for consulting services rendered in September.\n"
                "Amount due: $2,400.00. Due date: October 5, 2026."
            ),
        },
        {
            "from": "priya.sharma@company.com", "subject": "Notes - Q3 planning sync",
            "body": (
                "Recap from today's Q3 planning meeting with the team.\n"
                "Priya Sharma will own the roadmap doc. Launch target moved to Nov 3.\n"
                "Budget approved for two additional engineers."
            ),
        },
        {
            "from": "reminders@brightsmiledental.com", "subject": "Appointment reminder - Dr. Chen's office",
            "body": (
                "Reminder of your upcoming dental cleaning appointment with "
                "Dr. Chen on October 3, 2026 at 2:00 PM.\n"
                "Location: Bright Smile Dental, 220 Market St."
            ),
        },
        {
            "from": "management@parkviewapartments.com", "subject": "Rent due October 1st",
            "body": (
                "Reminder that your rent of $1,850.00 is due October 1, 2026.\n"
                "Please pay through the tenant portal to avoid a late fee."
            ),
        },
    ]


def _sample_calendar_events(now: datetime) -> List[Dict[str, Any]]:
    def _event(summary: str, days_from_now: int, hour: int, minutes: int, location: str = "") -> Dict[str, Any]:
        start = (now + timedelta(days=days_from_now)).replace(hour=hour, minute=0, second=0, microsecond=0)
        return {
            "summary": summary,
            "location": location,
            "start": {"dateTime": start.isoformat(), "timeZone": "UTC"},
            "end": {"dateTime": (start + timedelta(minutes=minutes)).isoformat(), "timeZone": "UTC"},
        }

    return [
        _event("Dentist appointment - Dr. Chen", 11, 14, 60, "Bright Smile Dental, 220 Market St"),
        _event("1:1 with Sarah Kim", 14, 10, 30),
        _event("Q3 planning follow-up sync", 7, 15, 45),
    ]


def _sample_contacts() -> List[Dict[str, Any]]:
    def _contact(given: str, family: str, email: str, phone: str) -> Dict[str, Any]:
        return {
            "names": [{"givenName": given, "familyName": family}],
            "emailAddresses": [{"value": email}],
            "phoneNumbers": [{"value": phone}],
        }

    return [
        _contact("Priya", "Sharma", "priya.sharma@company.com", "+1-415-555-0148"),
        _contact("Sarah", "Kim", "sarah.kim@company.com", "+1-415-555-0172"),
        _contact("", "Dr. Chen", "reminders@brightsmiledental.com", "+1-415-555-0199"),
    ]


@router.post("/admin/seed-real-google-data")
async def seed_real_google_data(body: SeedRealGoogleDataRequest):
    """Writes real synthetic content into the user's actual connected
    Google account - real Gmail messages (via messages.insert, not send -
    no outbound delivery), real Calendar events, and real Contacts if the
    connection has been granted the contacts scope (added alongside this
    endpoint; an already-connected account needs to reconnect Google to
    pick it up - see AVAILABLE_SOURCES in wi_web_service/auth/oauth.py).
    Distinct from /admin/seed-sample-data, which writes straight into this
    app's own knowledge graph and touches nothing in Google.
    """
    async with db_manager.session() as session:
        result = await session.execute(select(User).where(User.email == body.email))
        user = result.scalars().first()
        if user is None:
            raise HTTPException(status_code=404, detail=f"No user found with email {body.email}")

        conn_result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user.id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        connection = conn_result.scalars().first()
    if connection is None:
        raise HTTPException(status_code=404, detail="No active Google connection for this user")

    oauth_manager = GoogleOAuthManager()
    token_data = await oauth_manager.refresh_access_token(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes,
    )
    if token_data is None:
        raise HTTPException(status_code=502, detail="Could not refresh this account's Google access token")
    access_token = token_data["access_token"]

    now = datetime.now(timezone.utc)
    gmail_written = 0
    calendar_written = 0
    contacts_written = 0
    contacts_skipped_reason = None

    gmail_service = oauth_manager.build_service(connection, access_token, "gmail", "v1")
    for item in _sample_gmail_raw_messages():
        mime = MIMEText(item["body"])
        mime["From"] = item["from"]
        mime["Subject"] = item["subject"]
        raw = base64.urlsafe_b64encode(mime.as_bytes()).decode("utf-8")
        gmail_service.users().messages().insert(
            userId="me", body={"raw": raw, "labelIds": ["INBOX", "UNREAD"]},
        ).execute()
        gmail_written += 1

    calendar_service = oauth_manager.build_service(connection, access_token, "calendar", "v3")
    for event in _sample_calendar_events(now):
        calendar_service.events().insert(calendarId="primary", body=event).execute()
        calendar_written += 1

    if _CONTACTS_SCOPE in connection.granted_scopes:
        people_service = oauth_manager.build_service(connection, access_token, "people", "v1")
        for contact in _sample_contacts():
            people_service.people().createContact(
                body=contact, personFields="names,emailAddresses,phoneNumbers",
            ).execute()
            contacts_written += 1
    else:
        contacts_skipped_reason = (
            "Contacts scope not granted on this connection - reconnect Google "
            "(disconnect then /connect/google again) to grant it, then retry."
        )

    return {
        "status": "seeded",
        "user_id": str(user.id),
        "gmail_messages": gmail_written,
        "calendar_events": calendar_written,
        "contacts": contacts_written,
        "contacts_skipped_reason": contacts_skipped_reason,
    }
