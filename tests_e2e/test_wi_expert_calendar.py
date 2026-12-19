"""The expert Calendar chain, end to end (N07): availability → free times →
a real booking row → Calendar and "Needs you" → seen → cancel → the chat line.
A real Postgres; no Google and no model."""
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from wi_common.db.models import (
    Base,
    Expert,
    ExpertAvailability,
    ExpertChatMessage,
    ExpertConsultation,
    ExpertOffering,
    ExpertTimeOff,
    GoogleConnection,
    GoogleConnectionStatus,
    User,
)
from wi_common.tests.fake_redis import FakeRedis
from wi_expert.config import get_settings
from wi_expert.expert_calendar import google
from wi_expert.expert_calendar.router import (
    calendar,
    cancel_consultation,
    consultation_page,
    mark_seen,
    past_consultations,
)
from wi_expert.expert_calendar.slots import Interval
from wi_expert.expert_chats import consultation, events, service, views
from wi_expert.expert_chats.access import load_chat_for, load_viewer_by_id

from .conftest import db  # noqa: F401 - fixture

pytestmark = pytest.mark.asyncio


async def test_the_calendar_chain(db, monkeypatch):  # noqa: F811, PLR0915 - one chain, read top to bottom
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE users, taxonomy_domains RESTART IDENTITY CASCADE"))
    monkeypatch.setattr(get_settings().app, "expert_calendar_enabled", True)
    monkeypatch.setattr(consultation, "CONSULTATION_DELAY_SECONDS", 0)
    previous = events.use_redis(FakeRedis())
    try:
        async with db.session() as session:
            consumer = User(phone_number="+919000000002", invite_code=uuid.uuid4().hex[:8], name="Rahul",
                            timezone="UTC")
            expert_user = User(phone_number="+919000000001", invite_code=uuid.uuid4().hex[:8], name="Priya",
                               timezone="UTC")
            session.add_all([consumer, expert_user])
            await session.flush()
            expert = Expert(user_id=expert_user.id, market="IN", lifecycle="silver", first_name="Priya",
                            profile={"headline": "Small-animal vet"})
            session.add(expert)
            await session.flush()
            session.add_all([
                ExpertOffering(expert_id=expert.id, duration_minutes=30, price_minor=90_000, currency="INR"),
                ExpertAvailability(expert_id=expert.id, weekdays=31, start_minute=9 * 60, end_minute=18 * 60,
                                   max_per_day=5, min_notice_minutes=120, timezone="UTC"),
            ])
            # Today off: with 2 hours' notice, a run after 07:00 UTC would start today's times later than 09:00.
            today = datetime.now(UTC).date()
            session.add(ExpertTimeOff(expert_id=expert.id, starts_on=today, ends_on=today))
            await session.flush()
            chat = await service.open_chat(session, consumer.id, expert.id, "My dog keeps shaking his head.",
                                           topic="ear scratching")
            chat_id = chat.id
            consumer_id, expert_id, expert_user_id = consumer.id, expert.id, expert_user.id

        # The user starts the consultation; finish() writes the slots from the availability.
        async with db.session() as session:
            user = await session.get(User, consumer_id)
            access = await load_chat_for(session, user, chat_id, lock=True)
            pending = await consultation.start(session, access, 30)
            pending_id = pending.id
        await consultation.finish(chat_id, pending_id, 30)

        async with db.session() as session:
            slots = (await session.execute(
                select(ExpertChatMessage).where(ExpertChatMessage.chat_id == chat_id,
                                                ExpertChatMessage.kind == "slots")
                .order_by(ExpertChatMessage.seq.desc()).limit(1)
            )).scalar_one()
            assert slots.meta["timezone"] == "UTC"
            assert len(slots.meta["options"]) == 3
            assert all(option["starts_at"][11:16] == "09:00" for option in slots.meta["options"])
            user = await session.get(User, consumer_id)
            access = await load_chat_for(session, user, chat_id, lock=True)
            outcome = await consultation.pick(session, access, slots.id, slots.meta["options"][0]["id"])
            assert isinstance(outcome, consultation.PickBooked) and outcome.consultation is not None
            consultation_id = outcome.consultation.id
            starts_at = outcome.consultation.starts_at

        async with db.session() as session:
            row = await session.get(ExpertConsultation, consultation_id)
            assert (row.expert_id, row.user_id, row.chat_id) == (expert_id, consumer_id, chat_id)
            assert row.status == "booked" and row.simulated is True and row.slots_message_id is not None
            assert row.starts_at == starts_at
            viewer = await load_viewer_by_id(session, expert_user_id)
            rows = await views.load_summaries(session, viewer, include_wi=False)
            [row_summary] = rows
            assert row_summary.needs_you_reason == "booking_unconfirmed"
            assert row_summary.consultation_id == str(consultation_id)
            expert_user = await session.get(User, expert_user_id)

        # The Calendar shows it as next; opening it marks it seen; canceling writes the chat line.
        page = await calendar(user=expert_user)
        assert page.next is not None and page.next.id == str(consultation_id)
        assert any(day.consultations for day in page.days)
        await mark_seen(str(consultation_id), user=expert_user)
        async with db.session() as session:
            assert (await session.get(ExpertConsultation, consultation_id)).seen_by_expert_at is not None

        canceled = await cancel_consultation(str(consultation_id), user=expert_user)
        assert canceled.status == "canceled"
        async with db.session() as session:
            line = (await session.execute(
                select(ExpertChatMessage).where(
                    ExpertChatMessage.chat_id == chat_id,
                    ExpertChatMessage.kind == "system",
                    ExpertChatMessage.meta["event"].astext == "consultation_canceled",
                )
            )).scalar_one()
            assert line.body.startswith("The consultation on ") and line.body.endswith(" was canceled.")
            assert (await session.get(ExpertConsultation, consultation_id)).canceled_by == "expert"

        past = await past_consultations(when="past", cursor=None, user=expert_user)
        assert any(item.id == str(consultation_id) and item.status == "canceled" for item in past.consultations)
        assert datetime.now(UTC) - starts_at < timedelta(days=14)
    finally:
        events.use_redis(previous)


async def test_the_calendar_chain_with_google(db, monkeypatch):  # noqa: F811, PLR0915 - one chain, read top to bottom
    """The same chain with Google connected: a busy Google time is never
    offered, the booking gets an event, and canceling deletes it."""
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE users, taxonomy_domains RESTART IDENTITY CASCADE"))
    monkeypatch.setattr(get_settings().app, "expert_calendar_enabled", True)
    monkeypatch.setattr(get_settings().app, "expert_google_calendar_enabled", True)
    monkeypatch.setattr(consultation, "CONSULTATION_DELAY_SECONDS", 0)
    busy_at = None
    previous = events.use_redis(FakeRedis())

    def fake_busy(connection, now, zone_name):
        return [Interval(busy_at, busy_at + timedelta(minutes=30))]

    monkeypatch.setattr(google, "_fetch_busy_sync", fake_busy)
    meet = "https://meet.google.com/e2e-test-abc"
    monkeypatch.setattr(google, "_insert_event_sync", lambda connection, body: google.CreatedEvent("event-e2e", meet))
    monkeypatch.setattr(google, "_delete_event_sync", lambda connection, event_id: True)
    # The steps after a booking or cancel are saved as jobs (jobs.py); this test runs
    # the calendar ones by hand, so the worker is not started.
    from wi_expert.expert_calendar import details, jobs

    async def no_title(*args):
        return None

    monkeypatch.setattr(jobs, "kick", lambda: None)
    monkeypatch.setattr(details, "_shorten", no_title)
    try:
        async with db.session() as session:
            consumer = User(phone_number="+919000000012", invite_code=uuid.uuid4().hex[:8], name="Rahul",
                            timezone="UTC")
            expert_user = User(phone_number="+919000000011", invite_code=uuid.uuid4().hex[:8], name="Priya",
                               timezone="UTC")
            session.add_all([consumer, expert_user])
            await session.flush()
            expert = Expert(user_id=expert_user.id, market="IN", lifecycle="silver", first_name="Priya")
            session.add(expert)
            await session.flush()
            connection = GoogleConnection(
                user_id=expert_user.id, google_subject_id="e2e-google", google_email="expert@example.com",
                encrypted_refresh_token="unused", granted_scopes=[next(iter(google.CALENDAR_SCOPES))],
                status=GoogleConnectionStatus.ACTIVE,
            )
            session.add(connection)
            await session.flush()
            expert.calendar_google_connection_id = connection.id
            session.add_all([
                ExpertOffering(expert_id=expert.id, duration_minutes=30, price_minor=90_000, currency="INR"),
                ExpertAvailability(expert_id=expert.id, weekdays=31, start_minute=9 * 60, end_minute=18 * 60,
                                   max_per_day=5, min_notice_minutes=120, timezone="UTC"),
            ])
            await session.flush()
            chat = await service.open_chat(session, consumer.id, expert.id, "My dog keeps shaking his head.",
                                           topic="ear scratching")
            chat_id, consumer_id, expert_id, expert_user_id = chat.id, consumer.id, expert.id, expert_user.id

        now = datetime.now(UTC)
        next_day = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        busy_at = next_day
        async with db.session() as session:
            user = await session.get(User, consumer_id)
            access = await load_chat_for(session, user, chat_id, lock=True)
            pending = await consultation.start(session, access, 30)
            pending_id = pending.id
        await consultation.finish(chat_id, pending_id, 30)

        async with db.session() as session:
            slots = (await session.execute(
                select(ExpertChatMessage).where(ExpertChatMessage.chat_id == chat_id,
                                                ExpertChatMessage.kind == "slots")
                .order_by(ExpertChatMessage.seq.desc()).limit(1)
            )).scalar_one()
            assert all(option["starts_at"] != busy_at.isoformat() for option in slots.meta["options"])
            user = await session.get(User, consumer_id)
            access = await load_chat_for(session, user, chat_id, lock=True)
            outcome = await consultation.pick(session, access, slots.id, slots.meta["options"][0]["id"])
            assert isinstance(outcome, consultation.PickBooked) and outcome.consultation is not None
            consultation_id = outcome.consultation.id

        await google.create_event_for_consultation(consultation_id)
        async with db.session() as session:
            row = await session.get(ExpertConsultation, consultation_id)
            assert (row.google_event_id, row.meet_url) == ("event-e2e", meet)
            expert_user = await session.get(User, expert_user_id)

        # D41: the link is hidden before the window and handed out inside it.
        before = (await consultation_page(str(consultation_id), user=expert_user)).join
        assert before is not None and before.state == "not_yet" and before.meet_url is None
        now = datetime.now(UTC)
        async with db.session() as session:
            await session.execute(text(
                "UPDATE expert_consultations SET starts_at = :s, ends_at = :e WHERE id = :id"
            ), {"s": now - timedelta(minutes=5), "e": now + timedelta(minutes=25), "id": consultation_id})
            await session.commit()
        inside = (await consultation_page(str(consultation_id), user=expert_user)).join
        assert inside is not None and inside.state == "open" and inside.meet_url == meet
        next_consultation = await calendar(user=expert_user)
        assert next_consultation.next is not None and next_consultation.next.join is not None
        assert next_consultation.next.join.meet_url == meet

        await cancel_consultation(str(consultation_id), user=expert_user)
        await google.delete_event_for_consultation(consultation_id)
        async with db.session() as session:
            row = await session.get(ExpertConsultation, consultation_id)
            assert row.status == "canceled" and row.google_event_id is None
    finally:
        events.use_redis(previous)
