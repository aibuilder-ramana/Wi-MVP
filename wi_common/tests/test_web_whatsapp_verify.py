"""Verifying a number by a WhatsApp message (expert sign-up, owner
2026-12-16): wi_web_service/api/whatsapp_verify.py and wi-super-root's
whatsapp/verify_ref.py over the shared wi_common/whatsapp_verify.py, end to
end through the real web app against a disposable Postgres. WhatsApp sends
are faked.

- start gives a short ref and a wa.me link with "Hi Wi! Ref ..." typed.
- Until the message arrives the browser waits (pending).
- From the number typed: verified - the browser is signed in to that number
  (a new account, or the existing one), once; Wi replies with a resume link
  that signs the phone's browser in, once.
- From another number: mismatch, both shown masked; "use it" signs in with
  the number the message came from.
- An unknown or expired ref is told to start again.
"""
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote

import pytest

from wi_common import whatsapp_verify as verify
from wi_common.db.models import User, WhatsAppVerification
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run  # noqa: F401 - fixtures
from wi_super_root.whatsapp import verify_ref
from wi_web_service.config import get_settings

TYPED = "+91 80000 00041"


@pytest.fixture
def whatsapp(monkeypatch):
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(verify_ref, "send_text_message", lambda to, text: sent.append((to, text)))
    monkeypatch.setattr(get_settings().meta_whatsapp, "display_number", "+1 555 010 0999")
    return sent


def _start(client, phone=TYPED):  # noqa: F811
    response = client.post("/api/whatsapp-verify/start", json={"phone_number": phone})
    assert response.status_code == 200
    return response.json()


def _status(client):  # noqa: F811
    return client.get("/api/whatsapp-verify/status").json()


def test_refs_are_short_readable_and_found_in_the_message():
    ref = verify.new_ref()
    assert re.fullmatch(r"[2-9A-Z]{4}-[2-9A-Z]{4}", ref) and not set(ref) & set("01OIL")
    assert verify.ref_in(f"Hi Wi! Ref {ref}") == ref
    assert verify.ref_in(f"hi wi! ref {ref.lower()}") == ref
    assert verify.ref_in("my ref is good") is None


@requires_db
def test_the_message_from_the_number_typed_verifies_and_signs_this_browser_in(live_db, client, whatsapp):  # noqa: F811
    started = _start(client)
    assert re.fullmatch(r"[2-9A-Z]{4}-[2-9A-Z]{4}", started["ref"])
    assert started["whatsapp_url"].startswith("https://wa.me/15550100999?text=")
    assert unquote(started["whatsapp_url"].split("text=")[1]) == f"Hi Wi! Ref {started['ref']}"
    assert _status(client) == {"status": "pending", "ref": started["ref"]}
    assert client.get("/api/chat/me").json()["kind"] == "visitor"

    run(verify_ref.handle("918000000041", started["ref"]))                  # Meta sends bare digits

    [(to, reply)] = whatsapp
    assert to == "918000000041" and "Your number is verified" in reply and "/expert-signup#resume=" in reply
    done = _status(client)
    assert done == {"status": "verified", "phone": "••• ••• 0041"}
    me = client.get("/api/chat/me").json()
    assert me["kind"] == "member" and me["has_whatsapp"] is True
    [account] = live_db.scalars(__import__("sqlalchemy").select(User))
    assert account.phone_number == "+918000000041" and account.whatsapp_linked_at is not None
    assert _status(client) == {"status": "none"}                              # the cookie works once


@requires_db
def test_the_resume_link_signs_the_phones_browser_in_once(live_db, client, whatsapp):  # noqa: F811
    from fastapi.testclient import TestClient

    from wi_web_service import main

    started = _start(client)
    run(verify_ref.handle("918000000041", started["ref"]))
    token = whatsapp[0][1].split("#resume=")[1].split()[0]
    phone = TestClient(main.app, base_url="https://testserver")
    assert phone.post("/api/whatsapp-verify/resume", json={"token": token}).json()["status"] == "verified"
    assert phone.get("/api/chat/me").json()["kind"] == "member"
    again = TestClient(main.app, base_url="https://testserver").post("/api/whatsapp-verify/resume", json={"token": token})
    assert again.status_code == 410
    assert _status(client)["status"] == "verified"                            # the starting browser still can


@requires_db
def test_a_message_from_another_number_asks_which_to_use(live_db, client, whatsapp):  # noqa: F811
    started = _start(client)
    run(verify_ref.handle("918000000088", started["ref"]))
    assert "different number" in whatsapp[0][1] and "resume" not in whatsapp[0][1]
    assert _status(client) == {"status": "mismatch", "entered": "••• ••• 0041", "sent_from": "••• ••• 0088"}
    assert client.get("/api/chat/me").json()["kind"] == "visitor"           # not signed in by a mismatch

    used = client.post("/api/whatsapp-verify/use-sender")
    assert used.json() == {"status": "verified", "phone": "••• ••• 0088"}
    [account] = live_db.scalars(__import__("sqlalchemy").select(User))
    assert account.phone_number == "+918000000088"


@requires_db
def test_a_number_that_already_has_an_account_signs_in_to_it(live_db, client, whatsapp):  # noqa: F811
    asha = live_db.user(name="Asha", phone_number="+918000000041")
    started = _start(client)
    run(verify_ref.handle("918000000041", started["ref"]))
    _status(client)
    assert client.get("/api/chat/me").json()["name"] == "Asha"
    assert len(list(live_db.scalars(__import__("sqlalchemy").select(User)))) == 1 and asha.id


@requires_db
def test_an_unknown_or_expired_ref_is_told_to_start_again(live_db, client, whatsapp):  # noqa: F811
    run(verify_ref.handle("918000000041", "ABCD-EFGH"))
    started = _start(client)
    live_db.sql("UPDATE whatsapp_verifications SET expires_at = :t", t=datetime.now(UTC) - timedelta(minutes=1))
    run(verify_ref.handle("918000000041", started["ref"]))
    assert [text for _, text in whatsapp] == [verify_ref.UNKNOWN, verify_ref.UNKNOWN]
    assert _status(client) == {"status": "none"}


@requires_db
def test_starting_again_replaces_the_browsers_earlier_ref(live_db, client, whatsapp):  # noqa: F811
    first = _start(client)
    second = _start(client)
    assert first["ref"] != second["ref"]
    assert [row.ref for row in live_db.scalars(__import__("sqlalchemy").select(WhatsAppVerification))] == [second["ref"]]


def test_a_bad_number_is_refused(client):  # noqa: F811
    assert client.post("/api/whatsapp-verify/start", json={"phone_number": "12"}).status_code in (400, 429)
