"""Wi Experts chats tables (wi_common/db/models/expert_chat.py): the
constraints that keep a chat honest and the cascades that make account
deletion need no extra code. Needs a real Postgres and skips unless
NUDGES_TEST_DATABASE_URL points at a disposable database - CI sets it.
TRUNCATEs users and the taxonomy.
"""
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


@pytest_asyncio.fixture
async def db():
    from wi_common.db import models
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)  # this fixture TRUNCATEs users
    tables = [
        models.User, models.TaxonomyDomain, models.TaxonomyExpertise, models.Expert, models.ExpertTwin,
        models.ExpertChat, models.ExpertChatMessage, models.ChatLink, models.ChatListPref,
    ]
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: models.Base.metadata.create_all(c, tables=[t.__table__ for t in tables]))
        await conn.execute(text("TRUNCATE users, taxonomy_domains RESTART IDENTITY CASCADE"))
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    yield factory
    await engine.dispose()


async def _seed(session: AsyncSession) -> dict[str, uuid.UUID]:
    """A user who consults, an expert (with their own user) and the expert's twin."""
    from wi_common.db.models import Expert, ExpertTwin, TaxonomyDomain, TaxonomyExpertise, User

    asker = User(phone_number="+14155550123", invite_code=uuid.uuid4().hex[:8])
    expert_user = User(phone_number="+919822061234", invite_code=uuid.uuid4().hex[:8])
    session.add_all([
        asker, expert_user,
        TaxonomyDomain(id="finance", name="Finance"),
        TaxonomyExpertise(id="financial_planner", domain_id="finance", name="Financial planner"),
    ])
    await session.flush()
    expert = Expert(user_id=expert_user.id, market="IN", first_name="Rohan")
    session.add(expert)
    await session.flush()
    twin = ExpertTwin(expert_id=expert.id)
    session.add(twin)
    await session.flush()
    return {"asker": asker.id, "expert_user": expert_user.id, "expert": expert.id, "twin": twin.id}


async def _chat(session: AsyncSession, ids: dict[str, uuid.UUID]):
    from wi_common.db.models import ExpertChat

    chat = ExpertChat(user_id=ids["asker"], expert_id=ids["expert"], twin_id=ids["twin"],
                      expertise_id="financial_planner", topic="family budget")
    session.add(chat)
    await session.flush()
    return chat


async def _count(session: AsyncSession, model) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_defaults_of_a_new_chat_and_twin(db):
    from wi_common.db.models import ExpertTwin

    async with db() as session, session.begin():
        ids = await _seed(session)
        chat = await _chat(session, ids)
        twin = await session.get(ExpertTwin, ids["twin"])
        assert twin is not None and twin.enabled is True
        assert (chat.twin_enabled, chat.twin_turns, chat.twin_stop_at, chat.twin_extended) == (True, 0, 10, False)
        assert chat.last_message_at is not None
        assert chat.user_read_at is None and chat.first_reply_at is None


async def test_one_chat_per_user_and_expert(db):
    async with db() as session:
        ids = await _seed(session)
        await _chat(session, ids)
        with pytest.raises(IntegrityError, match="uq_expert_chats_user_expert"):
            await _chat(session, ids)


async def test_one_twin_per_expert(db):
    from wi_common.db.models import ExpertTwin

    async with db() as session:
        ids = await _seed(session)
        session.add(ExpertTwin(expert_id=ids["expert"]))
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_a_client_id_is_unique_per_chat_but_may_repeat_across_chats(db):
    from wi_common.db.models import ExpertChat, ExpertChatMessage, User

    async with db() as session, session.begin():
        ids = await _seed(session)
        chat = await _chat(session, ids)
        other = User(phone_number="+14155550199", invite_code=uuid.uuid4().hex[:8])
        session.add(other)
        await session.flush()
        other_chat = ExpertChat(user_id=other.id, expert_id=ids["expert"], twin_id=ids["twin"], topic="taxes")
        session.add(other_chat)
        await session.flush()
        session.add_all([
            ExpertChatMessage(chat_id=chat.id, sender="user", kind="text", body="hi", client_id="c1"),
            ExpertChatMessage(chat_id=other_chat.id, sender="user", kind="text", body="hi", client_id="c1"),
            # No client_id (server-made messages): any number of them.
            ExpertChatMessage(chat_id=chat.id, sender="twin", kind="text", body="a"),
            ExpertChatMessage(chat_id=chat.id, sender="twin", kind="text", body="b"),
        ])
        await session.flush()

    async with db() as session:
        ids = await _seed_ids(session)
        session.add(ExpertChatMessage(chat_id=ids["chat"], sender="user", kind="text", body="again", client_id="c1"))
        with pytest.raises(IntegrityError, match="uq_expert_chat_messages_client_id"):
            await session.flush()


async def _seed_ids(session: AsyncSession) -> dict[str, uuid.UUID]:
    from wi_common.db.models import ExpertChat

    chat = (await session.execute(select(ExpertChat).where(ExpertChat.topic == "family budget"))).scalar_one()
    return {"chat": chat.id}


async def test_messages_get_an_increasing_seq(db):
    from wi_common.db.models import ExpertChatMessage

    async with db() as session, session.begin():
        ids = await _seed(session)
        chat = await _chat(session, ids)
        messages = [ExpertChatMessage(chat_id=chat.id, sender="user", kind="text", body=str(i)) for i in range(3)]
        session.add_all(messages)
        await session.flush()
        await session.refresh(messages[0])
        seqs = (await session.execute(
            select(ExpertChatMessage.seq).where(ExpertChatMessage.chat_id == chat.id).order_by(ExpertChatMessage.seq)
        )).scalars().all()
        assert len(seqs) == 3 and seqs == sorted(set(seqs))
        # Server defaults: done, created now.
        assert messages[0].status == "done"
        assert abs(messages[0].created_at - datetime.now(UTC)) < timedelta(minutes=1)


@pytest.mark.parametrize("field,value", [
    ("sender", "robot"),
    ("kind", "image"),
    ("status", "running"),
])
async def test_message_values_outside_the_contract_are_refused(db, field, value):
    from wi_common.db.models import ExpertChatMessage

    async with db() as session:
        ids = await _seed(session)
        chat = await _chat(session, ids)
        fields = {"sender": "user", "kind": "text", "status": "done", field: value}
        session.add(ExpertChatMessage(chat_id=chat.id, body="x", **fields))
        with pytest.raises(IntegrityError):
            await session.flush()


@pytest.mark.parametrize("turns,stop_at", [(-1, 6), (0, 0), (0, 13)])
async def test_twin_counters_outside_the_limits_are_refused(db, turns, stop_at):
    from wi_common.db.models import ExpertChat

    async with db() as session:
        ids = await _seed(session)
        session.add(ExpertChat(user_id=ids["asker"], expert_id=ids["expert"], twin_id=ids["twin"], topic="x",
                               twin_turns=turns, twin_stop_at=stop_at))
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_the_expertise_of_a_chat_must_exist(db):
    from wi_common.db.models import ExpertChat

    async with db() as session:
        ids = await _seed(session)
        session.add(ExpertChat(user_id=ids["asker"], expert_id=ids["expert"], twin_id=ids["twin"], topic="x",
                               expertise_id="astrologer"))
        with pytest.raises(IntegrityError):
            await session.flush()


async def _full_chat(session: AsyncSession) -> dict[str, uuid.UUID]:
    from wi_common.db.models import ChatLink, ChatListPref, ExpertChatMessage

    ids = await _seed(session)
    chat = await _chat(session, ids)
    session.add_all([
        ExpertChatMessage(chat_id=chat.id, sender="user", kind="text", body="hi"),
        ExpertChatMessage(chat_id=chat.id, sender="twin", kind="text", body="hello", meta={"offer_one_to_one": True}),
        ExpertChatMessage(chat_id=chat.id, sender="system", kind="system", body="paused", meta={"event": "twin_paused"}),
        ChatLink(token_hash="a" * 64, user_id=ids["asker"], chat_id=chat.id,
                 expires_at=datetime.now(UTC) + timedelta(hours=24)),
        ChatLink(token_hash="b" * 64, user_id=ids["asker"], chat_id=None,
                 expires_at=datetime.now(UTC) + timedelta(hours=24)),
        ChatListPref(user_id=ids["asker"], wi_pinned_at=datetime.now(UTC)),
    ])
    await session.flush()
    return ids


async def test_deleting_the_user_who_consults_removes_their_chats_and_keeps_the_expert(db):
    from wi_common.db.models import ChatLink, ChatListPref, Expert, ExpertChat, ExpertChatMessage, ExpertTwin, User

    async with db() as session, session.begin():
        ids = await _full_chat(session)

    async with db() as session, session.begin():
        await session.delete(await session.get(User, ids["asker"]))

    async with db() as session:
        for model in (ExpertChat, ExpertChatMessage, ChatLink, ChatListPref):
            assert await _count(session, model) == 0, model
        # The expert and their twin are not the asker's: they stay.
        assert await _count(session, Expert) == 1
        assert await _count(session, ExpertTwin) == 1


async def test_deleting_the_expert_user_removes_the_twin_and_every_chat_with_them(db):
    from wi_common.db.models import ChatLink, ChatListPref, Expert, ExpertChat, ExpertChatMessage, ExpertTwin, User

    async with db() as session, session.begin():
        ids = await _full_chat(session)

    async with db() as session, session.begin():
        await session.delete(await session.get(User, ids["expert_user"]))

    async with db() as session:
        for model in (Expert, ExpertTwin, ExpertChat, ExpertChatMessage):
            assert await _count(session, model) == 0, model
        # The asker keeps their account, their prefs and the link to the list; the link to the chat goes.
        assert await _count(session, User) == 1
        assert await _count(session, ChatListPref) == 1
        links = (await session.execute(select(ChatLink.chat_id))).scalars().all()
        assert links == [None]
