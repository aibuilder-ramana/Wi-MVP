"""The web chat's expert card (wi_expert/expert_chats/suggest.py): every
finished real or dummy expert is considered, only a clear fit is shown, and
the pick is kept by the answer's digest so history shows it again."""
import uuid

import pytest
from sqlalchemy import select

from wi_common.db.models import ExpertSuggestion
from wi_common.security.gate import EXPERT_SUGGEST_PATH, EXPERT_SUGGESTIONS_PATH, answer_digest
from wi_expert.config import get_settings
from wi_expert.expert_chats import suggest
from wi_expert.tests.support import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_open import _seed, seed_script
from wi_expert.tests.test_expert_directory import _consumer

# The real pick, kept before the conftest's autouse stub replaces it per test.
REAL_PICK = suggest.pick
ASKED = {"question": "My dog stopped eating since yesterday", "answer": "Here is what to watch for:\n\n1. Water..."}


@pytest.fixture
def listed(live_db, client, monkeypatch):
    expert_id = _seed(live_db)
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)
    # Matching is deliberately independent of the curated Experts menu.
    monkeypatch.setattr(get_settings().app, "expert_directory_ids", "")
    sign_in(client, _consumer(live_db).id)
    return expert_id


def _picks(monkeypatch, index, reason="Small-animal vet: knows why dogs go off food.", brief=""):
    seen = []

    async def fake(question, answer, candidates, *, user_id):
        seen.append((question, [c.profile.name for c in candidates]))
        return suggest.Pick(index, reason, 0.9 if index else None, brief=brief)

    monkeypatch.setattr(suggest, "pick", fake)
    return seen


@requires_db
def test_a_fitting_expert_becomes_a_card_and_stays_for_the_history(live_db, client, listed, monkeypatch):
    seen = _picks(monkeypatch, 1)
    card = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()
    assert card["expert_id"] == str(listed) and card["first_name"] == "Pedro"
    assert card["reason"].startswith("Small-animal vet") and card["answer_digest"] == answer_digest(ASKED["answer"])
    assert seen[0][1] == ["Pedro Expert"]
    cards = client.get(EXPERT_SUGGESTIONS_PATH).json()["cards"]
    assert [c["answer_digest"] for c in cards] == [answer_digest(ASKED["answer"])]
    # The same answer again: one row, not two.
    client.post(EXPERT_SUGGEST_PATH, json=ASKED)
    assert len(live_db.scalars(select(ExpertSuggestion))) == 1


@requires_db
def test_no_fit_no_card_and_nothing_kept(live_db, client, listed, monkeypatch):
    _picks(monkeypatch, 0, "")
    assert client.post(EXPERT_SUGGEST_PATH, json=ASKED).json() is None
    assert live_db.scalars(select(ExpertSuggestion)) == []


@requires_db
def test_an_out_of_range_pick_is_no_card(live_db, client, listed, monkeypatch):
    async def bad(*_a, **_k):
        return suggest.Pick(7, "out of range", 0.9)
    monkeypatch.setattr(suggest, "pick", bad)
    assert client.post(EXPERT_SUGGEST_PATH, json=ASKED).json() is None


@requires_db
def test_no_eligible_expert_or_chats_off_means_no_model_call(live_db, client, listed, monkeypatch):
    seen = _picks(monkeypatch, 1)
    live_db.sql("UPDATE experts SET blocked_reason = 'test block'")
    assert client.post(EXPERT_SUGGEST_PATH, json=ASKED).json() is None
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", False)
    assert client.post(EXPERT_SUGGEST_PATH, json=ASKED).json() is None
    assert client.get(EXPERT_SUGGESTIONS_PATH).json() == {"cards": []}
    assert seen == []


@requires_db
def test_an_expert_no_longer_eligible_drops_out_of_the_history(live_db, client, listed, monkeypatch):
    _picks(monkeypatch, 1)
    client.post(EXPERT_SUGGEST_PATH, json=ASKED)
    live_db.sql("UPDATE experts SET blocked_reason = 'test block'")
    assert client.get(EXPERT_SUGGESTIONS_PATH).json() == {"cards": []}


@requires_db
def test_matching_considers_finished_real_and_dummy_experts(live_db, client, listed, monkeypatch):
    from wi_common.db.models import Expert

    real_user = live_db.user(name="Real Account", phone_number="+918000000777")
    live_db.add(Expert(user_id=real_user.id, market="IN", lifecycle="registered", first_name="Real",
                       last_name="Expert", is_dummy=False))
    seen = _picks(monkeypatch, 0, "")
    assert client.post(EXPERT_SUGGEST_PATH, json=ASKED).json() is None
    assert set(seen[0][1]) == {"Pedro Expert", "Real Expert"}


async def test_a_failing_model_is_no_card(monkeypatch):
    def broken(_user_id):
        raise RuntimeError("no key")
    monkeypatch.setattr(suggest, "_client", broken)
    assert await REAL_PICK("q", "a", [_candidate(1)], user_id=uuid.uuid4()) == suggest.NONE


def test_the_digest_ignores_spacing_and_the_tail():
    assert answer_digest("Hello   world\n\nmore") == answer_digest("Hello world more")
    assert answer_digest("x" * 600 + "A") == answer_digest("x" * 600 + "B")


@requires_db
def test_a_recommendation_opens_the_chat_with_the_question(live_db, client, listed, monkeypatch):
    from wi_common.db.models import ExpertChat, ExpertChatMessage

    _picks(monkeypatch, 1)
    card = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()
    chat, = live_db.scalars(select(ExpertChat))
    assert card["chat_id"] == str(chat.id) and chat.expert_id == listed
    assert [m.body for m in live_db.scalars(select(ExpertChatMessage))] == [ASKED["question"]]
    # The user reads it through the chats like any other.
    assert client.get(f"/api/chats/{chat.id}").status_code == 200


@requires_db
def test_the_same_expert_for_a_second_problem_is_the_same_chat(live_db, client, listed, monkeypatch):
    from wi_common.db.models import ExpertChat, ExpertChatMessage

    _picks(monkeypatch, 1)
    first = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()
    second = client.post(EXPERT_SUGGEST_PATH, json={"question": "My cat sneezes a lot", "answer": "Sneezing can..."}).json()
    assert first["chat_id"] == second["chat_id"]
    assert len(live_db.scalars(select(ExpertChat))) == 1
    assert [m.body for m in live_db.scalars(select(ExpertChatMessage))] == [ASKED["question"], "My cat sneezes a lot"]
    # The history's cards point at that chat too.
    assert {c["chat_id"] for c in client.get(EXPERT_SUGGESTIONS_PATH).json()["cards"]} == {first["chat_id"]}


@requires_db
def test_the_same_answer_twice_does_not_repeat_the_question_in_the_chat(live_db, client, listed, monkeypatch):
    from wi_common.db.models import ExpertChatMessage

    _picks(monkeypatch, 1)
    client.post(EXPERT_SUGGEST_PATH, json=ASKED)
    again = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()
    assert again["chat_id"] is not None
    assert len(live_db.scalars(select(ExpertChatMessage))) == 1


# --- the question is held until the person opens the chat (owner, 2026-12-15) ---------------

def _expert_user_id(live_db, expert_id):
    from wi_common.db.models import Expert

    return live_db.get(Expert, expert_id).user_id


def _twin_starts(monkeypatch):
    from wi_expert.expert_chats import twin

    started = []
    monkeypatch.setattr(twin, "start", lambda chat_id: started.append(chat_id))
    return started


@requires_db
def test_a_card_never_shows_the_question_to_the_expert_until_the_person_opens_the_chat(
    live_db, client, listed, monkeypatch,
):
    """Live 2026-12-15: showing the card put the person's question in the expert's inbox."""
    from wi_common.db.models import ExpertChatMessage

    _picks(monkeypatch, 1)
    started = _twin_starts(monkeypatch)
    person = _consumer(live_db).id
    chat_id = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()["chat_id"]
    [message] = live_db.scalars(select(ExpertChatMessage))
    assert message.status == "held" and started == []
    # Owner, 2026-12-16: not in the person's left bar either until they tap Chat or Book a consultation.
    assert chat_id not in [c["id"] for c in client.get("/api/chats").json()["chats"]]

    # The expert: no chat in the list, and even by its id no message and nothing unread.
    sign_in(client, _expert_user_id(live_db, listed))
    assert chat_id not in [c["id"] for c in client.get("/api/chats").json()["chats"]]
    assert client.get(f"/api/chats/{chat_id}").status_code == 404           # as if it didn't exist
    assert client.get(f"/api/chats/{chat_id}/messages").status_code == 404
    assert live_db.get(ExpertChatMessage, message.id).status == "held"      # the expert can't release it

    # The person opens the chat (Chat / Book a consultation / the WhatsApp link): now it is sent.
    sign_in(client, person)
    mine = client.get(f"/api/chats/{chat_id}").json()
    assert [m["body"] for m in mine["messages"]] == [ASKED["question"]]
    assert chat_id in [c["id"] for c in client.get("/api/chats").json()["chats"]]       # now in the left bar
    assert live_db.get(ExpertChatMessage, message.id).status == "done"
    sign_in(client, _expert_user_id(live_db, listed))
    assert chat_id in [c["id"] for c in client.get("/api/chats").json()["chats"]]
    assert [m["body"] for m in client.get(f"/api/chats/{chat_id}").json()["messages"]] == [ASKED["question"]]


@requires_db
def test_a_new_card_in_a_chat_already_going_waits_too_then_is_answered(live_db, client, listed, monkeypatch):
    from wi_common.db.models import ExpertChat, ExpertChatMessage

    _picks(monkeypatch, 1)
    started = _twin_starts(monkeypatch)
    person = _consumer(live_db).id
    chat_id = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()["chat_id"]
    client.get(f"/api/chats/{chat_id}")                                       # opened: the first question is sent
    live_db.sql("UPDATE expert_chats SET first_reply_at = now() WHERE id = :id", id=chat_id)   # the chat got going
    client.post(EXPERT_SUGGEST_PATH, json={"question": "My cat sneezes a lot", "answer": "Sneezing can..."})
    newest = max(live_db.scalars(select(ExpertChatMessage)), key=lambda m: m.seq)
    assert newest.body == "My cat sneezes a lot" and newest.status == "held" and started == []

    sign_in(client, person)
    client.get(f"/api/chats/{chat_id}")
    assert live_db.get(ExpertChatMessage, newest.id).status == "done"
    [chat] = live_db.scalars(select(ExpertChat))
    assert started == [chat.id]                     # answered like any message once the person is there


def _candidate(n, dummy=False):
    from types import SimpleNamespace

    from wi_expert.expert_chats.schemas import Avatar, ExpertProfileOut
    profile = ExpertProfileOut(first_name=f"E{n}", name=f"Expert {n}", headline=None, city=None, years_experience=None,
                               about=None, avatar=Avatar(url=None, initials="E"),
                               verified=False, expertises=[], offerings=[])
    return suggest.Candidate(SimpleNamespace(id=uuid.UUID(int=n), is_dummy=dummy), profile)  # type: ignore[arg-type]


def test_the_ranking_is_cleaned_and_a_real_expert_beats_a_demo_one():
    # Owner, 2026-12-19: a real tax notice went to the demo tax expert.
    demo, real, other = _candidate(1, dummy=True), _candidate(2), _candidate(3)
    ranked = suggest._ranked({"ranked": [
        {"pick": 1, "fit": 0.95, "reason": "demo"}, {"pick": 2, "fit": 0.7, "reason": "real"},
        {"pick": 9, "fit": 1.0, "reason": "out of range"}, {"pick": 2, "fit": 0.1, "reason": "again"},
    ]}, 3)
    assert [r[0] for r in ranked] == [1, 2]
    # The demo one fits clearly better (0.95 vs 0.7): it stands in.
    assert suggest.choose(ranked, [demo, real, other], 0.6) == (suggest.Pick(1, "demo", 0.95), True)
    close = suggest._ranked({"ranked": [{"pick": 1, "fit": 0.9, "reason": "demo"},
                                        {"pick": 2, "fit": 0.8, "reason": "real"}]}, 3)
    assert suggest.choose(close, [demo, real, other], 0.6) == (suggest.Pick(2, "real", 0.8), False)
    # No real expert fits enough: the demo one stands in.
    assert suggest.choose(ranked, [demo, real, other], 0.8) == (suggest.Pick(1, "demo", 0.95), True)
    # Nobody at the line: none.
    assert suggest.choose(ranked, [demo, real, other], 0.99) == (suggest.NONE, False)
    assert suggest._ranked({"ranked": [{"pick": "x"}]}, 3) == [] and suggest._ranked("junk", 3) == []


async def test_the_model_ranking_becomes_the_pick(monkeypatch):
    import json as json_

    async def answer(*_a, **_k):
        return json_.dumps({"ranked": [{"pick": 2, "fit": 0.82, "reason": "Fits."}]})
    monkeypatch.setattr(suggest, "_client", lambda _user_id: None)
    monkeypatch.setattr(suggest, "acomplete", answer)
    found = await REAL_PICK("q", "a", [_candidate(1), _candidate(2)], user_id=uuid.uuid4())
    assert found == suggest.Pick(2, "Fits.", 0.82)


@requires_db
def test_the_fit_is_kept_with_the_card(live_db, client, listed, monkeypatch):
    _picks(monkeypatch, 1)
    client.post(EXPERT_SUGGEST_PATH, json=ASKED)
    row, = live_db.scalars(select(ExpertSuggestion))
    assert row.fit_score == 0.9


@requires_db
def test_the_same_answer_twice_keeps_its_card_and_calls_no_model(live_db, client, listed, monkeypatch):
    # Codex review, 2026-12-20: a retry must not pay again or show a different expert.
    seen = _picks(monkeypatch, 1)
    first = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()
    _picks(monkeypatch, 0, "")                                              # a second pick would say none...
    again = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()
    assert again["suggestion_id"] == first["suggestion_id"] and again["expert_id"] == first["expert_id"]
    assert len(seen) == 1                                                   # ...but no model call happens
    row, = live_db.scalars(select(ExpertSuggestion))
    assert row.held_message_id is not None                                  # the card knows its held question



def test_the_real_tax_expert_beats_the_demo_one_on_the_measured_scores():
    # Measured live 2026-12-20 on "Got a tax demand notice under section 143(1)": demo 0.91-0.94,
    # the real chartered accountant 0.82-0.84 (three runs). Within the 0.20 margin: the real one.
    demo, real = _candidate(1, dummy=True), _candidate(2)
    for demo_fit, real_fit in ((0.94, 0.82), (0.91, 0.84)):
        ranked = suggest._ranked({"ranked": [{"pick": 1, "fit": demo_fit, "reason": "demo"},
                                             {"pick": 2, "fit": real_fit, "reason": "real"}]}, 2)
        assert suggest.choose(ranked, [demo, real], 0.6) == (suggest.Pick(2, "real", real_fit), False)
    # A weak real fit doesn't displace a clearly better demo one (bonus investing: 0.91 vs 0.62).
    weak = suggest._ranked({"ranked": [{"pick": 1, "fit": 0.91, "reason": "demo"},
                                       {"pick": 2, "fit": 0.62, "reason": "real"}]}, 2)
    assert suggest.choose(weak, [demo, real], 0.6) == (suggest.Pick(1, "demo", 0.91), True)
    # And a real 0.75 no longer beats a perfect demo fit (the dropped rule).
    far = suggest._ranked({"ranked": [{"pick": 1, "fit": 1.0, "reason": "demo"},
                                      {"pick": 2, "fit": 0.75, "reason": "real"}]}, 2)
    assert suggest.choose(far, [demo, real], 0.6) == (suggest.Pick(1, "demo", 1.0), True)


@requires_db
def test_a_card_whose_chat_cannot_open_is_neither_kept_nor_shown(live_db, client, listed, monkeypatch):
    # Codex review, 2026-12-20: the card used to be saved with no chat, its Chat button going
    # nowhere, and every retry returned that broken card.
    from wi_common.db.models import ExpertChatMessage
    from wi_expert.expert_chats import service

    async def refused(*_a, **_k):
        raise service.OpenChatError(409, "expert_unavailable")
    _picks(monkeypatch, 1)
    monkeypatch.setattr(service, "open_chat_with_message", refused)
    assert client.post(EXPERT_SUGGEST_PATH, json=ASKED).status_code == 503   # the caller shows no card
    assert live_db.scalars(select(ExpertSuggestion)) == []                    # nothing kept: the retry can work
    assert live_db.scalars(select(ExpertChatMessage)) == []


@requires_db
def test_the_expert_chat_opens_with_a_summary_not_the_rebuilt_question(live_db, client, listed, monkeypatch):
    """Owner, 2026-12-29: the chat opened with "To get this right for you... Their answers: Specific
    resources". It now opens with what the user asked, summed up as the user."""
    from wi_common.db.models import ExpertChatMessage

    brief = "I'm planning a career change into security and platform engineering. I want specific resources."
    _picks(monkeypatch, 1, brief=brief)
    rebuilt = {"question": "Pointers for a career change?\nTo get this right for you, a few quick questions:\n"
                           "Their answers: Specific resources", "answer": "Plan it in stages..."}
    client.post(EXPERT_SUGGEST_PATH, json=rebuilt)
    assert [m.body for m in live_db.scalars(select(ExpertChatMessage))] == [brief]


async def test_the_model_writes_the_brief_only_with_a_pick(monkeypatch):
    import json as json_

    replies = iter([{"ranked": [{"pick": 1, "fit": 0.9, "reason": "Fits."}], "brief": "  I want   help.  "},
                    {"ranked": [], "brief": "I want help."}])

    async def answer(*_a, **_k):
        return json_.dumps(next(replies))
    monkeypatch.setattr(suggest, "_client", lambda _user_id: None)
    monkeypatch.setattr(suggest, "acomplete", answer)
    assert (await REAL_PICK("q", "a", [_candidate(1)], user_id=uuid.uuid4())).brief == "I want help."
    assert (await REAL_PICK("q", "a", [_candidate(1)], user_id=uuid.uuid4())).brief == ""
    assert suggest._FORMAT["json_schema"]["schema"]["required"] == ["ranked", "brief"]


@requires_db
def test_the_connector_gets_a_real_expert_before_sign_in_and_nothing_is_kept(live_db, client, monkeypatch):
    """Owner, 2026-12-29 (ChatGPT app): real listed experts, also before sign-in; the card links to the
    expert's public page, so no chat is opened and no card is kept."""
    from sqlalchemy import update

    from wi_common.db.models import Expert, ExpertChat
    from wi_common.security.gate import EXPERT_MATCH_PATH
    from wi_expert.tests.support import run

    expert_id = _seed(live_db)
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)

    async def give_a_page():
        async with live_db.factory() as session:
            await session.execute(update(Expert).where(Expert.id == expert_id).values(public_slug="pedro-expert"))
            await session.commit()
    run(give_a_page())
    expert = live_db.scalars(select(Expert).where(Expert.id == expert_id))[0]
    seen = []

    async def fake(question, answer, candidates, *, user_id, answer_label="Wi's answer (start)"):
        seen.append((question, answer, answer_label, user_id, [c.expert.id for c in candidates]))
        return suggest.Pick(candidates.index(next(c for c in candidates if c.expert.id == expert_id)) + 1,
                            "Treats dogs.", 0.9, brief="My dog ate grapes an hour ago.")

    monkeypatch.setattr(suggest, "pick", fake)
    client.cookies.clear()                                                    # nobody signed in
    body = {"question": "My dog ate grapes", "about": "Who they are:\nDog owner"}
    found = client.post(EXPERT_MATCH_PATH, json=body).json()
    assert found["expert_id"] == str(expert_id) and found["slug"] == expert.public_slug and found["reason"] == "Treats dogs."
    assert found["brief"] == "My dog ate grapes an hour ago."                 # Introduce me's first message
    question, about, label, user_id, offered = seen[0]
    assert (question, about, user_id) == ("My dog ate grapes", "Who they are:\nDog owner", None)
    assert "assistant knows" in label and expert_id in offered
    assert live_db.scalars(select(ExpertSuggestion)) == [] and live_db.scalars(select(ExpertChat)) == []


@requires_db
def test_the_connector_match_is_none_when_chats_are_off_or_nobody_fits(live_db, client, monkeypatch):
    from wi_common.security.gate import EXPERT_MATCH_PATH

    _seed(live_db)
    body = {"question": "My dog ate grapes", "about": ""}
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", False)
    assert client.post(EXPERT_MATCH_PATH, json=body).json() is None
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)
    assert client.post(EXPERT_MATCH_PATH, json=body).json() is None           # the conftest's pick finds nobody
