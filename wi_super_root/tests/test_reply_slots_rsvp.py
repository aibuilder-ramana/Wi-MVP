"""Reply inside a thread, free slots and invite answers: the pure parts
(what a reply looks like, how free time is worked out, how an invite answer
changes the attendee list). Gmail, Calendar and the database are not used."""
import base64
from datetime import date, datetime, timedelta
from email import message_from_bytes
from zoneinfo import ZoneInfo

from wi_super_root.agent.helpers import _pending_actions as pending
from wi_super_root.agent.tools.calendar_tool import busy_intervals, format_windows, free_windows, with_own_response
from wi_super_root.agent.tools.email_tool import build_message, build_reply

IST = ZoneInfo("Asia/Kolkata")

HEADERS = {
    "From": "Ravi Kumar <ravi@acme.com>",
    "To": "me@x.com, ops@acme.com",
    "Cc": "Asha <asha@acme.com>, ME@x.com",
    "Subject": "Invoice approval",
    "Date": "Mon, 17 Nov 2026 09:00:00 +0530",
    "Message-ID": "<abc@mail.acme.com>",
    "References": "<root@mail.acme.com>",
}


# --- replies ---------------------------------------------------------------------

def test_a_reply_goes_back_to_the_sender_in_the_same_thread():
    p = build_reply(HEADERS, "thread-1", "me@x.com", "Approved.", reply_all=False)
    assert p["to"] == "ravi@acme.com" and p["cc"] == ""
    assert p["subject"] == "Re: Invoice approval"
    assert p["thread_id"] == "thread-1" and p["in_reply_to"] == "<abc@mail.acme.com>"
    assert p["references"] == "<root@mail.acme.com> <abc@mail.acme.com>"
    assert "Ravi Kumar" in p["replying_to"] and "Invoice approval" in p["replying_to"]


def test_reply_all_copies_everyone_else_but_never_the_user():
    p = build_reply(HEADERS, "t", "me@x.com", "Approved.", reply_all=True)
    assert p["cc"] == "ops@acme.com, asha@acme.com"


def test_reply_to_header_wins_and_re_is_not_doubled():
    p = build_reply({**HEADERS, "Reply-To": "billing@acme.com", "Subject": "RE: Invoice"}, "t", "me@x.com", "ok", False)
    assert p["to"] == "billing@acme.com" and p["subject"] == "RE: Invoice"


def test_the_sent_message_carries_the_thread_and_reply_headers():
    message = build_message(build_reply(HEADERS, "thread-1", "me@x.com", "Approved.", reply_all=True))
    assert message["threadId"] == "thread-1"
    mime = message_from_bytes(base64.urlsafe_b64decode(message["raw"]))
    assert mime["In-Reply-To"] == "<abc@mail.acme.com>"
    assert mime["References"] == "<root@mail.acme.com> <abc@mail.acme.com>"
    assert mime["Cc"] == "ops@acme.com, asha@acme.com"
    assert mime.get_payload(decode=True).decode() == "Approved."


def test_a_new_email_is_unchanged():
    message = build_message({"to": "a@b.com", "subject": "Hi", "body": "Hello"})
    assert "threadId" not in message
    mime = message_from_bytes(base64.urlsafe_b64decode(message["raw"]))
    assert mime["To"] == "a@b.com" and mime["In-Reply-To"] is None and mime["Cc"] is None


# --- free slots ------------------------------------------------------------------------

def _timed(start, end, **extra):
    return {"start": {"dateTime": start}, "end": {"dateTime": end}, **extra}


DAY = date(2026, 11, 19)
EARLY = datetime(2026, 11, 18, 8, 0, tzinfo=IST)


def _windows(events, duration=30, now=EARLY, last=DAY):
    return free_windows(busy_intervals(events, IST), DAY, last, IST, 9, 18, timedelta(minutes=duration), now)


def _spans(windows):
    return [(s.strftime("%H:%M"), e.strftime("%H:%M")) for s, e in windows]


def test_free_time_is_the_working_day_minus_meetings():
    events = [
        _timed("2026-11-19T10:00:00+05:30", "2026-11-19T11:00:00+05:30"),
        _timed("2026-11-19T10:30:00+05:30", "2026-11-19T12:00:00+05:30"),  # overlaps the first
        _timed("2026-11-19T15:00:00+05:30", "2026-11-19T15:20:00+05:30"),
    ]
    assert _spans(_windows(events)) == [("09:00", "10:00"), ("12:00", "15:00"), ("15:20", "18:00")]


def test_gaps_shorter_than_the_meeting_are_left_out():
    events = [
        _timed("2026-11-19T09:20:00+05:30", "2026-11-19T12:00:00+05:30"),
        _timed("2026-11-19T12:45:00+05:30", "2026-11-19T18:00:00+05:30"),
    ]
    assert _spans(_windows(events, duration=60)) == []
    assert _spans(_windows(events, duration=30)) == [("12:00", "12:45")]


def test_declined_free_and_cancelled_events_do_not_block():
    events = [
        _timed("2026-11-19T09:00:00+05:30", "2026-11-19T18:00:00+05:30",
               attendees=[{"email": "me@x.com", "self": True, "responseStatus": "declined"}]),
        _timed("2026-11-19T09:00:00+05:30", "2026-11-19T18:00:00+05:30", transparency="transparent"),
        _timed("2026-11-19T09:00:00+05:30", "2026-11-19T18:00:00+05:30", status="cancelled"),
        _timed("2026-11-19T09:00:00+05:30", "2026-11-19T18:00:00+05:30", eventType="workingLocation"),
    ]
    assert _spans(_windows(events)) == [("09:00", "18:00")]


def test_an_all_day_out_of_office_blocks_the_day():
    events = [{"start": {"date": "2026-11-19"}, "end": {"date": "2026-11-20"}, "eventType": "outOfOffice"}]
    assert _windows(events) == []


def test_the_past_is_never_offered():
    now = datetime(2026, 11, 19, 14, 10, tzinfo=IST)
    assert _spans(_windows([], now=now)) == [("14:10", "18:00")]


def test_free_times_read_one_line_per_day():
    windows = _windows([_timed("2026-11-19T12:00:00+05:30", "2026-11-19T13:00:00+05:30")], last=date(2026, 11, 20))
    text = format_windows(windows, "Asia/Kolkata")
    assert text.splitlines() == [
        "Free times (Asia/Kolkata):",
        "- Thu 19 Nov: 09:00-12:00, 13:00-18:00",
        "- Fri 20 Nov: 09:00-18:00",
    ]
    assert format_windows([], "UTC") == "No free time of that length in that range."


# --- invite answers --------------------------------------------------------------------

def test_only_the_users_own_answer_changes():
    attendees = [
        {"email": "boss@acme.com", "organizer": True, "responseStatus": "accepted"},
        {"email": "me@x.com", "self": True, "responseStatus": "needsAction"},
    ]
    out = with_own_response(attendees, "declined")
    assert out[0] == attendees[0]
    assert out[1] == {"email": "me@x.com", "self": True, "responseStatus": "declined"}
    assert with_own_response([{"email": "a@b.com"}], "accepted") is None


def test_an_invite_answer_takes_part_in_the_yes_no_arbitration():
    assert "respond_event" in pending.WRITE_KINDS
    assert "respond_event" in pending.other_write_kinds("send_email")
    assert pending.label_for("respond_event") == "invite reply"


# --- moving only the time ----------------------------------------------------------------

def test_moving_only_the_time_keeps_the_events_own_date_and_length():
    from wi_super_root.agent.tools.calendar_tool import same_day_at

    event = {"start": {"dateTime": "2026-11-20T15:00:00+05:30"}, "end": {"dateTime": "2026-11-20T15:45:00+05:30"}}
    assert same_day_at(event, "16:00") == ("2026-11-20T16:00:00+05:30", "2026-11-20T16:45:00+05:30")
    assert same_day_at(event, " 9:30 ") == ("2026-11-20T09:30:00+05:30", "2026-11-20T10:15:00+05:30")
    assert same_day_at({"start": {"date": "2026-11-20"}, "end": {"date": "2026-11-21"}}, "16:00") is None
    assert same_day_at(event, "4pm") is None and same_day_at(event, "25:00") is None
