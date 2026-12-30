"""Guests (wi_web_service/auth/guest.py) and adding a WhatsApp number
(api/whatsapp_number.py), end to end through the real app against a
disposable Postgres. wi-super-root is faked with httpx.MockTransport; Google
sign-in runs in mock mode; the WhatsApp code is faked.

- Google sign-in plays no part: a visitor's first message starts a guest
  (its own wi_guest cookie), GUEST_FREE_MESSAGES are answered, then
  sign_in_required; all visitors together get GUEST_MESSAGES_PER_DAY.
- A guest is never a signed-in user anywhere else, nor counted in the cap.
- Signing up with the WhatsApp code turns the guest into the number's new
  account, or folds it into the number's existing one (owner, 2026-12-16).
- Signing in with Google (off in production) still carries a guest over.
- Adding a free number puts it on the account; a number that already has an
  account folds this one into it and signs the browser in to it.
"""
import json
import uuid

import httpx
import pytest

from wi_common.db.models import User
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, sign_in  # noqa: F401 - fixtures
from wi_common.utils.phone import count_active_users
from wi_web_service.api import chat, whatsapp_number
from wi_web_service.auth import google_signin, guest, merge, otp
from wi_web_service.config import get_settings


@pytest.fixture
def super_root(monkeypatch):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/internal/web/messages" and request.method == "POST":
            return httpx.Response(200, json={"messages": [{"text": "Hi", "buttons": []}]})
        return httpx.Response(200, json={"messages": [], "items": [], "status": "merged"})

    real = httpx.AsyncClient

    def fake_client(**kwargs):
        return real(transport=httpx.MockTransport(handler), **kwargs)

    for module in (chat, merge):
        monkeypatch.setattr(module.httpx, "AsyncClient", fake_client)
        monkeypatch.setattr(module, "service_headers", lambda: {"X-Service-Token": "test-token"})
    return calls


@pytest.fixture
def guests_on(monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "google_signin_mode", "mock")
    monkeypatch.setattr(app, "env", "development")
    monkeypatch.setattr(app, "guest_free_messages", 10)
    monkeypatch.setattr(app, "guest_accounts_per_ip", 3)
    return app


def _send(client, text="hi"):  # noqa: F811
    return client.post("/api/chat/messages", json={"text": text})


def _sent_as(calls):
    return [json.loads(c.content)["user_id"] for c in calls if c.method == "POST"]


@pytest.mark.parametrize(("configured", "expected"), [
    ("+1 (202) 555-0131", "12025550131"), ("", None), ("123", None),
    ("12025550131?text=hello", None),
])
def test_visitor_gets_only_the_public_whatsapp_number(client, monkeypatch, configured, expected):
    monkeypatch.setattr(get_settings().meta_whatsapp, "display_number", configured)
    me = client.get("/api/chat/me").json()
    assert me["kind"] == "visitor" and not me["has_whatsapp"]
    assert me.get("wi_whatsapp_number") == expected


@requires_db
def test_with_google_sign_in_off_a_visitor_still_gets_the_free_messages(live_db, client, super_root, monkeypatch):  # noqa: F811
    app = get_settings().app
    monkeypatch.setattr(app, "google_signin_mode", "off")
    monkeypatch.setattr(app, "guest_free_messages", 3)
    assert client.get("/api/chat/me").json()["free_left"] == 3
    assert _send(client).status_code == 200
    assert len(_sent_as(super_root)) == 1


@requires_db
def test_with_no_free_messages_a_visitor_sees_the_chat_and_signs_in_to_send(live_db, client, super_root, monkeypatch):  # noqa: F811
    """GUEST_FREE_MESSAGES=0: the chat page, and sign-up before the first message."""
    app = get_settings().app
    monkeypatch.setattr(app, "google_signin_mode", "mock")
    monkeypatch.setattr(app, "env", "development")
    monkeypatch.setattr(app, "guest_free_messages", 0)
    monkeypatch.setattr(get_settings().meta_whatsapp, "display_number", "")
    assert client.get("/api/chat/me").json() == {"kind": "visitor", "name": None, "free_left": 0, "has_whatsapp": False}
    assert client.get("/api/chat/messages").json() == {"messages": []}
    sent = _send(client)
    assert sent.status_code == 403 and sent.json()["detail"]["code"] == "sign_in_required"
    assert super_root == []                                  # nothing reached Wi, no guest account made


def test_a_visitor_gets_ten_free_messages_by_default():
    """Owner, 2026-12-16."""
    from wi_web_service.config import AppConfig

    assert AppConfig.model_fields["guest_free_messages"].default == 10


@requires_db
def test_a_visitor_gets_the_free_messages_then_must_sign_in(live_db, client, super_root, guests_on, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings().meta_whatsapp, "display_number", "")
    assert client.get("/api/chat/me").json() == {"kind": "visitor", "name": None, "free_left": 10, "has_whatsapp": False}
    assert client.get("/api/chat/messages").json() == {"messages": []}

    first = _send(client)
    assert first.status_code == 200 and first.json()["free_left"] == 9
    assert client.cookies.get(guest.GUEST_COOKIE) and not client.cookies.get("wi_session")
    assert client.get("/api/chat/me").json()["kind"] == "guest"
    assert [_send(client).json()["free_left"] for _ in range(9)] == list(range(8, -1, -1))

    refused = _send(client)
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "sign_in_required"
    ids = _sent_as(super_root)
    assert len(ids) == 10 and len(set(ids)) == 1       # one guest account, ten answered messages

    account = live_db.get(User, uuid.UUID(ids[0]))
    assert account.preferences == {"guest": True, "guest_messages": 10}
    assert account.email is None and account.phone_number is None


@requires_db
def test_a_guest_is_nobody_anywhere_else(live_db, client, super_root, guests_on):  # noqa: F811
    _send(client)
    assert client.get("/api/me").status_code == 401
    assert client.get("/circle", follow_redirects=False).headers["location"] == "/login"

    async def count():
        from wi_common.db.session import db_manager

        async with db_manager.session() as session:
            return await count_active_users(session)
    assert run(count()) == 0


@requires_db
def test_one_address_can_start_only_a_few_guests_a_day(live_db, super_root, guests_on):  # noqa: F811
    from fastapi.testclient import TestClient

    from wi_web_service import main

    statuses = []
    for _ in range(4):
        fresh = TestClient(main.app, base_url="https://testserver")
        statuses.append(fresh.post("/api/chat/messages", json={"text": "hi"},
                                   headers={"x-forwarded-for": "203.0.113.9"}).status_code)
    assert statuses == [200, 200, 200, 403]


@requires_db
def test_a_member_chats_as_before(live_db, client, super_root, guests_on):  # noqa: F811
    asha = live_db.user(name="Asha", email="asha@example.com")
    member = sign_in(client, asha.id)
    assert member.get("/api/chat/me").json() == {"kind": "member", "name": "Asha", "free_left": None,
                                                 "has_whatsapp": False, "avatar_url": None,
                                                 "avatar_seed": asha.id.hex[:8], "is_expert": False}
    for _ in range(5):
        assert _send(member).status_code == 200
    assert set(_sent_as(super_root)) == {str(asha.id)}


def _google(client, email):  # noqa: F811
    start = client.get("/auth/google", params={"mock_email": email}, follow_redirects=False)
    return client.get(start.headers["location"], follow_redirects=False)


@requires_db
def test_a_guest_signing_in_with_a_new_google_account_becomes_it(live_db, client, super_root, guests_on):  # noqa: F811
    _send(client)
    guest_id = _sent_as(super_root)[0]
    response = _google(client, "new@example.com")
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert not client.cookies.get(guest.GUEST_COOKIE)
    account = live_db.get(User, uuid.UUID(guest_id))     # the same account: its chat goes on
    assert account.email == "new@example.com" and "guest" not in account.preferences
    assert client.get("/api/chat/me").json()["kind"] == "member"
    assert not [c for c in super_root if c.url.path == "/internal/accounts/merge"]


@requires_db
def test_a_guest_signing_in_to_an_existing_account_is_folded_into_it(live_db, client, super_root, guests_on):  # noqa: F811
    asha = live_db.user(name="Asha", email="asha@example.com")
    _send(client)
    guest_id = _sent_as(super_root)[0]
    response = _google(client, "asha@example.com")
    assert response.headers["location"] == "/"
    merges = [json.loads(c.content) for c in super_root if c.url.path == "/internal/accounts/merge"]
    assert merges == [{"from_user_id": guest_id, "into_user_id": str(asha.id)}]
    assert client.get("/api/chat/me").json()["name"] == "Asha"


@pytest.fixture
def codes(monkeypatch):
    sent: list[str] = []

    async def send(number):
        sent.append(number)

    async def verify(number, code):
        if code != "123456":
            raise whatsapp_number.otp.OTPInvalid("That code isn't right.")

    monkeypatch.setattr(whatsapp_number.otp, "generate_and_send_otp", send)
    monkeypatch.setattr(whatsapp_number.otp, "verify_otp", verify)
    return sent


@requires_db
def test_adding_a_free_whatsapp_number(live_db, client, super_root, codes):  # noqa: F811
    asha = live_db.user(name="Asha", email="asha@example.com")
    member = sign_in(client, asha.id)
    assert member.post("/api/me/whatsapp/code", json={"phone_number": "+91 80000 00007"}).json() == {"status": "sent"}
    wrong = member.post("/api/me/whatsapp/verify", json={"phone_number": "+91 80000 00007", "code": "000000"})
    assert wrong.status_code == 401
    ok = member.post("/api/me/whatsapp/verify", json={"phone_number": "+91 80000 00007", "code": "123456"})
    assert ok.json() == {"status": "registered", "merged": False}
    assert live_db.get(User, asha.id).phone_number == "+918000000007"
    assert member.post("/api/me/whatsapp/code", json={"phone_number": "+918000000008"}).status_code == 409


@requires_db
def test_a_number_that_has_an_account_folds_this_one_into_it(live_db, client, super_root, codes):  # noqa: F811
    web = live_db.user(name="Asha", email="asha@example.com")
    phone_account = live_db.user(name="Asha W", phone_number="+918000000009")
    member = sign_in(client, web.id)
    ok = member.post("/api/me/whatsapp/verify", json={"phone_number": "+918000000009", "code": "123456"})
    assert ok.json() == {"status": "registered", "merged": True}
    merges = [json.loads(c.content) for c in super_root if c.url.path == "/internal/accounts/merge"]
    assert merges == [{"from_user_id": str(web.id), "into_user_id": str(phone_account.id)}]
    # The browser is now signed in to the WhatsApp account.
    assert member.get("/api/chat/me").json()["name"] == "Asha W"


def test_guests_do_not_depend_on_google_sign_in(monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "google_signin_mode", "off")
    monkeypatch.setattr(app, "guest_free_messages", 3)
    assert guest.guests_on() and not google_signin.signin_available()
    monkeypatch.setattr(app, "guest_free_messages", 0)
    assert not guest.guests_on()


@requires_db
def test_all_visitors_together_have_a_daily_cap(live_db, super_root, guests_on, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    from wi_web_service import main

    monkeypatch.setattr(guests_on, "guest_messages_per_day", 2)
    statuses = []
    for ip in ("203.0.113.1", "203.0.113.2", "203.0.113.3"):
        fresh = TestClient(main.app, base_url="https://testserver")
        sent = fresh.post("/api/chat/messages", json={"text": "hi"}, headers={"x-forwarded-for": ip})
        statuses.append((sent.status_code, (sent.json().get("detail") or {}).get("code") if sent.status_code != 200 else None))
    assert statuses == [(200, None), (200, None), (403, "sign_in_required")]
    assert len(_sent_as(super_root)) == 2


@pytest.fixture
def login_codes(monkeypatch):
    from wi_web_service import main

    async def verify(number, code):
        if code != "123456":
            raise otp.OTPInvalid("That code isn't right.")

    monkeypatch.setattr(otp, "verify_otp", verify)


def _sign_up(client, phone):  # noqa: F811
    return client.post("/auth/otp/verify", json={"phone_number": phone, "code": "123456"})


@requires_db
def test_a_guest_signing_up_with_a_new_whatsapp_number_becomes_it(live_db, client, super_root, guests_on, login_codes):  # noqa: F811
    _send(client, "my knee hurts after running")
    guest_id = _sent_as(super_root)[0]
    response = _sign_up(client, "+91 80000 00021")
    assert response.status_code == 200 and response.json()["status"] == "signed_in"
    assert not client.cookies.get(guest.GUEST_COOKIE)
    account = live_db.get(User, uuid.UUID(guest_id))     # the same account: its free chat goes on
    assert account.phone_number == "+918000000021"
    assert "guest" not in account.preferences and "guest_messages" not in account.preferences
    assert account.timezone == "Asia/Kolkata"
    me = client.get("/api/chat/me").json()
    assert me["kind"] == "member" and me["name"] is None and me["has_whatsapp"] is True and me["avatar_url"] is None
    assert me["is_expert"] is False
    assert not [c for c in super_root if c.url.path == "/internal/accounts/merge"]
    _send(client)
    assert set(_sent_as(super_root)) == {guest_id}       # chats on, no limit, as the same account


@requires_db
def test_a_guest_signing_up_with_a_number_that_has_an_account_is_folded_into_it(live_db, client, super_root, guests_on, login_codes):  # noqa: F811
    """Someone who messaged Wi on WhatsApp first, then tried the website."""
    asha = live_db.user(name="Asha", phone_number="+918000000022")
    _send(client)
    guest_id = _sent_as(super_root)[0]
    assert _sign_up(client, "+918000000022").json() == {"status": "signed_in", "name": "Asha"}
    merges = [json.loads(c.content) for c in super_root if c.url.path == "/internal/accounts/merge"]
    assert merges == [{"from_user_id": guest_id, "into_user_id": str(asha.id)}]
    assert client.get("/api/chat/me").json()["name"] == "Asha"
    assert not client.cookies.get(guest.GUEST_COOKIE)


@requires_db
def test_signing_up_without_free_messages_used_makes_a_plain_account(live_db, client, super_root, login_codes):  # noqa: F811
    assert _sign_up(client, "+918000000023").json() == {"status": "signed_in", "name": None}
    assert client.get("/api/chat/me").json()["kind"] == "member"
    assert not [c for c in super_root if c.url.path == "/internal/accounts/merge"]


def test_the_login_page_never_offers_google(monkeypatch):
    from fastapi.testclient import TestClient

    from wi_web_service import main

    app = get_settings().app
    monkeypatch.setattr(app, "google_signin_mode", "mock")
    monkeypatch.setattr(app, "env", "development")
    page = TestClient(main.app, base_url="https://testserver").get("/login").text
    assert "Continue with Google" not in page and "/auth/google" not in page


@requires_db
def test_a_visitors_researched_answer_gets_the_expert_card_too(live_db, client, guests_on, monkeypatch):  # noqa: F811
    """Live 2026-12-16: a visitor's critical question (0.94) was researched,
    but the card was skipped for guests - neither a card nor "no expert yet"."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/internal/web/messages":
            return httpx.Response(200, json={"messages": [{"text": "Here is what to do", "buttons": []}],
                                             "chat": {"id": str(uuid.uuid4())}, "recommend_expert": True,
                                             "question": "admission for my child", "answer": "Here is what to do"})
        return httpx.Response(200, json={"saved": True})

    real = httpx.AsyncClient
    monkeypatch.setattr(chat.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(chat, "service_headers", lambda: {"X-Service-Token": "test-token"})
    asked: list[str] = []

    async def suggest(user_id, question, answer):
        asked.append(question)
        return chat.expert_cards.NO_FIT

    monkeypatch.setattr(chat.expert_cards, "suggest", suggest)
    reply = _send(client, "admission for my child").json()
    assert asked == ["admission for my child"]                          # wi-expert was asked, for a visitor
    assert reply["messages"][-1]["no_expert"] == chat.NO_EXPERT_YET


@requires_db
@pytest.mark.parametrize("lifecycle,expert", [("onboarding", False), ("registered", True), ("silver", True)])
def test_a_user_is_an_expert_only_after_finishing_the_expert_sign_up(live_db, client, lifecycle, expert):  # noqa: F811
    # Owner, 2026-12-17: a Wi user who started Become an expert but stopped half-way is
    # still only a user; the Expert view appears when every step is done.
    from wi_common.db.models import Expert

    asha = live_db.user(name="Asha", email="asha@example.com")
    live_db.add(Expert(id=uuid.uuid4(), user_id=asha.id, market="IN", lifecycle=lifecycle))
    assert sign_in(client, asha.id).get("/api/chat/me").json()["is_expert"] is expert


@requires_db
def test_the_menu_shows_the_expert_profiles_name_and_photo_when_the_account_has_none(live_db, client):  # noqa: F811
    # Owner, 2026-12-18: an expert who connected Google during the expert sign-up saw "You" in
    # the user view; the account falls back to the expert profile's name and photo.
    from wi_common.db.models import Expert

    asha = live_db.user(name=None, email="asha@example.com")
    live_db.add(Expert(id=uuid.uuid4(), user_id=asha.id, market="IN", lifecycle="registered",
                       first_name="Asha", last_name="Rao", avatar_url="https://photos.example/asha.jpg"))
    me = sign_in(client, asha.id).get("/api/chat/me").json()
    assert (me["name"], me["avatar_url"]) == ("Asha Rao", "https://photos.example/asha.jpg")


def test_google_gives_the_account_its_email_name_and_photo_the_same_for_user_and_expert():
    # Owner, 2026-12-18: "Google authentication will remain the same for both user and expert".
    from wi_common.google.connections import apply_google_identity

    user = User(email="old@example.com", name=None, avatar_url="https://photos.example/old.jpg")
    apply_google_identity(user, "asha@example.com", "Asha Rao", None)
    assert (user.email, user.name, user.avatar_url) == ("asha@example.com", "Asha Rao", "https://photos.example/old.jpg")
    apply_google_identity(user, "asha@example.com", None, "https://photos.example/new.jpg")
    assert (user.name, user.avatar_url) == ("asha", "https://photos.example/new.jpg")
