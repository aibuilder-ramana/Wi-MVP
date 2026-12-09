"""Real-time events of the chats (wi_web_service/expert_chats/events.py, E05)
on the in-memory Redis of conftest (CI has no Redis): the channels and
"online" (PUBSUB NUMSUB), the stream slots, the typing throttle, the SSE
generator (retry, heartbeat, clean close) and, against the disposable
Postgres, the whole GET /api/chats/events through the real middleware stack
(driven as raw ASGI, since test clients buffer a response until it ends):
an event reaching the other side, delivered on connect, read / pin / twin.
"""
import asyncio
import json
import logging
import uuid

import httpx
import pytest

from wi_common.db.models import ExpertChat
from wi_common.tests.test_expert_chats_api import _as, _send, _world
from wi_common.tests.test_expert_chats_open import chats_on  # noqa: F401 - fixture
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, session_cookie  # noqa: F401 - fixtures
from wi_web_service import main
from wi_web_service.auth import session
from wi_web_service.expert_chats import events
from wi_web_service.expert_chats.schemas import TypingEvent


def _parse(text: str) -> tuple[str, dict]:
    lines = dict(line.split(": ", 1) for line in text.strip().split("\n"))
    return lines["event"], json.loads(lines["data"])


async def _noop() -> None:
    return None


# ---------------------------------------------------------------- Redis primitives

def test_an_event_reaches_every_subscriber_of_the_channel_and_only_them(fake_redis):
    """Two tabs (or two replicas) of one user on one channel; another user's channel stays quiet."""
    me, other = uuid.uuid4(), uuid.uuid4()

    async def go():
        tab1, tab2, stranger = fake_redis.pubsub(), fake_redis.pubsub(), fake_redis.pubsub()
        await tab1.subscribe(events.channel(me))
        await tab2.subscribe(events.channel(me))
        await stranger.subscribe(events.channel(other))
        event = TypingEvent(chat_id="c", who="user", on=True)
        await events.publish([me], "typing", event)
        got = []
        for sub in (tab1, tab2):
            message = await sub.get_message(ignore_subscribe_messages=True, timeout=1)
            while message is None:
                message = await sub.get_message(ignore_subscribe_messages=True, timeout=1)
            got.append(message["data"])
        assert got == [events.frame("typing", event)] * 2
        assert got[0] == 'event: typing\ndata: {"chat_id":"c","who":"user","on":true}\n\n'
        assert await stranger.get_message(ignore_subscribe_messages=True, timeout=0.05) is None
    run(go())


def test_online_is_someone_subscribed_to_my_channel(fake_redis):
    me = uuid.uuid4()

    async def go():
        assert await events.is_online(me) is False
        tab = fake_redis.pubsub()
        await tab.subscribe(events.channel(me))
        assert await events.is_online(me) is True
        await tab.aclose()
        assert await events.is_online(me) is False
    run(go())


def test_five_streams_per_user_the_sixth_is_refused_and_a_closed_one_frees_its_slot(fake_redis):
    me = uuid.uuid4()

    async def go():
        slots = [await events.open_slot(me) for _ in range(events.MAX_STREAMS)]
        assert all(slots)
        assert await events.open_slot(me) is None
        assert await events.open_slot(uuid.uuid4()) is not None   # per user
        await events.close_slot(me, slots[0])
        assert await events.open_slot(me) is not None
    run(go())
    assert len(fake_redis.zsets[events._slots_key(me)]) == events.MAX_STREAMS


def test_a_slot_left_by_a_crashed_stream_expires_by_itself(fake_redis):
    me = uuid.uuid4()

    async def go():
        for _ in range(events.MAX_STREAMS):
            await events.open_slot(me)
        # Nobody refreshed them (the replica died): their time passes.
        key = events._slots_key(me)
        fake_redis.zsets[key] = dict.fromkeys(fake_redis.zsets[key], 1.0)
        assert await events.open_slot(me) is not None
    run(go())


def test_typing_goes_out_once_per_window_and_off_always_goes(fake_redis):
    chat, me = uuid.uuid4(), uuid.uuid4()

    async def go():
        assert await events.typing_allowed(chat, me, True) is True
        assert await events.typing_allowed(chat, me, True) is False
        assert await events.typing_allowed(uuid.uuid4(), me, True) is True   # per chat
        assert await events.typing_allowed(chat, me, False) is True          # off resets the window
        assert await events.typing_allowed(chat, me, True) is True
        assert await events.typing_allowed(chat, me, True) is False
        fake_redis.expire_now(f"chat-typing:{chat}:{me}")                    # 3 s later
        assert await events.typing_allowed(chat, me, True) is True
    run(go())
    assert fake_redis.values[f"chat-typing:{chat}:{me}"][1] is not None      # it has a TTL


# ---------------------------------------------------------------- the generator

def test_the_stream_sends_retry_then_events_then_pings_and_closes_clean(fake_redis, monkeypatch):
    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.05)
    me = uuid.uuid4()
    connected = []

    async def on_connected():
        connected.append(await events.is_online(me))   # already subscribed when it runs

    async def go():
        slot = await events.open_slot(me)
        gen = events.stream(me, slot, on_connected)
        assert await anext(gen) == "retry: 3000\n\n"
        await events.publish([me], "typing", TypingEvent(chat_id="c", who="expert", on=True))
        assert _parse(await anext(gen)) == ("typing", {"chat_id": "c", "who": "expert", "on": True})
        assert await anext(gen) == ": ping\n\n"
        assert await anext(gen) == ": ping\n\n"
        assert await events.is_online(me) is True
        await gen.aclose()
        assert await events.is_online(me) is False
        assert fake_redis.zsets[events._slots_key(me)] == {}
    run(go())
    assert connected == [True]


def test_a_cancelled_stream_still_unsubscribes_and_frees_its_slot(fake_redis):
    """The client went away: the server cancels the task while it waits for Redis."""
    me = uuid.uuid4()

    async def go():
        slot = await events.open_slot(me)
        gen = events.stream(me, slot, _noop)
        await anext(gen)

        async def consume():
            async for _ in gen:
                pass
        task = asyncio.create_task(consume())
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await events.is_online(me) is False
        assert fake_redis.zsets[events._slots_key(me)] == {}
    run(go())


def test_a_failing_on_connected_does_not_end_the_stream(fake_redis, caplog):
    me = uuid.uuid4()

    async def broken():
        raise RuntimeError("db down")

    async def go():
        gen = events.stream(me, await events.open_slot(me), broken)
        await anext(gen)
        await events.publish([me], "typing", TypingEvent(chat_id="c", who="user", on=False))
        assert _parse(await anext(gen))[0] == "typing"
        await gen.aclose()
    with caplog.at_level(logging.ERROR):
        run(go())
    assert "on_connected failed" in caplog.text


def test_the_stream_ends_after_its_maximum_life(fake_redis, monkeypatch):
    """So the browser reconnects and its session is checked again."""
    monkeypatch.setattr(events, "STREAM_MAX_SECONDS", 0.05)
    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.02)
    me = uuid.uuid4()

    async def go():
        chunks = [chunk async for chunk in events.stream(me, await events.open_slot(me), _noop)]
        assert chunks[0] == "retry: 3000\n\n" and set(chunks[1:]) <= {": ping\n\n"}
        assert await events.is_online(me) is False
    run(go())


def test_the_slot_is_refreshed_while_the_stream_lives(fake_redis, monkeypatch):
    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.02)
    me = uuid.uuid4()

    async def go():
        slot = await events.open_slot(me)
        key = events._slots_key(me)
        fake_redis.zsets[key][slot] = 1.0   # about to expire
        gen = events.stream(me, slot, _noop)
        for _ in range(3):
            await anext(gen)
        assert fake_redis.zsets[key][slot] > 1.0
        await gen.aclose()
    run(go())


# ---------------------------------------------------------------- GET /api/chats/events, end to end (raw ASGI)

class _Stream:
    """GET /api/chats/events as a browser tab: the real app, every
    middleware, the body read chunk by chunk as it is sent."""

    def __init__(self, user_id) -> None:
        cookie = f"{session.SESSION_COOKIE}={session_cookie(user_id)}".encode()
        self.scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
            "method": "GET", "scheme": "https", "path": "/api/chats/events", "raw_path": b"/api/chats/events",
            "query_string": b"", "root_path": "", "client": ("127.0.0.1", 50000), "server": ("testserver", 443),
            "headers": [(b"host", b"testserver"), (b"cookie", cookie), (b"accept", b"text/event-stream")],
        }
        self.sent: asyncio.Queue = asyncio.Queue()
        self.gone = asyncio.Event()
        self.requested = False
        self.buffer = ""

    async def _receive(self):
        if not self.requested:
            self.requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await self.gone.wait()
        return {"type": "http.disconnect"}

    async def open(self) -> dict:
        self.task = asyncio.create_task(main.app(self.scope, self._receive, self.sent.put))
        start = await asyncio.wait_for(self.sent.get(), 5)
        self.status = start["status"]
        self.headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
        return start

    async def next(self, timeout: float = 5) -> str:
        while "\n\n" not in self.buffer:
            message = await asyncio.wait_for(self.sent.get(), timeout)
            self.buffer += message.get("body", b"").decode()
        chunk, self.buffer = self.buffer.split("\n\n", 1)
        return chunk + "\n\n"

    async def events(self, n: int) -> list[tuple[str, dict]]:
        out = []
        while len(out) < n:
            chunk = await self.next()
            if chunk.startswith("event:"):
                out.append(_parse(chunk))
        return out

    async def close(self) -> None:
        self.gone.set()
        await asyncio.wait_for(self.task, 5)


def _api(user_id) -> httpx.AsyncClient:
    """REST calls in the same event loop as the stream."""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="https://testserver",
                             cookies={session.SESSION_COOKIE: session_cookie(user_id)})


@requires_db
def test_the_stream_is_a_404_while_the_flag_is_off_and_needs_a_session(live_db, client, monkeypatch):  # noqa: F811
    user = live_db.user(name="Ana Ruiz", phone_number="+15550190001")
    off = _as(client, user).get("/api/chats/events")
    assert off.status_code == 404 and off.json() == {"detail": "Not Found"}
    from wi_web_service.config import get_settings
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)
    client.cookies.clear()
    assert client.get("/api/chats/events").status_code == 401
    assert client.post(f"/api/chats/{uuid.uuid4()}/typing").status_code == 401


@requires_db
def test_the_sixth_stream_of_a_user_is_a_429(live_db, client, chats_on, fake_redis):  # noqa: F811
    user = live_db.user(name="Ana Ruiz", phone_number="+15550190001")

    async def fill():
        for _ in range(events.MAX_STREAMS):
            await events.open_slot(user.id)
    run(fill())
    response = _as(client, user).get("/api/chats/events")
    assert response.status_code == 429 and response.json() == {"detail": {"code": "too_many_streams"}}
    assert len(fake_redis.zsets[events._slots_key(user.id)]) == events.MAX_STREAMS


@requires_db
def test_a_message_reaches_the_other_side_live_and_is_delivered_at_once(live_db, client, chats_on, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)

    async def go():
        tab = _Stream(world.expert_user.id)
        await tab.open()
        assert tab.status == 200 and tab.headers["content-type"].startswith("text/event-stream")
        assert "no-store" in tab.headers["cache-control"] and tab.headers["x-accel-buffering"] == "no"
        assert await tab.next() == "retry: 3000\n\n"
        # Connecting delivered the opening question: both sides hear about it.
        [(kind, ticks)] = await tab.events(1)
        assert kind == "ticks" and ticks["chat_id"] == world.chat and ticks["expert_delivered_at"] is not None
        assert await events.is_online(world.expert_user.id) is True

        async with _api(world.consumer.id) as api:
            sent = await api.post(f"/api/chats/{world.chat}/messages", json={"body": "Live hello", "client_id": "a1"})
        assert sent.status_code == 200
        got = await tab.events(3)
        assert [kind for kind, _ in got] == ["message", "chat", "ticks"]
        message = got[0][1]
        assert message["chat_id"] == world.chat
        assert message["message"] | {"created_at": None} == sent.json() | {"created_at": None, "mine": False,
                                                                             "ticks": None, "client_id": None}
        assert message["message"]["created_at"] == sent.json()["created_at"]
        assert got[1][1]["chat"]["role"] == "expert" and got[1][1]["chat"]["unread"] == 2
        assert got[1][1]["chat"]["last_message"]["preview"] == "Live hello"
        await tab.close()
        assert await events.is_online(world.expert_user.id) is False
        assert fake_redis.zsets[events._slots_key(world.expert_user.id)] == {}
    run(go())

    # The sender's own tabs got the same message with mine=true and, the expert being online, delivered.
    mine = [_parse(text) for name, text in fake_redis.published if name == events.channel(world.consumer.id)]
    kinds = [kind for kind, _ in mine]
    assert kinds[-3:] == ["message", "chat", "ticks"]
    own = mine[-3][1]["message"]
    assert own["mine"] is True and own["ticks"] == "delivered"
    assert mine[-2][1]["chat"]["last_message"]["ticks"] == "delivered"
    chat = live_db.get(ExpertChat, world.chat_id)
    assert chat.expert_delivered_at >= own_created(own)


def own_created(message: dict):
    from datetime import datetime
    return datetime.fromisoformat(message["created_at"].replace("Z", "+00:00"))


@requires_db
def test_while_the_other_side_is_offline_the_message_stays_sent_until_they_connect(live_db, client, chats_on, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    sent = _send(_as(client, world.consumer), world.chat, "Anyone there?")
    assert sent.json()["ticks"] == "sent"
    to_user = [_parse(t) for n, t in fake_redis.published if n == events.channel(world.consumer.id)]
    assert [k for k, _ in to_user] == ["message", "chat"]   # no ticks: nobody delivered it
    assert live_db.get(ExpertChat, world.chat_id).expert_delivered_at is None

    async def go():
        tab = _Stream(world.expert_user.id)
        await tab.open()
        await tab.next()
        [(kind, _)] = await tab.events(1)
        assert kind == "ticks"
        await tab.close()
    run(go())
    assert live_db.get(ExpertChat, world.chat_id).expert_delivered_at is not None
    ticks = [_parse(t) for n, t in fake_redis.published if n == events.channel(world.consumer.id)][-1]
    assert ticks[0] == "ticks" and ticks[1]["expert_delivered_at"] is not None
    assert _as(client, world.consumer).get(f"/api/chats/{world.chat}").json()["messages"][-1]["ticks"] == "delivered"


@requires_db
def test_typing_reaches_only_the_other_side_once_per_window(live_db, client, chats_on, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    me = _as(client, world.consumer)
    for _ in range(3):
        assert me.post(f"/api/chats/{world.chat}/typing").status_code == 204
    assert me.post(f"/api/chats/{world.chat}/typing", json={"on": False}).status_code == 204
    published = [(n, _parse(t)) for n, t in fake_redis.published]
    expert_channel = events.channel(world.expert_user.id)
    assert published == [
        (expert_channel, ("typing", {"chat_id": world.chat, "who": "user", "on": True})),
        (expert_channel, ("typing", {"chat_id": world.chat, "who": "user", "on": False})),
    ]
    expert = _as(client, world.expert_user)
    assert expert.post(f"/api/chats/{world.chat}/typing", json={"on": True}).status_code == 204
    assert fake_redis.published[-1][0] == events.channel(world.consumer.id)
    assert _parse(fake_redis.published[-1][1])[1]["who"] == "expert"
    assert expert.post(f"/api/chats/{world.chat}/typing", json={"on": True, "x": 1}).status_code == 422
    stranger = _as(client, live_db.user(name="Stranger", phone_number="+15550190002"))
    assert stranger.post(f"/api/chats/{world.chat}/typing").status_code == 404


@requires_db
def test_read_pin_and_the_twin_switches_publish_ticks_and_rows(live_db, client, chats_on, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    expert_channel, user_channel = events.channel(world.expert_user.id), events.channel(world.consumer.id)

    def since(mark):
        return [(n, *_parse(t)) for n, t in fake_redis.published[mark:]]

    expert = _as(client, world.expert_user)
    mark = len(fake_redis.published)
    assert expert.post(f"/api/chats/{world.chat}/read", json={"through_seq": 999}).status_code == 200
    got = since(mark)
    assert {(n, k) for n, k, _ in got} == {(expert_channel, "ticks"), (user_channel, "ticks"), (expert_channel, "chat")}
    assert next(d for n, k, d in got if k == "chat")["chat"]["unread"] == 0
    assert next(d for n, k, d in got if k == "ticks")["expert_read_at"] is not None

    mark = len(fake_redis.published)
    assert expert.post("/api/chats/pin", json={"ids": [world.chat, "wi"], "pinned": True}).status_code == 200
    got = since(mark)
    assert {(n, k, d["chat"]["id"]) for n, k, d in got} == {(expert_channel, "chat", world.chat),
                                                            (expert_channel, "chat", "wi")}

    mark = len(fake_redis.published)
    assert expert.post(f"/api/chats/{world.chat}/twin", json={"enabled": False}).status_code == 200
    got = since(mark)
    rows = [d["chat"] for n, k, d in got if n == expert_channel and k == "chat"]
    assert rows and all(row["twin"]["enabled"] is False for row in rows)
    # The switch line is for the expert only (D23); the user still gets the row.
    assert [d for n, k, d in got if n == user_channel and k == "message"] == []
    expert_line = [d["message"] for n, k, d in got if n == expert_channel and k == "message"]
    assert len(expert_line) == 1 and expert_line[0]["meta"] == {"event": "twin_paused", "reason": "toggle"}

    mark = len(fake_redis.published)
    assert expert.post("/api/chats/twin", json={"enabled": False}).status_code == 200
    assert since(mark) == []   # this chat's switch is already off: nothing changed
    assert expert.post("/api/chats/twin", json={"enabled": True}).status_code == 200
    got = since(mark)
    assert any(n == expert_channel and k == "chat" and d["chat"]["twin"]["enabled"] for n, k, d in got)
    assert not any(n == user_channel and k == "message" for n, k, d in got)
    assert any(n == expert_channel and k == "message" and d["message"]["meta"]["event"] == "twin_resumed"
               for n, k, d in got)


@requires_db
def test_redis_down_never_fails_a_write(live_db, client, chats_on, fake_redis, caplog):  # noqa: F811
    world = _world(live_db, client, chats_on)
    fake_redis.fail = True
    me = _as(client, world.consumer)
    with caplog.at_level(logging.ERROR):
        assert _send(me, world.chat, "private-words").status_code == 200
        assert me.post(f"/api/chats/{world.chat}/read", json={"through_seq": 999}).status_code == 200
        assert me.post(f"/api/chats/{world.chat}/typing").status_code == 204
        assert me.get("/api/chats").status_code == 200
    assert "on_message_saved failed" in caplog.text and "private-words" not in caplog.text
