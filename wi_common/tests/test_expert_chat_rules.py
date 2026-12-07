"""Pure rules of the Wi Experts chats (wi_web_service/expert_chats/rules.py):
twin on/off, the stop and the one-time extension of the twin, ticks and
unread counts. Table-driven; no database."""
from datetime import UTC, datetime, timedelta

import pytest

from wi_common.db.models import ExpertChat, ExpertChatMessage, ExpertTwin
from wi_web_service.expert_chats.rules import plan_twin_message, ticks_for, twin_effective, unread_for

T = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
BEFORE = T - timedelta(seconds=1)
AFTER = T + timedelta(seconds=1)


def _chat(**fields) -> ExpertChat:
    base = {"twin_enabled": True, "twin_turns": 0, "twin_stop_at": 6, "twin_extended": False}
    return ExpertChat(**{**base, **fields})


def _msg(sender: str, created_at: datetime = T, status: str = "done") -> ExpertChatMessage:
    return ExpertChatMessage(sender=sender, kind="text", body="x", status=status, created_at=created_at)


# --- twin_effective -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("global_on,chat_on,turns,stop_at,expected", [
    (True, True, 0, 6, True),
    (True, True, 5, 6, True),       # the 6th message is still to come
    (True, True, 6, 6, False),      # budget used up: the twin is done in this chat
    (True, True, 8, 9, True),       # extended chat: 3 more to go
    (True, True, 9, 9, False),
    (False, True, 0, 6, False),     # global pause
    (True, False, 0, 6, False),     # paused in this chat
    (False, False, 0, 6, False),
])
def test_twin_effective(global_on, chat_on, turns, stop_at, expected):
    chat = _chat(twin_enabled=chat_on, twin_turns=turns, twin_stop_at=stop_at)
    assert twin_effective(chat, ExpertTwin(enabled=global_on)) is expected


# --- plan_twin_message: the stop at 6 and the extension to k + 6 -----------------------------------------------

@pytest.mark.parametrize("n,stop_at,extended,cannot,offer,finish,new_stop_at,new_extended", [
    # Normal case: nothing special until the 6th message, which proposes and finishes.
    (1, 6, False, False, False, False, 6, False),
    (5, 6, False, False, False, False, 6, False),
    (6, 6, False, False, True, True, 6, False),
    # Cannot answer before the 6th: propose, and 6 more messages (k + 6), once.
    (1, 6, False, True, True, False, 7, True),
    (3, 6, False, True, True, False, 9, True),
    (5, 6, False, True, True, False, 11, True),
    # The extended chat runs to k + 6 and its last message proposes again and finishes.
    (4, 9, True, False, False, False, 9, True),   # inside an extension: nothing special
    (9, 9, True, False, True, True, 9, True),
    # Cannot answer again during the extension: it says so (proposes) but never extends twice.
    (5, 9, True, True, True, False, 9, True),
    (7, 9, True, True, True, False, 9, True),
    (9, 9, True, True, True, True, 9, True),
    # Cannot answer at the 6th message or later: no extension, it finishes.
    (6, 6, False, True, True, True, 6, False),
    # Extension from the very first message reaches 7.
    (1, 7, True, False, False, False, 7, True),
    (7, 7, True, False, True, True, 7, True),
])
def test_plan_twin_message(n, stop_at, extended, cannot, offer, finish, new_stop_at, new_extended):
    plan = plan_twin_message(n=n, twin_stop_at=stop_at, twin_extended=extended, cannot_answer=cannot)
    assert (plan.offer_one_to_one, plan.finish, plan.twin_stop_at, plan.twin_extended) == (
        offer, finish, new_stop_at, new_extended)


def _run_conversation(cannot_at: set[int]) -> tuple[list[int], int, bool]:
    """Play the twin's turns: which message numbers proposed the one-to-one,
    the final stop_at and whether it was extended. Stops when the twin is done."""
    chat = _chat()
    twin = ExpertTwin(enabled=True)
    offers = []
    while twin_effective(chat, twin):
        chat.twin_turns += 1
        plan = plan_twin_message(
            n=chat.twin_turns, twin_stop_at=chat.twin_stop_at, twin_extended=chat.twin_extended,
            cannot_answer=chat.twin_turns in cannot_at,
        )
        chat.twin_stop_at, chat.twin_extended = plan.twin_stop_at, plan.twin_extended
        if plan.offer_one_to_one:
            offers.append(chat.twin_turns)
    return offers, chat.twin_turns, chat.twin_extended


@pytest.mark.parametrize("cannot_at,offers,total,extended", [
    (set(), [6], 6, False),                    # the normal case
    ({3}, [3, 9], 9, True),                    # cannot at 3: propose, 6 more, propose again at 9
    ({3, 5, 8}, [3, 5, 8, 9], 9, True),        # more "cannot" during the extension: no second extension
    ({1}, [1, 7], 7, True),
    ({6}, [6], 6, False),                      # at the 6th it is the last anyway
    ({5}, [5, 11], 11, True),
])
def test_whole_conversation_of_the_twin(cannot_at, offers, total, extended):
    assert _run_conversation(cannot_at) == (offers, total, extended)


def test_the_stop_never_exceeds_the_database_limit():
    # ck_expert_chats_twin_stop_at: BETWEEN 1 AND 12.
    for k in range(1, 6):
        plan = plan_twin_message(n=k, twin_stop_at=6, twin_extended=False, cannot_answer=True)
        assert 1 <= plan.twin_stop_at <= 12


# --- ticks_for ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("expert_read,twin_read,expert_delivered,expected", [
    # Nothing reached the message.
    (None, None, None, "sent"),
    (BEFORE, BEFORE, BEFORE, "sent"),     # older marks do not cover it
    (None, None, T, "delivered"),         # a mark equal to the message time covers it
    (None, None, AFTER, "delivered"),
    (None, T, None, "read_ai"),           # the twin read it
    (None, AFTER, AFTER, "read_ai"),
    (BEFORE, T, T, "read_ai"),            # the expert's mark is older: still green
    (T, None, None, "read_human"),        # a person read it
    (AFTER, T, T, "read_human"),          # human beats green (green turns blue)
    (AFTER, None, AFTER, "read_human"),
])
def test_ticks_of_a_user_message(expert_read, twin_read, expert_delivered, expected):
    chat = _chat(expert_read_at=expert_read, twin_read_at=twin_read, expert_delivered_at=expert_delivered)
    assert ticks_for(chat, _msg("user")) == expected


@pytest.mark.parametrize("sender", ["twin", "expert"])
@pytest.mark.parametrize("user_read,user_delivered,expected", [
    (None, None, "sent"),
    (BEFORE, BEFORE, "sent"),
    (None, T, "delivered"),
    (BEFORE, AFTER, "delivered"),
    (T, None, "read_human"),
    (AFTER, AFTER, "read_human"),
])
def test_ticks_of_a_twin_or_expert_message(sender, user_read, user_delivered, expected):
    chat = _chat(user_read_at=user_read, user_delivered_at=user_delivered)
    assert ticks_for(chat, _msg(sender)) == expected


def test_the_twin_never_turns_its_own_messages_green():
    # Marks of the other direction must not leak: the twin reading is for the user's messages only.
    chat = _chat(twin_read_at=AFTER, expert_read_at=AFTER, expert_delivered_at=AFTER)
    assert ticks_for(chat, _msg("twin")) == "sent"
    assert ticks_for(chat, _msg("expert")) == "sent"


def test_the_users_own_marks_do_not_tick_the_users_messages():
    chat = _chat(user_read_at=AFTER, user_delivered_at=AFTER)
    assert ticks_for(chat, _msg("user")) == "sent"


def test_system_messages_have_no_ticks():
    chat = _chat(user_read_at=AFTER, expert_read_at=AFTER, twin_read_at=AFTER)
    assert ticks_for(chat, _msg("system")) is None


def test_a_paused_twin_leaves_the_message_grey_until_the_expert_reads_it():
    # Twin paused: twin_read_at stays unset, so the tick never goes green.
    chat = _chat(expert_delivered_at=T)
    message = _msg("user")
    assert ticks_for(chat, message) == "delivered"
    chat.expert_read_at = AFTER
    assert ticks_for(chat, message) == "read_human"


# --- unread_for ------------------------------------------------------------------------------------------------

def test_unread_for_the_user_counts_finished_twin_and_expert_messages_after_the_mark():
    messages = [
        _msg("user", BEFORE),
        _msg("twin", BEFORE),
        _msg("expert", T),
        _msg("twin", AFTER),
        _msg("system", AFTER),
        _msg("twin", AFTER, status="pending"),    # still generating
        _msg("twin", AFTER, status="failed"),
    ]
    assert unread_for(_chat(user_read_at=None), messages, "user") == 3   # twin, expert, twin (done)
    assert unread_for(_chat(user_read_at=BEFORE), messages, "user") == 2
    assert unread_for(_chat(user_read_at=T), messages, "user") == 1
    assert unread_for(_chat(user_read_at=AFTER), messages, "user") == 0


def test_unread_for_the_expert_counts_only_the_users_messages_after_the_mark():
    messages = [_msg("user", BEFORE), _msg("user", AFTER), _msg("twin", AFTER), _msg("expert", AFTER),
                _msg("system", AFTER)]
    assert unread_for(_chat(expert_read_at=None), messages, "expert") == 2
    assert unread_for(_chat(expert_read_at=BEFORE), messages, "expert") == 1
    assert unread_for(_chat(expert_read_at=AFTER), messages, "expert") == 0


def test_unread_of_an_empty_chat_is_zero():
    assert unread_for(_chat(), [], "user") == 0
    assert unread_for(_chat(), [], "expert") == 0
