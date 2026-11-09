import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from wi_meta import MAX_BUTTON_TITLE_LENGTH, MAX_REPLY_BUTTONS
from wi_nudges import payloads, presentation as p

OCC = str(uuid.uuid4())
NOW = datetime(2026, 10, 29, 15, 0, tzinfo=ZoneInfo("America/Los_Angeles")).astimezone(timezone.utc)


def due(day, hour, minute=0):
    return datetime(2026, 10, day, hour, minute, tzinfo=ZoneInfo("America/Los_Angeles")).astimezone(timezone.utc)


def test_format_when_names_the_day_time_and_zone():
    assert p.format_when(due(30, 15), "America/Los_Angeles", NOW) == "tomorrow at 3:00 PM PDT"
    assert p.format_when(due(29, 17, 30), "America/Los_Angeles", NOW) == "today at 5:30 PM PDT"
    assert p.format_when(due(28, 9), "America/Los_Angeles", NOW) == "yesterday at 9:00 AM PDT"
    assert p.format_when(due(31, 9), "America/Los_Angeles", NOW) == "Sat Oct 31 at 9:00 AM PDT"


def test_format_when_can_leave_the_zone_out():
    assert p.format_when(due(29, 17, 30), "America/Los_Angeles", NOW, zone=False) == "today at 5:30 PM"
    assert p.format_when(due(31, 9), "America/Los_Angeles", NOW, zone=False) == "Sat Oct 31 at 9:00 AM"


def test_format_when_includes_the_year_when_it_differs():
    later = datetime(2027, 1, 5, 9, 0, tzinfo=ZoneInfo("America/Los_Angeles")).astimezone(timezone.utc)
    assert "2027" in p.format_when(later, "America/Los_Angeles", NOW)


def test_noon_and_midnight_use_12_hour_clock():
    assert "12:00 PM" in p.format_when(due(31, 12), "America/Los_Angeles", NOW)
    assert "12:30 AM" in p.format_when(due(31, 0, 30), "America/Los_Angeles", NOW)


@pytest.mark.parametrize("kind,first_title", [("todo", "Done"), ("event", "Got it")])
def test_fire_buttons_follow_the_kind_and_fit_whatsapp_limits(kind, first_title):
    buttons = p.fire_buttons(kind, OCC)
    assert [b.title for b in buttons] == [first_title, "Snooze", "Ask Wi"]
    assert len(buttons) <= MAX_REPLY_BUTTONS
    assert all(len(b.title) <= MAX_BUTTON_TITLE_LENGTH for b in buttons)
    assert all(payloads.decode(b.id) for b in buttons)


@pytest.mark.parametrize("recurring,third", [(False, "Pick a time"), (True, "Skip this one")])
def test_snooze_choices(recurring, third):
    buttons = p.snooze_buttons(OCC, recurring)
    assert [b.title for b in buttons] == ["In 1 hour", "Tomorrow 9 AM", third]
    assert all(len(b.title) <= MAX_BUTTON_TITLE_LENGTH for b in buttons)


def test_private_mode_never_leaks_the_reminder_text():
    secret = "pay the oncologist"
    assert secret not in p.reminder_body(secret, "todo", "private")
    assert secret not in " ".join(p.template_params(secret, "private"))
    assert secret in p.reminder_body(secret, "todo", "detailed")
    assert secret in " ".join(p.template_params(secret, "detailed"))


def test_event_and_todo_wording_differ():
    assert "Reminder" in p.reminder_body("call mom", "todo", "detailed")
    assert "Heads up" in p.reminder_body("dentist", "event", "detailed", "Tue 3:00 PM")


def test_a_snoozed_refire_shows_the_original_due_time():
    assert "(was due today at 9:00 AM)" in p.reminder_body(
        "call mom", "todo", "detailed", "today at 9:00 AM", refire=True)


@pytest.mark.parametrize("raw", [
    "line one\nline two", "tab\there", "a    b", "bell\x07char", "zero​width", "  padded  ",
])
def test_template_params_have_no_newlines_tabs_control_chars_or_space_runs(raw):
    cleaned = p.sanitize_template_param(raw)
    assert "\n" not in cleaned and "\t" not in cleaned
    assert "    " not in cleaned
    assert not any(ord(c) < 32 for c in cleaned)
    assert cleaned == cleaned.strip()


def test_template_params_are_length_limited_and_never_empty():
    assert len(p.sanitize_template_param("x" * 500)) <= p.MAX_TEMPLATE_PARAM
    assert p.sanitize_template_param("\n\n   \t") == "a reminder"


def test_truncation_does_not_split_an_emoji_sequence():
    family = "\U0001f468‍\U0001f469‍\U0001f467"   # ZWJ sequence
    text = "a" * 58 + family + "tail"
    cut = p.truncate(text, 60)
    assert len(cut) <= 60
    assert not cut.rstrip("…").endswith("‍")
    flag = "x" * 58 + "\U0001f44d\U0001f3fd" + "tail"       # emoji + skin-tone modifier
    assert "\U0001f3fd" not in p.truncate(flag, 59) or "\U0001f44d\U0001f3fd" in p.truncate(flag, 59)


def test_created_text_one_time_and_recurring():
    one = p.created_text("call mom", "tomorrow at 3:00 PM PDT", None, [])
    assert one == "Reminder set - I'll remind you about \"call mom\" tomorrow at 3:00 PM PDT."
    rec = p.created_text("send the report", "Fri Oct 30 at 5:00 PM PDT", {"freq": "weekly", "interval": 1, "byday": [4]}, [],
                         ends_text="Thu Dec 31")
    assert "every Friday" in rec and "starting Fri Oct 30" in rec and "ends Thu Dec 31" in rec


def test_created_text_states_assumptions_and_timezone_source():
    text = p.created_text("x", "tomorrow", None, ["9:00 AM by default"], timezone_note="Using Pacific time from your calendar.")
    assert "(9:00 AM by default)" in text and text.endswith("Using Pacific time from your calendar.")


def test_list_text_numbers_items_and_counts_overflow():
    items = [{"title": f"item {i}", "line": "tomorrow"} for i in range(1, 4)]
    text = p.list_text(items, total=8)
    assert text.startswith("You have 8 reminders:") and "1. item 1\n   tomorrow" in text and "...and 5 more." in text
    assert 'Reply "done 1", "cancel 2" or "move 1 to 5pm".' in text
    assert "no open reminders" in p.list_text([], 0)


def test_a_single_reminder_list_asks_for_no_number():
    text = p.list_text([{"title": "payment", "line": "Today at 7:06 PM"}], total=1)
    assert text == ("You have 1 reminder:\n\n1. payment\n   Today at 7:06 PM\n\n"
                    'Reply "done", "cancel" or "move to 5pm".')


def test_a_longer_list_keeps_numbered_examples_that_exist():
    items = [{"title": f"item {i}", "line": "tomorrow"} for i in (1, 2)]
    assert 'Reply "done 1", "cancel 2" or "move 1 to 5pm".' in p.list_text(items, total=2)
