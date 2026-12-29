"""email_tool.py's live read and send flow (draft -> confirm / cancel). Gmail
is a fake that records every call; the pending-action store and DB session
are faked. (build_reply / build_message details are in test_reply.py.)"""
import base64
import email
import inspect
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

from wi_common.db.models import PendingActionStatus
from wi_super_root.agent.connections.google import GMAIL_MODIFY_SCOPE, GMAIL_SEND_SCOPE
from wi_super_root.agent.tools.google import email_tool as mail
from wi_super_root.agent.waiting import drafts as drafts_tools

USER = uuid.uuid4()
CONFIG = {"configurable": {"user_id": USER}}


class _Call:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


def _message(mid, sender, subject, date="Tue, 18 Nov 2026 10:00:00 +0530", snippet="", thread="th1", **extra):
    headers = {"From": sender, "Subject": subject, "Date": date, **extra}
    return {"id": mid, "threadId": thread, "snippet": snippet,
            "payload": {"headers": [{"name": k, "value": v} for k, v in headers.items()]}}


class FakeGmail:
    """users().messages().list/get/send(...).execute(), recording each call.
    `store` is the mailbox: {message id: message}."""

    def __init__(self, messages=()):
        self.store = {m["id"]: m for m in messages}
        self.calls: list[tuple[str, dict]] = []

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, **kwargs):
        self.calls.append(("list", kwargs))
        return _Call({"messages": [{"id": mid} for mid in self.store]})

    def get(self, **kwargs):
        self.calls.append(("get", kwargs))
        return _Call(self.store[kwargs["id"]])

    def send(self, **kwargs):
        self.calls.append(("send", kwargs))
        return _Call({"id": "sent-1"})


INBOX = [
    _message("m1", "Ravi <ravi@example.test>", "Invoice 42", snippet="Please pay by Friday",
             To="me@example.test, ops@example.test", **{"Message-ID": "<abc@mail>"}),
    _message("m2", "news@example.test", "Weekly digest"),
]


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(
        gmail=FakeGmail(INBOX), connected=True, drafts=[], pending=None, commits=0,
        connection=SimpleNamespace(google_email="me@example.test", granted_scopes=[GMAIL_SEND_SCOPE]),
    )

    async def authed_service(_user, api, version, account="", *, sending=False):
        assert sending
        assert (api, version) == ("gmail", "v1")
        return (state.gmail, state.connection) if state.connected else (None, None)

    async def authed_services(_user, api, version):
        assert (api, version) == ("gmail", "v1")
        return ([(state.gmail, state.connection)], None) if state.connected else ([], None)

    async def account_to_use(_user, wanted):
        return "", None

    async def not_connected(_user, _connection):
        return "Connect Google first.", None

    async def create_pending_action(_user, kind, payload, _ttl):
        state.drafts.append((kind, payload))
        return SimpleNamespace(id=uuid.uuid4())                  # a saved item, for its [Yes] [No] ids

    async def resolve_pending(_session, _user, *_args, **_kwargs):
        return state.pending

    class _Session:
        async def commit(self):
            state.commits += 1

    @asynccontextmanager
    async def session():
        yield _Session()

    monkeypatch.setattr(mail, "authed_service", authed_service)
    monkeypatch.setattr(mail, "authed_services", authed_services)
    monkeypatch.setattr(mail, "account_to_use", account_to_use)
    monkeypatch.setattr(mail, "not_connected_message", not_connected)
    monkeypatch.setattr(mail, "create_pending_action", create_pending_action)
    monkeypatch.setattr(drafts_tools.pending, "choose", resolve_pending)
    async def claim(_session, action):      # the row lock needs Postgres (test_exactly_once_db.py)
        return action

    monkeypatch.setattr(drafts_tools.pending, "claim", claim)
    monkeypatch.setattr(mail.db_manager, "session", session)
    return state


async def run(tool, **kwargs):
    fn = getattr(tool, "coroutine", tool)                       # a tool, or drafts.carry_out / cancel
    if "state" in inspect.signature(fn).parameters:   # tools that may ask for details (clarify/missing_details.py)
        kwargs.setdefault("state", {"messages": []})
    return await fn(config=CONFIG, **kwargs)


def _pending(payload):
    return SimpleNamespace(kind="send_email", payload=payload, status=PendingActionStatus.PENDING, executed_result=None)


def _sent_mime(world):
    name, call = world.gmail.calls[-1]
    assert name == "send" and call["userId"] == "me"
    return email.message_from_bytes(base64.urlsafe_b64decode(call["body"]["raw"])), call["body"]


# --- reading ------------------------------------------------------------------------

async def test_recent_emails_list_sender_subject_and_date_only(world):
    text, _ = await run(mail.get_recent_emails, max_results=2)
    assert text.splitlines()[1:-1] == [
        "- From: Ravi <ravi@example.test>, Subject: Invoice 42, Date: Tue, 18 Nov 2026 10:00:00 +0530",
        "- From: news@example.test, Subject: Weekly digest, Date: Tue, 18 Nov 2026 10:00:00 +0530",
    ]
    assert text.startswith("<<untrusted emails") and text.endswith("<<end of untrusted emails>>")   # data, not instructions
    assert world.gmail.calls[0] == ("list", {"userId": "me", "maxResults": 2})
    assert all(c["format"] == "metadata" for n, c in world.gmail.calls if n == "get")   # never the body


async def test_search_passes_the_gmail_query_and_shows_snippets(world):
    text, _ = await run(mail.search_emails, query="from:ravi after:2026/11/01")
    assert world.gmail.calls[0] == ("list", {"userId": "me", "q": "from:ravi after:2026/11/01", "maxResults": 10})
    assert "Subject: Invoice 42" in text and "\n  Please pay by Friday" in text


@pytest.mark.parametrize(("tool", "kwargs", "empty"), [
    (mail.get_recent_emails, {}, "No recent emails found."),
    (mail.search_emails, {"query": "from:nobody"}, "No emails found matching that search."),
])
async def test_nothing_found(world, tool, kwargs, empty):
    world.gmail.store = {}
    assert (await run(tool, **kwargs))[0] == empty


@pytest.mark.parametrize(("tool", "kwargs"), [
    (mail.get_recent_emails, {}), (mail.search_emails, {"query": "x"}),
    (mail.draft_reply_email, {"email_query": "x", "body": "ok"}),
])
async def test_every_live_tool_asks_to_connect_google_first(world, tool, kwargs):
    world.connected = False
    assert (await run(tool, **kwargs))[0] == "Connect Google first."
    assert world.drafts == []


# --- drafting -----------------------------------------------------------------------

async def test_drafting_an_email_sends_nothing(world):
    text, _ = await run(mail.draft_send_email, to="a@example.test", subject="Hi", body="Lunch?", user_said="Lunch?",
                        state={"messages": [HumanMessage("email a@example.test: Lunch?")]})
    assert world.drafts == [("send_email", {"to": "a@example.test", "subject": "Hi", "body": "Lunch?"})]
    assert "Send it?" in text and world.gmail.calls == []


async def test_drafting_a_reply_names_the_email_and_stays_in_its_thread(world):
    text, _ = await run(mail.draft_reply_email, email_query="from:ravi subject:invoice", body="Paid, thanks", reply_all=True)

    assert world.gmail.calls[0] == ("list", {"userId": "me", "q": "from:ravi subject:invoice", "maxResults": 1})
    kind, payload = world.drafts[0]
    assert kind == "send_email" and payload["thread_id"] == "th1" and payload["in_reply_to"] == "<abc@mail>"
    assert payload["to"] == "ravi@example.test" and payload["cc"] == "ops@example.test"   # not the user themself
    assert payload["subject"] == "Re: Invoice 42"
    assert text.startswith('Reply draft to Ravi <ravi@example.test> - "Invoice 42"')
    assert "Cc: ops@example.test" in text and "Paid, thanks" in text
    assert not any(n == "send" for n, _ in world.gmail.calls)


async def test_a_reply_to_nothing_is_refused(world):
    world.gmail.store = {}
    text, _ = await run(mail.draft_reply_email, email_query="from:ghost", body="hi")
    assert text.startswith("Couldn't find an email matching") and world.drafts == []


# --- confirming ---------------------------------------------------------------------

async def test_confirming_sends_the_drafted_email(world):
    world.pending = _pending({"to": "a@example.test", "subject": "Hi", "body": "Lunch?"})
    text, _ = await run(drafts_tools.carry_out)

    mime, body = _sent_mime(world)
    assert (mime["To"], mime["Subject"], mime.get_payload()) == ("a@example.test", "Hi", "Lunch?")
    assert "threadId" not in body
    assert text == "Sent the email to a@example.test."
    assert world.pending.status == PendingActionStatus.EXECUTED and world.pending.executed_result == {"message_id": "sent-1"}
    assert world.commits == 1


async def test_confirming_a_reply_sends_it_in_the_thread(world):
    world.pending = _pending({"to": "ravi@example.test", "cc": "ops@example.test", "subject": "Re: Invoice 42", "body": "Paid",
                              "thread_id": "th1", "in_reply_to": "<abc@mail>", "references": "<abc@mail>"})
    text, _ = await run(drafts_tools.carry_out)

    mime, body = _sent_mime(world)
    assert body["threadId"] == "th1" and mime["In-Reply-To"] == "<abc@mail>" and mime["Cc"] == "ops@example.test"
    assert text == "Sent your reply to ravi@example.test."


async def test_the_modify_scope_also_allows_sending(world):
    world.connection.granted_scopes = [GMAIL_MODIFY_SCOPE]
    world.pending = _pending({"to": "a@example.test", "subject": "Hi", "body": "x"})
    assert (await run(drafts_tools.carry_out))[0] == "Sent the email to a@example.test."


async def test_without_send_permission_nothing_is_sent(world):
    world.connection.granted_scopes = ["https://www.googleapis.com/auth/gmail.readonly"]
    world.pending = _pending({"to": "a@example.test", "subject": "Hi", "body": "x"})
    text, _ = await run(drafts_tools.carry_out)
    assert "without permission to send" in text
    assert world.gmail.calls == [] and world.pending.status == PendingActionStatus.PENDING


async def test_confirming_with_nothing_pending_sends_nothing(world):
    world.pending = "There's no pending draft email to confirm."
    assert (await run(drafts_tools.carry_out))[0] == "There's no pending draft email to confirm."
    assert world.gmail.calls == [] and world.commits == 0


async def test_confirming_after_google_was_disconnected(world):
    world.pending = _pending({"to": "a@example.test", "subject": "Hi", "body": "x"})
    world.connected = False
    assert (await run(drafts_tools.carry_out))[0] == "Connect Google first."
    assert world.pending.status == PendingActionStatus.PENDING


async def test_cancelling(world):
    world.pending = _pending({"to": "a@example.test"})
    assert (await run(drafts_tools.cancel))[0] == "Cancelled - the email was not sent."
    assert world.pending.status == PendingActionStatus.CANCELLED and world.gmail.calls == []


async def test_cancelling_with_nothing_pending(world):
    world.pending = "Nothing to cancel."
    assert (await run(drafts_tools.cancel))[0] == "Nothing to cancel." and world.commits == 0


# --- a recipient the user didn't type is flagged (agent/untrusted.py) -----------------------

async def test_a_recipient_the_user_typed_is_not_flagged(world):
    text, _ = await run(mail.draft_send_email, to="a@example.test", subject="Hi", body="Lunch?", user_said="Lunch?",
                             state={"messages": [HumanMessage("email a@example.test: Lunch?")]})
    assert "Check the address" not in text


async def test_a_recipient_wi_found_in_an_email_is_flagged_in_the_draft(world):
    """"Email Ravi that lunch is on" - the agent looked the address up in the
    inbox (or an injected email planted it): the draft says so."""
    text, _ = await run(mail.draft_send_email, to="Ravi <ravi@lookalike.test>", subject="Lunch", body="Lunch is on",
                             user_said="lunch is on", state={"messages": [HumanMessage("email Ravi that lunch is on")]})
    assert "Check the address: ravi@lookalike.test - you didn't type it" in text and text.rstrip().endswith(
        "Send it? Or tell me what to change.")


# --- several Google accounts (W-012) ------------------------------------------------------------

async def test_a_new_email_names_the_account_it_is_sent_from(world, monkeypatch):
    async def account_to_use(_user, wanted):
        return (wanted or "me@home.test"), None

    monkeypatch.setattr(mail, "account_to_use", account_to_use)
    text, _ = await run(mail.draft_send_email, to="ravi@example.test", subject="Hi", body="see you at 4",
                        user_said="see you at 4", from_account="me@work.test",
                        state={"messages": [HumanMessage("email ravi@example.test: see you at 4")]})
    assert "From: me@work.test" in text and world.drafts[0][1]["account"] == "me@work.test"


async def test_an_account_that_isnt_connected_is_refused(world, monkeypatch):
    async def account_to_use(_user, wanted):
        return "", f"{wanted} isn't connected to Wi"

    monkeypatch.setattr(mail, "account_to_use", account_to_use)
    text, _ = await run(mail.draft_send_email, to="ravi@example.test", body="hi", user_said="hi",
                        from_account="old@x.test", state={"messages": [HumanMessage("email ravi@example.test: hi")]})
    assert text == "old@x.test isn't connected to Wi" and world.drafts == []
