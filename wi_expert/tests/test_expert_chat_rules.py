"""Pure rules of the Wi Experts chats (wi_expert/expert_chats/rules.py):
twin on/off, when the twin stops and the chat moves to booking a call, ticks and
unread counts. Table-driven; no database."""
from datetime import UTC, datetime, timedelta

import pytest

from wi_common.db.models import ExpertChat, ExpertChatMessage, ExpertTwin
from wi_common.db.models.expert_chat import TWIN_TURNS
from wi_expert.expert_chats.rules import (
    chat_closed_for_user,
    plan_twin_message,
    ticks_for,
    twin_effective,
    unread_for,
)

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


# --- plan_twin_message: clarify, then answer and book a consultation (owner, 2026-12-30) -------------------------------

@pytest.mark.parametrize("n,stop_at,asks,cannot,finish", [
    (1, 10, True, False, False),     # a clarifying question: the chat goes on
    (9, 10, True, False, False),
    (10, 10, True, False, True),     # the 10th message is the last, question or not
    (1, 10, False, False, True),     # it gave its answer: book a consultation
    (4, 10, False, False, True),
    (2, 10, True, True, True),       # can't answer well here: book a consultation
    (6, 6, True, False, True),       # an older chat stops at its own limit
])
def test_plan_twin_message(n, stop_at, asks, cannot, finish):
    plan = plan_twin_message(n=n, twin_stop_at=stop_at, asks_questions=asks, cannot_answer=cannot)
    assert (plan.offer_one_to_one, plan.finish) == (finish, finish)
    assert plan.twin_stop_at == (n if finish else stop_at)


def _run_conversation(answer_at: int | None) -> tuple[list[int], int]:
    """Play the twin's turns (questions until `answer_at`): the messages that
    offered a call and how many the twin wrote."""
    chat = _chat(twin_stop_at=TWIN_TURNS)
    twin = ExpertTwin(enabled=True)
    offers = []
    while twin_effective(chat, twin):
        chat.twin_turns += 1
        plan = plan_twin_message(n=chat.twin_turns, twin_stop_at=chat.twin_stop_at,
                                 asks_questions=chat.twin_turns != answer_at, cannot_answer=False)
        chat.twin_stop_at = plan.twin_stop_at
        if plan.offer_one_to_one:
            offers.append(chat.twin_turns)
    return offers, chat.twin_turns


@pytest.mark.parametrize("answer_at,offers,total", [
    (None, [10], 10),     # questions all along: the 10th message closes it
    (3, [3], 3),          # answered at 3: the call is offered there and the twin stops
    (1, [1], 1),
])
def test_whole_conversation_of_the_twin(answer_at, offers, total):
    assert _run_conversation(answer_at) == (offers, total)


@pytest.mark.parametrize("turns,stop_at,booked,closed", [
    (0, 10, None, False),    # nothing said yet
    (3, 10, None, False),    # still clarifying
    (3, 3, None, True),      # it answered: the user books a consultation to continue
    (10, 10, None, True),
    (3, 3, T, False),        # a call is booked: they can write again
])
def test_chat_closed_for_user(turns, stop_at, booked, closed):
    chat = _chat(twin_turns=turns, twin_stop_at=stop_at, booked_simulated_at=booked)
    assert chat_closed_for_user(chat) is closed
    chat.twin_enabled = False                # the expert wrote here: open again (owner, 2026-12-31)
    assert chat_closed_for_user(chat) is False
    chat.twin_enabled = True
    assert chat_closed_for_user(chat) is closed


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
