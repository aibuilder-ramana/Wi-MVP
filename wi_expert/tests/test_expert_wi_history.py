"""The user's conversation with Wi, read at handoff (wi_expert/expert_chats/
wi_history.py, D35), against a fake wi-super-root (httpx.MockTransport).

The contract with wi-super-root's GET /internal/web/messages/{user_id}
(#325): {"messages": [{"role": "user" | "wi", "text": str, "at": ISO | null}]},
oldest first, and 409 when the user has no WhatsApp number. If super-root
changes that shape, these tests are the ones that break."""
import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from wi_expert.config import AppConfig, ServiceUrlsConfig, get_settings
from wi_expert.expert_chats import wi_history
from wi_expert.tests.support import run

OPENED = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
SECRET = "my-very-private-wi-message"


def _at(minutes: int) -> str:
    return (OPENED + timedelta(minutes=minutes)).isoformat()


class FakeSuperRoot:
    """wi-super-root's /internal/web/messages/{user_id}: answers `status`
    with `body`, or raises `error`, or takes `delay` seconds."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.status = 200
        self.body: object = {"messages": []}
        self.error: Exception | None = None
        self.delay = 0.0

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return httpx.Response(self.status, json=self.body)

    def says(self, *messages: dict[str, object]) -> None:
        self.status, self.body = 200, {"messages": list(messages)}


@pytest.fixture
def super_root(monkeypatch) -> FakeSuperRoot:
    fake = FakeSuperRoot()
    real = httpx.AsyncClient

    def fake_client(**kwargs):
        return real(transport=httpx.MockTransport(fake.handler), **kwargs)

    monkeypatch.setattr(wi_history.httpx, "AsyncClient", fake_client)
    monkeypatch.setattr(wi_history, "service_headers", lambda: {"X-Service-Token": "test-token"})
    monkeypatch.setattr(get_settings().admin, "super_root_url", "http://super-root.test")
    return fake


def _load(user_id: uuid.UUID | None = None, opened_at: datetime = OPENED) -> list[wi_history.WiMessage]:
    return run(wi_history.load(uuid.uuid4(), user_id or uuid.uuid4(), opened_at))


# ---------------------------------------------------------------- the contract

def test_it_asks_super_root_for_the_users_messages_with_the_service_token(super_root):
    user_id = uuid.uuid4()
    super_root.says({"role": "user", "text": "My dog limps", "at": _at(-10)},
                    {"role": "wi", "text": "Let me find you a vet.", "at": _at(-9)})
    found = _load(user_id)
    [request] = super_root.calls
    assert request.method == "GET"
    assert str(request.url) == f"http://super-root.test/internal/web/messages/{user_id}"
    assert request.headers["X-Service-Token"] == "test-token"
    assert found == [wi_history.WiMessage("user", "My dog limps", OPENED - timedelta(minutes=10)),
                     wi_history.WiMessage("wi", "Let me find you a vet.", OPENED - timedelta(minutes=9))]


def test_a_409_means_no_whatsapp_and_no_history(super_root, caplog):
    super_root.status, super_root.body = 409, {"detail": "no_whatsapp"}
    with caplog.at_level(logging.INFO):
        assert _load() == []
    [record] = [r for r in caplog.records if r.name == wi_history.logger.name]
    assert record.outcome == "no_whatsapp" and record.messages == 0


def test_extra_fields_unknown_roles_and_unusable_messages_are_ignored(super_root):
    super_root.says(
        {"role": "user", "text": "kept", "at": None, "buttons": [{"id": "x"}], "new_field": 1},
        {"role": "tool", "text": "a tool result", "at": None},
        {"role": "system", "text": "a note", "at": None},
        {"role": "wi", "text": "   ", "at": None},
        {"role": "wi", "text": None, "at": None},
        {"role": "wi", "at": None},
        {"role": "wi", "text": "bad time", "at": "yesterday"},
        {"role": "wi", "text": "naive time is UTC", "at": "2026-12-11T11:00:00"},
        "not an object",
    )
    assert [(m.role, m.text, m.at) for m in _load()] == [
        ("user", "kept", None), ("wi", "naive time is UTC", datetime(2026, 12, 11, 11, 0, tzinfo=UTC))]


def test_the_answer_also_carries_extra_top_level_fields(super_root):
    super_root.status, super_root.body = 200, {"messages": [{"role": "user", "text": "hi", "at": None}], "more": True}
    assert len(_load()) == 1


@pytest.mark.parametrize("body", [{}, {"messages": "nope"}, [], "text"])
def test_an_answer_without_a_messages_list_is_unavailable(super_root, body, caplog):
    super_root.status, super_root.body = 200, body
    with caplog.at_level(logging.INFO):
        assert _load() == []
    [record] = [r for r in caplog.records if r.name == wi_history.logger.name]
    assert record.outcome == "unavailable"


# ---------------------------------------------------------------- what the twin gets

def test_only_messages_from_before_the_chat_and_null_times_count_as_older(super_root):
    super_root.says({"role": "user", "text": "very old", "at": None},
                    {"role": "user", "text": "before", "at": _at(-1)},
                    {"role": "wi", "text": "same instant", "at": _at(0)},
                    {"role": "user", "text": "after the chat opened", "at": _at(5)})
    assert [m.text for m in _load()] == ["very old", "before"]


def test_the_last_20_messages_each_cut_to_1000_chars():
    messages = [wi_history.WiMessage("user", f"m{i} " + "x" * 2_000, None) for i in range(30)]
    kept = wi_history.before_chat(messages, OPENED)
    assert len(kept) <= wi_history.MAX_MESSAGES
    assert all(len(m.text) == wi_history.MAX_MESSAGE_CHARS for m in kept)
    assert kept[-1].text.startswith("m29 ")                       # the newest are kept


def test_at_most_6000_chars_in_all_keeping_the_newest():
    messages = [wi_history.WiMessage("user", f"{i:02d}" + "y" * 798, None) for i in range(20)]   # 800 each
    kept = wi_history.before_chat(messages, OPENED)
    assert sum(len(m.text) for m in kept) <= wi_history.MAX_TOTAL_CHARS
    assert [m.text[:2] for m in kept] == [f"{i:02d}" for i in range(13, 20)]   # 7 x 800 = 5,600
    short = [wi_history.WiMessage("wi", "ok", None)] * 25
    assert len(wi_history.before_chat(short, OPENED)) == 20


# ---------------------------------------------------------------- never in the way

@pytest.mark.parametrize("status", [401, 404, 500, 503])
def test_an_error_status_means_no_history(super_root, status):
    super_root.status, super_root.body = status, {"messages": [{"role": "user", "text": SECRET, "at": None}]}
    assert _load() == []


def test_a_network_error_means_no_history(super_root, caplog):
    super_root.error = httpx.ConnectError(SECRET)
    with caplog.at_level(logging.INFO):
        assert _load() == []
    [record] = [r for r in caplog.records if r.name == wi_history.logger.name]
    assert record.outcome == "unavailable" and record.error == "ConnectError"
    assert SECRET not in caplog.text


def test_a_slow_super_root_is_dropped_after_the_timeout(super_root, monkeypatch):
    monkeypatch.setattr(wi_history, "TIMEOUT_SECONDS", 0.05)
    super_root.delay = 1.0
    super_root.says({"role": "user", "text": "late", "at": None})
    started = datetime.now(UTC)
    assert _load() == []
    assert datetime.now(UTC) - started < timedelta(seconds=0.9)


def test_the_logs_carry_counts_and_the_outcome_never_the_text(super_root, caplog):
    super_root.says({"role": "user", "text": SECRET, "at": _at(-3)}, {"role": "wi", "text": SECRET, "at": _at(-2)})
    with caplog.at_level(logging.DEBUG):
        assert len(_load()) == 2
    [record] = [r for r in caplog.records if r.name == wi_history.logger.name]
    assert record.outcome == "ok" and record.messages == 2 and record.chat_id
    assert SECRET not in caplog.text


def test_the_super_root_url_has_web_services_name_and_default(monkeypatch):
    monkeypatch.delenv("ADMIN_SUPER_ROOT_URL", raising=False)
    assert ServiceUrlsConfig(_env_file=None).super_root_url == "http://wi-super-root.railway.internal:8000"
    monkeypatch.setenv("ADMIN_SUPER_ROOT_URL", "http://localhost:8001")
    assert ServiceUrlsConfig(_env_file=None).super_root_url == "http://localhost:8001"


def test_the_handoff_flag_is_off_by_default(monkeypatch):
    monkeypatch.delenv("EXPERT_HANDOFF_HISTORY_ENABLED", raising=False)
    assert AppConfig(_env_file=None).expert_handoff_history_enabled is False
