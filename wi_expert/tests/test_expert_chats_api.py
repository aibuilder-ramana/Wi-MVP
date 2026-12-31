"""GET/POST /api/chats (wi_expert/expert_chats/router.py, E04) against a
disposable Postgres (fixtures in test_web_live_db): permissions (a chat that
is not mine is a 404), the list with the Wi row, its order and unread counts,
the ticks, idempotent sending, P2 (the expert writes, the twin steps back), read marks,
pins and the twin switches. Chats are opened through the internal endpoint
(E02) and the sessions are plain cookies.
"""
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select

from wi_common.db.models import ChatListPref, Expert, ExpertChat, ExpertChatMessage, ExpertTwin, User
from wi_common.db.session import db_manager
from wi_expert.expert_chats import hooks, rules, views
from wi_expert.expert_chats.access import Viewer
from wi_expert.tests.support import client, live_db, requires_db, run, sign_in  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_open import _consumer, _count, _open, _seed, chats_on  # noqa: F401 - fixture

BASE = datetime.now(UTC) - timedelta(days=1)
LONG = "x" * 4000


@dataclass
class World:
    expert: Expert
    expert_user: User
    consumer: User
    chat_id: uuid.UUID

    @property
    def chat(self) -> str:
        return str(self.chat_id)


def _as(client, user):
    client.cookies.clear()
    return sign_in(client, user.id)


def _world(live_db, client, headers) -> World:  # noqa: F811
    """The seeded expert (Pedro) and the test user, with one open chat (the user's question)."""
    expert_id = _seed(live_db)
    chat_id = uuid.UUID(_open(client, headers, expert_id, expertise_id="dog_walker").json()["chat_id"])
    expert = live_db.get(Expert, expert_id)
    return World(expert, live_db.get(User, expert.user_id), _consumer(live_db), chat_id)


def _extra_expert(live_db, n: int, **expert_fields) -> tuple[User, Expert]:  # noqa: F811
    user = live_db.user(name=f"Account {n}", phone_number=f"+1555019{n:04d}")
    fields = {"first_name": f"Ex{n}", "last_name": "Pert", "profile": {"headline": f"Headline {n}"},
              "market": "US", "lifecycle": "registered"} | expert_fields
    return user, live_db.add(Expert(user_id=user.id, **fields))


def _open_for(live_db, client, headers, user, expert, question="Hello there"):  # noqa: F811
    body = _open(client, headers, expert.id, user_phone=None, user_id=str(user.id), question=question).json()
    return uuid.UUID(body["chat_id"])


def _msg(live_db, chat_id, sender, body="hi", *, minutes=0, status="done", kind="text", bump=True, meta=None):  # noqa: F811
    """A message at BASE + minutes (the chat's last_message_at follows it)."""
    at = BASE + timedelta(minutes=minutes)
    message = live_db.add(ExpertChatMessage(chat_id=chat_id, sender=sender, kind=kind, body=body, status=status,
                                            created_at=at, meta=meta))
    if bump and kind != "system":
        live_db.sql("UPDATE expert_chats SET last_message_at = :at WHERE id = :id", at=at, id=chat_id)
    return message


def _reset_chat(live_db, chat_id, **marks):  # noqa: F811
    """Drop the opening question and set watermarks (column=value)."""
    live_db.sql("DELETE FROM expert_chat_messages WHERE chat_id = :id", id=chat_id)
    for column, value in marks.items():
        live_db.sql(f"UPDATE expert_chats SET {column} = :v WHERE id = :id", v=value, id=chat_id)  # noqa: S608 - test column names


def _row(live_db, chat_id) -> ExpertChat:  # noqa: F811
    return live_db.get(ExpertChat, chat_id)


def _send(client, chat, body="Hello", client_id=None):
    return client.post(f"/api/chats/{chat}/messages", json={"body": body, "client_id": str(uuid.uuid4()) if client_id is None else client_id})


def _ids(response) -> list[str]:
    return [c["id"] for c in response.json()["chats"]]


# ---------------------------------------------------------------- flag, session, permissions

ROUTES = [
    ("get", "/api/chats/me", None), ("get", "/api/chats", None),
    ("post", "/api/chats/pin", {"ids": ["wi"], "pinned": True}), ("post", "/api/chats/twin", {"enabled": True}),
    ("get", f"/api/chats/{uuid.uuid4()}", None), ("get", f"/api/chats/{uuid.uuid4()}/messages", None),
    ("get", f"/api/chats/{uuid.uuid4()}/consultations/{uuid.uuid4()}/join", None),
    ("post", f"/api/chats/{uuid.uuid4()}/messages", {"body": "x", "client_id": "c"}),
    ("post", f"/api/chats/{uuid.uuid4()}/read", {"through_seq": 1}),
    ("post", f"/api/chats/{uuid.uuid4()}/twin", {"enabled": True}),
]


@requires_db
@pytest.mark.parametrize("method,path,body", ROUTES)
def test_every_route_is_a_404_while_the_flag_is_off(live_db, client, method, path, body):  # noqa: F811
    user = live_db.user(name="Ana Ruiz", phone_number="+15550190001")
    response = getattr(_as(client, user), method)(path, **({"json": body} if body is not None else {}))
    assert response.status_code == 404 and response.json() == {"detail": "Not Found"}


@requires_db
@pytest.mark.parametrize("method,path,body", ROUTES)
def test_every_route_needs_a_session(live_db, client, chats_on, method, path, body):  # noqa: F811
    response = getattr(client, method)(path, **({"json": body} if body is not None else {}))
    assert response.status_code == 401


@requires_db
def test_a_chat_that_is_not_mine_is_a_404_everywhere(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    stranger = _as(client, live_db.user(name="Stranger", phone_number="+15550190002"))
    gone = {"code": "chat_not_found"}
    for response in (
        stranger.get(f"/api/chats/{world.chat}"), stranger.get(f"/api/chats/{world.chat}/messages"),
        _send(stranger, world.chat), stranger.post(f"/api/chats/{world.chat}/read", json={"through_seq": 1}),
        stranger.post(f"/api/chats/{world.chat}/twin", json={"enabled": False}),
        stranger.post("/api/chats/pin", json={"ids": [world.chat], "pinned": True}),
        stranger.get(f"/api/chats/{uuid.uuid4()}"), stranger.get("/api/chats/wi"), stranger.get("/api/chats/not-a-uuid"),
    ):
        assert response.status_code == 404 and response.json()["detail"] == gone
    # Nothing changed, and the stranger's own list has only the Wi row.
    assert _count(live_db, ExpertChatMessage) == 1
    assert _ids(stranger.get("/api/chats")) == ["wi"]


# ---------------------------------------------------------------- /me

@requires_db
def test_me_for_a_plain_user_and_for_an_expert(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    plain = _as(client, world.consumer).get("/api/chats/me")
    assert plain.status_code == 200 and plain.json()["is_expert"] is False and plain.json()["twin"] is None
    assert plain.json()["user"]["id"] == str(world.consumer.id)

    mine = _as(client, world.expert_user).get("/api/chats/me").json()
    twin = live_db.scalars(select(ExpertTwin))[0]
    assert mine["is_expert"] is True and mine["twin"] == {"id": str(twin.id), "enabled": True, "to_teach": 0}
    assert mine["user"] == {"id": str(world.expert_user.id), "first_name": "Pedro", "name": "Pedro Expert",
                            "avatar": {"url": None, "initials": "PE"}}


@requires_db
def test_me_of_an_expert_without_a_chat_yet_has_no_twin_row_and_never_a_phone(live_db, client, chats_on):  # noqa: F811
    user, _ = _extra_expert(live_db, 1)
    mine = _as(client, user).get("/api/chats/me")
    assert mine.json()["twin"] == {"id": None, "enabled": True, "to_teach": 0}
    assert _count(live_db, ExpertTwin) == 0
    assert user.phone_number not in mine.text and user.phone_number.removeprefix("+") not in mine.text


@requires_db
def test_an_expert_still_onboarding_is_not_an_expert_for_the_footer(live_db, client, chats_on):  # noqa: F811
    user, _ = _extra_expert(live_db, 2, lifecycle="onboarding")
    assert _as(client, user).get("/api/chats/me").json()["is_expert"] is False


@requires_db
def test_a_user_without_a_name_reads_wi_user(live_db, client, chats_on):  # noqa: F811
    nameless = live_db.user(phone_number="+15550190003")
    body = _as(client, nameless).get("/api/chats/me").json()["user"]
    assert body["name"] is None and body["first_name"] is None and body["avatar"]["initials"] == "WU"


# ---------------------------------------------------------------- the list

@requires_db
def test_the_list_of_a_user_has_the_expert_and_the_wi_row(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE experts SET avatar_url = 'https://img.example/p.png' WHERE id = :id", id=world.expert.id)
    response = _as(client, world.consumer).get("/api/chats")
    assert response.status_code == 200
    chat, wi = response.json()["chats"]
    assert chat == {
        "id": world.chat, "kind": "expert", "role": "user", "title": "Pedro Expert",
        "subtitle": "Small-animal vet and dog-walking pro",
        "avatar": {"url": "https://img.example/p.png", "initials": "PE"},
        "last_message": {"preview": "How do I plan the family budget for next year given two kids?",
                         "sender": "user", "at": chat["last_message"]["at"], "ticks": "sent"},
        "unread": 0, "pinned_at": None, "twin": None, "you_asked": False,
    }
    assert wi == {
        "id": "wi", "kind": "wi", "role": "user", "title": "Wi", "subtitle": None,
        "avatar": {"url": None, "initials": "W"},
        "last_message": {"preview": "Ask me anything", "sender": "wi", "at": None, "ticks": None},
        "unread": 0, "pinned_at": None, "twin": None, "you_asked": False,
    }


@requires_db
def test_a_user_with_no_chats_gets_only_the_wi_row(live_db, client, chats_on):  # noqa: F811
    newcomer = live_db.user(name="New Comer", phone_number="+15550190004")
    assert _ids(_as(client, newcomer).get("/api/chats")) == ["wi"]


# UUIDs and timestamps carry random digits ("…:41.968347Z"): drop them before
# looking for pieces of the phone number.
_IDS_AND_TIMES = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\d{4}-\d{2}-\d{2}T[\d:.]+(?:Z|[+-]\d{2}:\d{2})?")


def _without_ids_and_times(text: str) -> str:
    return _IDS_AND_TIMES.sub("", text)


@requires_db
def test_the_expert_sees_the_user_as_the_other_side_and_never_the_phone(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE users SET name = NULL WHERE id = :id", id=world.consumer.id)   # P4: no name
    response = _as(client, world.expert_user).get("/api/chats")
    chat = response.json()["chats"][0]
    assert chat["role"] == "expert" and chat["title"] == "Wi user" and chat["avatar"]["initials"] == "WU"
    assert chat["subtitle"] is None and chat["you_asked"] is False
    assert chat["twin"] == {"enabled": True, "global_enabled": True, "effective": True}
    assert "3474417737" not in response.text and "347" not in _without_ids_and_times(response.text)
    live_db.sql("UPDATE users SET name = 'Maria del Carmen Lopez' WHERE id = :id", id=world.consumer.id)
    chat = _as(client, world.expert_user).get("/api/chats").json()["chats"][0]
    assert chat["title"] == "Maria del Carmen Lopez" and chat["avatar"]["initials"] == "ML"


@requires_db
def test_an_expert_who_consults_another_expert_sees_you_asked(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    other_user, other = _extra_expert(live_db, 3)
    asked = _open_for(live_db, client, chats_on, world.expert_user, other)
    chats = {c["id"]: c for c in _as(client, world.expert_user).get("/api/chats").json()["chats"]}
    assert chats[str(asked)]["you_asked"] is True and chats[str(asked)]["role"] == "user"
    assert chats[str(asked)]["title"] == "Ex3 Pert" and chats[str(asked)]["twin"] is None
    assert chats[world.chat]["you_asked"] is False and chats[world.chat]["role"] == "expert"
    # The other expert sees it as theirs, titled with Pedro's account name.
    theirs = _as(client, other_user).get("/api/chats").json()["chats"][0]
    assert (theirs["role"], theirs["you_asked"], theirs["title"]) == ("expert", False, "Pedro Expert")
    # A user who is not an expert never gets the mark.
    assert not any(c["you_asked"] for c in _as(client, world.consumer).get("/api/chats").json()["chats"])


@requires_db
def test_the_list_is_ordered_pinned_first_then_newest_message_then_wi(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    experts = [_extra_expert(live_db, n)[1] for n in (4, 5, 6)]
    chats = [_open_for(live_db, client, chats_on, world.consumer, e) for e in experts]
    _msg(live_db, world.chat_id, "twin", minutes=10)
    _msg(live_db, chats[0], "twin", minutes=30)
    _msg(live_db, chats[1], "twin", minutes=20)
    _msg(live_db, chats[2], "twin", minutes=40)
    me = _as(client, world.consumer)
    assert _ids(me.get("/api/chats")) == [str(chats[2]), str(chats[0]), str(chats[1]), world.chat, "wi"]
    # Pins go on top, the one pinned last first (not by message time); Wi can be pinned too.
    assert me.post("/api/chats/pin", json={"ids": [world.chat], "pinned": True}).status_code == 200
    assert me.post("/api/chats/pin", json={"ids": [str(chats[1])], "pinned": True}).status_code == 200
    assert _ids(me.get("/api/chats")) == [str(chats[1]), world.chat, str(chats[2]), str(chats[0]), "wi"]
    assert me.post("/api/chats/pin", json={"ids": ["wi"], "pinned": True}).status_code == 200
    assert _ids(me.get("/api/chats"))[0] == "wi"


@requires_db
def test_a_new_message_moves_the_chat_to_the_top(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    other = _extra_expert(live_db, 7)[1]
    second = _open_for(live_db, client, chats_on, world.consumer, other)
    _msg(live_db, world.chat_id, "user", minutes=-50)
    _msg(live_db, second, "user", minutes=-40)
    me = _as(client, world.consumer)
    assert _ids(me.get("/api/chats")) == [str(second), world.chat, "wi"]
    assert _send(me, world.chat, "ping").status_code == 200
    assert _ids(me.get("/api/chats"))[0] == world.chat


@requires_db
def test_the_wi_row_never_has_an_unread_count(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _msg(live_db, world.chat_id, "twin", minutes=1)
    rows = _as(client, world.consumer).get("/api/chats").json()["chats"]
    assert rows[0]["unread"] == 1 and rows[-1]["id"] == "wi" and rows[-1]["unread"] == 0


# ---------------------------------------------------------------- last message, unread, ticks

@requires_db
def test_the_last_message_skips_system_lines_and_the_twins_spinner(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _reset_chat(live_db, world.chat_id)
    _msg(live_db, world.chat_id, "user", "**Question** about `dogs`\n\n# and more", minutes=1)
    _msg(live_db, world.chat_id, "system", "Pedro paused the AI twin", minutes=2, kind="system")
    _msg(live_db, world.chat_id, "twin", "", minutes=3, status="pending")
    last = _as(client, world.consumer).get("/api/chats").json()["chats"][0]["last_message"]
    assert last["sender"] == "user" and last["preview"] == "Question about dogs and more"


@requires_db
def test_a_long_preview_is_one_line_cut_with_an_ellipsis(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _msg(live_db, world.chat_id, "twin", "word " * 100, minutes=1)
    preview = _as(client, world.consumer).get("/api/chats").json()["chats"][0]["last_message"]["preview"]
    assert len(preview) == views.PREVIEW_CHARS and preview.endswith("…") and "\n" not in preview


@requires_db
def test_unread_for_the_user_counts_the_twin_and_the_expert_after_the_read_mark(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _reset_chat(live_db, world.chat_id, user_read_at=BASE + timedelta(minutes=5))
    _msg(live_db, world.chat_id, "user", minutes=1)
    _msg(live_db, world.chat_id, "twin", minutes=4)             # before the mark: read
    _msg(live_db, world.chat_id, "twin", minutes=6)
    _msg(live_db, world.chat_id, "expert", minutes=7)
    _msg(live_db, world.chat_id, "twin", "", minutes=8, status="pending")   # still generating: not counted
    _msg(live_db, world.chat_id, "system", minutes=9, kind="system")
    _msg(live_db, world.chat_id, "user", minutes=10)            # my own: never unread for me
    assert _as(client, world.consumer).get("/api/chats").json()["chats"][0]["unread"] == 2


@requires_db
def test_unread_for_the_expert_counts_the_users_messages(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _reset_chat(live_db, world.chat_id, expert_read_at=BASE + timedelta(minutes=5))
    _msg(live_db, world.chat_id, "user", minutes=1)
    _msg(live_db, world.chat_id, "user", minutes=6)
    _msg(live_db, world.chat_id, "user", minutes=7)
    _msg(live_db, world.chat_id, "twin", minutes=8)
    _msg(live_db, world.chat_id, "expert", minutes=9)
    assert _as(client, world.expert_user).get("/api/chats").json()["chats"][0]["unread"] == 2


@requires_db
def test_the_sql_unread_count_is_the_rule_of_rules_unread_for(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _reset_chat(live_db, world.chat_id, user_read_at=BASE + timedelta(minutes=3),
                expert_read_at=BASE + timedelta(minutes=6))
    for minute, sender, status in [(1, "user", "done"), (2, "twin", "done"), (4, "twin", "done"), (5, "user", "done"),
                                   (7, "expert", "done"), (8, "twin", "pending"), (9, "user", "done"),
                                   (10, "twin", "failed"), (11, "system", "done")]:
        _msg(live_db, world.chat_id, sender, minutes=minute, status=status, kind="system" if sender == "system" else "text")
    chat = _row(live_db, world.chat_id)
    messages = live_db.scalars(select(ExpertChatMessage).where(ExpertChatMessage.chat_id == world.chat_id))
    for side, who in (("user", world.consumer), ("expert", world.expert_user)):
        row = _as(client, who).get("/api/chats").json()["chats"][0]
        assert row["unread"] == rules.unread_for(chat, messages, side)


@requires_db
def test_ticks_of_my_last_message_follow_the_other_sides_marks(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _reset_chat(live_db, world.chat_id)
    _msg(live_db, world.chat_id, "user", minutes=10)
    me = _as(client, world.consumer)

    def ticks():
        return me.get("/api/chats").json()["chats"][0]["last_message"]["ticks"]

    assert ticks() == "sent"
    live_db.sql("UPDATE expert_chats SET expert_delivered_at = :t WHERE id = :id", t=BASE + timedelta(minutes=11), id=world.chat_id)
    assert ticks() == "delivered"
    live_db.sql("UPDATE expert_chats SET twin_read_at = :t WHERE id = :id", t=BASE + timedelta(minutes=11), id=world.chat_id)
    assert ticks() == "read_ai"
    live_db.sql("UPDATE expert_chats SET expert_read_at = :t WHERE id = :id", t=BASE + timedelta(minutes=12), id=world.chat_id)
    assert ticks() == "read_human"
    # On the expert's list the user's message is not mine: no ticks.
    assert _as(client, world.expert_user).get("/api/chats").json()["chats"][0]["last_message"]["ticks"] is None


@requires_db
def test_asking_for_the_list_or_the_chat_marks_delivered_for_my_side_only(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _msg(live_db, world.chat_id, "user", minutes=1)
    assert _row(live_db, world.chat_id).expert_delivered_at is None
    assert _as(client, world.expert_user).get("/api/chats").status_code == 200
    chat = _row(live_db, world.chat_id)
    assert chat.expert_delivered_at is not None and chat.user_delivered_at is None
    # The user's message now shows two grey ticks to its sender.
    assert _as(client, world.consumer).get("/api/chats").json()["chats"][0]["last_message"]["ticks"] == "delivered"
    assert _row(live_db, world.chat_id).user_delivered_at is not None
    # Opening the chat does the same, for that chat.
    live_db.sql("UPDATE expert_chats SET user_delivered_at = NULL WHERE id = :id", id=world.chat_id)
    assert _as(client, world.consumer).get(f"/api/chats/{world.chat}").status_code == 200
    assert _row(live_db, world.chat_id).user_delivered_at is not None


@requires_db
def test_the_list_does_not_run_a_query_per_chat(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    statements: list[str] = []

    @event.listens_for(db_manager.engine.sync_engine, "before_cursor_execute")
    def _count_sql(conn, cursor, statement, parameters, context, executemany):  # noqa: ARG001
        statements.append(statement)

    def list_as(user) -> int:
        # Undelivered everywhere, so every listing also reads the moved chats for the `ticks` event (E05).
        live_db.sql("UPDATE expert_chats SET user_delivered_at = NULL, expert_delivered_at = NULL")
        statements.clear()
        response = _as(client, user).get("/api/chats")
        assert response.status_code == 200
        return len(statements)

    few_user, few_expert = list_as(world.consumer), list_as(world.expert_user)
    for n in range(10, 19):
        expert = _extra_expert(live_db, n)[1]
        chat = _open_for(live_db, client, chats_on, world.consumer, expert)
        _msg(live_db, chat, "twin", minutes=n)
        _msg(live_db, chat, "user", minutes=n + 1)
        client_expert = _open_for(live_db, client, chats_on, live_db.user(name=f"Asker {n}", phone_number=f"+1555018{n:04d}"),
                                  world.expert)
        _msg(live_db, client_expert, "user", minutes=n)
    assert len(_as(client, world.consumer).get("/api/chats").json()["chats"]) == 11
    assert len(_as(client, world.expert_user).get("/api/chats").json()["chats"]) == 11     # 10 + Wi
    assert list_as(world.consumer) == few_user and list_as(world.expert_user) == few_expert
    assert few_user <= 9 and few_expert <= 9


# ---------------------------------------------------------------- the chat and its messages

@requires_db
def test_the_detail_of_a_chat_for_the_user_and_for_the_expert(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE users SET name = 'Ana Ruiz' WHERE id = :id", id=world.consumer.id)
    _msg(live_db, world.chat_id, "twin", "**Hi**", minutes=1)
    _msg(live_db, world.chat_id, "expert", "It's me", minutes=2)
    _msg(live_db, world.chat_id, "system", "Pedro paused the AI twin", minutes=3, kind="system")
    twin = live_db.scalars(select(ExpertTwin))[0]

    as_user = _as(client, world.consumer).get(f"/api/chats/{world.chat}")
    assert as_user.status_code == 200
    detail = as_user.json()
    assert detail["chat"]["id"] == world.chat and detail["chat"]["role"] == "user"
    assert detail["expert"] == {"first_name": "Pedro", "name": "Pedro Expert",
                                "headline": "Small-animal vet and dog-walking pro",
                                "avatar": {"url": None, "initials": "PE"}}
    assert detail["user"] == {"first_name": "Ana", "name": "Ana Ruiz", "avatar": {"url": None, "initials": "AR"}}
    assert detail["twin"] == {"id": str(twin.id), "enabled": True, "chat_enabled": True, "turns": 0, "effective": True}
    assert detail["has_more"] is False
    assert [(m["sender"], m["mine"]) for m in detail["messages"]] == [
        ("user", True), ("twin", False), ("expert", False), ("system", False)]
    assert [m["seq"] for m in detail["messages"]] == sorted(m["seq"] for m in detail["messages"])
    assert detail["messages"][0]["meta"] == {} and detail["messages"][-1]["ticks"] is None

    detail = _as(client, world.expert_user).get(f"/api/chats/{world.chat}").json()
    assert detail["chat"]["role"] == "expert" and detail["chat"]["twin"]["effective"] is True
    assert [(m["sender"], m["mine"]) for m in detail["messages"]] == [
        ("user", False), ("twin", True), ("expert", True), ("system", False)]
    # The twin's and the expert's messages carry the user's ticks on the expert's side; the user's message none.
    assert detail["messages"][0]["ticks"] is None and detail["messages"][1]["ticks"] in ("sent", "delivered")


@requires_db
def test_the_detail_shows_a_pending_twin_message_without_ticks(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    # A fresh one: a bubble older than 2 minutes turns failed on read (E07, test_expert_chats_twin).
    live_db.add(ExpertChatMessage(chat_id=world.chat_id, sender="twin", kind="text", body="", status="pending",
                                  created_at=datetime.now(UTC)))
    pending = _as(client, world.expert_user).get(f"/api/chats/{world.chat}").json()["messages"][-1]
    assert pending["status"] == "pending" and pending["ticks"] is None


@requires_db
def test_the_detail_has_the_newest_50_and_older_ones_page_back(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    for i in range(1, 120):
        _msg(live_db, world.chat_id, "twin" if i % 2 else "user", f"m{i}", minutes=i, bump=False)
    me = _as(client, world.consumer)
    detail = me.get(f"/api/chats/{world.chat}").json()
    seqs = [m["seq"] for m in detail["messages"]]
    assert len(seqs) == 50 and detail["has_more"] is True and seqs == sorted(seqs)
    assert detail["messages"][-1]["body"] == "m119"

    page = me.get(f"/api/chats/{world.chat}/messages", params={"before_seq": seqs[0], "limit": 50}).json()
    assert len(page["messages"]) == 50 and page["has_more"] is True
    assert page["messages"][-1]["seq"] == seqs[0] - 1 and page["messages"][0]["body"] == "m20"
    oldest = me.get(f"/api/chats/{world.chat}/messages",
                    params={"before_seq": page["messages"][0]["seq"], "limit": 500}).json()   # 500 is clamped to 50
    assert len(oldest["messages"]) == 20 and oldest["has_more"] is False        # m0 (the question) is the oldest
    assert oldest["messages"][0]["sender"] == "user" and oldest["messages"][1]["body"] == "m1"
    small = me.get(f"/api/chats/{world.chat}/messages", params={"limit": 3}).json()
    assert [m["body"] for m in small["messages"]] == ["m117", "m118", "m119"] and small["has_more"] is True
    assert me.get(f"/api/chats/{world.chat}/messages", params={"limit": 0}).status_code == 422
    assert me.get(f"/api/chats/{world.chat}/messages", params={"before_seq": -1}).status_code == 422


# ---------------------------------------------------------------- sending

@requires_db
def test_the_user_sends_and_the_chat_moves_up(live_db, client, chats_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    seen = []

    async def spy(chat, message):
        seen.append((chat.id, message.sender, message.seq))
    monkeypatch.setattr(hooks, "on_message_saved", spy)

    before = _row(live_db, world.chat_id).last_message_at
    response = _send(_as(client, world.consumer), world.chat, "  Is it OK to walk him twice a day?  ", "c-1")
    assert response.status_code == 200
    message = response.json()
    assert (message["sender"], message["kind"], message["status"], message["mine"], message["ticks"]) == (
        "user", "text", "done", True, "sent")
    assert message["body"] == "Is it OK to walk him twice a day?" and message["meta"] == {}
    stored = live_db.scalars(select(ExpertChatMessage).where(ExpertChatMessage.client_id == "c-1"))[0]
    assert stored.id == uuid.UUID(message["id"]) and stored.seq == message["seq"]
    chat = _row(live_db, world.chat_id)
    assert chat.last_message_at == stored.created_at and chat.last_message_at > before
    assert seen == [(world.chat_id, "user", stored.seq)]
    # The expert's copy of the same message is not "mine".
    expert_view = _as(client, world.expert_user).get(f"/api/chats/{world.chat}").json()["messages"][-1]
    assert expert_view["id"] == message["id"] and expert_view["mine"] is False


@requires_db
def test_sending_twice_with_the_same_client_id_saves_one_message(live_db, client, chats_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    seen = []

    async def spy(chat, message):
        seen.append(message.id)
    monkeypatch.setattr(hooks, "on_message_saved", spy)
    me = _as(client, world.consumer)
    first, again = _send(me, world.chat, "One", "same"), _send(me, world.chat, "One", "same")
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    assert _count(live_db, ExpertChatMessage) == 2 and len(seen) == 1       # the opening question + one
    # The same client_id in another chat is another message.
    other = _extra_expert(live_db, 20)[1]
    second_chat = _open_for(live_db, client, chats_on, world.consumer, other)
    assert _send(me, str(second_chat), "One", "same").json()["id"] != first.json()["id"]


@requires_db
@pytest.mark.parametrize("body,client_id", [
    ("", "c"), ("   \n ", "c"), ("x" * 4001, "c"), ("ok", ""), ("ok", "  "), ("ok", "c" * 65),
])
def test_a_bad_body_or_client_id_is_a_422_and_saves_nothing(live_db, client, chats_on, body, client_id):  # noqa: F811
    world = _world(live_db, client, chats_on)
    response = _send(_as(client, world.consumer), world.chat, body, client_id)
    assert response.status_code == 422 and response.json()["detail"]["code"] == "validation"
    assert _count(live_db, ExpertChatMessage) == 1


@requires_db
def test_the_limits_of_a_body_are_1_and_4000_characters(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    me = _as(client, world.consumer)
    assert _send(me, world.chat, "a", "one").status_code == 200
    assert _send(me, world.chat, LONG, "max").json()["body"] == LONG
    assert me.post(f"/api/chats/{world.chat}/messages", json={"body": "x"}).status_code == 422      # no client_id
    assert me.post(f"/api/chats/{world.chat}/messages", json={"body": "x", "client_id": "c", "sender": "expert"}
                   ).status_code == 422                                                                # extra field


@requires_db
def test_the_expert_sends_as_the_expert_and_the_twin_steps_back_p2(live_db, client, chats_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    seen = []

    async def spy(chat, message):
        seen.append((message.sender, message.kind, message.body, (message.meta or {}).get("event")))
    monkeypatch.setattr(hooks, "on_message_saved", spy)

    me = _as(client, world.expert_user)
    response = _send(me, world.chat, "Hi, it's Pedro. Let me help.", "e-1")
    assert response.status_code == 200 and response.json()["sender"] == "expert" and response.json()["mine"] is True
    chat = _row(live_db, world.chat_id)
    assert chat.twin_enabled is False                                                  # P2
    lines = live_db.scalars(select(ExpertChatMessage).where(ExpertChatMessage.kind == "system"))
    assert [(m.sender, m.body, m.meta) for m in lines] == [
        ("system", "Pedro is replying personally", {"event": "twin_paused", "reason": "expert_replied"})]
    expert_message = live_db.scalars(select(ExpertChatMessage).where(ExpertChatMessage.client_id == "e-1"))[0]
    assert lines[0].seq == expert_message.seq + 1 and chat.last_message_at == expert_message.created_at   # the line doesn't move the chat
    assert seen == [("expert", "text", "Hi, it's Pedro. Let me help.", None),
                    ("system", "system", "Pedro is replying personally", "twin_paused")]
    # The switch line is for the expert only (D23); the user still sees the
    # twin is off and the expert's message as the last bubble.
    user_detail = _as(client, world.consumer).get(f"/api/chats/{world.chat}").json()
    assert user_detail["twin"]["chat_enabled"] is False and user_detail["twin"]["effective"] is False
    assert user_detail["messages"][-1]["body"] == "Hi, it's Pedro. Let me help."
    assert "Pedro is replying personally" not in [m["body"] for m in user_detail["messages"]]
    expert_detail = _as(client, world.expert_user).get(f"/api/chats/{world.chat}").json()
    assert expert_detail["messages"][-1]["body"] == "Pedro is replying personally"

    # A second message adds no second line; a repeat of the first is idempotent.
    seen.clear()
    assert _send(_as(client, world.expert_user), world.chat, "More", "e-2").status_code == 200
    assert _send(me, world.chat, "Hi, it's Pedro. Let me help.", "e-1").status_code == 200
    assert _count(live_db, ExpertChatMessage) == 4 and [s[0] for s in seen] == ["expert"]
    # The expert can switch the twin back on (below); the user's messages never touch the twin.
    live_db.sql("UPDATE expert_chats SET twin_enabled = true WHERE id = :id", id=world.chat_id)
    _send(_as(client, world.consumer), world.chat, "Thanks", "u-1")
    assert _row(live_db, world.chat_id).twin_enabled is True


@requires_db
def test_p2_does_nothing_when_the_twin_is_already_off(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE expert_chats SET twin_enabled = false")           # already off by hand
    assert _send(_as(client, world.expert_user), world.chat, "Hello", "e-1").status_code == 200
    assert _count(live_db, ExpertChatMessage) == 2                       # no system line
    assert _row(live_db, world.chat_id).twin_enabled is False


@requires_db
def test_the_expert_writing_after_the_twins_last_message_opens_the_chat_again(live_db, client, chats_on):  # noqa: F811
    # Owner, 2026-12-31: the twin used its messages and closed the chat; the expert chose to keep talking.
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE expert_chats SET twin_turns = twin_stop_at")
    assert _send(_as(client, world.consumer), world.chat, "Still there?", "u-1").status_code == 409
    assert _send(_as(client, world.expert_user), world.chat, "Hello", "e-1").status_code == 200
    assert _row(live_db, world.chat_id).twin_enabled is False
    assert _send(_as(client, world.consumer), world.chat, "Thanks!", "u-2").status_code == 200


@requires_db
def test_p2_with_the_global_switch_off_still_hands_the_chat_to_the_expert(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE expert_twins SET enabled = false")
    assert _send(_as(client, world.expert_user), world.chat, "Hello", "e-1").status_code == 200
    assert _row(live_db, world.chat_id).twin_enabled is False


@requires_db
def test_a_failing_hook_does_not_fail_the_send_nor_log_the_text(live_db, client, chats_on, monkeypatch, caplog):  # noqa: F811
    world = _world(live_db, client, chats_on)

    async def boom(chat, message):
        raise RuntimeError("hook down")
    monkeypatch.setattr(hooks, "on_message_saved", boom)
    secret = "my-very-private-question-9f3"
    with caplog.at_level(logging.DEBUG):
        response = _send(_as(client, world.consumer), world.chat, secret, "c-1")
    assert response.status_code == 200 and _count(live_db, ExpertChatMessage) == 2
    assert "on_message_saved failed" in caplog.text
    assert secret not in caplog.text and "3474417737" not in caplog.text


@requires_db
def test_nothing_in_the_logs_carries_message_text_or_phones(live_db, client, chats_on, caplog):  # noqa: F811
    world = _world(live_db, client, chats_on)
    secret = "another-private-text-77a"
    with caplog.at_level(logging.DEBUG):
        me = _as(client, world.consumer)
        _send(me, world.chat, secret, "c-1")
        _as(client, world.expert_user)
        _send(client, world.chat, secret + "-expert", "c-2")
        client.post(f"/api/chats/{world.chat}/twin", json={"enabled": False})
        me.get("/api/chats")
    assert "private-text" not in caplog.text and "5550100001" not in caplog.text and "3474417737" not in caplog.text


# ---------------------------------------------------------------- read marks

@requires_db
def test_read_moves_my_mark_to_that_message_and_never_backwards(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _reset_chat(live_db, world.chat_id)
    first = _msg(live_db, world.chat_id, "twin", minutes=1)
    second = _msg(live_db, world.chat_id, "expert", minutes=2)
    third = _msg(live_db, world.chat_id, "twin", minutes=3)
    me = _as(client, world.consumer)

    response = me.post(f"/api/chats/{world.chat}/read", json={"through_seq": second.seq})
    assert response.status_code == 200 and response.json()["unread"] == 1 and response.json()["id"] == world.chat
    chat = _row(live_db, world.chat_id)
    assert chat.user_read_at == second.created_at and chat.expert_read_at is None
    assert chat.user_delivered_at is not None and chat.user_delivered_at >= second.created_at

    assert me.post(f"/api/chats/{world.chat}/read", json={"through_seq": first.seq}).json()["unread"] == 1
    assert _row(live_db, world.chat_id).user_read_at == second.created_at              # not backwards
    assert me.post(f"/api/chats/{world.chat}/read", json={"through_seq": third.seq + 1000}).json()["unread"] == 0
    assert _row(live_db, world.chat_id).user_read_at == third.created_at
    assert me.post(f"/api/chats/{world.chat}/read", json={"through_seq": 0}).status_code == 200
    assert _row(live_db, world.chat_id).user_read_at == third.created_at


@requires_db
def test_the_expert_reading_turns_the_users_ticks_blue(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _reset_chat(live_db, world.chat_id, twin_read_at=BASE + timedelta(minutes=2))
    asked = _msg(live_db, world.chat_id, "user", minutes=1)
    user = _as(client, world.consumer)
    assert user.get("/api/chats").json()["chats"][0]["last_message"]["ticks"] == "read_ai"
    expert = _as(client, world.expert_user)
    assert expert.post(f"/api/chats/{world.chat}/read", json={"through_seq": asked.seq}).json()["unread"] == 0
    chat = _row(live_db, world.chat_id)
    assert chat.expert_read_at == asked.created_at and chat.user_read_at is None
    assert _as(client, world.consumer).get(f"/api/chats/{world.chat}").json()["messages"][-1]["ticks"] == "read_human"


@requires_db
def test_the_read_body_needs_through_seq(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    assert _as(client, world.consumer).post(f"/api/chats/{world.chat}/read", json={}).status_code == 422


# ---------------------------------------------------------------- pins

@requires_db
def test_pin_and_unpin_my_chats_keeping_the_first_pin_date(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    me = _as(client, world.consumer)
    pinned = me.post("/api/chats/pin", json={"ids": [world.chat], "pinned": True})
    assert pinned.status_code == 200 and _ids(pinned) == [world.chat]
    stamp = pinned.json()["chats"][0]["pinned_at"]
    assert stamp is not None and _row(live_db, world.chat_id).user_pinned_at is not None
    assert _row(live_db, world.chat_id).expert_pinned_at is None
    again = me.post("/api/chats/pin", json={"ids": [world.chat, world.chat], "pinned": True})
    assert again.json()["chats"][0]["pinned_at"] == stamp
    unpinned = me.post("/api/chats/pin", json={"ids": [world.chat], "pinned": False})
    assert unpinned.json()["chats"][0]["pinned_at"] is None and _row(live_db, world.chat_id).user_pinned_at is None
    assert me.post("/api/chats/pin", json={"ids": [world.chat], "pinned": False}).status_code == 200


@requires_db
def test_each_side_pins_on_its_own(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    assert _as(client, world.expert_user).post("/api/chats/pin", json={"ids": [world.chat], "pinned": True}
                                                ).json()["chats"][0]["pinned_at"] is not None
    chat = _row(live_db, world.chat_id)
    assert chat.expert_pinned_at is not None and chat.user_pinned_at is None
    assert _as(client, world.consumer).get("/api/chats").json()["chats"][0]["pinned_at"] is None


@requires_db
def test_the_wi_chat_pins_through_the_list_prefs(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    me = _as(client, world.consumer)
    response = me.post("/api/chats/pin", json={"ids": ["wi", world.chat], "pinned": True})
    assert sorted(_ids(response)) == sorted(["wi", world.chat])
    stamp = live_db.get(ChatListPref, world.consumer.id).wi_pinned_at
    assert stamp is not None
    me.post("/api/chats/pin", json={"ids": ["wi"], "pinned": True})
    assert live_db.get(ChatListPref, world.consumer.id).wi_pinned_at == stamp
    assert me.post("/api/chats/pin", json={"ids": ["wi"], "pinned": False}).json()["chats"][0]["pinned_at"] is None
    assert live_db.get(ChatListPref, world.consumer.id).wi_pinned_at is None
    assert me.post("/api/chats/pin", json={"ids": ["wi"], "pinned": False}).status_code == 200      # unpin with no row yet


@requires_db
def test_one_foreign_or_unknown_id_refuses_the_whole_pin(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    other = _extra_expert(live_db, 30)[1]
    someone = live_db.user(name="Someone", phone_number="+15550180030")
    foreign = _open_for(live_db, client, chats_on, someone, other)
    me = _as(client, world.consumer)
    for ids in ([world.chat, str(foreign)], [world.chat, str(uuid.uuid4())], [world.chat, "nope"], ["wi", str(foreign)]):
        response = me.post("/api/chats/pin", json={"ids": ids, "pinned": True})
        assert response.status_code == 404 and response.json()["detail"]["code"] == "chat_not_found"
    assert _row(live_db, world.chat_id).user_pinned_at is None and _row(live_db, foreign).user_pinned_at is None
    assert live_db.get(ChatListPref, world.consumer.id) is None


@requires_db
@pytest.mark.parametrize("ids", [[], ["wi"] * 201, [str(uuid.uuid4()) for _ in range(201)]])
def test_pin_needs_between_1_and_200_ids(live_db, client, chats_on, ids):  # noqa: F811
    world = _world(live_db, client, chats_on)
    response = _as(client, world.consumer).post("/api/chats/pin", json={"ids": ids, "pinned": True})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "validation"


# ---------------------------------------------------------------- the twin, per chat

@requires_db
def test_the_expert_switches_the_twin_of_one_chat(live_db, client, chats_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    seen = []

    async def spy(chat, message):
        seen.append((message.sender, message.body))
    monkeypatch.setattr(hooks, "on_message_saved", spy)
    me = _as(client, world.expert_user)

    off = me.post(f"/api/chats/{world.chat}/twin", json={"enabled": False})
    assert off.status_code == 200
    body = off.json()
    assert body["chat"]["twin"] == {"enabled": False, "global_enabled": True, "effective": False}
    assert body["message"]["sender"] == "system" and body["message"]["body"] == "Pedro paused the AI twin"
    assert body["message"]["meta"] == {"event": "twin_paused", "reason": "toggle"}
    assert _row(live_db, world.chat_id).twin_enabled is False

    on = me.post(f"/api/chats/{world.chat}/twin", json={"enabled": True}).json()
    assert on["chat"]["twin"]["effective"] is True and on["message"]["body"] == "Pedro resumed the AI twin"
    assert on["message"]["meta"]["event"] == "twin_resumed"

    # The same value again: no change, no message.
    same = me.post(f"/api/chats/{world.chat}/twin", json={"enabled": True}).json()
    assert same["message"] is None and _count(live_db, ExpertChatMessage) == 3
    assert seen == [("system", "Pedro paused the AI twin"), ("system", "Pedro resumed the AI twin")]
    # Switch lines don't move the chat up and only the expert sees them (D23).
    assert _row(live_db, world.chat_id).last_message_at == live_db.scalars(select(ExpertChatMessage).where(
        ExpertChatMessage.sender == "user"))[0].created_at
    user_detail = _as(client, world.consumer).get(f"/api/chats/{world.chat}").json()
    assert [m["body"] for m in user_detail["messages"][1:]] == []
    expert_detail = _as(client, world.expert_user).get(f"/api/chats/{world.chat}").json()
    assert [m["body"] for m in expert_detail["messages"][1:]] == [
        "Pedro paused the AI twin", "Pedro resumed the AI twin"]


@requires_db
def test_the_user_never_sees_the_twins_switch_lines_not_even_paginated(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _reset_chat(live_db, world.chat_id)
    _msg(live_db, world.chat_id, "twin", "Hi", minutes=1)
    paused = _msg(live_db, world.chat_id, "system", "Pedro paused the AI twin", minutes=2, kind="system",
                  meta={"event": "twin_paused", "reason": "toggle"})
    _msg(live_db, world.chat_id, "user", "Hello", minutes=3)
    paused_seq = live_db.get(ExpertChatMessage, paused.id).seq

    me = _as(client, world.consumer)
    detail = me.get(f"/api/chats/{world.chat}").json()
    assert [m["body"] for m in detail["messages"]] == ["Hi", "Hello"]
    page = me.get(f"/api/chats/{world.chat}/messages",
                  params={"before_seq": paused_seq + 1, "limit": 2}).json()
    assert [m["body"] for m in page["messages"]] == ["Hi"] and page["has_more"] is False

    expert_detail = _as(client, world.expert_user).get(f"/api/chats/{world.chat}").json()
    assert [m["body"] for m in expert_detail["messages"]] == ["Hi", "Pedro paused the AI twin", "Hello"]


@requires_db
def test_only_the_expert_of_the_chat_switches_its_twin(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    response = _as(client, world.consumer).post(f"/api/chats/{world.chat}/twin", json={"enabled": False})
    assert response.status_code == 403 and response.json()["detail"]["code"] == "not_the_expert"
    assert _row(live_db, world.chat_id).twin_enabled is True
    # Not even an expert who is the one asking (they are the user of that chat).
    other = _extra_expert(live_db, 31)[1]
    asked = _open_for(live_db, client, chats_on, world.expert_user, other)
    assert _as(client, world.expert_user).post(f"/api/chats/{asked}/twin", json={"enabled": False}).status_code == 403


@requires_db
@pytest.mark.parametrize("sql", [
    "UPDATE expert_twins SET enabled = false",        # the global pause is on: the chat switch changes nothing visible
    "UPDATE expert_chats SET twin_turns = twin_stop_at",         # the twin already used its messages
])
def test_a_switch_that_changes_nothing_for_the_user_writes_no_line(live_db, client, chats_on, sql):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql(sql)
    body = _as(client, world.expert_user).post(f"/api/chats/{world.chat}/twin", json={"enabled": False}).json()
    assert body["message"] is None and _row(live_db, world.chat_id).twin_enabled is False
    assert _count(live_db, ExpertChatMessage) == 1


# ---------------------------------------------------------------- the twin, global

def _chats_of_pedro(live_db, client, chats_on, world, count):  # noqa: F811
    chats = [world.chat_id]
    for n in range(40, 40 + count - 1):
        asker = live_db.user(name=f"Asker {n}", phone_number=f"+1555017{n:04d}")
        chats.append(_open_for(live_db, client, chats_on, asker, world.expert))
    return chats


@requires_db
def test_the_global_pause_and_resume_touch_every_chat(live_db, client, chats_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    chats = _chats_of_pedro(live_db, client, chats_on, world, 3)
    live_db.sql("UPDATE expert_chats SET twin_enabled = false WHERE id = :id", id=chats[2])   # one already paused by hand
    live_db.sql("UPDATE expert_chats SET twin_turns = twin_stop_at WHERE id = :id", id=chats[1])         # one where the twin is done
    seen = []

    async def spy(chat, message):
        seen.append((chat.id, message.body))
    monkeypatch.setattr(hooks, "on_message_saved", spy)
    me = _as(client, world.expert_user)

    off = me.post("/api/chats/twin", json={"enabled": False})
    assert off.status_code == 200
    twin = live_db.scalars(select(ExpertTwin))[0]
    assert off.json()["twin"] == {"id": str(twin.id), "enabled": False, "to_teach": 0} and twin.enabled is False
    assert sorted(c["id"] for c in off.json()["chats"]) == sorted(str(c) for c in (chats[0], chats[1]))
    # A line only where the twin was actually answering (not the done chat, not the one paused by hand).
    assert sorted(seen) == sorted([(chats[0], "Pedro paused the AI twin")])
    assert [_row(live_db, c).twin_enabled for c in chats] == [True, True, False]               # chat switches kept
    summary = {c["id"]: c["twin"] for c in me.get("/api/chats").json()["chats"] if c["kind"] == "expert"}
    assert all(t["global_enabled"] is False and t["effective"] is False for t in summary.values())

    seen.clear()
    on = me.post("/api/chats/twin", json={"enabled": True}).json()
    assert on["twin"]["enabled"] is True
    assert sorted(c["id"] for c in on["chats"]) == sorted(str(c) for c in chats)                # all three changed
    assert [_row(live_db, c).twin_enabled for c in chats] == [True, True, True]                # P6: every chat on
    assert sorted(seen) == sorted([(chats[0], "Pedro resumed the AI twin"), (chats[2], "Pedro resumed the AI twin")])
    assert _as(client, world.expert_user).get("/api/chats").json()["chats"][0]["twin"]["global_enabled"] is True
    # Again: nothing left to change.
    seen.clear()
    again = me.post("/api/chats/twin", json={"enabled": True}).json()
    assert again["chats"] == [] and seen == []


@requires_db
def test_activating_the_global_twin_reenables_chats_paused_one_by_one(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    me = _as(client, world.expert_user)
    me.post(f"/api/chats/{world.chat}/twin", json={"enabled": False})
    assert _row(live_db, world.chat_id).twin_enabled is False
    response = me.post("/api/chats/twin", json={"enabled": True}).json()          # the global switch is already on
    assert _row(live_db, world.chat_id).twin_enabled is True
    assert [c["id"] for c in response["chats"]] == [world.chat]


@requires_db
def test_a_chat_opened_while_the_global_pause_is_on_starts_with_the_twin_off(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _as(client, world.expert_user).post("/api/chats/twin", json={"enabled": False})
    other = live_db.user(name="Latecomer", phone_number="+15550190050")
    chat = _open_for(live_db, client, chats_on, other, world.expert)
    detail = _as(client, other).get(f"/api/chats/{chat}").json()
    assert detail["twin"]["enabled"] is False and detail["twin"]["chat_enabled"] is True
    assert detail["twin"]["effective"] is False


@requires_db
def test_the_global_pause_before_any_chat_creates_the_twin(live_db, client, chats_on):  # noqa: F811
    user, expert = _extra_expert(live_db, 60)
    response = _as(client, user).post("/api/chats/twin", json={"enabled": False})
    assert response.status_code == 200 and response.json()["chats"] == []
    twin = live_db.scalars(select(ExpertTwin))[0]
    assert twin.expert_id == expert.id and twin.enabled is False
    assert _as(client, user).get("/api/chats/me").json()["twin"] == {"id": str(twin.id), "enabled": False, "to_teach": 0}


@requires_db
def test_a_user_who_is_not_an_expert_has_no_global_twin(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    response = _as(client, world.consumer).post("/api/chats/twin", json={"enabled": False})
    assert response.status_code == 404 and response.json()["detail"]["code"] == "no_expert"
    assert live_db.scalars(select(ExpertTwin))[0].enabled is True


# ---------------------------------------------------------------- small pieces

@pytest.mark.parametrize("name,expected", [
    ("Pedro Gómez", "PG"), ("Wi user", "WU"), ("Ana", "A"), ("maria del carmen lopez", "ML"), ("  ", "?"),
    ("ana  ruiz ", "AR"),
])
def test_initials(name, expected):
    assert views.initials(name) == expected


def test_a_viewer_is_an_expert_only_after_the_onboarding():
    uid = uuid.uuid4()
    assert not Viewer(uid, None, None).is_expert and not Viewer(uid, uid, "onboarding").is_expert
    assert Viewer(uid, uid, "registered").is_expert and Viewer(uid, uid, "gold").is_expert

