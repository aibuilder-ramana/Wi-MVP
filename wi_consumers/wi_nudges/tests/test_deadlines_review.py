"""Three outcomes (ask / drop / review), undated urgent events, broader phishing checks, and the
"1 or 2" question for a numeric date that can be read two ways."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from wi_nudges.config import NudgesConfig
from wi_nudges.deadlines import answers, dates, detect, gates

from .conftest import FakeSender
from .deadline_helpers import FakeLlm, add_email, email_text, only_row, rows
from .helpers import NOW
from .test_deadlines_answers import live, nudges, occurrences_of, typed  # noqa: F401  (fixture re-export)
from .test_deadlines_events import answer, validated
from .test_deadlines_intake import deadlines_on, run, setup  # noqa: F401
from wi_nudges.deadlines import sender as dl

pytestmark = pytest.mark.asyncio
REF = date(2026, 10, 29)
CFG = NudgesConfig()


def before(content, sender="", **kw):
    return gates.before_model(content, ["INBOX"], REF, 7, sender=sender, **kw)


# ---------------- conflicting status -> review ----------------

@pytest.mark.parametrize("body", [
    "Invoice ACCT-517132 for $1,747.25 is listed as outstanding in the email summary.\n"
    "The account portal currently shows Paid, but the overdue label is still displayed in the email.",
    "Your account update includes a pending payment of ₹27.85.\nAmount due: ₹27.85\n"
    "A note from support says this payment may already be settled; the ledger has not updated.",
    "Thank you for your payment. Your invoice is now overdue and this is a final notice.",
])
def test_paid_and_unpaid_in_one_email_is_set_aside_for_review(body):
    assert before(email_text(body=body)) == "review:conflicting_status"


@pytest.mark.parametrize("body", [
    "If you have already paid, please disregard this notice. Your invoice for $120.00 is overdue.",
    "Your invoice for $120.00 is overdue. Amount due: $120.00",
    "Thank you for your payment of $84.20. Your next statement is due by November 14, 2026.",
])
def test_boilerplate_and_plain_paid_mail_is_not_a_conflict(body):
    assert before(email_text(body=body)) is None


# ---------------- security notices ----------------

def test_fraud_alerts_are_not_bills():
    body = "Unusual account activity involving a payment has been flagged for review.\nTransaction amount: $250.00 on Nov 14, 2026"
    assert before(email_text(body=body)) == "security_notice"


# ---------------- phishing ----------------

@pytest.mark.parametrize("sender,subject,body", [
    ("Hearthside Gas <helpdesk@account-check.example>", "Suspicious billing instruction",
     "Immediate payment verification required. Amount due $142.80. To reinstate the account, remit the payment using prepaid store vouchers."),
    ("Canyon Clinic Billing <urgent@verification-billing.example>", "Re: URGENT PAYMENT ALERT!!!",
     "Amount due $375.00 by January 31, 2026. Respond with your full card number and security PIN."),
    ("Acme Electric <billing@acme-secure-login.example>", "Your bill", "Please pay $90.00 by November 14, 2026 - act now."),
    ("PayPal Billing <notice@random-mailer.example>", "URGENT: payment due", "Pay $90.00 by November 14, 2026."),
])
def test_scam_wording_or_a_sender_that_does_not_fit_plus_urgency_is_phishing(sender, subject, body):
    content = f"Subject: {subject}\nFrom: {sender}\nTo: me@example.com\n\n{body}"
    assert before(content, sender) == "suspected_phishing"


@pytest.mark.parametrize("sender,subject,body", [
    ("Westfield Card Alerts <alerts@westfieldcard.example>", "Payment due", "Your payment of $90.00 is due by November 14, 2026."),
    ("Acme Electric <billing@acmeelectric.com>", "URGENT: payment overdue", "Immediate payment of $90.00 is required, overdue since Oct 20, 2026."),
    ("Rent Co <noreply@stripe.com>", "Rent due", "Your rent of $900 is due by November 14, 2026."),     # a platform sending for a company: no urgency, not enough alone
    ("Acme Electric <alerts@acmeelectric.com>", "Bill ready", "Your payment of $90.00 is due by November 14, 2026."),
])
def test_ordinary_senders_are_not_blocked(sender, subject, body):
    content = f"Subject: {subject}\nFrom: {sender}\nTo: me@example.com\n\n{body}"
    assert before(content, sender) is None


def test_failed_sender_authentication_is_phishing_when_the_mailbox_recorded_it():
    content = email_text(body="Your payment of $90.00 is due by November 14, 2026.")
    assert before(content, auth="mx.google.com; dkim=pass; spf=pass; dmarc=fail") == "suspected_phishing"
    assert before(content, auth="mx.google.com; dkim=pass; spf=pass; dmarc=pass") is None


# ---------------- undated urgent events need real evidence ----------------

def test_an_open_balance_with_no_deadline_is_not_an_alarm():
    sentence = "We have an open balance against invoice BILL-690359 - Balance outstanding: ₹37.79"
    content = email_text(body=sentence + "\nPlease open the account statement for details or contact billing.")
    assert validated(answer("overdue", sentence, amount="₹37.79"), content) == "no_due_evidence"
    assert "no_due_evidence" in detect.REVIEW_REASONS


def test_an_undated_overdue_notice_needs_an_amount_and_strong_wording_or_a_request():
    strong = "Despite previous reminders, invoice BILL-1 remains unsettled"
    content = email_text(body=strong + ". Amount due: $120.00")
    assert validated(answer("overdue", strong, amount="$120.00"), content).event == "overdue"
    assert validated(answer("overdue", strong, amount=None), content) == "no_due_evidence"
    weak = "Balance outstanding: $120.00"
    asked = email_text(body=weak + "\nPlease make payment as soon as possible to avoid a late fee.")
    assert validated(answer("overdue", weak, amount="$120.00"), asked).event == "overdue"


def test_an_undated_failed_payment_needs_an_amount():
    sentence = "We were unable to process your payment"
    content = email_text(body=sentence + " of $85.00.")
    assert validated(answer("payment_failed", sentence, amount="$85.00"), content).event == "payment_failed"
    assert validated(answer("payment_failed", sentence, amount=None), content) == "no_due_evidence"


def test_an_overdue_notice_with_its_own_date_does_not_need_the_extra_evidence():
    sentence = "Your invoice INV-204 due October 20, 2026 is outstanding"
    result = validated(answer("overdue", sentence, due_date="2026-10-20", amount=None), email_text(body=sentence + "."))
    assert (result.event, result.due_date) == ("overdue", date(2026, 10, 20))


# ---------------- outcomes through intake ----------------

async def test_conflicting_mail_is_counted_as_review_and_never_reaches_the_model(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    body = "Invoice ACCT-1 for $1,747.25 is outstanding. The portal shows Paid, but the overdue label is still displayed."
    llm = FakeLlm()
    event = await add_email(db, user_id, content=email_text(body=body))
    assert await run(event, llm) == "review:conflicting_status"
    assert llm.calls == [] and await rows(db) == []


async def test_a_model_claiming_an_open_balance_is_overdue_is_set_aside(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    sentence = "Balance outstanding: $47.29"
    llm = FakeLlm(default=answer("overdue", sentence, amount="$47.29"))
    event = await add_email(db, user_id, content=email_text(body="Unpaid charge on your account.\n" + sentence))
    assert await run(event, llm) == "review:no_due_evidence"
    assert await rows(db) == []


# ---------------- the "1 or 2" question ----------------

SENTENCE = "Your payment of $50.00 is due by 12/11/2026"          # Nov 12 or Dec 11 (today is Oct 29)


async def ambiguous_question(db, make_user, live):
    user_id, phone = await make_user("+99955512345")        # a place whose date style Wi does not know
    from wi_common.db.models import NudgePreference
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).timezone_source = "calendar"      # a guessed zone: no evidence
    live(phone)
    event = await add_email(db, user_id, content=email_text(body=SENTENCE + "."))
    llm = FakeLlm(default=answer("upcoming", SENTENCE, amount="$50.00", due_date="2026-11-12"))
    assert await run(event, llm) == "stored"
    fake = FakeSender()
    await dl.run_once(fake, "w1", NOW)
    return user_id, phone, fake, await only_row(db)


async def test_an_ambiguous_date_is_stored_with_both_readings_and_asked_as_one_or_two(db, make_user, live):
    _, _, fake, row = await ambiguous_question(db, make_user, live)
    assert (row.due_date, row.due_expression, row.date_assumption) == (date(2026, 11, 12), "2026-12-11", "12/11/2026")
    assert len(fake.calls) == 1 and fake.calls[0][0] == "text"
    assert "Reply 1 for Thu Nov 12, 2 for Fri Dec 11" in fake.calls[0][2]


async def test_replying_two_sets_the_reminder_for_the_later_date(db, make_user, live):
    user_id, phone, _, row = await ambiguous_question(db, make_user, live)
    result = await typed(user_id, phone, "2")
    assert result.status.value == "completed" and result.text.startswith("Done.")
    assert (await only_row(db)).due_date == date(2026, 12, 11)
    [occurrence] = await occurrences_of(db, user_id)
    assert occurrence.next_fire_at == datetime(2026, 12, 10, 17, 0, tzinfo=timezone.utc)      # 9 AM Pacific the day before


async def test_replying_one_sets_the_reminder_for_the_earlier_date(db, make_user, live):
    user_id, phone, _, _ = await ambiguous_question(db, make_user, live)
    await typed(user_id, phone, "first")
    [occurrence] = await occurrences_of(db, user_id)
    assert occurrence.next_fire_at == datetime(2026, 11, 11, 17, 0, tzinfo=timezone.utc)
    assert len(await nudges(db, user_id)) == 1


async def test_a_bare_yes_does_not_pick_a_date(db, make_user, live):
    user_id, phone, _, _ = await ambiguous_question(db, make_user, live)
    result = await typed(user_id, phone, "yes")
    assert result.status.value == "needs_clarification" and "1" in result.text and "2" in result.text
    assert await nudges(db, user_id) == [] and (await only_row(db)).status == "OPEN"


async def test_no_declines_and_details_shows_both_dates(db, make_user, live):
    user_id, phone, _, _ = await ambiguous_question(db, make_user, live)
    details = await typed(user_id, phone, "details", wamid="wamid.in.2")
    assert "Thursday, November 12" in details.text and "Friday, December 11" in details.text
    declined = await typed(user_id, phone, "no", wamid="wamid.in.3")
    assert declined.text == "Okay, no reminder." and (await only_row(db)).status == "DECLINED"


@pytest.mark.parametrize("text,expected", [
    ("1", "1"), ("2", "2"), ("first", "1"), ("second", "2"), ("the earlier one", "1"), ("later", "2"), ("Option 2", "2"),
    ("3", None), ("1 or 2", None), ("2pm", None),
])
async def test_choice_replies(text, expected):
    assert answers.classify_reply(text) == expected


async def test_one_or_two_is_never_sent_as_a_template(db, make_user, live, monkeypatch):
    from wi_nudges.config import get_config
    user_id, phone = await make_user("+99955512345")
    live(phone)
    from wi_common.db.models import NudgePreference as _Pref
    async with db.session() as session:
        (await session.get(_Pref, user_id)).timezone_source = "calendar"
    monkeypatch.setattr(get_config(), "deadline_templates_approved", True)
    event = await add_email(db, user_id, content=email_text(body=SENTENCE + "."))
    await run(event, FakeLlm(default=answer("upcoming", SENTENCE, amount="$50.00", due_date="2026-11-12")))
    # a closed 24-hour window: a normal question would go as a template, this one waits for a session
    from wi_common.db.models import NudgePreference
    from sqlalchemy import update
    async with db.session() as session:
        await session.execute(update(NudgePreference).where(NudgePreference.user_id == user_id).values(
            last_inbound_at=NOW - timedelta(days=3), timezone_source="calendar"))
    fake = FakeSender()
    await dl.run_once(fake, "w1", NOW)
    assert fake.calls == [] and (await only_row(db)).status == "PENDING"


# ---------------- which way round does the email write its dates? ----------------

@pytest.mark.parametrize("sender,text,expected", [
    ("Cloudline <billing@cloudline.in>", "Pay ₹500", "dmy"),
    ("Acme <billing@acme.com>", "Pay ₹500", "dmy"),
    ("Acme <billing@acme.com>", "Pay £40", "dmy"),
    ("Acme <billing@acme.co.uk>", "Pay 40", "dmy"),
    ("Acme <billing@acme.com.au>", "Pay A$40", "dmy"),
    ("Acme <billing@acme.us>", "Pay $40", "mdy"),
    ("Acme <billing@acme.com>", "Pay $40", None),                  # a bare $ is US, Canada and Australia alike
    ("Acme <billing@acme.com>", "Pay 40", None),
    ("Acme <billing@acme.com>", "Pay ₹500 or $6", None),           # mixed currencies say nothing
    ("Acme <billing@acme.in>", "Pay $6", "dmy"),                   # a bare $ says nothing, so the domain stands
    ("", "", None),
])
def test_the_senders_convention(sender, text, expected):
    assert dates.sender_convention(sender, text) == expected


@pytest.mark.parametrize("tz,source,phone,expected", [
    ("Asia/Kolkata", "asked", "+919876543210", "dmy"),
    ("Asia/Kolkata", "explicit", None, "dmy"),
    ("Asia/Kolkata", "calendar", None, None),                      # a zone guessed from the Calendar does not count
    ("Asia/Kolkata", "calendar", "+919876543210", "dmy"),          # the phone's country code still does
    ("America/New_York", "stored", None, "mdy"),
    ("America/Los_Angeles", "stored", "+14155550100", "mdy"),
    ("America/Toronto", "stored", None, None),                     # Canada writes both ways
    ("America/Toronto", "stored", "+14165550100", "mdy"),          # ... but a US-style +1 number is weak evidence only: it does count
    ("Europe/London", "stored", "+14155550100", None),             # zone and phone disagree
    (None, None, None, None),
])
def test_the_users_convention(tz, source, phone, expected):
    assert dates.user_convention(tz, source, phone) == expected


@pytest.mark.parametrize("sender,user,expected", [
    ("dmy", "dmy", "dmy"), ("dmy", None, "dmy"), ("mdy", "mdy", "mdy"),
    ("dmy", "mdy", None),              # the signals disagree: ask
    (None, "dmy", "dmy"),              # no signal from the sender: where the reader lives decides
    (None, "mdy", "mdy"),
    (None, None, None),
])
def test_the_users_place_decides_only_when_the_sender_is_silent(sender, user, expected):
    assert dates.pick_convention(sender, user) == expected


def _validate_numeric(sender, user_convention, body="Your payment of {amt} is due by 12/11/2026", amount="₹500", model_pick="2026-12-11"):
    sentence = body.format(amt=amount)
    return detect.validate(
        detect.parse_answer(answer("upcoming", sentence, amount=amount, due_date=model_pick)),
        email_text(sender=sender, body=sentence + "."), datetime(2026, 10, 29, 20, 0, tzinfo=timezone.utc), CFG,
        "Asia/Kolkata", sender, user_convention,
    )


def test_an_indian_sender_reads_day_first_whatever_the_model_picked():
    for pick in ("2026-11-12", "2026-12-11"):
        result = _validate_numeric("Cloudline <billing@cloudline.in>", "dmy", model_pick=pick)
        assert (result.due_date, result.alt_date, result.date_assumption) == (date(2026, 11, 12), None, "12/11/2026")


def test_a_us_sender_reads_month_first():
    result = _validate_numeric("Acme <billing@acme.us>", "mdy", amount="$500")
    assert (result.due_date, result.alt_date) == (date(2026, 12, 11), None)


def test_when_the_sender_and_the_reader_disagree_the_user_is_asked():
    result = _validate_numeric("Cloudline <billing@cloudline.in>", "mdy")           # Indian vendor, US reader
    assert (result.due_date, result.alt_date) == (date(2026, 11, 12), date(2026, 12, 11))


def test_the_readers_place_decides_when_the_sender_gives_no_signal():
    result = _validate_numeric("Ramana <ramana@gmail.com>", "mdy", amount="$50.00")
    assert (result.due_date, result.alt_date) == (date(2026, 12, 11), None)
    result = _validate_numeric("Acme <billing@acme.com>", "dmy", amount="$500")
    assert (result.due_date, result.alt_date) == (date(2026, 11, 12), None)


def test_with_no_signal_at_all_the_user_is_still_asked():
    result = _validate_numeric("Ramana <ramana@gmail.com>", None, amount="$50.00")
    assert (result.due_date, result.alt_date) == (date(2026, 11, 12), date(2026, 12, 11))


def test_a_weekday_still_beats_any_convention():
    sentence = "Your payment of ₹500 is due Fri 12/11/2026"                       # Dec 11 is a Friday, Nov 12 a Thursday
    result = detect.validate(
        detect.parse_answer(answer("upcoming", sentence, amount="₹500", due_date="2026-11-12")),
        email_text(body=sentence + "."), datetime(2026, 10, 29, 20, 0, tzinfo=timezone.utc), CFG, "Asia/Kolkata",
        "Cloudline <billing@cloudline.in>", "dmy",
    )
    assert result.due_date == date(2026, 12, 11)


async def _ask(db, make_user, live, sender, body, phone, tz, now=NOW):
    user_id, phone = await make_user(phone=phone, tz=tz)
    live(phone)
    sentence = body
    event = await add_email(db, user_id, content=email_text(sender=sender, body=sentence + "."), sender=sender)
    llm = FakeLlm(default=answer("upcoming", sentence, amount="₹500" if "₹" in sentence else "$500", due_date="2026-11-12"))
    assert await run(event, llm) == "stored"
    fake = FakeSender()
    await dl.run_once(fake, "w1", now)
    return await only_row(db), fake


async def test_an_indian_user_with_an_indian_vendor_gets_a_normal_question_that_says_how_the_date_was_read(db, make_user, live):
    row, fake = await _ask(db, make_user, live, "Cloudline <billing@cloudline.in>",
                           "Your payment of ₹500 is due by 12/11/2026", "+919876543210", "Asia/Kolkata",
                           now=NOW + timedelta(hours=6, minutes=30))                   # 10:00 AM in India: inside the send hours
    assert (row.due_date, row.due_expression) == (date(2026, 11, 12), None)
    text = fake.calls[0][2]
    assert "Thursday, November 12" in text and "The email writes the date as 12/11/2026" in text and "Reply 1" not in text


async def test_a_us_user_with_a_us_vendor_reads_the_same_text_as_december_11(db, make_user, live):
    row, fake = await _ask(db, make_user, live, "Acme <billing@acme.us>",
                           "Your payment of $500 is due by 12/11/2026", None, "America/Los_Angeles")
    assert (row.due_date, row.due_expression) == (date(2026, 12, 11), None)
    assert "Friday, December 11" in fake.calls[0][2]


async def test_a_us_user_with_an_indian_vendor_is_asked(db, make_user, live):
    row, fake = await _ask(db, make_user, live, "Cloudline <billing@cloudline.in>",
                           "Your payment of ₹500 is due by 12/11/2026", None, "America/Los_Angeles")
    assert (row.due_date, row.due_expression) == (date(2026, 11, 12), "2026-12-11")
    assert "Reply 1 for Thu Nov 12, 2 for Fri Dec 11" in fake.calls[0][2]
