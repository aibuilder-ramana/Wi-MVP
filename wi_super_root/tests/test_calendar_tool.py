"""calendar_tool.py's read, create, update and delete flows, each through its
draft -> confirm / cancel handshake. Google Calendar is a fake that records
every call; the pending-action store and DB session are faked. (Free slots and
invite replies are in test_reply_slots_rsvp.py.)"""
import inspect
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

from wi_common.db.models import PendingActionStatus
from wi_super_root.agent.tools.google import calendar_tool as cal
from wi_super_root.agent.waiting import drafts as drafts_tools

USER = uuid.uuid4()
CONFIG = {"configurable": {"user_id": USER}}


class _Call:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


class FakeCalendar:
    """events().list/insert/patch/delete(...).execute(), recording each call."""

    def __init__(self, items=()):
        self.items = list(items)
        self.pages: list[list[dict]] | None = None   # set to page events.list results
        self.time_zone = "Asia/Kolkata"
        self.calls: list[tuple[str, dict]] = []

    def events(self):
        return self

    def list(self, **kwargs):
        self.calls.append(("list", kwargs))
        if self.pages is None:
            return _Call({"items": self.items, "timeZone": self.time_zone})
        index = int(kwargs.get("pageToken") or 0)
        page = {"items": self.pages[index], "timeZone": self.time_zone}
        if index + 1 < len(self.pages):
            page["nextPageToken"] = str(index + 1)
        return _Call(page)

    def get(self, **kwargs):
        self.calls.append(("get", kwargs))
        return _Call(next(e for e in self.items if e["id"] == kwargs["eventId"]))

    def insert(self, **kwargs):
        self.calls.append(("insert", kwargs))
        return _Call({"id": "new-event"})

    def patch(self, **kwargs):
        self.calls.append(("patch", kwargs))
        return _Call({"id": kwargs["eventId"], "summary": kwargs["body"].get("summary", "Standup")})

    def delete(self, **kwargs):
        self.calls.append(("delete", kwargs))
        return _Call(None)


EVENT = {"id": "ev1", "summary": "Standup",
         "start": {"dateTime": "2026-11-20T09:00:00+05:30"}, "end": {"dateTime": "2026-11-20T09:30:00+05:30"}}


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(calendar=FakeCalendar([EVENT]), connected=True, drafts=[], pending=None, commits=0)

    connection = SimpleNamespace(google_email="me@x.test")

    async def authed_service(_user, _api, _version, account="", *, sending=False):
        return (state.calendar, connection) if state.connected else (None, None)

    async def authed_services(_user, _api, _version):
        return ([(state.calendar, connection)], None) if state.connected else ([], None)

    async def account_to_use(_user, wanted):
        return "", None

    async def not_connected(_user, _connection):
        return "Connect Google first.", None

    async def create_pending_action(user_id, kind, payload, ttl):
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

    monkeypatch.setattr(cal, "authed_service", authed_service)
    monkeypatch.setattr(cal, "authed_services", authed_services)
    monkeypatch.setattr(cal, "account_to_use", account_to_use)
    monkeypatch.setattr(cal, "not_connected_message", not_connected)
    monkeypatch.setattr(cal, "create_pending_action", create_pending_action)
    monkeypatch.setattr(drafts_tools.pending, "choose", resolve_pending)
    async def claim(_session, action):      # the row lock needs Postgres (test_exactly_once_db.py)
        return action

    monkeypatch.setattr(drafts_tools.pending, "claim", claim)
    monkeypatch.setattr(cal.db_manager, "session", session)
    return state


def _pending(kind, payload):
    return SimpleNamespace(kind=kind, payload=payload, status=PendingActionStatus.PENDING, executed_result=None)


async def run(tool, **kwargs):
    fn = getattr(tool, "coroutine", tool)                       # a tool, or drafts.carry_out / cancel
    if "state" in inspect.signature(fn).parameters:   # tools that may ask for details (clarify/missing_details.py)
        kwargs.setdefault("state", {"messages": []})
    return await fn(config=CONFIG, **kwargs)


# --- reading ------------------------------------------------------------------------

async def test_upcoming_events_are_listed_live(world):
    world.calendar.items = [EVENT, {"summary": "Holiday", "start": {"date": "2026-11-25"}}, {}]
    text, _ = await run(cal.get_upcoming_events, max_results=3)
    assert text.splitlines()[1:-1] == [
        "- Standup, Fri 20 Nov, 9:00-9:30 AM", "- Holiday, Wed 25 Nov (all day)", "- (no title), ?",
    ]
    assert text.startswith("<<untrusted calendar events") and text.endswith("<<end of untrusted calendar events>>")
    _, query = world.calendar.calls[0]
    assert query["maxResults"] == 3 and query["singleEvents"] is True and query["orderBy"] == "startTime"


async def test_no_upcoming_events(world):
    world.calendar.items = []
    assert (await run(cal.get_upcoming_events))[0] == "No upcoming events found."


@pytest.mark.parametrize("tool", [cal.get_upcoming_events, cal.draft_delete_event])
async def test_every_live_tool_asks_to_connect_google_first(world, tool):
    world.connected = False
    kwargs = {"event_query": "standup"} if tool is cal.draft_delete_event else {}
    assert (await run(tool, **kwargs))[0] == "Connect Google first."


# --- create -------------------------------------------------------------------------

async def test_without_google_an_event_is_the_connect_prompt_not_a_draft(world, monkeypatch):
    """Live 2026-12-16: no Google, yet a draft - asked to connect first now."""
    async def prompt(_user_id):
        return "Connect your Google account so Wi can read your email and calendar.", {"kind": "connect_prompt"}

    monkeypatch.setattr(cal, "connect_first", prompt)
    text, _ = await run(cal.draft_create_event, summary="Lunch", start_iso="2026-11-20T13:00:00+05:30",
                        when_said="20 Nov at 1pm", state={"messages": [HumanMessage("lunch on 20 Nov at 1pm")]},
                        end_iso="2026-11-20T14:00:00+05:30")
    assert text.startswith("Connect your Google account") and world.drafts == []


async def test_drafting_an_event_creates_nothing_yet(world):
    text, _ = await run(cal.draft_create_event, summary="Lunch", start_iso="2026-11-20T13:00:00+05:30",
                        when_said="20 Nov at 1pm", state={"messages": [HumanMessage("lunch on 20 Nov at 1pm")]},
                     end_iso="2026-11-20T14:00:00+05:30", attendees=["a@example.test"], location="Cafe")
    assert "Draft ready - Lunch, Fri 20 Nov, 1:00-2:00 PM, inviting a@example.test (they get an email invite)" in text
    assert "Create it?" in text
    assert world.drafts == [("create_event", {"summary": "Lunch", "start_iso": "2026-11-20T13:00:00+05:30",
                                              "end_iso": "2026-11-20T14:00:00+05:30", "attendees": ["a@example.test"],
                                              "location": "Cafe"})]
    assert world.calendar.calls == []


@pytest.mark.parametrize(("start", "end", "error"), [
    ("tomorrow at 1", "2026-11-20T14:00:00Z", "valid ISO 8601"),
    ("2026-11-20T13:00:00", "2026-11-20T14:00:00Z", "UTC offset"),   # naive start
    ("2026-11-20T13:00:00Z", "2026-11-20T14:00:00", "UTC offset"),   # naive end
])
async def test_a_draft_with_a_bad_time_is_refused(world, start, end, error):
    text, _ = await run(cal.draft_create_event, summary="Lunch", start_iso=start, end_iso=end, when_said="at 1",
                        state={"messages": [HumanMessage("lunch at 1")]})
    assert error in text and world.drafts == []


async def test_confirming_creates_the_event_with_attendees(world):
    world.pending = _pending("create_event", {"summary": "Lunch", "start_iso": "S", "end_iso": "E",
                                              "attendees": ["a@example.test"], "location": "Cafe"})
    text, _ = await run(drafts_tools.carry_out)

    assert text == "Created the event: Lunch and sent the invite to a@example.test."
    name, call = world.calendar.calls[0]
    assert name == "insert" and call["calendarId"] == "primary" and call["sendUpdates"] == "all"
    assert call["body"] == {"summary": "Lunch", "start": {"dateTime": "S"}, "end": {"dateTime": "E"},
                            "location": "Cafe", "attendees": [{"email": "a@example.test"}]}
    assert world.pending.status == PendingActionStatus.EXECUTED
    assert world.pending.executed_result == {"event_id": "new-event"} and world.commits == 1


async def test_confirming_without_attendees_sends_none(world):
    world.pending = _pending("create_event", {"summary": "Focus", "start_iso": "S", "end_iso": "E"})
    await run(drafts_tools.carry_out)
    assert "attendees" not in world.calendar.calls[0][1]["body"]


@pytest.mark.parametrize("tool", [drafts_tools.carry_out, drafts_tools.carry_out, drafts_tools.carry_out])
async def test_confirming_with_nothing_pending_changes_nothing(world, tool):
    world.pending = "There's no pending draft to confirm."
    text, _ = await run(tool)
    assert text == "There's no pending draft to confirm."
    assert world.calendar.calls == [] and world.commits == 0


@pytest.mark.parametrize(("tool", "kind"), [
    (drafts_tools.carry_out, "create_event"),
    (drafts_tools.carry_out, "update_event"),
    (drafts_tools.carry_out, "delete_event"),
])
async def test_confirming_after_google_was_disconnected_asks_to_reconnect(world, tool, kind):
    world.pending = _pending(kind, {"summary": "x", "event_id": "ev1", "changes": {}})
    world.connected = False
    assert (await run(tool))[0] == "Connect Google first."
    assert world.pending.status == PendingActionStatus.PENDING


@pytest.mark.parametrize(("tool", "kind", "message"), [
    (drafts_tools.cancel, "create_event", "Cancelled - the event was not created."),
    (drafts_tools.cancel, "update_event", "Cancelled - the event was not changed."),
    (drafts_tools.cancel, "delete_event", "Cancelled - the event was not deleted."),
])
async def test_cancelling_a_draft(world, tool, kind, message):
    world.pending = _pending(kind, {})
    assert (await run(tool))[0] == message
    assert world.pending.status == PendingActionStatus.CANCELLED and world.commits == 1
    assert world.calendar.calls == []


@pytest.mark.parametrize("tool", [drafts_tools.cancel, drafts_tools.cancel, drafts_tools.cancel])
async def test_cancelling_with_nothing_pending(world, tool):
    world.pending = "Nothing to cancel."
    assert (await run(tool))[0] == "Nothing to cancel." and world.commits == 0


# --- finding one event ----------------------------------------------------------------

@pytest.mark.parametrize(("items", "expected"), [
    ([], "Couldn't find an upcoming event matching \"standup\""),
    ([EVENT, EVENT], "More than one upcoming event matches \"standup\""),
])
async def test_an_event_must_match_exactly_once(world, items, expected):
    world.calendar.items = items
    text, _ = await run(cal.draft_delete_event, event_query="standup")
    assert text.startswith(expected) and world.drafts == []


# --- update -------------------------------------------------------------------------

async def test_moving_only_the_time_keeps_the_date_and_length(world):
    text, _ = await run(cal.draft_update_event, event_query="standup", new_start_time="10:30")

    kind, payload = world.drafts[0]
    assert kind == "update_event" and payload["event_id"] == "ev1"
    assert payload["changes"]["start_iso"] == "2026-11-20T10:30:00+05:30"
    assert payload["changes"]["end_iso"] == "2026-11-20T11:00:00+05:30"
    assert "start to Fri 20 Nov, 10:30 AM" in text
    _, query = world.calendar.calls[0]
    assert query["q"] == "standup" and query["maxResults"] == 5


async def test_renaming_and_moving_location(world):
    text, _ = await run(cal.draft_update_event, event_query="standup", new_summary="Sync", new_location="Room 2")
    payload = world.drafts[0][1]
    assert payload["summary"] == "Sync" and payload["start_iso"] == EVENT["start"]["dateTime"]
    assert payload["changes"] == {"summary": "Sync", "start_iso": None, "end_iso": None, "location": "Room 2"}
    assert 'title to "Sync"' in text and 'location to "Room 2"' in text


async def test_a_draft_with_no_changes_says_so(world):
    text, _ = await run(cal.draft_update_event, event_query="standup")
    assert "no changes given" in text


@pytest.mark.parametrize(("kwargs", "error"), [
    ({"new_start_iso": "soon"}, "new_start_iso must be a valid ISO 8601"),
    ({"new_end_iso": "2026-11-20T10:00:00"}, "new_end_iso must include a UTC offset"),
    ({"new_start_time": "half past ten"}, "new_start_time must be HH:MM"),
])
async def test_a_bad_update_is_refused(world, kwargs, error):
    text, _ = await run(cal.draft_update_event, event_query="standup", **kwargs)
    assert error in text and world.drafts == []


async def test_an_all_day_event_cannot_be_moved_by_time(world):
    world.calendar.items = [{"id": "h", "summary": "Holiday", "start": {"date": "2026-11-25"}, "end": {"date": "2026-11-26"}}]
    text, _ = await run(cal.draft_update_event, event_query="holiday", new_start_time="10:00")
    assert "only works for an event with a set time" in text


async def test_confirming_an_update_patches_only_what_changed(world):
    world.pending = _pending("update_event", {"event_id": "ev1", "summary": "Standup", "changes": {
        "summary": None, "start_iso": "S2", "end_iso": "E2", "location": "Room 2"}})
    text, _ = await run(drafts_tools.carry_out)

    name, call = world.calendar.calls[0]
    assert name == "patch" and call["eventId"] == "ev1"
    assert call["body"] == {"start": {"dateTime": "S2"}, "end": {"dateTime": "E2"}, "location": "Room 2"}
    assert text == "Updated the event: Standup." and world.pending.status == PendingActionStatus.EXECUTED


# --- delete -------------------------------------------------------------------------

async def test_drafting_a_delete_deletes_nothing_yet(world):
    text, _ = await run(cal.draft_delete_event, event_query="standup")
    assert text.startswith('Found "Standup", Fri 20 Nov, 9:00-9:30 AM.') and text.endswith("Delete it?")
    assert world.drafts[0] == ("delete_event", {"event_id": "ev1", "summary": "Standup",
                                                "start_iso": EVENT["start"]["dateTime"], "end_iso": EVENT["end"]["dateTime"]})
    assert [name for name, _ in world.calendar.calls] == ["list"]


async def test_confirming_a_delete_deletes_that_event(world):
    world.pending = _pending("delete_event", {"event_id": "ev1", "summary": "Standup"})
    text, _ = await run(drafts_tools.carry_out)
    assert world.calendar.calls == [("delete", {"calendarId": "primary", "eventId": "ev1"})]
    assert text == "Deleted the event: Standup." and world.pending.executed_result == {"event_id": "ev1"}


# --- same_day_at ----------------------------------------------------------------------

@pytest.mark.parametrize(("event", "hhmm", "expected"), [
    (EVENT, "16:00", ("2026-11-20T16:00:00+05:30", "2026-11-20T16:30:00+05:30")),
    ({"start": {"dateTime": "2026-11-20T09:00:00Z"}, "end": {"dateTime": "2026-11-20T10:15:00Z"}}, " 7:05 ",
     ("2026-11-20T07:05:00+00:00", "2026-11-20T08:20:00+00:00")),
    (EVENT, "25:00", None),
    (EVENT, "10", None),
    ({"start": {"date": "2026-11-20"}}, "10:00", None),
    ({}, "10:00", None),
])
def test_same_day_at(event, hhmm, expected):
    assert cal.same_day_at(event, hhmm) == expected


# --- free slots (the tool; the slot maths is in test_reply_slots_rsvp.py) -----------

MONDAY = "2030-01-07"   # far enough ahead that "now" never trims the day


@pytest.fixture
def no_stored_zone(monkeypatch):
    async def stored(_user):
        return None
    monkeypatch.setattr(cal, "stored_timezone", stored)


async def test_free_slots_reads_every_page_in_the_users_zone(world, monkeypatch):
    async def stored(_user):
        return "Europe/London"
    monkeypatch.setattr(cal, "stored_timezone", stored)
    world.calendar.pages = [
        [{"start": {"dateTime": "2030-01-07T09:00:00+00:00"}, "end": {"dateTime": "2030-01-07T12:00:00+00:00"}}],
        [{"start": {"dateTime": "2030-01-07T13:00:00+00:00"}, "end": {"dateTime": "2030-01-07T17:00:00+00:00"}}],
    ]
    text, _ = await run(cal.find_free_slots, start_date=MONDAY, end_date=MONDAY, duration_minutes=60)

    assert text == "Free times (Europe/London):\n- Mon 07 Jan: 12:00-13:00, 17:00-18:00"
    lists = [c for name, c in world.calendar.calls if name == "list"]
    assert [c.get("pageToken") for c in lists] == [None, "1"]           # both pages, no zone probe
    assert lists[0]["timeMin"] == "2030-01-07T00:00:00+00:00" and lists[0]["timeMax"] == "2030-01-08T00:00:00+00:00"


async def test_free_slots_falls_back_to_the_calendars_zone(world, no_stored_zone):
    world.calendar.items = []
    text, _ = await run(cal.find_free_slots, start_date=MONDAY, end_date=MONDAY)
    assert text.startswith("Free times (Asia/Kolkata):") and "09:00-18:00" in text
    assert world.calendar.calls[0][1] == {"calendarId": "primary", "maxResults": 1}   # the zone probe


async def test_free_slots_uses_utc_for_an_unknown_zone(world, no_stored_zone):
    world.calendar.items, world.calendar.time_zone = [], "Mars/Olympus"
    assert (await run(cal.find_free_slots, start_date=MONDAY, end_date=MONDAY))[0].startswith("Free times (UTC):")


async def test_free_slots_accepts_dates_in_either_order_and_caps_at_two_weeks(world, no_stored_zone):
    world.calendar.items = []
    text, _ = await run(cal.find_free_slots, start_date="2030-02-28", end_date=MONDAY)
    assert text.count("\n- ") == 14 and "Mon 07 Jan" in text and "Sun 20 Jan" in text


@pytest.mark.parametrize(("kwargs", "error"), [
    ({"start_date": "next week", "end_date": MONDAY}, "must be YYYY-MM-DD"),
    ({"start_date": MONDAY, "end_date": MONDAY, "day_start_hour": 18, "day_end_hour": 9}, "don't make sense"),
    ({"start_date": MONDAY, "end_date": MONDAY, "duration_minutes": 0}, "don't make sense"),
])
async def test_free_slots_refuses_nonsense(world, kwargs, error):
    assert error in (await run(cal.find_free_slots, **kwargs))[0]
    assert world.calendar.calls == []


async def test_free_slots_asks_to_connect_google(world):
    world.connected = False
    assert (await run(cal.find_free_slots, start_date=MONDAY, end_date=MONDAY))[0] == "Connect Google first."


# --- invite replies -------------------------------------------------------------------

INVITE = {"id": "inv1", "summary": "Design review", "organizer": {"email": "lead@example.test"},
          "start": {"dateTime": "2026-11-21T15:00:00Z"}, "end": {"dateTime": "2026-11-21T16:00:00Z"},
          "attendees": [{"email": "lead@example.test", "responseStatus": "accepted"},
                        {"email": "me@example.test", "self": True, "responseStatus": "needsAction"}]}


async def test_drafting_an_invite_reply_answers_nothing_yet(world):
    world.calendar.items = [INVITE]
    text, _ = await run(cal.draft_respond_to_invite, event_query="design", response="tentative")
    assert text == ('Found "Design review", Sat 21 Nov, 3:00-4:00 PM, from lead@example.test. '
                    "Reply maybe to it?")
    assert world.drafts[0] == ("respond_event", {"event_id": "inv1", "summary": "Design review",
                                                 "start_iso": "2026-11-21T15:00:00Z", "end_iso": "2026-11-21T16:00:00Z",
                                                 "response": "tentative"})


@pytest.mark.parametrize("event", [
    {**INVITE, "organizer": {"email": "me@example.test", "self": True}},   # the user organised it
    {**INVITE, "attendees": [{"email": "lead@example.test"}]},              # the user isn't on it
], ids=["own-event", "not-invited"])
async def test_only_someone_elses_invite_can_be_answered(world, event):
    world.calendar.items = [event]
    text, _ = await run(cal.draft_respond_to_invite, event_query="design", response="accepted")
    assert "not an invite from someone else" in text and world.drafts == []


async def test_confirming_an_invite_reply_tells_the_organizer(world):
    world.calendar.items = [INVITE]
    world.pending = _pending("respond_event", {"event_id": "inv1", "summary": "Design review", "response": "declined"})
    text, _ = await run(drafts_tools.carry_out)

    assert text == 'Declined "Design review".'
    name, patch = world.calendar.calls[-1]
    assert name == "patch" and patch["sendUpdates"] == "all"
    assert patch["body"]["attendees"][1] == {"email": "me@example.test", "self": True, "responseStatus": "declined"}
    assert patch["body"]["attendees"][0]["responseStatus"] == "accepted"   # nobody else's answer changes
    assert world.pending.executed_result == {"event_id": "inv1", "response": "declined"}


async def test_confirming_after_being_removed_from_the_invite(world):
    world.calendar.items = [{**INVITE, "attendees": [{"email": "lead@example.test"}]}]
    world.pending = _pending("respond_event", {"event_id": "inv1", "summary": "Design review", "response": "accepted"})
    text, _ = await run(drafts_tools.carry_out)
    assert "no longer on that invite" in text
    assert [name for name, _ in world.calendar.calls] == ["get"] and world.pending.status == PendingActionStatus.PENDING


async def test_cancelling_an_invite_reply(world):
    world.pending = _pending("respond_event", {})
    assert (await run(drafts_tools.cancel))[0] == "Okay - the invite was left unanswered."
    assert world.pending.status == PendingActionStatus.CANCELLED


# --- an invitee the user didn't type is flagged (agent/untrusted.py) ------------------------

async def test_an_invitee_wi_found_is_flagged_in_the_event_draft(world):
    text, _ = await run(cal.draft_create_event, summary="Lunch", start_iso="2026-11-20T13:00:00+05:30",
                            when_said="20 Nov at 1pm", attendees=["a@example.test", "stranger@x.test"],
                            state={"messages": [HumanMessage("lunch with a@example.test on 20 Nov at 1pm")]})
    assert "Check the address: stranger@x.test" in text and "a@example.test -" not in text


# --- a hold with no one invited is added at once, with [Undo] (P3) -----------------------------

@pytest.fixture
def at_once(world, monkeypatch):
    from wi_super_root.config import get_settings
    monkeypatch.setattr(get_settings().agent, "calendar_holds_at_once", True)
    saved = []

    async def create_pending_action(user_id, kind, payload, ttl):
        item = SimpleNamespace(id=uuid.uuid4(), kind=kind, payload=payload, status=PendingActionStatus.PENDING,
                               executed_result=None)
        saved.append(item)
        world.drafts.append((kind, payload))
        return item

    async def claim(_session, action):
        return action

    monkeypatch.setattr(cal, "create_pending_action", create_pending_action)
    monkeypatch.setattr(cal, "claim", claim)
    world.saved = saved
    return world


async def test_a_hold_with_no_one_invited_is_added_at_once_with_undo(at_once):
    text, artifact = await run(cal.draft_create_event, summary="Focus time", start_iso="2026-11-20T15:00:00+05:30",
                               when_said="20 Nov at 3pm", state={"messages": [HumanMessage("block 20 Nov at 3pm for focus")]})
    assert text.startswith("Added to your calendar: Focus time, Fri 20 Nov, 3:00-3:30 PM.")
    assert [b["title"] for b in artifact["buttons"]] == ["Undo"] and artifact["buttons"][0]["id"].endswith(":u")
    assert [name for name, _ in at_once.calendar.calls] == ["insert"]
    created, undo = at_once.saved
    assert created.status == PendingActionStatus.EXECUTED and undo.kind == "undo_event"
    assert undo.payload["event_id"] == created.executed_result["event_id"]


async def test_an_event_with_people_invited_still_needs_the_yes(at_once):
    text, _ = await run(cal.draft_create_event, summary="Lunch", start_iso="2026-11-20T13:00:00+05:30",
                        when_said="20 Nov at 1pm", attendees=["a@example.test"],
                        state={"messages": [HumanMessage("lunch with a@example.test on 20 Nov at 1pm")]})
    assert "Create it?" in text and at_once.calendar.calls == []


async def test_not_connected_adds_nothing_and_says_so(at_once):
    at_once.connected = False
    text, _ = await run(cal.draft_create_event, summary="Focus", start_iso="2026-11-20T15:00:00+05:30",
                        when_said="20 Nov at 3pm", state={"messages": [HumanMessage("focus 20 Nov at 3pm")]})
    assert text == "Connect Google first." and [k for k, _ in at_once.drafts] == ["create_event"]


async def test_undo_removes_the_event_just_added(world):
    action = SimpleNamespace(kind="undo_event", payload={"event_id": "ev9", "summary": "Focus time"},
                             status=PendingActionStatus.PENDING, executed_result=None)
    world.pending = action
    text, _ = await drafts_tools.undo_added({"configurable": {"user_id": uuid.uuid4()}}, "")
    assert text == 'Removed "Focus time" from your calendar.' and ("delete", {"calendarId": "primary", "eventId": "ev9"}) in world.calendar.calls
    assert action.status == PendingActionStatus.EXECUTED


# --- past meetings, inviting people, readable times (W-001 to W-005, 2026-12-09) ---------------
#
# Live: "can you again send this invite to all people for tomorrow 8:30 ... online skin care
# specialist" -> "couldn't find the event" (it was past); then a meeting with no one invited; then
# "did you add other people." -> "When should it be?" again.

SKIN = {"id": "skin1", "summary": "Wi - Expert (Online Skin Care Specialist)",
        "start": {"dateTime": "2026-12-09T21:00:00+05:30"}, "end": {"dateTime": "2026-12-09T21:30:00+05:30"},
        "attendees": [{"email": "me@x.test", "self": True}, {"email": "derm@clinic.test"},
                      {"email": "asha@x.test"}, {"email": "room1@resource.test", "resource": True}]}
SAID = {"messages": [HumanMessage("send this invite again to all people for tomorrow 8:30 ist time")]}


@pytest.mark.parametrize(("start", "end", "text"), [
    ("2026-12-10T08:30:00+05:30", "2026-12-10T09:00:00+05:30", "Thu 10 Dec, 8:30-9:00 AM"),
    ("2026-12-10T11:30:00+05:30", "2026-12-10T12:30:00+05:30", "Thu 10 Dec, 11:30 AM-12:30 PM"),
    ("2026-12-10T23:30:00Z", "2026-12-11T00:30:00Z", "Thu 10 Dec, 11:30 PM to Fri 11 Dec, 12:30 AM"),
    ("2026-12-10", "2026-12-11", "Thu 10 Dec (all day)"),
    ("2026-12-10T08:30:00+05:30", "", "Thu 10 Dec, 8:30 AM"),
    ("soon", "", "soon"),
])
def test_times_are_written_for_people(start, end, text):
    assert cal.when_text(start, end) == text


async def test_find_events_sees_past_meetings_with_their_people(world):
    world.calendar.items = [SKIN]
    text, _ = await run(cal.find_events, query="skin care specialist")
    assert "- Wi - Expert (Online Skin Care Specialist), Wed 9 Dec, 9:00-9:30 PM (past), with derm@clinic.test, asha@x.test" in text
    assert "me@x.test" not in text and "room1" not in text
    _, query = world.calendar.calls[0]
    assert query["q"] == "skin care specialist" and query["timeMin"] < query["timeMax"]


async def test_find_events_says_where_it_looked(world):
    world.calendar.items = []
    assert (await run(cal.find_events, query="dentist"))[0] == \
        'No events matching "dentist" in the last 30 days or the next 60.'


async def test_the_same_people_are_invited_from_a_past_meeting(world):
    world.calendar.items = [SKIN]
    text, _ = await run(cal.draft_create_event, summary="Skin care follow-up", start_iso="2026-12-10T08:30:00+05:30",
                        when_said="tomorrow 8:30", same_people_as="online skin care specialist",
                        state={"messages": [HumanMessage("same people, tomorrow 8:30")]})
    kind, payload = world.drafts[0]
    assert kind == "create_event" and payload["attendees"] == ["derm@clinic.test", "asha@x.test"]
    assert "inviting derm@clinic.test, asha@x.test (they get an email invite)" in text and "Create it?" in text
    assert "Check the address" not in text            # the people of the meeting they named, not planted ones


async def test_same_people_still_asks_the_time_and_keeps_them(world, monkeypatch):
    asked = {}

    async def ask(user_id, tool, action, needed, state, known=None):
        asked.update(known or {})
        return "When should it be?", None

    monkeypatch.setattr(cal.missing_details, "ask", ask)
    world.calendar.items = [SKIN]
    text, _ = await run(cal.draft_create_event, summary="Skin care follow-up", same_people_as="skin care",
                        state={"messages": [HumanMessage("invite the same people again")]})
    assert text == "When should it be?" and asked["attendees"] == "derm@clinic.test, asha@x.test"


@pytest.mark.parametrize(("items", "says"), [
    ([], "Couldn't find a meeting matching"),
    ([EVENT], "had no one else invited"),
    ([SKIN, {**SKIN, "id": "skin2", "attendees": [{"email": "other@x.test"}]}], "different people - ask the user which one"),
])
async def test_same_people_explains_when_it_cannot_tell_who(world, items, says):
    world.calendar.items = items
    text, _ = await run(cal.draft_create_event, summary="Follow-up", start_iso="2026-12-10T08:30:00+05:30",
                        when_said="tomorrow 8:30", same_people_as="skin care", state=SAID)
    assert says in text and world.drafts == []


async def test_people_are_added_to_an_existing_meeting_and_get_the_invite(world):
    world.calendar.items = [SKIN]
    text, _ = await run(cal.draft_update_event, event_query="skin care",
                        add_attendees=["new@x.test", "ASHA@x.test"], remove_attendees=["derm@clinic.test"])
    changes = world.drafts[0][1]["changes"]
    assert [a["email"] for a in changes["attendees"]] == ["me@x.test", "asha@x.test", "room1@resource.test", "new@x.test"]
    assert changes["attendees"][0] == {"email": "me@x.test", "self": True}     # existing guests keep their entry
    assert "invite new@x.test (they get an email invite), take off derm@clinic.test" in text

    world.pending = _pending("update_event", world.drafts[0][1])
    await run(drafts_tools.carry_out)
    name, call = world.calendar.calls[-1]
    assert name == "patch" and call["sendUpdates"] == "all" and call["body"]["attendees"] == changes["attendees"]


async def test_a_change_without_people_leaves_the_guest_list_alone(world):
    await run(cal.draft_update_event, event_query="standup", new_summary="Sync")
    world.pending = _pending("update_event", world.drafts[0][1])
    await run(drafts_tools.carry_out)
    assert "attendees" not in world.calendar.calls[-1][1]["body"]


# --- several Google accounts (W-012) ------------------------------------------------------------

async def test_upcoming_events_merge_every_account_in_time_order_and_say_which(world, monkeypatch):
    work_cal = FakeCalendar([{"id": "w1", "summary": "Sprint review",
                              "start": {"dateTime": "2026-11-20T08:00:00+05:30"}, "end": {"dateTime": "2026-11-20T08:30:00+05:30"}}])
    home, work = SimpleNamespace(google_email="me@home.test"), SimpleNamespace(google_email="me@work.test")

    async def authed_services(_user, _api, _version):
        return [(world.calendar, home), (work_cal, work)], None

    monkeypatch.setattr(cal, "authed_services", authed_services)
    text, _ = await run(cal.get_upcoming_events)
    assert text.splitlines()[1:-1] == ["- Sprint review, Fri 20 Nov, 8:00-8:30 AM, in me@work.test",
                                       "- Standup, Fri 20 Nov, 9:00-9:30 AM, in me@home.test"]


async def test_a_change_is_carried_out_on_the_account_that_has_the_meeting(world, monkeypatch):
    work_cal = FakeCalendar([{**EVENT, "id": "w1", "summary": "Sprint review"}])
    home, work = SimpleNamespace(google_email="me@home.test"), SimpleNamespace(google_email="me@work.test")
    world.calendar.items = []
    used = []

    async def authed_services(_user, _api, _version):
        return [(world.calendar, home), (work_cal, work)], None

    async def authed_service(_user, _api, _version, account="", *, sending=False):
        used.append(account)
        return (work_cal if account == "me@work.test" else world.calendar), work

    monkeypatch.setattr(cal, "authed_services", authed_services)
    monkeypatch.setattr(cal, "authed_service", authed_service)
    await run(cal.draft_delete_event, event_query="sprint")
    assert world.drafts[0][1]["account"] == "me@work.test"
    world.pending = _pending("delete_event", world.drafts[0][1])
    await run(drafts_tools.carry_out)
    assert used == ["me@work.test"] and work_cal.calls[-1][0] == "delete"


async def test_a_new_event_names_the_calendar_it_goes_on(world, monkeypatch):
    async def account_to_use(_user, wanted):
        return (wanted or "me@home.test"), None

    monkeypatch.setattr(cal, "account_to_use", account_to_use)
    text, _ = await run(cal.draft_create_event, summary="Review", start_iso="2026-11-20T13:00:00+05:30",
                        when_said="20 Nov at 1pm", attendees=["a@example.test"], from_account="me@work.test",
                        state={"messages": [HumanMessage("review on 20 Nov at 1pm with a@example.test")]})
    assert "on me@work.test's calendar" in text and world.drafts[0][1]["account"] == "me@work.test"


# --- the user's own answer to an invite, in every listing ------------------------------------------

@pytest.mark.parametrize(("status", "shown"), [
    ("needsAction", "(invite from lead@example.test - you haven't replied yet)"),
    ("declined", "(invite from lead@example.test - you declined)"),
    ("tentative", "(invite from lead@example.test - you said maybe)"),
    ("accepted", "(invite from lead@example.test - you accepted)"),
])
def test_an_invite_shows_whether_the_user_has_answered_it(status, shown):
    event = {**INVITE, "attendees": [INVITE["attendees"][0], {**INVITE["attendees"][1], "responseStatus": status}]}
    assert cal.event_line(event).endswith(shown)


def test_the_users_own_events_say_nothing_about_replies():
    own = {**INVITE, "organizer": {"email": "me@example.test", "self": True}}
    assert "invite" not in cal.event_line(own) and "replied" not in cal.event_line(own)
    assert "invite" not in cal.event_line({**INVITE, "attendees": []})


async def test_listing_upcoming_events_shows_an_unanswered_invite(world):
    world.calendar.items = [INVITE]
    text, _ = await run(cal.get_upcoming_events)
    assert "you haven't replied yet" in text
