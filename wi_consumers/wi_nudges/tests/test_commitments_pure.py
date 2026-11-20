"""Commitment detection without a database: cues, recipients, validation (every
rejection reason), the model's reply shape, sensitivity and wording."""
import json
import uuid
from datetime import UTC, date, datetime, timezone

import pytest

from wi_nudges.commitments import detect, people, texts
from wi_nudges.commitments.detect import ExtractionError
from wi_nudges.config import NudgesConfig
from wi_nudges.deadlines.plan import ReminderPlan

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")

CFG = NudgesConfig()
SENT = date(2026, 11, 2)          # Monday
HEADERS = {"subject": "Proposal", "from": "Me <me@example.com>", "to": "Sarah Chen <sarah@acme.com>"}


def item(**over):
    base = dict(
        promiser="me", is_request=False, is_conditional=False, is_hedged=False, already_done=False,
        evidence="I'll send the proposal by Friday.", due_expression="by Friday", due_date_guess="2026-11-06",
        recipient_hint="Sarah", confidence="high",
    )
    base.update(over)
    return detect._Commitment(**base)


def check(*items, body="Thanks for the call. I'll send the proposal by Friday.", authored=None, headers=HEADERS):
    return detect.validate(list(items), headers, body, body if authored is None else authored, SENT, CFG)


# ------------------------------------------------------------------ cues

@pytest.mark.parametrize("text", [
    "I'll send the draft by Friday.", "I’ll send the draft by Friday.", "I will get back to you tomorrow.",
    "Let me check and revert by the 15th.", "I'm going to call you next Tuesday.", "I can send it on Monday.",
    "I will review the material and share my thoughts this week.", "I promise to reply by Nov 13.",
])
def test_promises_with_a_time_pass_the_prefilter(text):
    assert detect.looks_like_commitment(text)


@pytest.mark.parametrize("text", [
    "Can you send me the file by Friday?", "We'll send it by Friday.", "Thanks for the call.",
    "I'll send the proposal.", "The meeting is on Friday.", "See you Friday!",
    "I'll send it soon.",
])
def test_requests_we_vague_and_no_time_do_not(text):
    assert not detect.looks_like_commitment(text)


def test_a_promise_wrapped_across_lines_is_still_one_sentence():
    wrapped = "Thanks for the call. I'll send the\nproposal over to you\nby Monday morning."
    assert detect.looks_like_commitment(wrapped)
    assert not detect.looks_like_commitment("I'll send the proposal over.\n\nThe offsite is on Friday.")      # a paragraph break is a break


def test_a_date_far_from_the_promise_does_not_count():
    far = "I'll send the proposal." + " Lorem ipsum dolor sit amet." * 12 + " The offsite is on Friday."
    assert not detect.looks_like_commitment(far)
    assert detect.looks_like_commitment("I'll send the proposal by Friday. " + "x " * 300)


# ------------------------------------------------------------ recipients

RAW = "Subject: Proposal\nFrom: Me <me@example.com>\nTo: Sarah Chen <sarah@acme.com>, bob@acme.com\nCc: Me <me@example.com>, Dana Lee <dana@acme.com>\n\nBody here."


def test_headers_are_parsed_and_own_addresses_are_never_recipients():
    headers, body = people.split_message(RAW)
    assert headers["subject"] == "Proposal" and body == "Body here."
    found = people.recipients(headers, ["me@example.com"])
    assert [p.address for p in found] == ["sarah@acme.com", "bob@acme.com", "dana@acme.com"]
    assert found[0].name == "Sarah Chen" and found[1].name == "bob@acme.com" and not found[1].has_name


def test_mail_only_to_yourself_has_no_recipients():
    headers, _ = people.split_message("Subject: Note\nFrom: Me <me@example.com>\nTo: me@example.com\n\nRemember to send it Friday.")
    assert people.recipients(headers, ["me@example.com"]) == []


def test_the_recipient_is_the_one_person_or_the_one_the_hint_names():
    headers, _ = people.split_message(RAW)
    everyone = people.recipients(headers, ["me@example.com"])
    assert people.pick_recipient(None, everyone[:1]).name == "Sarah Chen"          # a single recipient is always them
    assert people.pick_recipient("Sarah", everyone).address == "sarah@acme.com"
    assert people.pick_recipient("dana", everyone).address == "dana@acme.com"
    assert people.pick_recipient("bob", everyone).address == "bob@acme.com"        # address local part
    assert people.pick_recipient("Priya", everyone) is None                         # a name nobody has: never invented
    assert people.pick_recipient(None, everyone) is None
    assert people.pick_recipient("acme", everyone) is None


def test_two_people_matching_the_hint_is_unclear_not_a_guess():
    headers, _ = people.split_message("Subject: x\nFrom: me@x.com\nTo: Sam Lee <sam1@a.com>, Sam Ray <sam2@a.com>\n\nb")
    assert people.pick_recipient("Sam", people.recipients(headers, ["me@x.com"])) is None


def test_forwarded_text_is_cut_off_and_auto_replies_are_recognised():
    body = "I'll send it Friday.\n\n---------- Forwarded message ---------\nFrom: Sarah\nShe said she'll call Monday."
    assert people.authored_text(body) == "I'll send it Friday.\n\n"
    assert "Begin forwarded" not in people.authored_text("hi\nBegin forwarded message:\nstuff")
    assert people.is_auto_reply({"subject": "Automatic reply: hi"}, "x")
    assert people.is_auto_reply({"subject": "hi"}, "I am currently out of the office until Monday.")
    assert not people.is_auto_reply({"subject": "hi"}, "I'll send the proposal Friday.")
    assert people.is_quoted_line("> I'll send it by Friday.", "I'll send it by Friday.")
    assert not people.is_quoted_line("I'll send it by Friday.", "I'll send it by Friday.")


# ---------------------------------------------------------------- validate

def test_a_clean_promise_is_accepted_with_the_code_resolved_date():
    result = check(item())
    assert isinstance(result, detect.Accepted)
    assert result.resolved.due == date(2026, 11, 6) and result.recipient_hint == "Sarah" and result.due_expression == "by Friday"


def test_the_models_date_is_only_a_cross_check_never_the_date():
    assert check(item(due_date_guess="2026-11-13")) == "date_disagreement"
    assert check(item(due_date_guess="garbage")) == "date_disagreement"
    assert check(item(due_date_guess=None)).resolved.due == date(2026, 11, 6)


@pytest.mark.parametrize("over,reason", [
    (dict(promiser="other"), "not_my_promise"), (dict(promiser="unclear"), "not_my_promise"),
    (dict(is_request=True), "request"), (dict(is_conditional=True), "conditional"), (dict(is_hedged=True), "hedged"),
    (dict(already_done=True), "already_done"), (dict(confidence="medium"), "low_confidence"),
    (dict(confidence="low"), "low_confidence"),
    (dict(evidence=""), "bad_evidence"), (dict(evidence="I'll send it " + "x" * 400), "bad_evidence"),
    (dict(evidence="I'll mail the proposal by Friday."), "evidence_not_found"),
    (dict(evidence="Thanks for the call."), "no_first_person"),
    (dict(due_expression="by Thursday"), "bad_due_expression"), (dict(due_expression=""), "bad_due_expression"),
])
def test_every_rejection_reason(over, reason):
    assert check(item(**over)) == reason


@pytest.mark.parametrize("sentence", [
    "I'll try to send the proposal by Friday.", "I'll probably send the proposal by Friday.",
    "I'll maybe send the proposal by Friday.",
])
def test_hedged_wording_is_rejected_even_when_the_model_says_firm(sentence):
    assert check(item(evidence=sentence), body=sentence) == "hedged"


@pytest.mark.parametrize("sentence", ["I hope to send the proposal by Friday.", "I might send the proposal by Friday."])
def test_hedges_with_no_promise_cue_are_rejected_too(sentence):
    assert check(item(evidence=sentence), body=sentence) in ("hedged", "no_first_person")


@pytest.mark.parametrize("sentence", [
    "If you approve it, I'll send the proposal by Friday.", "Once legal signs off I'll send the proposal by Friday.",
    "Unless something changes I'll send the proposal by Friday.",
])
def test_conditional_wording_is_rejected_even_when_the_model_says_firm(sentence):
    assert check(item(evidence=sentence), body=sentence) == "conditional"


def test_a_period_phrase_is_not_held_to_the_models_guess_but_a_concrete_date_is():
    body = "I will review the material and share my thoughts this week."
    # The live model reads "this week" as the weekend (2026-11-07); we use Friday and say so in the question.
    week = item(evidence=body, due_expression="this week", due_date_guess="2026-11-07")
    accepted = check(week, body=body)
    assert isinstance(accepted, detect.Accepted) and accepted.resolved.due == date(2026, 11, 6) and accepted.resolved.phrase == "this week"
    assert check(item(due_date_guess="2026-11-07")) == "date_disagreement"          # "by Friday" is concrete: must agree


def test_vague_and_ambiguous_dates_come_back_as_their_own_reasons():
    assert check(item(evidence="I'll send it soon.", due_expression="soon", due_date_guess=None), body="I'll send it soon.") == "vague_date"
    assert check(item(evidence="I'll send it Monday.", due_expression="Monday", due_date_guess=None), body="I'll send it Monday.") == "ambiguous_date"
    assert check(item(evidence="I'll send it every Friday.", due_expression="every Friday", due_date_guess=None), body="I'll send it every Friday.") == "unresolvable_date"


def test_a_date_in_the_past_or_far_future_is_out_of_range():
    far = item(evidence="I'll send it by Jan 5.", due_expression="Jan 5", due_date_guess=None)
    assert check(far, body="I'll send it by Jan 5.") == "out_of_range"           # 64 days out, horizon is 45
    near = item(evidence="I'll send it by Dec 10.", due_expression="Dec 10", due_date_guess=None)
    assert check(near, body="I'll send it by Dec 10.").resolved.due == date(2026, 12, 10)


def test_two_different_promises_suppress_the_whole_email_but_a_request_beside_a_promise_does_not():
    second = item(evidence="I'll call you tomorrow.", due_expression="tomorrow", due_date_guess="2026-11-03")
    body = "I'll send the proposal by Friday. I'll call you tomorrow."
    assert check(item(), second, body=body) == "multiple_commitments"
    request = item(is_request=True, evidence="Can you send the file by Friday?", due_expression="by Friday")
    assert isinstance(check(item(), request, body="Can you send the file by Friday? I'll send the proposal by Friday."), detect.Accepted)
    assert check() == "no_commitment"


def test_text_in_a_forwarded_block_is_never_the_users_promise():
    body = "FYI.\n\n---------- Forwarded message ---------\nSarah: I'll send the proposal by Friday."
    authored = people.authored_text(body)
    assert check(item(), body=body, authored=authored) == "in_forwarded_text"


def test_quoted_lines_and_auto_replies_are_rejected():
    body = "> I'll send the proposal by Friday.\nOk."
    assert check(item(), body=body) == "quoted_line"
    assert check(item(), headers={**HEADERS, "subject": "Automatic reply: Proposal"}) == "auto_reply"


def test_curly_apostrophes_and_whitespace_still_match_the_users_own_sentence():
    body = "Thanks.\nI’ll  send the proposal\nby Friday."
    assert isinstance(check(item(evidence="I’ll send the proposal by Friday."), body=body), detect.Accepted)


# ------------------------------------------------------------- the reply

def good(**over):
    entry = dict(promiser="me", is_request=False, is_conditional=False, is_hedged=False, already_done=False,
                 evidence="e", due_expression="d", due_date_guess=None, recipient_hint=None, confidence="high")
    entry.update(over)
    return entry


def test_the_models_reply_is_parsed_strictly():
    assert detect.parse_answer(json.dumps({"commitments": []})) == []
    assert len(detect.parse_answer(json.dumps({"commitments": [good()]}))) == 1
    assert len(detect.parse_answer("```json\n" + json.dumps({"commitments": [good()]}) + "\n```")) == 1


@pytest.mark.parametrize("reply", [
    "", "not json", "[]", json.dumps({"commitments": None}), json.dumps({"commitments": [{"evidence": "x"}]}),
    json.dumps({"commitments": [good(is_hedged="false")]}), json.dumps({"other": 1}),
])
def test_anything_else_is_malformed_and_raises(reply):
    with pytest.raises(ExtractionError) as caught:
        detect.parse_answer(reply)
    assert caught.value.kind == "malformed"


async def test_a_slow_or_failing_model_raises_never_no_commitment():
    import asyncio

    async def slow(system, user, usage):
        await asyncio.sleep(1)
        return "{}"

    async def broken(system, user, usage):
        raise RuntimeError("boom")

    cfg = NudgesConfig(deadline_extractor_timeout_seconds=0.05)
    with pytest.raises(ExtractionError) as timeout:
        await detect.extract("h", "a", SENT, "UTC", slow, cfg, user_id=TEST_USER)
    assert timeout.value.kind == "timeout"
    with pytest.raises(ExtractionError) as provider:
        await detect.extract("h", "a", SENT, "UTC", broken, CFG, user_id=TEST_USER)
    assert provider.value.kind == "provider"


async def test_the_prompt_carries_the_sent_date_weekday_and_zone_and_never_a_forwarded_block():
    seen = []

    async def llm(system, user, usage):
        seen.append(user)
        return json.dumps({"commitments": []})

    body = "I'll send it Friday.\n---------- Forwarded message ---------\nsecret forwarded text"
    await detect.extract("Subject: x\nFrom: a\nTo: b", people.authored_text(body), SENT, "America/New_York", llm, CFG, user_id=TEST_USER)
    assert "2026-11-02 (Monday)" in seen[0] and "America/New_York" in seen[0] and "secret forwarded" not in seen[0]


def test_a_long_email_is_windowed_around_the_promise():
    body = "filler " * 3000 + "I'll send the proposal by Friday. " + "more " * 3000
    shown = detect.excerpt("Subject: x", body)
    assert "I'll send the proposal by Friday." in shown and len(shown) <= detect.MAX_PROMPT_CHARS + 100


# -------------------------------------------------------------- sensitive

@pytest.mark.parametrize("text,expected", [
    ("I'll send the invoice by Friday.", True), ("I'll wire $500 by Friday.", True), ("I'll call the doctor's office by Friday.", True),
    ("I'll share my tax documents by Friday.", True), ("I'll send the prescription details Friday", True),
    ("I'll send the proposal by Friday.", False), ("I'll send the deck by Monday.", False),
])
def test_money_and_health_wording_is_detected(text, expected):
    assert detect.looks_sensitive(text, None) is expected


def test_the_subject_counts_too():
    assert detect.looks_sensitive("I'll send it by Friday.", "Invoice 2214")


# ---------------------------------------------------------------- wording

PLAN_MORNING = ReminderPlan(datetime(2026, 11, 5, 17, 0, tzinfo=UTC), datetime(2026, 11, 5, 9, 0), "morning")


def ask(**over):
    base = dict(
        sent=date(2026, 11, 2), counterparty="Sarah", subject="Proposal", evidence="I'll send the proposal by Friday.",
        due=date(2026, 11, 6), phrase=None, plan=PLAN_MORNING, zone=None, sensitive=False,
    )
    base.update(over)
    return texts.question(**base)


def test_the_question_names_the_person_quotes_the_users_sentence_and_shows_the_date():
    assert ask() == (
        "On Mon, Nov 2 you emailed Sarah: “I'll send the proposal by Friday.” That looks due Friday, November 6. "
        "Want a reminder on Thursday, November 5 at 9:00 AM? Reply YES, NO or DETAILS.")


def test_a_period_phrase_is_named_in_the_question():
    assert "(I read “this week” as by that day)" in ask(phrase="this week")


def test_an_unconfirmed_zone_is_named_and_fixable():
    text = ask(zone="Pacific")
    assert "9:00 AM Pacific time" in text and 'say "change my time zone"' in text


def test_without_a_clear_person_the_subject_stands_in():
    text = ask(counterparty=None)
    assert "you emailed about “Proposal”:" in text
    assert texts.title_base(None, "Proposal") == 'Follow up on "Proposal"'


def test_sensitive_text_is_generic_and_leaks_nothing():
    text = ask(sensitive=True, evidence="I'll send the invoice for $500 by Friday.")
    assert text == ("An email you sent says you'd do something by Friday, November 6. "
                    "Want a reminder on Thursday, November 5 at 9:00 AM? Reply YES, NO or DETAILS.")
    assert "Sarah" not in text and "$" not in text


def test_the_first_question_carries_the_one_time_disclosure():
    assert ask(disclose=True).endswith('Say "stop suggesting promises" any time.')
    assert "I noticed this" not in ask()


def test_a_long_sentence_is_trimmed_and_newlines_are_flattened():
    long = "I'll send the proposal by Friday.\nand " + "word " * 100
    text = ask(evidence=long)
    assert "\n" not in text and "…" in text


def test_details_names_person_subject_time_and_the_reading():
    plan = PLAN_MORNING
    text = texts.details(
        received=datetime(2026, 11, 2, 21, 12, tzinfo=UTC), tz="America/Los_Angeles", counterparty="Sarah Chen",
        subject="Proposal", evidence="I'll send the proposal by Friday.", due_expression="by Friday", due=date(2026, 11, 6),
        plan=plan, zone=None,
    )
    assert text == (
        "Email to Sarah Chen, subject “Proposal”, sent Mon, Nov 2 at 1:12 PM. You wrote: “I'll send the proposal by Friday.” "
        "I read “by Friday” as Friday, November 6. Want a reminder on Thursday, November 5 at 9:00 AM? Reply YES or NO.")


def test_the_reminder_title_and_template_values():
    assert texts.reminder_title("Follow up with Sarah", date(2026, 11, 6)) == "Follow up with Sarah, due Fri Nov 6"
    params = texts.template_params(
        sent=date(2026, 11, 2), counterparty="Sarah", subject="x", evidence="line one\nline two", due=date(2026, 11, 6),
        plan=PLAN_MORNING, zone=None, sensitive=False)
    assert params[0] == "Mon, Nov 2" and params[1] == "Sarah" and "\n" not in params[2] and params[3].startswith("on Thursday")
    generic = texts.template_params(
        sent=None, counterparty=None, subject=None, evidence=None, due=date(2026, 11, 6), plan=PLAN_MORNING, zone=None, sensitive=True)
    assert generic == ["Friday, November 6", "on Thursday, November 5 at 9:00 AM"]
