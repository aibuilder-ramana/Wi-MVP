"""GmailConnector: how new mail is found (history.list since the stored
historyId, or the catch-up window), what's skipped (spam/trash, excluded tabs,
already-recorded ids, noise), when the checkpoint moves, and parsing. Gmail is
a fake; the DB lookup and the noise LLM are faked."""
import base64
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from googleapiclient.errors import HttpError

from wi_connectors.core.connector import ConnectorConfig
from wi_connectors.wi_google import connector as gmail_module
from wi_connectors.wi_google.connector import GmailConnector

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode()


def _http_error(status: int) -> HttpError:
    return HttpError(SimpleNamespace(status=status, reason="x"), b"{}")


def _full(mid, subject="Invoice", labels=("INBOX",)):
    return {"id": mid, "threadId": f"t-{mid}", "historyId": "9", "labelIds": list(labels), "snippet": f"snippet {mid}",
            "internalDate": "1763460000000",
            "payload": {"mimeType": "text/plain", "headers": [{"name": "Subject", "value": subject}, {"name": "From", "value": "a@example.test"}],
                        "body": {"data": _b64(f"body of {mid}")}}}


class _Call:
    def __init__(self, fn):
        self._fn = fn

    def execute(self):
        return self._fn()


class FakeGmail:
    def __init__(self):
        self.history_pages: list[dict] | Exception = []
        self.list_pages: list[dict] = []
        self.full: dict[str, dict | Exception] = {}
        self.profile_history_id = "500"
        self.calls: list[tuple[str, dict]] = []

    def users(self):
        return self

    def history(self):
        return SimpleNamespace(list=self._history_list)

    def messages(self):
        return SimpleNamespace(list=self._messages_list, get=self._messages_get)

    def getProfile(self, **kwargs):   # noqa: N802 - Google's API name
        self.calls.append(("getProfile", kwargs))
        return _Call(lambda: {"historyId": self.profile_history_id})

    def _history_list(self, **kwargs):
        self.calls.append(("history.list", kwargs))
        if isinstance(self.history_pages, Exception):
            error = self.history_pages
            return _Call(lambda: (_ for _ in ()).throw(error))
        index = int(kwargs.get("pageToken") or 0)
        return _Call(lambda: self.history_pages[index])

    def _messages_list(self, **kwargs):
        self.calls.append(("messages.list", kwargs))
        index = int(kwargs.get("pageToken") or 0)
        return _Call(lambda: self.list_pages[index])

    def _messages_get(self, **kwargs):
        self.calls.append(("messages.get", kwargs))

        def answer():
            value = self.full[kwargs["id"]]
            if isinstance(value, Exception):
                raise value
            return value
        return _Call(answer)


@pytest.fixture
def make(monkeypatch):
    state = SimpleNamespace(recorded=set(), noise=set(), classified=[])

    async def classify(subject, snippet, *, user_id):
        state.classified.append(subject)
        return subject in state.noise

    monkeypatch.setattr(gmail_module, "_classify_with_llm", classify)

    def build(checkpoint=None, **config):
        settings = {"catchup_days": 3, "max_results_per_page": 50, "exclude_categories": ["promotions", "social"],
                    "enable_noise_filter": False, "max_retries": 0, **config}
        connector = GmailConnector(ConnectorConfig("gmail", uuid.uuid4(), uuid.uuid4(), "at", "rt", [], settings),
                                   {"last_sync_token": checkpoint} if checkpoint else None)
        connector._service = FakeGmail()

        async def direct(fn, _description):
            return fn()

        async def recorded(ids):
            return {i for i in ids if i in state.recorded}

        connector._call_google_api = direct
        connector._already_ingested_ids = recorded
        return connector

    state.build = build
    return state


async def collect(connector):
    return [m["id"] async for m in connector.fetch_new_items_since_checkpoint()]


def _added(*messages):
    return {"messagesAdded": [{"message": {"id": mid, "labelIds": list(labels)}} for mid, labels in messages]}


# --- incremental sync --------------------------------------------------------------

async def test_new_mail_since_the_checkpoint_across_every_page(make):
    connector = make.build(checkpoint="100")
    gmail = connector._service
    gmail.history_pages = [
        {"history": [_added(("m1", ["INBOX"]), ("m2", ["SPAM"]))], "historyId": "150", "nextPageToken": "1"},
        {"history": [_added(("m1", ["INBOX"]), ("m3", ["CATEGORY_PROMOTIONS"]), ("m4", ["INBOX", "CATEGORY_UPDATES"]))], "historyId": "200"},
    ]
    gmail.full = {mid: _full(mid) for mid in ("m1", "m4")}

    assert await collect(connector) == ["m1", "m4"]            # spam, promotions and the duplicate dropped
    assert connector.sync_state.last_sync_token == "200"         # only after every page was read
    first = gmail.calls[0][1]
    assert first["startHistoryId"] == "100" and first["historyTypes"] == ["messageAdded"]


async def test_already_recorded_messages_are_not_fetched_again(make):
    connector = make.build(checkpoint="100")
    connector._service.history_pages = [{"history": [_added(("m1", ["INBOX"]), ("m2", ["INBOX"]))], "historyId": "120"}]
    connector._service.full = {"m2": _full("m2")}
    make.recorded.add("m1")

    assert await collect(connector) == ["m2"]
    assert [c["id"] for n, c in connector._service.calls if n == "messages.get"] == ["m2"]


async def test_spam_and_trash_can_be_included(make):
    connector = make.build(checkpoint="100", include_spam_trash=True)
    assert connector._wanted_labels(["SPAM"]) and not connector._wanted_labels(["CATEGORY_SOCIAL"])


@pytest.mark.parametrize("status", [404, 410])
async def test_an_expired_checkpoint_falls_back_to_the_catch_up(make, status):
    connector = make.build(checkpoint="1")
    connector._service.history_pages = _http_error(status)
    connector._service.list_pages = [{"messages": [{"id": "m9"}]}]
    connector._service.full = {"m9": _full("m9")}

    assert await collect(connector) == ["m9"]
    assert connector.sync_state.last_sync_token == "500"


async def test_any_other_gmail_error_fails_the_sync_and_keeps_the_checkpoint(make):
    connector = make.build(checkpoint="100")
    connector._service.history_pages = _http_error(403)
    with pytest.raises(HttpError):
        await collect(connector)
    assert connector.sync_state.last_sync_token == "100"


# --- catch-up (first connect) ------------------------------------------------------

async def test_first_connect_fetches_the_catch_up_window(make):
    connector = make.build()
    gmail = connector._service
    gmail.list_pages = [{"messages": [{"id": "m1"}], "nextPageToken": "1"}, {"messages": [{"id": "m2"}]}]
    gmail.full = {"m1": _full("m1"), "m2": _full("m2")}

    assert await collect(connector) == ["m1", "m2"]
    assert gmail.calls[0][0] == "getProfile"                      # read BEFORE fetching, so nothing arriving mid-fetch is lost
    query = gmail.calls[1][1]
    assert query["q"].startswith("after:") and "before:" in query["q"]
    assert query["q"].endswith("-category:promotions -category:social") and query["labelIds"] == ["INBOX"]
    after, before = (int(part.split(":")[1]) for part in query["q"].split()[:2])
    assert before - after == 3 * 86400
    assert connector.sync_state.last_sync_token == "500"


# --- one message ----------------------------------------------------------------------

async def test_a_message_deleted_before_it_is_fetched_is_skipped(make):
    connector = make.build()
    connector._service.full = {"gone": _http_error(404)}
    assert await connector._fetch_message("gone") is None


async def test_other_fetch_errors_fail_the_sync(make):
    connector = make.build()
    connector._service.full = {"m1": _http_error(500)}
    with pytest.raises(HttpError):
        await connector._fetch_message("m1")


async def test_noise_is_tagged_not_dropped(make):
    connector = make.build(enable_noise_filter=True)
    connector._service.full = {"m1": _full("m1", subject="Your OTP"), "m2": _full("m2", subject="Invoice")}
    make.noise.add("Your OTP")

    assert (await connector._fetch_message("m1"))["skip_reason"] == "noise"
    assert "skip_reason" not in await connector._fetch_message("m2")


async def test_no_noise_call_when_the_filter_is_off(make):
    connector = make.build(enable_noise_filter=False)
    connector._service.full = {"m1": _full("m1")}
    await connector._fetch_message("m1")
    assert make.classified == []


def test_parsing_a_multipart_message(make):
    connector = make.build()
    msg = {"id": "m1", "threadId": "t1", "internalDate": "1763460000000", "labelIds": ["INBOX"], "snippet": "hi",
           "payload": {"mimeType": "multipart/mixed", "headers": [
               {"name": "Subject", "value": "Bill"}, {"name": "From", "value": "a@x"}, {"name": "To", "value": "me@x"}, {"name": "Cc", "value": "c@x"}],
               "parts": [{"mimeType": "multipart/alternative", "parts": [
                   {"mimeType": "text/plain", "body": {"data": _b64("Pay ₹1800")}},
                   {"mimeType": "text/html", "body": {"data": _b64("<p>Pay ₹1800</p>")}}]}]}}
    parsed = connector._parse_message(msg)

    assert (parsed["subject"], parsed["from"], parsed["to"], parsed["cc"]) == ("Bill", "a@x", "me@x", "c@x")
    assert parsed["body_text"] == "Pay ₹1800" and parsed["body_html"] == "<p>Pay ₹1800</p>"
    assert parsed["internal_date"] == datetime.fromtimestamp(1763460000, tz=UTC).isoformat()   # UTC, never host-local
    assert parsed["raw_payload"] is msg


# --- the noise classifier itself -----------------------------------------------------

@pytest.mark.parametrize(("answer", "skip"), [("SKIP", True), (" skip.", True), ("KEEP", False), ("maybe", False)])
async def test_the_classifier_only_skips_on_an_explicit_skip(monkeypatch, answer, skip):
    monkeypatch.setattr(gmail_module, "build_client", lambda *a, **_kwargs: SimpleNamespace(complete=lambda *_: answer))
    assert await gmail_module._classify_with_llm("s", "x", user_id=TEST_USER) is skip


async def test_the_classifier_keeps_mail_when_the_llm_fails(monkeypatch):
    def broken(*_args):
        raise RuntimeError("llm down")
    monkeypatch.setattr(gmail_module, "build_client", broken)
    assert await gmail_module._classify_with_llm("s", "x", user_id=TEST_USER) is False


# --- auth -----------------------------------------------------------------------------

async def test_authentication_failure_is_reported_not_raised(make, monkeypatch):
    connector = make.build()

    def broken(*_args, **_kwargs):
        raise ValueError("bad token")
    monkeypatch.setattr(gmail_module, "build", broken)
    assert await connector.authenticate() is False
