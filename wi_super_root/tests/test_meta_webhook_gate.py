"""The edges of whatsapp/webhook.py not covered by test_meta_webhook.py:
Meta's verify handshake, the X-Hub-Signature-256 check (off, unconfigured,
wrong, right), duplicate-message suppression with its bounded memory, the
DONE/FAILED bookkeeping never raising, and the demo link-token consume
against a real Postgres. Meta is faked; nothing is sent."""
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from wi_common.db.models import User
from wi_common.security.whatsapp_signing import mint_token
from wi_super_root.tests._pg import add_user, bound_database, needs_db
from wi_super_root.whatsapp import webhook as hook


@pytest.fixture
def meta(monkeypatch):
    cfg = SimpleNamespace(webhook_verify_token="verify-me", app_secret="app-secret", validate_signatures=True)
    monkeypatch.setattr(hook, "get_settings", lambda: SimpleNamespace(meta_whatsapp=cfg))
    app = FastAPI()
    app.include_router(hook.router)
    return cfg, TestClient(app)


def test_the_handshake_echoes_the_challenge_only_for_the_right_token(meta):
    _cfg, http = meta
    ok = http.get("/webhooks/whatsapp-meta", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me",
                                                     "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    bad = http.get("/webhooks/whatsapp-meta", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                                      "hub.challenge": "12345"})
    assert bad.status_code == 403


def _post(http, body: bytes, signature: str | None):
    headers = {"content-type": "application/json"}
    if signature is not None:
        headers["x-hub-signature-256"] = signature
    return http.post("/webhooks/whatsapp-meta", content=body, headers=headers)


def test_an_unsigned_or_wrongly_signed_webhook_is_refused(meta):
    _cfg, http = meta
    body = json.dumps({"entry": []}).encode()
    assert _post(http, body, None).status_code == 403
    assert _post(http, body, "sha256=" + "0" * 64).status_code == 403
    wrong_key = "sha256=" + hmac.new(b"other", body, hashlib.sha256).hexdigest()
    assert _post(http, body, wrong_key).status_code == 403


def test_a_correctly_signed_webhook_is_accepted(meta):
    cfg, http = meta
    body = json.dumps({"entry": []}).encode()
    signature = "sha256=" + hmac.new(cfg.app_secret.encode(), body, hashlib.sha256).hexdigest()
    assert _post(http, body, signature).status_code == 200


async def test_signature_checking_without_a_secret_fails_closed(meta):
    cfg, _http = meta
    cfg.app_secret = ""
    with pytest.raises(HTTPException) as raised:
        await hook._verify_meta_signature(SimpleNamespace(headers={}), b"{}")
    assert raised.value.status_code == 500


async def test_signature_checking_can_be_switched_off(meta):
    cfg, _http = meta
    cfg.validate_signatures = False
    await hook._verify_meta_signature(SimpleNamespace(headers={}), b"{}")


def test_duplicate_message_ids_are_suppressed_with_bounded_memory(monkeypatch):
    monkeypatch.setattr(hook, "_MAX_RECENT_MESSAGE_IDS", 2)
    monkeypatch.setattr(hook, "_recent_message_ids", type(hook._recent_message_ids)())
    monkeypatch.setattr(hook, "_recent_message_ids_set", set())
    assert hook._already_processed("") is False
    assert hook._already_processed("a") is False
    assert hook._already_processed("a") is True
    hook._already_processed("b")
    hook._already_processed("c")          # evicts "a"
    assert hook._already_processed("a") is False
    assert hook._already_processed("c") is True


async def test_marking_done_or_failed_never_raises(monkeypatch):
    monkeypatch.setattr(hook, "_plumbing_on", lambda: True)

    async def broken(message_id):
        raise RuntimeError("db down")

    monkeypatch.setattr(hook.inbound, "finish_inbound", broken)
    monkeypatch.setattr(hook.inbound, "fail_inbound", broken)
    await hook._finish("wamid.1")
    await hook._fail("wamid.1")


async def test_a_failing_handler_is_marked_failed_and_still_raises(monkeypatch):
    monkeypatch.setattr(hook, "_plumbing_on", lambda: True)
    marked = []

    async def fail(message_id):
        marked.append(("failed", message_id))

    async def finish(message_id):
        marked.append(("done", message_id))

    async def handler():
        raise ValueError("boom")

    monkeypatch.setattr(hook.inbound, "fail_inbound", fail)
    monkeypatch.setattr(hook.inbound, "finish_inbound", finish)
    with pytest.raises(ValueError):
        await hook._run_and_finish("wamid.1", handler)
    assert marked == [("failed", "wamid.1")]


# --- demo link tokens ------------------------------------------------------------------------

@pytest_asyncio.fixture
async def db():
    async with bound_database() as manager:
        yield manager


@pytest.fixture
def texts(monkeypatch):
    sent = []
    monkeypatch.setattr(hook, "send_text_message", lambda to, body: sent.append((to, body)) or "wamid")
    return sent


@needs_db
async def test_a_valid_link_token_marks_the_account_linked_and_names_it(db, texts):
    user_id = await add_user(db, phone_number=None)
    before = datetime.now(UTC)
    assert await hook._try_consume_whatsapp_link_token("14155550100", mint_token("link", user_id), "Asha") is True
    async with db.session() as session:
        user = await session.get(User, user_id)
    assert user.name == "Asha" and user.whatsapp_linked_at >= before
    assert texts == [("14155550100", "You're connected, Asha! ✅ Head back to the demo to continue.")]


@needs_db
async def test_a_token_for_a_deleted_account_is_not_consumed(db, texts):
    assert await hook._try_consume_whatsapp_link_token("1", mint_token("link", uuid.uuid4()), None) is False
    assert texts == []


async def test_a_token_minted_for_another_purpose_is_not_a_link_token(texts):
    assert await hook._try_consume_whatsapp_link_token("1", mint_token("connect", uuid.uuid4()), None) is False
    assert await hook._try_consume_whatsapp_link_token("1", "garbage", None) is False
    assert texts == []


async def test_a_database_error_while_linking_is_not_consumed(texts, monkeypatch):
    def broken():
        raise RuntimeError("db down")

    monkeypatch.setattr(hook.db_manager, "session", broken)
    assert await hook._try_consume_whatsapp_link_token("1", mint_token("link", uuid.uuid4()), None) is False


async def test_an_unverified_token_is_answered_as_a_normal_message(monkeypatch, texts):
    answered = []

    async def answer(from_number, body, send_fn, **kwargs):
        answered.append((from_number, body, kwargs["profile_name"], kwargs["message_id"]))

    monkeypatch.setattr(hook, "_answer_via_agent", answer)
    await hook._handle_possible_link_code("1", "my code is abc.def.ghi", "abc.def.ghi", "Asha", message_id="wamid.9")
    assert answered == [("1", "my code is abc.def.ghi", "Asha", "wamid.9")]
