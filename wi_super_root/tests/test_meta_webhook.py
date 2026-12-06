"""Webhook routing: durable dedupe, statuses, both tap shapes, and the
nudge tap handler - everything that must happen BEFORE the model."""
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from wi_common.config import get_settings
from wi_super_root.whatsapp import inbound
from wi_super_root.whatsapp import webhook as hook
from wi_super_root.whatsapp.reply import AgentReply

NUDGE_PAYLOAD = f"nudge:done:{uuid.uuid4()}"


@pytest.fixture(autouse=True)
def _plumbing_on(monkeypatch):
    """These tests exercise the Nudges plumbing; the plumbing-OFF behaviour
    has its own tests in test_nudges_flags.py."""
    monkeypatch.setattr(get_settings().feature_flags, "nudges_plumbing_enabled", True)


class FakeTasks:
    def __init__(self):
        self.tasks = []

    def add_task(self, fn, *args, **kwargs):
        self.tasks.append((fn, args, kwargs))

    async def run_all(self):
        for fn, args, kwargs in self.tasks:
            await fn(*args, **kwargs)


@pytest.fixture
def wired(monkeypatch):
    """Replaces every outward-facing function with a recorder."""
    calls = SimpleNamespace(
        claimed=[], finished=[], failed=[], typing=[], nudge_taps=[], answers=[], link_codes=[], statuses=[],
        deadline_replies=[],
    )
    state = SimpleNamespace(duplicate=False, claim_error=False)

    async def claim(wamid, from_number, now=None):
        if state.claim_error:
            raise RuntimeError("db down")
        calls.claimed.append(wamid)
        return not state.duplicate

    async def finish(wamid, now=None):
        calls.finished.append(wamid)

    async def nudge_tap(from_number, payload, message_id):
        calls.nudge_taps.append((from_number, payload, message_id))

    async def answer(from_number, body, send_fn, **kwargs):
        calls.answers.append((from_number, body, kwargs))

    async def link_code(from_number, body, token, display_name, message_id=None):
        calls.link_codes.append((from_number, token, message_id))

    async def status(event):
        calls.statuses.append(event)

    async def suggestion_toggle(from_number, body, display_name, message_id):
        calls.deadline_replies.append((from_number, body, message_id))

    async def fail(wamid, now=None):
        calls.failed.append(wamid)

    monkeypatch.setattr(inbound, "claim_inbound", claim)
    monkeypatch.setattr(inbound, "finish_inbound", finish)
    monkeypatch.setattr(inbound, "fail_inbound", fail)
    monkeypatch.setattr(hook, "mark_read_with_typing_indicator", lambda message_id: calls.typing.append(message_id))
    monkeypatch.setattr(hook, "_handle_nudge_tap", nudge_tap)
    monkeypatch.setattr(hook, "_answer_via_agent", answer)
    monkeypatch.setattr(hook, "_handle_possible_link_code", link_code)
    monkeypatch.setattr(hook, "_handle_status", status)
    monkeypatch.setattr(hook, "_handle_possible_suggestion_toggle", suggestion_toggle)
    monkeypatch.setattr(hook, "_recent_message_ids", type(hook._recent_message_ids)())
    monkeypatch.setattr(hook, "_recent_message_ids_set", set())
    return calls, state


async def handle(message):
    tasks = FakeTasks()
    await hook._handle_message(message, [], tasks)
    await tasks.run_all()


def text(body, wamid="wamid.1"):
    return {"id": wamid, "from": "14155550100", "type": "text", "text": {"body": body}}


async def test_a_duplicate_delivery_does_nothing_at_all(wired):
    calls, state = wired
    state.duplicate = True
    await handle(text("remind me tomorrow"))
    assert calls.answers == [] and calls.typing == [] and calls.finished == []


async def test_a_database_failure_falls_back_to_the_in_memory_guard(wired):
    calls, state = wired
    state.claim_error = True
    await handle(text("hello", "wamid.fallback"))
    await handle(text("hello", "wamid.fallback"))                       # the redelivery
    assert len(calls.answers) == 1


async def test_a_text_message_goes_to_the_agent_with_its_message_id_and_buttons_sender(wired):
    calls, _ = wired
    await handle(text("remind me to call mom tomorrow at 3", "wamid.txt"))
    [(from_number, body, kwargs)] = calls.answers
    assert (from_number, body) == ("14155550100", "remind me to call mom tomorrow at 3")
    assert kwargs["message_id"] == "wamid.txt" and kwargs["send_buttons_fn"] is hook.send_reply_buttons_message
    assert calls.typing == ["wamid.txt"] and calls.finished == ["wamid.txt"]


async def test_a_template_quick_reply_tap_goes_to_nudges_not_the_model(wired):
    calls, _ = wired
    await handle({"id": "wamid.tap", "from": "14155550100", "type": "button",
                  "button": {"payload": NUDGE_PAYLOAD, "text": "Done"}})
    assert calls.nudge_taps == [("14155550100", NUDGE_PAYLOAD, "wamid.tap")]
    assert calls.answers == [] and calls.finished == ["wamid.tap"]


async def test_a_session_reply_button_tap_goes_to_nudges_too(wired):
    calls, _ = wired
    await handle({"id": "wamid.tap2", "from": "14155550100", "type": "interactive",
                  "interactive": {"type": "button_reply", "button_reply": {"id": NUDGE_PAYLOAD, "title": "Done"}}})
    assert calls.nudge_taps == [("14155550100", NUDGE_PAYLOAD, "wamid.tap2")] and calls.answers == []


@pytest.mark.parametrize("message", [
    {"type": "interactive", "interactive": {"type": "button_reply", "button_reply": {"id": "social_yes:abc", "title": "Yes"}}},
    {"type": "button", "button": {"payload": "social_yes:abc", "text": "Yes"}},
])
async def test_a_tap_on_an_old_wi_social_card_is_ignored(wired, message):
    """Wi Social is gone (replaced by Wi Expert, whose cards use URL
    buttons). A Yes/No tap on a card sent before that is just finished."""
    calls, _ = wired
    await handle({"id": "wamid.s", "from": "14155550100", **message})
    assert calls.nudge_taps == calls.answers == [] and calls.finished == ["wamid.s"]


@pytest.mark.parametrize(("payload", "title", "words"), [
    ("clarify:just_suggest", "Just suggest", "Just suggest - go ahead and assume the rest."),
    ("plan:make", "Make it a plan", "Yes, make it a plan Wi tracks with me."),
    ("plan:no", "No thanks", "No thanks, I don't need a plan."),
])
async def test_an_answer_button_tap_reaches_the_agent_as_words(wired, payload, title, words):
    """The "Just suggest" and plan-offer buttons (agent/tools/answers/plan.py) work like typing those words."""
    calls, _ = wired
    await handle({"id": "wamid.b", "from": "14155550100", "type": "interactive",
                  "interactive": {"type": "button_reply", "button_reply": {"id": payload, "title": title}}})
    [(from_number, body, _kwargs)] = calls.answers
    assert (from_number, body) == ("14155550100", words) and calls.nudge_taps == []


async def test_an_unknown_payload_is_ignored_and_finished(wired):
    calls, _ = wired
    await handle({"id": "wamid.u", "from": "14155550100", "type": "button", "button": {"payload": "who-knows", "text": "?"}})
    assert calls.nudge_taps == calls.answers == [] and calls.finished == ["wamid.u"]


@pytest.mark.parametrize("message", [
    {"type": "image", "image": {}},
    {"type": "text", "text": {"body": "   "}},
])
async def test_non_text_and_blank_messages_are_finished_without_a_reply(wired, message):
    calls, _ = wired
    await handle({"id": "wamid.n", "from": "14155550100", **message})
    assert calls.answers == [] and calls.finished == ["wamid.n"]


async def test_a_link_token_message_is_routed_to_the_link_handler(wired):
    calls, _ = wired
    token = "12345678-1234-1234-1234-123456789012.7." + "a" * 64
    await handle(text(f"Hi Wi, connect my account {token}", "wamid.link"))
    assert calls.link_codes == [("14155550100", token, "wamid.link")] and calls.answers == []


def _client(monkeypatch):
    async def no_signature(request, raw_body):
        return None

    monkeypatch.setattr(hook, "_verify_meta_signature", no_signature)
    app = FastAPI()
    app.include_router(hook.router)
    return TestClient(app)


def test_delivery_statuses_in_a_webhook_are_dispatched(wired, monkeypatch):
    calls, _ = wired
    client = _client(monkeypatch)
    payload = {"entry": [{"changes": [{"value": {"statuses": [
        {"id": "wamid.A", "status": "delivered", "timestamp": "1790000000"},
        {"id": "wamid.B", "status": "read", "timestamp": "1790000001"},
    ]}}]}]}
    assert client.post("/webhooks/whatsapp-meta", json=payload).status_code == 200
    assert [(e.wamid, e.status) for e in calls.statuses] == [("wamid.A", "delivered"), ("wamid.B", "read")]


def test_a_webhook_with_a_status_and_a_message_handles_both(wired, monkeypatch):
    calls, _ = wired
    client = _client(monkeypatch)
    payload = {"entry": [{"changes": [{"value": {
        "statuses": [{"id": "wamid.A", "status": "sent", "timestamp": "1790000000"}],
        "messages": [text("hi", "wamid.m")],
    }}]}]}
    client.post("/webhooks/whatsapp-meta", json=payload)
    assert len(calls.statuses) == 1 and len(calls.answers) == 1


# ------------------------------------------------------------ nudge tap handler

@pytest.fixture
def tap_env(monkeypatch):
    env = SimpleNamespace(sent=[], disclosures=[], touched=[], handled=[], recorded=[], demo=False,
                          user=SimpleNamespace(id=uuid.uuid4()))

    async def get_user(phone):
        return env.user

    async def is_demo(user_id):
        return env.demo

    async def touch(user_id):
        env.touched.append(user_id)

    async def disclosures(user_id, from_number, send_fn):
        env.disclosures.append(from_number)

    async def handle_tap(user_id, from_number, payload, message_id, llm_complete=None):
        env.handled.append((user_id, payload, message_id))
        return SimpleNamespace(text="Done - call Mom.", buttons=[SimpleNamespace(id="nudge:undo:x", title="Undo")])

    async def send(send_fn, send_buttons_fn, from_number, reply, confirm_fn=None):
        env.sent.append(reply)

    async def record(user_id, from_number, text):
        env.recorded.append((user_id, from_number, text))

    monkeypatch.setattr(hook, "record_assistant_message", record)
    monkeypatch.setattr(hook, "get_user_by_phone", get_user)
    monkeypatch.setattr(hook, "touch_nudge_window", touch)
    monkeypatch.setattr(hook, "send_pending_nudge_disclosures", disclosures)
    monkeypatch.setattr(hook.nudges_service, "handle_tap", handle_tap)
    monkeypatch.setattr(hook, "send_agent_reply", send)
    return env


async def test_a_nudge_tap_is_handled_and_answered_with_its_buttons(tap_env):
    await hook._handle_nudge_tap("14155550100", NUDGE_PAYLOAD, "wamid.t")
    assert tap_env.handled == [(tap_env.user.id, NUDGE_PAYLOAD, "wamid.t")]
    assert tap_env.touched == [tap_env.user.id] and tap_env.disclosures == ["14155550100"]
    [reply] = tap_env.sent
    assert isinstance(reply, AgentReply)
    assert reply.messages[0].text == "Done - call Mom." and reply.messages[0].buttons == [{"id": "nudge:undo:x", "title": "Undo"}]


async def test_the_tap_outcome_is_written_into_the_agents_thread(tap_env):
    await hook._handle_nudge_tap("14155550100", NUDGE_PAYLOAD, "wamid.t")
    assert tap_env.recorded == [(tap_env.user.id, "14155550100", "Done - call Mom.")]


async def test_a_demo_account_taps_reach_nudges_like_anyone_else(tap_env):
    """Signed-in demo accounts use the real reminder and agent paths (whatsapp/turns.py); a stale
    guard here once dropped their taps and typed answers, so a question Wi had sent them
    could never be answered."""
    tap_env.demo = True
    await hook._handle_nudge_tap("14155550100", NUDGE_PAYLOAD, "wamid.t")
    assert tap_env.handled == [(tap_env.user.id, NUDGE_PAYLOAD, "wamid.t")] and len(tap_env.sent) == 1


async def test_a_tap_from_an_unknown_number_is_ignored(tap_env, monkeypatch):
    async def nobody(phone):
        return None

    monkeypatch.setattr(hook, "get_user_by_phone", nobody)
    await hook._handle_nudge_tap("19990000000", NUDGE_PAYLOAD, "wamid.t")
    assert tap_env.handled == []


async def test_taps_work_even_when_the_creation_flag_is_off(tap_env, monkeypatch):
    monkeypatch.setattr(get_settings().feature_flags, "nudges_enabled", False)
    await hook._handle_nudge_tap("14155550100", NUDGE_PAYLOAD, "wamid.t")
    assert len(tap_env.handled) == 1



# ------------------------------------------- failure semantics (review finding 1)

@pytest.fixture
def instant_retries(monkeypatch):
    sleeps = []

    async def no_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(hook.asyncio, "sleep", no_sleep)
    return sleeps


async def test_a_handler_that_succeeds_marks_the_message_done_not_failed(wired):
    calls, _ = wired

    async def ok():
        return None

    await hook._run_and_finish("wamid.ok", ok)
    assert calls.finished == ["wamid.ok"] and calls.failed == []


async def test_a_handler_that_raises_marks_the_message_failed_not_done_and_still_raises(wired):
    calls, _ = wired

    async def boom():
        raise RuntimeError("db down")

    with pytest.raises(RuntimeError):
        await hook._run_and_finish("wamid.bad", boom)
    assert calls.failed == ["wamid.bad"] and calls.finished == []         # a redelivery will be reprocessed


async def test_a_tap_is_retried_through_a_transient_failure_and_then_succeeds(tap_env, monkeypatch, instant_retries):
    attempts = []
    original = hook.nudges_service.handle_tap

    async def flaky(user_id, from_number, payload, message_id, llm_complete=None):
        attempts.append(1)
        if len(attempts) < 3:
            raise ConnectionError("db blip")
        return await original(user_id, from_number, payload, message_id)

    told = []
    monkeypatch.setattr(hook.nudges_service, "handle_tap", flaky)
    monkeypatch.setattr(hook, "send_text_message", lambda to, body: told.append(body))
    await hook._handle_nudge_tap("14155550100", NUDGE_PAYLOAD, "wamid.t")
    assert len(attempts) == 3 and len(tap_env.sent) == 1 and told == []   # answered, user never saw an error
    assert instant_retries == [0.5, 2.0]


async def test_a_tap_that_keeps_failing_tells_the_user_and_marks_the_message_failed(tap_env, monkeypatch, instant_retries):
    told, finished, failed = [], [], []

    async def always_fails(user_id, from_number, payload, message_id, llm_complete=None):
        raise ConnectionError("db down")

    async def finish(wamid, now=None):
        finished.append(wamid)

    async def fail(wamid, now=None):
        failed.append(wamid)

    monkeypatch.setattr(hook.nudges_service, "handle_tap", always_fails)
    monkeypatch.setattr(hook, "send_text_message", lambda to, body: told.append((to, body)))
    monkeypatch.setattr(inbound, "finish_inbound", finish)
    monkeypatch.setattr(inbound, "fail_inbound", fail)
    with pytest.raises(ConnectionError):
        await hook._run_and_finish("wamid.t", hook._handle_nudge_tap, "14155550100", NUDGE_PAYLOAD, "wamid.t")
    assert told == [("14155550100", hook._TAP_FAILED_MESSAGE)]            # not a silent dead button
    assert tap_env.sent == [] and failed == ["wamid.t"] and finished == []


async def test_telling_the_user_about_a_failed_tap_cannot_itself_crash_the_handler(tap_env, monkeypatch, instant_retries):
    async def always_fails(*args, **kwargs):
        raise ConnectionError("db down")

    def send_fails(to, body):
        raise TimeoutError("meta down too")

    monkeypatch.setattr(hook.nudges_service, "handle_tap", always_fails)
    monkeypatch.setattr(hook, "send_text_message", send_fails)
    with pytest.raises(ConnectionError):                                   # the ORIGINAL error, not the send's
        await hook._handle_nudge_tap("14155550100", NUDGE_PAYLOAD, "wamid.t")


async def test_a_status_event_is_retried_and_a_failed_one_goes_to_the_durable_path(monkeypatch, instant_retries):
    seen = []

    async def flaky_record(wamid, status, timestamp, error_code, error_message):
        seen.append((wamid, status, error_code))
        if len(seen) < 2:
            raise ConnectionError("db blip")
        return True

    monkeypatch.setattr(hook.nudges_service, "record_status", flaky_record)
    event = inbound.StatusEvent("wamid.F", "failed", None, "131026", "undeliverable")
    await hook._handle_status(event)
    assert seen == [("wamid.F", "failed", "131026")] * 2


async def test_a_status_that_keeps_failing_is_logged_and_swallowed(monkeypatch, instant_retries, caplog):
    import logging

    async def always_fails(*args, **kwargs):
        raise ConnectionError("db down")

    monkeypatch.setattr(hook.nudges_service, "record_status", always_fails)
    with caplog.at_level(logging.ERROR, logger="wi_super_root.whatsapp.webhook"):
        await hook._handle_status(inbound.StatusEvent("wamid.X", "delivered", None, None, None))   # must not raise
    assert any("failed to apply delivery status" in r.getMessage() for r in caplog.records)


async def test_an_unknown_tap_is_not_retried_or_reported_as_a_failure(tap_env, monkeypatch, instant_retries):
    told = []

    async def nobody(phone):
        return None

    monkeypatch.setattr(hook, "get_user_by_phone", nobody)
    monkeypatch.setattr(hook, "send_text_message", lambda to, body: told.append(body))
    await hook._handle_nudge_tap("14155550100", NUDGE_PAYLOAD, "wamid.t")
    assert tap_env.handled == [] and told == [] and instant_retries == []


# ------------------------------- the only typed message that skips the agent: a toggle

@pytest.mark.parametrize("body", ["stop suggesting promises", "suggest deadlines again"])
async def test_a_suggestion_toggle_is_applied_directly(wired, body):
    calls, _ = wired
    await handle(text(body, "wamid.ans"))
    assert calls.deadline_replies == [("14155550100", body, "wamid.ans")]
    assert calls.answers == [] and calls.finished == ["wamid.ans"]


@pytest.mark.parametrize("body", ["yes", "No thanks", "details", "why", "remind me to call mom", "what's on my calendar"])
async def test_an_answer_goes_to_the_agent_and_its_one_yes_no_step(wired, body):
    """A yes, no or "details" to a suggestion is read by the agent's one
    yes/no step, like every other answer (agent/reply/router.py)."""
    calls, _ = wired
    await handle(text(body))
    assert calls.deadline_replies == [] and len(calls.answers) == 1


async def test_with_the_plumbing_off_a_toggle_goes_to_the_agent_as_before(wired, monkeypatch):
    calls, _ = wired
    monkeypatch.setattr(get_settings().feature_flags, "nudges_plumbing_enabled", False)
    await handle(text("stop suggesting promises"))
    assert calls.deadline_replies == [] and len(calls.answers) == 1


@pytest.fixture
def reply_env(monkeypatch):
    env = SimpleNamespace(sent=[], touched=[], disclosures=[], recorded=[], asked_agent=[], reply=None,
                          user=SimpleNamespace(id=uuid.uuid4()), handled=[])

    async def get_user(phone):
        return env.user

    async def handle_toggle(user_id, from_number, body, message_id):
        env.handled.append((user_id, from_number, body, message_id))
        return env.reply

    async def touch(user_id):
        env.touched.append(user_id)

    async def disclosures(user_id, from_number, send_fn):
        env.disclosures.append(from_number)

    async def send(send_fn, send_buttons_fn, from_number, reply, confirm_fn=None):
        env.sent.append(reply)

    async def record(user_id, from_number, text):
        env.recorded.append((user_id, from_number, text))

    async def agent(from_number, body, send_fn, **kwargs):
        env.asked_agent.append((from_number, body, kwargs))

    monkeypatch.setattr(hook, "get_user_by_phone", get_user)
    monkeypatch.setattr(hook.nudges_service, "handle_suggestion_toggle", handle_toggle)
    monkeypatch.setattr(hook, "touch_nudge_window", touch)
    monkeypatch.setattr(hook, "send_pending_nudge_disclosures", disclosures)
    monkeypatch.setattr(hook, "send_agent_reply", send)
    monkeypatch.setattr(hook, "record_assistant_message", record)
    monkeypatch.setattr(hook, "_answer_via_agent", agent)
    return env


async def test_a_toggle_reply_is_sent_and_written_into_the_thread(reply_env):
    reply_env.reply = SimpleNamespace(text="Okay - no more promise suggestions.", buttons=[SimpleNamespace(id="nudge:x", title="Undo")])
    await hook._handle_possible_suggestion_toggle("14155550100", "stop suggesting promises", "Sam", "wamid.in.1")
    assert reply_env.handled == [(reply_env.user.id, "14155550100", "stop suggesting promises", "wamid.in.1")]
    [sent] = reply_env.sent
    assert sent.messages[0].text == "Okay - no more promise suggestions." and sent.messages[0].buttons == [{"id": "nudge:x", "title": "Undo"}]
    assert reply_env.recorded == [(reply_env.user.id, "14155550100", "Okay - no more promise suggestions.")]
    assert reply_env.touched == [reply_env.user.id] and reply_env.disclosures == ["14155550100"] and reply_env.asked_agent == []


async def test_text_that_is_not_a_toggle_goes_to_the_agent_unchanged(reply_env):
    reply_env.reply = None
    await hook._handle_possible_suggestion_toggle("14155550100", "stop suggesting promises please?", "Sam", "wamid.in.2")
    [(from_number, body, kwargs)] = reply_env.asked_agent
    assert (from_number, body) == ("14155550100", "stop suggesting promises please?")
    assert kwargs["message_id"] == "wamid.in.2" and kwargs["profile_name"] == "Sam"
    assert kwargs["send_buttons_fn"] is hook.send_reply_buttons_message
    assert reply_env.sent == [] and reply_env.recorded == []


async def test_an_unknown_number_falls_through_to_the_agent(reply_env, monkeypatch):
    async def nobody(phone):
        return None

    monkeypatch.setattr(hook, "get_user_by_phone", nobody)
    await hook._handle_possible_suggestion_toggle("19990000000", "stop suggesting promises", None, "wamid.in.4")
    assert len(reply_env.asked_agent) == 1 and reply_env.sent == []


async def test_a_database_error_is_retried_then_surfaces_so_the_message_is_reprocessed(reply_env, monkeypatch):
    attempts = {"n": 0}

    async def flaky(user_id, from_number, body, message_id):
        attempts["n"] += 1
        raise RuntimeError("db down")

    monkeypatch.setattr(hook.nudges_service, "handle_suggestion_toggle", flaky)
    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(hook.asyncio, "sleep", no_wait)
    with pytest.raises(RuntimeError):
        await hook._handle_possible_suggestion_toggle("14155550100", "stop suggesting promises", None, "wamid.in.5")
    assert attempts["n"] == 3 and reply_env.asked_agent == [] and reply_env.sent == []
