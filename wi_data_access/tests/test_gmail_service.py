"""wi_data_access.services.gmail - the pure parsing functions get direct
unit tests against realistic Gmail API response shapes; search_messages/
get_thread are tested against a mocked Gmail service (no real network/
Google API call), same mocking style llm_gateway's tests use for the
Anthropic/OpenAI SDKs.
"""
import base64
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from googleapiclient.errors import HttpError

from wi_data_access.services.gmail import (
    GmailAccessError,
    GmailMessageFull,
    _extract_body_text,
    _header,
    _parse_full,
    _parse_summary,
    get_thread,
    search_messages,
)

USER_ID = uuid.uuid4()
CONNECTION_ID = uuid.uuid4()


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode()


def _fake_message(body_text: str = "") -> dict:
    payload = {
        "headers": [
            {"name": "Subject", "value": "Re: Project update"},
            {"name": "From", "value": "alice@example.com"},
            {"name": "To", "value": "bob@example.com"},
            {"name": "Date", "value": "Wed, 15 Oct 2026 09:00:00 -0400"},
        ],
    }
    if body_text:
        payload["mimeType"] = "text/plain"
        payload["body"] = {"data": _b64(body_text)}
    return {"id": "msg_1", "threadId": "thread_1", "snippet": "Here's the update...", "payload": payload}


def test_header_finds_case_insensitively():
    headers = [{"name": "Subject", "value": "Hi"}]
    assert _header(headers, "subject") == "Hi"
    assert _header(headers, "Missing") == ""


def test_extract_body_text_plain_part():
    assert _extract_body_text({"mimeType": "text/plain", "body": {"data": _b64("hello")}}) == "hello"


def test_extract_body_text_walks_nested_parts():
    nested = {
        "mimeType": "multipart/alternative",
        "parts": [
            {"mimeType": "text/html", "body": {"data": _b64("<p>hi</p>")}},
            {"mimeType": "text/plain", "body": {"data": _b64("plain text body")}},
        ],
    }
    assert _extract_body_text(nested) == "plain text body"


def test_extract_body_text_returns_empty_for_no_plain_part():
    assert _extract_body_text({"mimeType": "text/html", "body": {"data": _b64("<p>hi</p>")}}) == ""


def test_parse_summary_extracts_headers_and_snippet():
    summary = _parse_summary(_fake_message())
    assert summary.id == "msg_1"
    assert summary.thread_id == "thread_1"
    assert summary.subject == "Re: Project update"
    assert summary.sender_email == "alice@example.com"
    assert summary.snippet == "Here's the update..."


def test_parse_full_includes_body_and_recipients():
    full = _parse_full(_fake_message(body_text="The real body."))
    assert isinstance(full, GmailMessageFull)
    assert full.recipients == "bob@example.com"
    assert full.body_text == "The real body."


@pytest.mark.asyncio
async def test_search_messages_returns_summaries_skipping_404s(monkeypatch):
    fake_service = MagicMock()
    fake_service.users.return_value.messages.return_value.list.return_value.execute.return_value = {
        "messages": [{"id": "msg_1"}, {"id": "msg_gone"}]
    }

    def fake_get(userId, id, format, metadataHeaders):
        if id == "msg_gone":
            resp = MagicMock(status=404)
            raise HttpError(resp, b"not found")
        return MagicMock(execute=MagicMock(return_value=_fake_message()))

    fake_service.users.return_value.messages.return_value.get.side_effect = fake_get

    with patch("wi_data_access.services.gmail._gmail_service", new=AsyncMock(return_value=fake_service)):
        results = await search_messages(USER_ID, CONNECTION_ID, "after:2026/10/15", max_results=10)

    assert len(results) == 1
    assert results[0].id == "msg_1"


@pytest.mark.asyncio
async def test_search_messages_raises_gmail_access_error_on_api_failure():
    fake_service = MagicMock()
    resp = MagicMock(status=500)
    fake_service.users.return_value.messages.return_value.list.return_value.execute.side_effect = HttpError(
        resp, b"server error"
    )

    with patch("wi_data_access.services.gmail._gmail_service", new=AsyncMock(return_value=fake_service)):
        with pytest.raises(GmailAccessError):
            await search_messages(USER_ID, CONNECTION_ID, "q", max_results=10)


@pytest.mark.asyncio
async def test_get_thread_returns_full_messages():
    fake_service = MagicMock()
    fake_service.users.return_value.threads.return_value.get.return_value.execute.return_value = {
        "messages": [_fake_message(body_text="first"), _fake_message(body_text="second")]
    }

    with patch("wi_data_access.services.gmail._gmail_service", new=AsyncMock(return_value=fake_service)):
        thread = await get_thread(USER_ID, CONNECTION_ID, "thread_1")

    assert thread.thread_id == "thread_1"
    assert [m.body_text for m in thread.messages] == ["first", "second"]


@pytest.mark.asyncio
async def test_get_thread_raises_on_missing_thread():
    fake_service = MagicMock()
    resp = MagicMock(status=404)
    fake_service.users.return_value.threads.return_value.get.return_value.execute.side_effect = HttpError(
        resp, b"not found"
    )

    with patch("wi_data_access.services.gmail._gmail_service", new=AsyncMock(return_value=fake_service)):
        with pytest.raises(GmailAccessError):
            await get_thread(USER_ID, CONNECTION_ID, "missing_thread")


@pytest.mark.asyncio
async def test_active_connection_query_binds_both_connection_id_and_user_id():
    """The actual security property: a connection_id that belongs to a
    different user must not resolve - verified by inspecting the real
    compiled WHERE clause (not just the function's return value), since a
    query that silently dropped the user_id condition would still "work"
    for the single-user case every other test here exercises.
    """
    from wi_data_access.services.gmail import _active_connection

    fake_result = MagicMock()
    fake_result.scalars.return_value.first.return_value = None
    fake_session = AsyncMock()
    fake_session.execute = AsyncMock(return_value=fake_result)
    fake_session.__aenter__ = AsyncMock(return_value=fake_session)
    fake_session.__aexit__ = AsyncMock(return_value=False)

    with patch("wi_data_access.services.gmail.db_manager") as mock_db_manager:
        mock_db_manager.session.return_value = fake_session
        with pytest.raises(GmailAccessError):
            await _active_connection(USER_ID, CONNECTION_ID)

    executed_statement = fake_session.execute.call_args.args[0]
    compiled = str(executed_statement.whereclause.compile(compile_kwargs={"literal_binds": True}))
    assert CONNECTION_ID.hex in compiled
    assert USER_ID.hex in compiled
