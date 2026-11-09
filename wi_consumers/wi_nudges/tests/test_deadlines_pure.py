"""The pure parts of deadline suggestions: reading dates, planning the
reminder time, telling one bill from another, copy and the prefilter."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from wi_nudges.config import NudgesConfig
from wi_nudges.deadlines import dates, detect, fingerprint, texts
from wi_nudges.deadlines.plan import plan_reminder

CFG = NudgesConfig()
REF = date(2026, 11, 1)


# ------------------------------------------------------------------ dates

@pytest.mark.parametrize("text,expected", [
    ("Your payment is due by November 14, 2026", date(2026, 11, 14)),
    ("due Nov. 14th, 2026", date(2026, 11, 14)),
    ("pay by 14 Nov 2026", date(2026, 11, 14)),
    ("due the 14th of November 2026", date(2026, 11, 14)),
    ("due 2026-11-14", date(2026, 11, 14)),
    ("due 11/14/2026", date(2026, 11, 14)),
    ("due 11/14/26", date(2026, 11, 14)),
    ("due 14/11/2026", date(2026, 11, 14)),
    ("due Saturday, November 14", date(2026, 11, 14)),     # no year: taken from the email date
    ("due 11/14", date(2026, 11, 14)),
    ("due Sept 5, 2026", date(2026, 9, 5)),
    ("due 3/3/2026", date(2026, 3, 3)),                   # same both ways: not ambiguous
])
def test_dates_are_read_in_the_ways_emails_write_them(text, expected):
    assert expected in dates.find_dates(text, REF).dates


def test_a_missing_year_rolls_to_next_year_for_a_date_well_behind_the_email():
    assert date(2027, 1, 5) in dates.find_dates("due January 5", REF).dates


def test_an_ambiguous_numeric_date_is_reported_and_never_guessed():
    found = dates.find_dates("due 03/04/2026", REF)
    assert found.ambiguous and found.dates == set()


def test_impossible_dates_are_ignored():
    assert dates.find_dates("due February 30, 2026 or 2026-13-45", REF).dates == set()


def test_march_2026_is_not_march_20():
    assert dates.find_dates("renews in March 2026", REF).dates == set()


@pytest.mark.parametrize("evidence,due,ok", [
    ("Your payment of $84.20 is due by November 14, 2026", date(2026, 11, 14), True),
    ("Payment due: 11/14/2026", date(2026, 11, 14), True),
    ("Statement date November 14, 2026", date(2026, 11, 14), False),         # a date, but no deadline cue
    ("Your payment is due by November 15, 2026", date(2026, 11, 14), False),  # quote says another day
    ("Pay by 03/04/2026", date(2026, 4, 3), False),                           # ambiguous
    ("Please pay soon", date(2026, 11, 14), False),
])
def test_a_quote_supports_a_date_only_when_it_states_a_deadline_containing_it(evidence, due, ok):
    assert dates.quote_supports(evidence, due, REF) is ok


def test_payment_dues_is_grounded_as_a_deadline_statement():
    assert dates.quote_supports(
        "Payment dues for $1 on November 14, 2026", date(2026, 11, 14), REF,
    )


# ------------------------------------------------------------------- plan

def utc(y, m, d, h=0, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=timezone.utc)


def local_to_utc(tz, y, m, d, h, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=ZoneInfo(tz)).astimezone(timezone.utc)


PT = "America/Los_Angeles"


def test_due_in_a_week_reminds_the_day_before_at_nine():
    plan = plan_reminder(date(2026, 11, 14), local_to_utc(PT, 2026, 11, 3, 10), PT, CFG)
    assert plan.style == "morning" and plan.remind_at == local_to_utc(PT, 2026, 11, 13, 9)
    assert plan.remind_local == datetime(2026, 11, 13, 9, 0)


def test_due_the_day_after_tomorrow_still_gets_the_morning_slot():
    plan = plan_reminder(date(2026, 11, 5), local_to_utc(PT, 2026, 11, 3, 20), PT, CFG)
    assert plan.style == "morning" and plan.remind_local == datetime(2026, 11, 4, 9, 0)


def test_due_tomorrow_before_nine_still_gets_the_nine_oclock_slot_today():
    plan = plan_reminder(date(2026, 11, 4), local_to_utc(PT, 2026, 11, 3, 7), PT, CFG)
    assert plan.style == "morning" and plan.remind_local == datetime(2026, 11, 3, 9, 0)


def test_due_tomorrow_after_nine_gets_this_evening_at_six():
    plan = plan_reminder(date(2026, 11, 4), local_to_utc(PT, 2026, 11, 3, 11), PT, CFG)
    assert plan.style == "evening" and plan.remind_local == datetime(2026, 11, 3, 18, 0)


def test_due_tomorrow_and_already_past_six_gets_thirty_minutes_from_now():
    plan = plan_reminder(date(2026, 11, 4), local_to_utc(PT, 2026, 11, 3, 19, 10), PT, CFG)
    assert plan.style == "evening" and plan.remind_local == datetime(2026, 11, 3, 19, 40)


def test_the_evening_slot_never_rolls_past_midnight():
    # 11:35 PM + 30 minutes is 00:05 TOMORROW - a clock time that "is before 8:30 PM" but is not this evening.
    assert plan_reminder(date(2026, 11, 4), local_to_utc(PT, 2026, 11, 3, 23, 35), PT, CFG) is None


def test_the_evening_reminder_is_never_later_than_eight_thirty():
    assert plan_reminder(date(2026, 11, 4), local_to_utc(PT, 2026, 11, 3, 20, 0), PT, CFG).remind_local == datetime(2026, 11, 3, 20, 30)
    assert plan_reminder(date(2026, 11, 4), local_to_utc(PT, 2026, 11, 3, 20, 1), PT, CFG) is None
    assert plan_reminder(date(2026, 11, 4), local_to_utc(PT, 2026, 11, 3, 22, 30), PT, CFG) is None


@pytest.mark.parametrize("due", [date(2026, 11, 3), date(2026, 11, 2), date(2026, 10, 1)])
def test_due_today_or_past_gets_nothing(due):
    assert plan_reminder(due, local_to_utc(PT, 2026, 11, 3, 8), PT, CFG) is None


def test_the_users_zone_decides_today_not_the_servers():
    now = utc(2026, 11, 4, 3, 30)        # still Nov 3 (7:30 PM) in Pacific, already Nov 4 in UTC
    assert plan_reminder(date(2026, 11, 4), now, PT, CFG).style == "evening"
    assert plan_reminder(date(2026, 11, 4), now, "UTC", CFG) is None


def test_the_reminder_lands_on_wall_clock_nine_across_a_dst_change():
    # US clocks go back on Nov 1, 2026: the day before Nov 2 is Nov 1 (fall-back day).
    plan = plan_reminder(date(2026, 11, 2), local_to_utc(PT, 2026, 10, 30, 10), PT, CFG)
    assert plan.remind_local == datetime(2026, 11, 1, 9, 0)
    assert plan.remind_at == datetime(2026, 11, 1, 9, 0, tzinfo=ZoneInfo(PT)).astimezone(timezone.utc)
    spring = plan_reminder(date(2027, 3, 15), local_to_utc(PT, 2027, 3, 1, 10), PT, CFG)
    assert spring.remind_at == local_to_utc(PT, 2027, 3, 14, 9)        # Mar 14 2027 is the spring-forward day


def test_a_slot_less_than_the_minimum_lead_away_falls_to_the_evening_rule():
    plan = plan_reminder(date(2026, 11, 4), local_to_utc(PT, 2026, 11, 3, 8, 50), PT, CFG)
    assert plan.style == "evening"


# ------------------------------------------------------------ fingerprint

@pytest.mark.parametrize("header,domain", [
    ("Acme Electric <billing@acme-electric.com>", "acme-electric.com"),
    ("billing@mail.acme.com", "acme.com"),
    ("Bank <alerts@statements.mybank.co.uk>", "mybank.co.uk"),
    ("noreply@a.b.example.com.au", "example.com.au"),
    ("not an address", None),
    ("", None),
])
def test_the_sender_is_the_registrable_domain(header, domain):
    assert fingerprint.sender_domain(header) == domain


def test_subdomains_of_one_sender_are_one_sender():
    assert fingerprint.sender_domain("a@billing.acme.com") == fingerprint.sender_domain("b@mail.acme.com")


@pytest.mark.parametrize("raw,norm", [
    ("$84.20", "USD 84.20"), ("USD 1,234.5", "USD 1234.50"), ("€12", "EUR 12.00"), ("12 EUR", "EUR 12.00"),
    ("£9.99", "GBP 9.99"), ("84.2", "84.20"), ("about $9", "USD 9.00"), ("US$5", "USD 5.00"), ("C$7.5", "CAD 7.50"),
    ("N/A", None), ("", None), (None, None),
])
def test_amounts_are_normalized_with_their_currency(raw, norm):
    assert fingerprint.normalize_amount(raw) == norm


@pytest.mark.parametrize("raw,ref", [
    ("account ending 4417", "4417"), ("xxxx-xxxx-xxxx-4417", "4417"), ("Acct #123456789", "6789"),
    ("INV-77", "inv77"), ("", None), (None, None),
])
def test_account_references_keep_the_last_four_digits(raw, ref):
    assert fingerprint.normalize_account_ref(raw) == ref


def same(a, b, same_thread=False):
    return fingerprint.same_deadline(*a, *b, same_thread=same_thread)


BILL = ("acme.com", date(2026, 11, 14), "USD 84.20", "4417")
BARE = ("acme.com", date(2026, 11, 14), None, None)


def test_the_same_bill_matches_itself_and_an_email_that_adds_or_repeats_identifiers():
    assert same(BILL, BILL)
    assert same(BILL, ("acme.com", date(2026, 11, 14), "USD 84.20", None))        # amount matches, account just not repeated
    assert same(("acme.com", date(2026, 11, 14), "USD 84.20", None), BILL)
    assert same(BILL, ("acme.com", date(2026, 11, 14), "84.20", "4417"))          # currency unstated on one side
    assert same(BARE, BARE)                                                       # two generic reminders, nothing to tell them apart


def test_an_email_that_states_nothing_is_not_assumed_to_be_a_bill_that_stated_something():
    assert not same(BILL, BARE) and not same(BARE, BILL)
    assert not same(("acme.com", date(2026, 11, 14), "USD 84.20", None), BARE)
    assert not same(("acme.com", date(2026, 11, 14), None, "1111"), BARE)         # account 1111 vs a bill with no account at all


def test_the_same_gmail_thread_ties_a_sparse_reminder_to_the_original_but_never_overrides_a_conflict():
    assert same(BILL, BARE, same_thread=True) and same(BARE, BILL, same_thread=True)
    assert not same(BILL, ("acme.com", date(2026, 11, 14), "USD 61.05", "4417"), same_thread=True)
    assert not same(BILL, ("acme.com", date(2026, 12, 1), "USD 84.20", "4417"), same_thread=True)    # a moved date is a new question


def test_different_amounts_currencies_accounts_dates_or_senders_are_different_bills():
    assert not same(BILL, ("acme.com", date(2026, 11, 14), "USD 61.05", "4417"))      # electricity vs gas
    assert not same(BILL, ("acme.com", date(2026, 11, 14), "EUR 84.20", "4417"))      # $100 vs EUR 100
    assert not same(BILL, ("acme.com", date(2026, 11, 14), "USD 84.20", "9921"))      # two cards
    assert not same(BILL, ("acme.com", date(2026, 11, 15), "USD 84.20", "4417"))      # one day apart is NOT the same
    assert not same(BILL, ("other.com", date(2026, 11, 14), "USD 84.20", "4417"))
    assert not same((None, date(2026, 11, 14), None, None), (None, date(2026, 11, 14), None, None))


def test_the_deadline_key_is_stable_and_sensitive_to_every_part():
    base = fingerprint.deadline_key("acme.com", date(2026, 11, 14), "84.20", "4417")
    assert base == fingerprint.deadline_key("acme.com", date(2026, 11, 14), "84.20", "4417")
    assert len({base,
                fingerprint.deadline_key("acme.com", date(2026, 11, 15), "84.20", "4417"),
                fingerprint.deadline_key("acme.com", date(2026, 11, 14), "84.21", "4417"),
                fingerprint.deadline_key("acme.com", date(2026, 11, 14), "84.20", "4418"),
                fingerprint.deadline_key("other.com", date(2026, 11, 14), "84.20", "4417")}) == 5


# ----------------------------------------------------------------- prefilter

def test_the_prefilter_needs_both_a_deadline_word_and_a_date():
    assert detect.looks_like_deadline("Your payment is due by November 14, 2026", REF)
    assert detect.looks_like_deadline("Pay before 11/14", REF)
    assert not detect.looks_like_deadline("Weekly newsletter: top stories of November 14, 2026", REF)
    assert not detect.looks_like_deadline("Your payment is due soon, please pay", REF)
    assert not detect.looks_like_deadline("", REF)


@pytest.mark.parametrize("text", [
    "Payment dues for $1 on November 14, 2026",              # the inflection that was missed in production
    "Amount owed: $40, please settle by Nov 14, 2026",
    "Outstanding balance of $12 as of November 14, 2026",
    "Your plan renewed on November 14, 2026 and expires Dec 1, 2026",
    "Last date to apply: 14 November 2026",
    "भुगतान की अंतिम तिथि 14 November 2026",                    # Hindi cue (the date parser reads English month names only)
    "बकाया राशि 14 November 2026 तक जमा करें",                  # Hindi: pay outstanding amount by
])
def test_the_prefilter_reads_inflections_and_hindi_deadline_words(text):
    assert detect.looks_like_deadline(text, REF), text


@pytest.mark.parametrize("text", [
    "Top stories of November 14, 2026. Read more online.",
    "Your order shipped November 14, 2026",
    "Statement date November 14, 2026",
    "Happy birthday! The party was on November 14, 2026",
])
def test_dates_in_ordinary_mail_still_stop_at_the_free_prefilter(text):
    assert not detect.looks_like_deadline(text, REF), text


def test_the_inflection_fix_does_not_match_inside_other_words():
    assert not dates.has_deadline_cue("A reproduced the produce list dated Nov 14, 2026")
    assert not dates.has_deadline_cue("Fall residue, Nov 14 2026")


def test_an_ambiguous_date_still_reaches_the_model_so_it_can_be_counted_and_rejected():
    assert detect.looks_like_deadline("Payment due 03/04/2026", REF)


# --------------------------------------------------------------------- copy

def test_the_question_names_only_the_kind_and_the_dates():
    plan = plan_reminder(date(2026, 11, 14), local_to_utc(PT, 2026, 11, 3, 10), PT, CFG)
    text = texts.question("payment", date(2026, 11, 14), plan)
    assert text == (
        "An email says you have a payment due Saturday, November 14. Want a reminder on Friday, November 13 at 9:00 AM? "
        "Reply YES or NO, or DETAILS to see what it is about."
    )
    assert texts.question("other", date(2026, 11, 14), plan).startswith("An email says you have a deadline on Saturday, November 14.")


def test_the_evening_wording():
    plan = plan_reminder(date(2026, 11, 4), local_to_utc(PT, 2026, 11, 3, 11), PT, CFG)
    assert "Want a reminder this evening at 6:00 PM?" in texts.question("payment", date(2026, 11, 4), plan)


def test_template_variables_never_carry_a_payee_amount_or_account():
    plan = plan_reminder(date(2026, 11, 14), local_to_utc(PT, 2026, 11, 3, 10), PT, CFG)
    assert texts.template_params("payment", date(2026, 11, 14), plan) == [
        "a payment due Saturday, November 14", "on Friday, November 13 at 9:00 AM",
    ]


def test_details_names_the_sender_the_date_received_and_the_quote():
    plan = plan_reminder(date(2026, 11, 14), local_to_utc(PT, 2026, 11, 3, 10), PT, CFG)
    text = texts.details("Acme Electric", datetime(2026, 11, 1, 15, tzinfo=timezone.utc),
                         "Your payment of $84.20 is due by November 14, 2026", plan)
    assert text.startswith("This came from an Acme Electric email received Nov 1. It says: \"Your payment of $84.20")
    assert text.endswith("Want a reminder on Friday, November 13 at 9:00 AM? Reply YES or NO.")


def test_the_stored_reminder_title_is_built_from_the_sender_not_from_model_text():
    assert texts.reminder_title("payment", "Acme Electric", "$84.20", date(2026, 11, 14)) == "Payment to Acme Electric ($84.20), due Sat Nov 14"
    assert texts.reminder_title("other", "Lincoln School", None, date(2026, 11, 13)) == "Deadline from Lincoln School, due Fri Nov 13"
    assert texts.reminder_title("payment", None, None, date(2026, 11, 14)) == "Payment, due Sat Nov 14"
    assert len(texts.reminder_title("payment", "x" * 200, None, date(2026, 11, 14))) < 90


# ----------------------------------------------------------------- the flags

def _flags(**kw):
    from wi_common.config import FeatureFlags
    return FeatureFlags(**kw)


def test_the_deadlines_flag_needs_the_plumbing_the_flag_and_a_listed_number():
    on = dict(nudges_plumbing_enabled=True, nudges_deadlines_enabled=True, nudges_allowlist="+1 (415) 555-0123, 16509247693")
    assert _flags(**on).nudges_deadlines_enabled_for("14155550123")
    assert _flags(**on).nudges_deadlines_enabled_for("+16509247693")
    assert not _flags(**{**on, "nudges_plumbing_enabled": False}).nudges_deadlines_enabled_for("14155550123")
    assert not _flags(**{**on, "nudges_deadlines_enabled": False}).nudges_deadlines_enabled_for("14155550123")
    assert not _flags(**on).nudges_deadlines_enabled_for("19998887777")


def test_an_empty_allowlist_or_a_missing_number_never_matches_anyone():
    base = dict(nudges_plumbing_enabled=True, nudges_deadlines_enabled=True)
    assert not _flags(**base, nudges_allowlist="").nudges_deadlines_enabled_for("14155550123")
    assert not _flags(**base, nudges_allowlist="14155550123").nudges_deadlines_enabled_for("")
    assert not _flags(**base, nudges_allowlist=" , ").nudges_deadlines_enabled_for("")


def test_everything_defaults_off():
    flags = _flags()
    assert (flags.nudges_deadlines_enabled, flags.nudges_deadlines_send_enabled, flags.nudges_allowlist) == (False, False, "")
    assert not flags.nudges_deadlines_enabled_for("14155550123")
