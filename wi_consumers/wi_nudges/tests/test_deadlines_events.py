"""Act-now events (due today, overdue, failed payment), the wider prefilter, numeric-date
disambiguation, and the deterministic false-positive gates."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from wi_nudges.config import NudgesConfig
from wi_nudges.deadlines import dates, detect, gates, texts
from wi_nudges.deadlines.plan import plan_for, plan_urgent

from .deadline_helpers import FakeLlm, add_email, email_text, only_row, rows
from .helpers import NOW
from .test_deadlines_intake import deadlines_on, run, setup  # noqa: F401  (fixture re-export)

CFG = NudgesConfig()
REF = date(2026, 10, 29)
RECEIVED = datetime(2026, 10, 29, 20, 0, tzinfo=timezone.utc)


def answer(event, evidence, **over):
    body = {
        "event": event, "kind": "payment", "amount": "$84.20", "account_ref": None, "due_date": None,
        "evidence": evidence, "confidence": "high", "already_handled": False,
    }
    body.update(over)
    return json.dumps({"deadline": body})


def parsed(raw):
    return detect.parse_answer(raw)


# ---------------- prefilter ----------------

@pytest.mark.parametrize("text", [
    "Payment to Minol for $3 on Nov 18th",                                  # no deadline word at all
    "Hi, please send Rs. 1,200 for the club on 5 Nov.",
    "Your rent of €900 is collected on 1 Nov 2026",
    "Your invoice INV-9 for $40 is overdue.",                               # event cue, no date
    "We were unable to process your payment of $85.00.",
    "Your payment is due today.",
])
def test_prefilter_lets_money_and_act_now_mail_through(text):
    assert detect.looks_like_deadline(email_text(subject="Hello", body=text), REF)


@pytest.mark.parametrize("text", [
    "Top stories of November 14, 2026. Read more online.",
    "Lunch tomorrow? Pay you back later.",
    "The test failed on my laptop, can you look?",                          # event word, no money / obligation
    "See you on Nov 18th at the park.",
])
def test_prefilter_still_drops_ordinary_mail(text):
    assert not detect.looks_like_deadline(email_text(subject="Hello", body=text), REF)


def test_a_bill_word_in_the_subject_does_not_make_a_distant_date_count():
    body = "Filler text. " * 40 + "Top stories of November 14, 2026. Read more online."
    assert not detect.looks_like_deadline(email_text(subject="Your November bill is ready", body=body), REF)


# ---------------- validate: each event ----------------

def validated(raw, content, received=RECEIVED):
    return detect.validate(parsed(raw), content, received, CFG)


def test_minol_style_sentence_validates_as_an_upcoming_payment():
    sentence = "Payment to Minol for $3 on Nov 18th"
    content = email_text(body=sentence + ".")
    result = validated(answer("upcoming", sentence, amount="$3", due_date="2026-11-18"), content)
    assert (result.event, result.kind, result.due_date) == ("upcoming", "payment", date(2026, 11, 18))


def test_an_upcoming_date_that_is_the_email_date_becomes_due_today():
    sentence = "Your payment of $84.20 is due by October 29, 2026"
    result = validated(answer("upcoming", sentence, due_date="2026-10-29"), email_text(body=sentence + "."))
    assert (result.event, result.kind, result.due_date) == ("due_today", "today", REF)


def test_a_past_date_is_rejected_unless_the_quote_says_overdue():
    plain = "Your payment of $84.20 was scheduled for October 20, 2026"
    assert validated(answer("upcoming", plain, due_date="2026-10-20"), email_text(body=plain + ".")) == "out_of_range"
    overdue = "Your payment of $84.20 due October 20, 2026 is overdue"
    result = validated(answer("upcoming", overdue, due_date="2026-10-20"), email_text(body=overdue + "."))
    assert (result.event, result.kind, result.due_date) == ("overdue", "overdue", date(2026, 10, 20))


def test_overdue_without_a_date_is_anchored_to_the_email_date():
    sentence = "Your account is past due by $84.20"
    result = validated(answer("overdue", sentence), email_text(body=sentence + "."))
    assert (result.event, result.kind, result.due_date) == ("overdue", "overdue", REF)


def test_overdue_requires_overdue_wording_and_a_trusted_date():
    sentence = "Thanks for being a customer, your balance is $84.20"
    assert validated(answer("overdue", sentence), email_text(body=sentence + ".")) == "event_not_in_quote"
    future = "Your payment of $84.20 is overdue since November 20, 2026"
    assert validated(answer("overdue", future, due_date="2026-11-20"), email_text(body=future + ".")) == "overdue_in_future"
    stale = "Your payment of $84.20 due January 2, 2025 is overdue"
    assert validated(answer("overdue", stale, due_date="2025-01-02"), email_text(body=stale + ".")) == "too_stale"


def test_a_date_the_quote_does_not_contain_is_not_trusted_for_overdue():
    sentence = "Your payment of $84.20 is overdue"
    result = validated(answer("overdue", sentence, due_date="2026-10-01"), email_text(body=sentence + "."))
    assert result.due_date == REF                       # the model's date was ignored, not believed


def test_payment_failed_requires_failure_wording():
    ok = "We were unable to process your payment of $84.20"
    assert validated(answer("payment_failed", ok), email_text(body=ok + ".")).kind == "failed"
    bad = "Your payment of $84.20 is scheduled"
    assert validated(answer("payment_failed", bad), email_text(body=bad + ".")) == "event_not_in_quote"


def test_failed_and_overdue_must_be_payments():
    sentence = "Your library book is overdue since October 20, 2026"
    assert validated(answer("overdue", sentence, kind="other", amount=None, due_date="2026-10-20"),
                     email_text(body=sentence + ".")) == "not_payment"


def test_due_today_needs_today_wording():
    ok = "Your payment of $84.20 falls due today"
    assert validated(answer("due_today", ok), email_text(body=ok + ".")).kind == "today"
    bad = "Your payment of $84.20 is expected soon"
    assert validated(answer("due_today", bad), email_text(body=bad + ".")) == "event_not_in_quote"


def test_zero_amounts_and_ungrounded_amounts_are_rejected():
    sentence = "We were unable to process your payment of $0.00"
    assert validated(answer("payment_failed", sentence, amount="$0.00"), email_text(body=sentence + ".")) == "zero_amount"
    grounded = "We were unable to process your payment"
    assert validated(answer("payment_failed", grounded, amount="$99.00"), email_text(body=grounded + ".")) == "amount_not_in_email"


def test_old_replies_without_an_event_field_are_still_upcoming():
    raw = json.dumps({"deadline": {
        "kind": "payment", "amount": "$84.20", "account_ref": None, "due_date": "2026-11-14",
        "evidence": "Your payment of $84.20 is due by November 14, 2026", "confidence": "high", "already_handled": False,
    }})
    assert parsed(raw).event == "upcoming"


# ---------------- numeric dates ----------------

def test_a_weekday_pins_an_ambiguous_numeric_date():
    sentence = "Your payment of $50.00 is due Tue 03/11/2026"        # Nov 3 is a Tuesday, Mar 11 a Wednesday
    content = email_text(body=sentence + ".")
    result = validated(answer("upcoming", sentence, amount="$50.00", due_date="2026-11-03"), content)
    assert result.due_date == date(2026, 11, 3)
    # the weekday decides, not the model's pick: naming the other reading still lands on Nov 3
    assert validated(answer("upcoming", sentence, amount="$50.00", due_date="2026-03-11"), content).due_date == date(2026, 11, 3)


def test_the_same_day_written_plainly_elsewhere_pins_an_ambiguous_date():
    content = email_text(body="Amount due $50.00 by 03/11/2026.\nDue date: November 3, 2026")
    result = validated(answer("upcoming", "Amount due $50.00 by 03/11/2026", amount="$50.00", due_date="2026-11-03"), content)
    assert result.due_date == date(2026, 11, 3)


def test_when_only_one_reading_is_an_upcoming_date_it_is_that_one():
    sentence = "Your payment of $50.00 is due by 03/11/2026"          # Mar 11 2026 has passed; Nov 3 has not
    result = validated(answer("upcoming", sentence, amount="$50.00", due_date="2026-11-03"), email_text(body=sentence + "."))
    assert (result.due_date, result.date_assumption) == (date(2026, 11, 3), None)


def test_when_both_readings_are_upcoming_the_user_is_asked_which():
    sentence = "Your payment of $50.00 is due by 12/11/2026"           # Nov 12 or Dec 11, both ahead
    content = email_text(body=sentence + ".")
    result = validated(answer("upcoming", sentence, amount="$50.00", due_date="2026-11-12"), content)
    assert (result.due_date, result.alt_date, result.date_assumption) == (date(2026, 11, 12), date(2026, 12, 11), "12/11/2026")
    # whichever reading the model picked, the earlier is on record and the other is the alternative
    other = validated(answer("upcoming", sentence, amount="$50.00", due_date="2026-12-11"), content)
    assert (other.due_date, other.alt_date) == (date(2026, 11, 12), date(2026, 12, 11))
    question = texts.choose_question("payment", result.date_assumption, result.due_date, result.alt_date)
    assert "12/11/2026" in question and "Reply 1 for Thu Nov 12, 2 for Fri Dec 11" in question and "$" not in question


def test_the_weekday_check_does_not_trip_on_words_like_month():
    assert dates.weekday_in("pay this month") is None
    assert dates.weekday_in("due Fri 3 Nov") == 4


# ---------------- gates ----------------

def test_quoted_and_forwarded_history_is_removed():
    content = email_text(body=(
        "Thanks, will do.\n\nOn Mon, Oct 5, 2026, Acme <b@acme.com> wrote:\n> Your payment of $84.20 is due by November 14, 2026\n"))
    clean = gates.top_level(content)
    assert "November 14" not in clean and "will do" in clean
    original = email_text(body="Please see below.\n\n-----Original Message-----\nFrom: Acme\nYour payment of $84.20 is due by November 14, 2026")
    assert "November 14" not in gates.top_level(original)


def before(content, labels):
    return gates.before_model(content, labels, REF, 7)


def test_bulk_labels_and_scams_are_blocked_before_the_model():
    bill = "Your payment of $84.20 is due by November 14, 2026."
    assert before(email_text(body=bill), ["INBOX", "CATEGORY_PROMOTIONS"]) == "bulk_mail"
    assert before(email_text(body=bill), ["SPAM"]) == "bulk_mail"
    scam = bill + " Your account will be suspended. Click here to verify your account."
    assert before(email_text(body=scam), ["INBOX"]) == "suspected_phishing"
    assert before(email_text(body=bill), ["INBOX", "CATEGORY_UPDATES"]) is None
    seller = "You are owed $120.00 for invoice INV-1; your buyer has not paid yet."
    assert before(email_text(body=seller), ["INBOX"]) == "outgoing_invoice"
    assert before(email_text(body="We sent a payment reminder to your client about invoice 9."), ["INBOX"]) == "outgoing_invoice"
    assert before(email_text(body="Accounts receivable notice: you owe $50 on your customer account, due by November 14, 2026"), ["INBOX"]) is None


def test_a_fresh_forwarded_bill_is_kept_and_an_old_one_is_not():
    def forwarded(sent):
        return email_text(subject="Fwd: bill", body=f"FYI\n\n---- Forwarded message ----\nFrom: Acme\nDate: {sent}\n\n"
                                                     "Your payment of $84.20 is due by November 14, 2026.")
    assert before(forwarded("October 27, 2026"), ["INBOX"]) is None
    assert before(forwarded("2026-08-02"), ["INBOX"]) == "old_forward"
    assert before(forwarded("Thursday, 23 October 2025"), ["INBOX"]) == "old_forward"
    no_date = email_text(body="FYI\n\n---- Forwarded message ----\nFrom: Acme\n\nYour payment of $84.20 is due by November 14, 2026.")
    assert before(no_date, ["INBOX"]) is None                       # no Date line, no verdict: the model and range checks decide


@pytest.mark.parametrize("sentence,event,expected", [
    ("Thank you for your payment of $84.20.", "upcoming", "already_handled"),
    ("Your account is paid in full.", "overdue", "already_handled"),
    ("No payment is required at this time.", "upcoming", "already_handled"),
    ("Amount due: $0.00", "upcoming", "nothing_to_pay"),
    ("Amount due: ₹0.00", "upcoming", "nothing_to_pay"),
    ("Your payment will be automatically charged on November 14, 2026.", "upcoming", "already_handled"),
    ("No manual payment is needed if the automatic payment completes.", "upcoming", "already_handled"),
    ("Your recurring payment posted successfully on 01/30/2025.", "upcoming", "already_handled"),
    ("If autopay fails you will need to pay by November 14, 2026.", "upcoming", None),
    ("This is a quotation, valid until Nov 30.", "upcoming", "not_a_bill"),
    ("If you have already paid, please disregard this notice.", "overdue", None),     # boilerplate, not a paid email
    ("Amount due: $120.00", "upcoming", None),
    ("We could not process your automatic payment of $85.00.", "payment_failed", None),
    ("Thank you for your payment. We could not process your latest automatic payment.", "payment_failed", None),
])
def test_settled_state(sentence, event, expected):
    assert gates.settled(sentence, event) == expected


# ---------------- planning ----------------

def test_urgent_plans():
    pacific = "America/Los_Angeles"
    afternoon = datetime(2026, 10, 29, 22, 0, tzinfo=timezone.utc)                  # 3 PM Pacific
    plan = plan_urgent("failed", afternoon, pacific, CFG)
    assert (plan.style, plan.remind_local) == ("evening", datetime(2026, 10, 29, 18, 0))
    late = datetime(2026, 10, 30, 4, 30, tzinfo=timezone.utc)                       # 9:30 PM Pacific
    assert plan_urgent("today", late, pacific, CFG) is None
    tomorrow = plan_urgent("overdue", late, pacific, CFG)
    assert (tomorrow.style, tomorrow.remind_local) == ("morning", datetime(2026, 10, 30, 9, 0))
    assert plan_for("payment", date(2026, 11, 14), afternoon, pacific, CFG).style == "morning"   # the day-before rule is unchanged


# ---------------- texts ----------------

def test_act_now_wording_names_only_the_kind_of_thing():
    plan = plan_urgent("failed", datetime(2026, 10, 29, 22, 0, tzinfo=timezone.utc), "America/Los_Angeles", CFG)
    question = texts.question("failed", REF, plan)
    assert "a payment that did not go through" in question and "this evening at 6:00 PM" in question
    assert "$" not in question
    assert texts.question("overdue", REF, plan).startswith("An email says you have an overdue payment.")
    assert "overdue" in texts.reminder_title("overdue", "Acme Electric", "$84.20", REF)
    assert "did not go through" in texts.reminder_title("failed", "Acme Electric", "$84.20", REF)


# ---------------- end to end through intake ----------------

async def stored(db, make_user, deadlines_on, content, llm, labels=("INBOX",), sender=None, **email_kw):
    user_id, _ = await setup(db, make_user, deadlines_on)
    kw = {"sender": sender} if sender else {}
    event = await add_email(db, user_id, content=content, labels=labels, **kw, **email_kw)
    return user_id, event, await run(event, llm)


async def test_a_money_only_sentence_with_no_cue_word_is_stored(db, make_user, deadlines_on):
    sentence = "Payment to Minol for $3 on Nov 18th"
    llm = FakeLlm(default=answer("upcoming", sentence, amount="$3", due_date="2026-11-18"))
    user_id, _, outcome = await stored(db, make_user, deadlines_on, email_text(subject="Minol", body=sentence + "."), llm)
    assert outcome == "stored" and len(llm.calls) == 1
    row = await only_row(db, user_id)
    assert (row.kind, row.due_date, row.amount_norm) == ("payment", date(2026, 11, 18), "USD 3.00")


async def test_a_failed_payment_is_stored_with_an_evening_reminder(db, make_user, deadlines_on):
    sentence = "We were unable to process your payment of $85.00"
    llm = FakeLlm(default=answer("payment_failed", sentence, amount="$85.00"))
    user_id, _, outcome = await stored(db, make_user, deadlines_on, email_text(body=sentence + ". Please update your card."), llm)
    assert outcome == "stored"
    row = await only_row(db, user_id)
    assert (row.kind, row.status, row.due_date) == ("failed", "PENDING", date(2026, 10, 29))
    assert row.remind_at == datetime(2026, 10, 30, 1, 0, tzinfo=timezone.utc)      # 6:00 PM Pacific


async def test_an_overdue_bill_is_stored(db, make_user, deadlines_on):
    sentence = "Your invoice INV-204 for $120.00 due October 20, 2026 is overdue"
    llm = FakeLlm(default=answer("overdue", sentence, amount="$120.00", due_date="2026-10-20"))
    user_id, _, outcome = await stored(db, make_user, deadlines_on, email_text(body=sentence + "."), llm)
    assert outcome == "stored"
    row = await only_row(db, user_id)
    assert (row.kind, row.due_date) == ("overdue", date(2026, 10, 20))


async def test_the_same_overdue_notice_twice_is_one_question(db, make_user, deadlines_on):
    sentence = "Your invoice for $120.00 is overdue"
    llm = FakeLlm(default=answer("overdue", sentence, amount="$120.00"))
    user_id, _, first = await stored(db, make_user, deadlines_on, email_text(body=sentence + "."), llm)
    second_event = await add_email(db, user_id, content=email_text(body=sentence + "."), thread_id="thread-2")
    assert first == "stored" and await run(second_event, llm) == "same_deadline"
    assert [r.status for r in await rows(db, user_id)] == ["PENDING", "SUPPRESSED"]


async def test_a_different_amount_from_the_same_sender_is_a_different_bill(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    for index, amount in enumerate(("$120.00", "$45.00")):
        sentence = f"Your invoice for {amount} is overdue"
        event = await add_email(db, user_id, content=email_text(body=sentence + "."), thread_id=f"t{index}")
        assert await run(event, FakeLlm(default=answer("overdue", sentence, amount=amount))) == "stored"


async def test_act_now_events_are_ahead_of_upcoming_deadlines_in_the_send_queue(db, make_user, deadlines_on):
    from wi_common.db.session import db_manager
    from wi_nudges.deadlines import store

    user_id, _ = await setup(db, make_user, deadlines_on)
    upcoming = await add_email(db, user_id, thread_id="t-up")
    assert await run(upcoming, FakeLlm()) == "stored"
    sentence = "We were unable to process your payment of $85.00"
    failed = await add_email(db, user_id, content=email_text(body=sentence + "."), thread_id="t-fail", sender="Bank <alerts@bank.com>")
    assert await run(failed, FakeLlm(default=answer("payment_failed", sentence, amount="$85.00"))) == "stored"
    async with db_manager.session() as session:
        order = [r.kind for r in await store.sendable_candidates(session, NOW + timedelta(hours=1))]
    assert order == ["failed", "payment"]


async def test_a_stale_due_today_email_is_dropped(db, make_user, deadlines_on):
    sentence = "Your payment of $84.20 falls due today"
    llm = FakeLlm(default=answer("due_today", sentence))
    _, _, outcome = await stored(db, make_user, deadlines_on, email_text(body=sentence + "."), llm,
                                 received=NOW - timedelta(days=2))
    assert outcome == "stale_due_today"


async def test_an_old_failed_payment_email_is_dropped(db, make_user, deadlines_on):
    sentence = "We were unable to process your payment of $85.00"
    llm = FakeLlm(default=answer("payment_failed", sentence, amount="$85.00"))
    _, _, outcome = await stored(db, make_user, deadlines_on, email_text(body=sentence + "."), llm,
                                 received=NOW - timedelta(days=4))
    assert outcome == "urgent_too_old"


@pytest.mark.parametrize("name,content,labels,expected", [
    ("old forward", email_text(subject="Fwd: bill", body="FYI\n\n---- Forwarded message ----\nFrom: Acme\nDate: 2026-08-02\n\nYour payment of $84.20 is due by November 14, 2026."), ("INBOX",), "old_forward"),
    ("promo", email_text(body="Your payment of $84.20 is due by November 14, 2026."), ("INBOX", "CATEGORY_PROMOTIONS"), "bulk_mail"),
    ("phish", email_text(body="Your payment of $84.20 is due by November 14, 2026. Verify your account now or it will be suspended."), ("INBOX",), "suspected_phishing"),
    ("quoted bill only", email_text(body="Thanks!\n\nOn Mon, Oct 5, 2026, Acme <b@acme.com> wrote:\n> Your payment of $84.20 is due by November 14, 2026"), ("INBOX",), "no_keywords"),
])
async def test_gated_mail_never_reaches_the_model(db, make_user, deadlines_on, name, content, labels, expected):
    llm = FakeLlm()
    _, _, outcome = await stored(db, make_user, deadlines_on, content, llm, labels=labels)
    assert outcome == expected and llm.calls == []


async def test_a_model_fooled_by_a_paid_email_is_stopped_in_code(db, make_user, deadlines_on):
    body = "Thank you for your payment of $84.20. Your next statement is due by November 14, 2026."
    sentence = "Your next statement is due by November 14, 2026"
    llm = FakeLlm(default=answer("upcoming", sentence, due_date="2026-11-14", amount=None))
    _, _, outcome = await stored(db, make_user, deadlines_on, email_text(body=body), llm)
    assert outcome == "already_handled" and len(llm.calls) == 1
    assert await rows(db) == []


async def test_a_zero_balance_statement_is_stopped_in_code(db, make_user, deadlines_on):
    body = "Amount due: $0.00\nYour statement date is November 14, 2026. Payment is due by November 30, 2026."
    sentence = "Payment is due by November 30, 2026"
    llm = FakeLlm(default=answer("upcoming", sentence, due_date="2026-11-30", amount=None))
    _, _, outcome = await stored(db, make_user, deadlines_on, email_text(body=body), llm)
    assert outcome == "nothing_to_pay"
