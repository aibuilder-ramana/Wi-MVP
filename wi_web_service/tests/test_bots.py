"""The /bots/gmail/* routes - the credential boundary Wi-Bots depends on
(see api/bots.py's module docstring). Mounts just bots_router on a fresh
app rather than importing wi_web_service.main (which pulls in Twilio/
Redis/full OAuth config this test has no need to stand up).
"""
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from wi_data_access.services.gmail import GmailAccessError, GmailMessageFull, GmailMessageSummary, GmailThread
from wi_data_access.utils.internal_auth import issue_internal_token
from wi_web_service.api.bots import router

app = FastAPI()
app.include_router(router)
client = TestClient(app)

USER_ID = uuid.uuid4()
CONNECTION_ID = uuid.uuid4()


def _token(audience="wi-email", permissions=("gmail.read",), account_id=None):
    return issue_internal_token(USER_ID, account_id or str(CONNECTION_ID), audience, list(permissions))


def _enabled_settings():
    settings = MagicMock()
    settings.feature_flags.email_tools_enabled = True
    return settings


@pytest.fixture(autouse=True)
def email_tools_enabled():
    """Most tests here are about the token/account checks downstream of
    the flag, not the flag itself - that gets its own explicit test
    (test_disabled_flag_rejects_even_a_valid_token) without this fixture.
    """
    with patch("wi_web_service.api.bots.get_data_access_settings", return_value=_enabled_settings()):
        yield


def test_disabled_flag_rejects_even_a_valid_token():
    settings = MagicMock()
    settings.feature_flags.email_tools_enabled = False
    token = _token()
    with patch("wi_web_service.api.bots.get_data_access_settings", return_value=settings):
        response = client.post(
            "/bots/gmail/messages/search",
            json={"query": "today"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 503


def test_search_without_authorization_header_is_rejected():
    response = client.post("/bots/gmail/messages/search", json={"query": "today"})
    assert response.status_code == 401


def test_search_with_token_for_wrong_audience_is_rejected():
    token = _token(audience="wi-calendar")
    response = client.post(
        "/bots/gmail/messages/search",
        json={"query": "today"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401


def test_search_with_token_missing_gmail_read_permission_is_forbidden():
    token = _token(permissions=())
    response = client.post(
        "/bots/gmail/messages/search",
        json={"query": "today"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403


def test_search_with_non_uuid_account_id_is_rejected():
    token = _token(account_id="not-a-uuid")
    response = client.post(
        "/bots/gmail/messages/search",
        json={"query": "today"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401


def test_search_returns_results_for_a_valid_token():
    token = _token()
    fake_results = [
        GmailMessageSummary(id="m1", thread_id="t1", subject="Hi", sender_email="a@x.com", snippet="...", date="today")
    ]
    with patch("wi_web_service.api.bots.search_messages", new=AsyncMock(return_value=fake_results)) as mock_search:
        response = client.post(
            "/bots/gmail/messages/search",
            json={"query": "today"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 200
    assert response.json() == [
        {"id": "m1", "thread_id": "t1", "subject": "Hi", "sender_email": "a@x.com", "snippet": "...", "date": "today"}
    ]
    # The connection the token claims, not merely "some active connection
    # for this user" - this is the fix for the account-binding gap.
    mock_search.assert_awaited_once_with(USER_ID, CONNECTION_ID, "today", 20)


def test_search_maps_gmail_access_error_to_502():
    token = _token()
    with patch("wi_web_service.api.bots.search_messages", new=AsyncMock(side_effect=GmailAccessError("boom"))):
        response = client.post(
            "/bots/gmail/messages/search",
            json={"query": "today"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 502


def test_thread_without_token_is_rejected():
    response = client.get("/bots/gmail/threads/t1")
    assert response.status_code == 401


def test_thread_returns_full_messages_for_a_valid_token():
    token = _token()
    fake_thread = GmailThread(
        thread_id="t1",
        messages=[
            GmailMessageFull(
                id="m1", thread_id="t1", subject="Hi", sender_email="a@x.com", snippet="...", date="today",
                recipients="b@x.com", body_text="full body",
            )
        ],
    )
    with patch("wi_web_service.api.bots.get_thread", new=AsyncMock(return_value=fake_thread)) as mock_thread:
        response = client.get("/bots/gmail/threads/t1", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["messages"][0]["body_text"] == "full body"
    mock_thread.assert_awaited_once_with(USER_ID, CONNECTION_ID, "t1")
