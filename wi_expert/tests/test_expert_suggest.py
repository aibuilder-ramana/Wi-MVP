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


def _picks(monkeypatch, index, reason="Small-animal vet: knows why dogs go off food."):
    seen = []

    async def fake(question, answer, candidates, *, user_id, context=None):
        seen.append((question, [c.profile.name for c in candidates]))
        return suggest.Pick(index, reason, 0.9 if index else None)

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
    assert await REAL_PICK("q", "a", [_candidate(1)], user_id=uuid.uuid4()) == suggest.UNAVAILABLE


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
    # Owner, 2026-12-16: not in the person's left bar either until they tap Chat or Book a call.
    assert chat_id not in [c["id"] for c in client.get("/api/chats").json()["chats"]]

    # The expert: no chat in the list, and even by its id no message and nothing unread.
    sign_in(client, _expert_user_id(live_db, listed))
    assert chat_id not in [c["id"] for c in client.get("/api/chats").json()["chats"]]
    assert client.get(f"/api/chats/{chat_id}").status_code == 404           # as if it didn't exist
    assert client.get(f"/api/chats/{chat_id}/messages").status_code == 404
    assert live_db.get(ExpertChatMessage, message.id).status == "held"      # the expert can't release it

    # The person opens the chat (Chat / Book a call / the WhatsApp link): now it is sent.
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


def _candidate(n, dummy=False, about=None, document=None):
    from types import SimpleNamespace

    from wi_expert.expert_chats.schemas import Avatar, ExpertProfileOut
    profile = ExpertProfileOut(first_name=f"E{n}", name=f"Expert {n}", headline=None, city=None, years_experience=None,
                               about=about, avatar=Avatar(url=None, initials="E"),
                               verified=False, expertises=[], offerings=[])
    return suggest.Candidate(SimpleNamespace(id=uuid.UUID(int=n), is_dummy=dummy), profile,  # type: ignore[arg-type]
                             document)


def _ranked(*items):
    """(pick, fit, reason) best first, as suggest._ordered gives them to choose()."""
    return sorted(items, key=lambda r: -r[1])


def test_a_real_expert_beats_a_demo_one():
    # Owner, 2026-12-19: a real tax notice went to the demo tax expert.
    demo, real, other = _candidate(1, dummy=True), _candidate(2), _candidate(3)
    ranked = _ranked((1, 0.95, "demo"), (2, 0.7, "real"))
    # The demo one fits clearly better (0.95 vs 0.7): it stands in.
    assert suggest.choose(ranked, [demo, real, other], 0.6) == (suggest.Pick(1, "demo", 0.95), True)
    close = _ranked((1, 0.9, "demo"), (2, 0.8, "real"))
    assert suggest.choose(close, [demo, real, other], 0.6) == (suggest.Pick(2, "real", 0.8), False)
    # No real expert fits enough: the demo one stands in.
    assert suggest.choose(ranked, [demo, real, other], 0.8) == (suggest.Pick(1, "demo", 0.95), True)
    # Nobody at the line: none.
    assert suggest.choose(ranked, [demo, real, other], 0.99) == (suggest.NONE, False)


def _model_says(monkeypatch, reply):
    import json as json_
    prompts = []

    async def answer(_client, _system, prompt, *_a, **_k):
        prompts.append(prompt)
        return json_.dumps(reply)
    monkeypatch.setattr(suggest, "_client", lambda _user_id: None)
    monkeypatch.setattr(suggest, "acomplete", answer)
    return prompts


async def test_the_model_ranking_becomes_the_pick_when_its_quotes_hold(monkeypatch):
    _model_says(monkeypatch, {"needs": ["dog not eating"], "ranked": [
        {"pick": 2, "fit": 0.82, "reason": "Fits.", "evidence": [{"need": 1, "quote": "dogs that stop eating"}]}]})
    found = await REAL_PICK("q", "a", [_candidate(1), _candidate(2, about="Helps with dogs that stop eating.")],
                            user_id=uuid.uuid4())
    assert found == suggest.Pick(2, "Fits.", 0.82)


async def test_an_expert_without_evidence_for_every_need_is_dropped(monkeypatch):
    # The fintech case (owner, 2026-12-20): AI agents in production, at a fintech. One expert has
    # both in their own words; the other only the agents, so the model can't quote "fintech" for them.
    agents_only = _candidate(1, about="Makes AI coding agents reliable in production.")
    both = _candidate(2, about="Applied AI and enterprise platforms across capital markets and fintech.")
    prompts = _model_says(monkeypatch, {"needs": ["production LLM agents", "fintech"], "ranked": [
        {"pick": 1, "fit": 0.94, "reason": "Agents.", "evidence": [
            {"need": 1, "quote": "AI coding agents reliable in production"},
            {"need": 2, "quote": "fintech experience"}]},                         # not in their text
        {"pick": 2, "fit": 0.88, "reason": "Both.", "evidence": [
            {"need": 1, "quote": "Applied AI"}, {"need": 2, "quote": "capital markets and fintech"}]}]})
    found = await REAL_PICK("q", "a", [agents_only, both], user_id=uuid.uuid4())
    assert (found.index, found.ranked, found.dropped) == (2, ((2, 0.88),), 1)
    # The model saw exactly the text the quotes are checked against.
    assert agents_only.match_text in prompts[0] and both.match_text in prompts[0]


async def test_a_malformed_reply_is_unavailable_never_trimmed_into_a_card(monkeypatch):
    # Precision first (Codex review, 2026-12-20): fail closed, and say "couldn't match", not "nobody fits".
    quote = [{"need": 1, "quote": "dogs that stop eating"}]
    dogs = [_candidate(1, about="Helps with dogs that stop eating.")]
    for reply in ({"ranked": [{"pick": 1, "fit": 0.9, "reason": "Fits."}]},                       # old shape
                  {"needs": [], "ranked": [{"pick": 1, "fit": 0.9, "reason": "r", "evidence": quote}]},
                  {"needs": ["a", "b", "c", "d", "e"], "ranked": []},                             # too many needs
                  {"needs": ["a"], "ranked": [{"pick": 1, "fit": 1.4, "reason": "r", "evidence": quote}]},
                  {"needs": ["a"], "ranked": [{"pick": 5, "fit": 0.9, "reason": "r", "evidence": quote}]},
                  {"needs": ["a"], "ranked": [{"pick": 1, "fit": 0.9, "reason": "r",
                                               "evidence": [{"need": 2, "quote": "dogs"}]}]}):
        _model_says(monkeypatch, reply)
        assert await REAL_PICK("q", "a", dogs, user_id=uuid.uuid4()) == suggest.UNAVAILABLE, reply
    # Nobody ranked is a real "no match", with or without needs (small talk has none).
    _model_says(monkeypatch, {"needs": [], "ranked": []})
    assert await REAL_PICK("q", "a", dogs, user_id=uuid.uuid4()) == suggest.NONE


async def test_quotes_count_only_from_the_experts_own_words(monkeypatch):
    # Codex review, 2026-12-20: the generated match document and the name are never evidence.
    vet = _candidate(1, about="Ten years in small-animal practice.",
                     document="Helps with: dogs that stop eating, cat behaviour.")
    for quote in ("dogs that stop eating", "Expert 1"):
        _model_says(monkeypatch, {"needs": ["dog not eating"], "ranked": [
            {"pick": 1, "fit": 0.9, "reason": "r", "evidence": [{"need": 1, "quote": quote}]}]})
        found = await REAL_PICK("q", "a", [vet], user_id=uuid.uuid4())
        assert (found, found.dropped) == (suggest.NONE, 1), quote
    _model_says(monkeypatch, {"needs": ["dog not eating"], "ranked": [{"pick": 1, "fit": 0.9, "reason": "r", "evidence": [
        {"need": 1, "quote": "small-animal practice"}]}]})
    assert (await REAL_PICK("q", "a", [vet], user_id=uuid.uuid4())).index == 1


async def test_the_reason_is_cut_to_eighteen_words(monkeypatch):
    _model_says(monkeypatch, {"needs": ["dogs"], "ranked": [{"pick": 1, "fit": 0.9, "reason": "word " * 30,
                                                             "evidence": [{"need": 1, "quote": "dogs"}]}]})
    found = await REAL_PICK("q", "a", [_candidate(1, about="Dogs.")], user_id=uuid.uuid4())
    assert len(found.reason.split()) == 18


@requires_db
def test_unavailable_matching_is_a_503_with_nothing_kept(live_db, client, listed, monkeypatch):
    async def down(*_a, **_k):
        return suggest.UNAVAILABLE
    monkeypatch.setattr(suggest, "pick", down)
    assert client.post(EXPERT_SUGGEST_PATH, json=ASKED).status_code == 503
    assert live_db.scalars(select(ExpertSuggestion)) == []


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
        ranked = _ranked((1, demo_fit, "demo"), (2, real_fit, "real"))
        assert suggest.choose(ranked, [demo, real], 0.6) == (suggest.Pick(2, "real", real_fit), False)
    # A weak real fit doesn't displace a clearly better demo one (bonus investing: 0.91 vs 0.62).
    weak = _ranked((1, 0.91, "demo"), (2, 0.62, "real"))
    assert suggest.choose(weak, [demo, real], 0.6) == (suggest.Pick(1, "demo", 0.91), True)
    # And a real 0.75 no longer beats a perfect demo fit (the dropped rule).
    far = _ranked((1, 1.0, "demo"), (2, 0.75, "real"))
    assert suggest.choose(far, [demo, real], 0.6) == (suggest.Pick(1, "demo", 1.0), True)


@requires_db
def test_the_signed_in_users_context_reaches_the_matcher(live_db, client, listed, monkeypatch):
    # Matching plan 2.3 (owner, 2026-12-20): work, city and country, reply language - read only.
    from wi_common.db.models import UserPreference
    from wi_common.experts.user_context import UserMatchContext

    consumer = _consumer(live_db)
    live_db.sql("UPDATE users SET linkedin_profile = CAST(:p AS jsonb), location_city = 'Pune', "
                "location_country = 'India' WHERE id = :id", id=consumer.id, p='{"headline": "Founder, bakery chain", '
                '"work_experience": [{"title": "Founder", "company": "Crumbs Pvt Ltd", "dates": "2021 - Present"}]}')
    live_db.add(UserPreference(user_id=consumer.id, key="language", text="Reply in Hindi"))
    seen = []

    async def fake(question, answer, candidates, *, user_id, context=None):
        seen.append(context)
        return suggest.NONE
    monkeypatch.setattr(suggest, "pick", fake)
    client.post(EXPERT_SUGGEST_PATH, json=ASKED)
    assert seen == [UserMatchContext(work="Founder, bakery chain", current_role="Founder at Crumbs Pvt Ltd",
                                     lives_in="Pune, India", language="Reply in Hindi")]


async def test_the_users_context_sits_between_the_experts_and_the_message(monkeypatch):
    from wi_common.experts.user_context import UserMatchContext

    prompts = _model_says(monkeypatch, {"needs": ["x"], "ranked": []})
    await REAL_PICK("my question", "a", [_candidate(1)], user_id=uuid.uuid4(),
                    context=UserMatchContext(work="CTO at a payments company", lives_in="Austin, United States"))
    prompt = prompts[0]
    assert prompt.index("Experts:") < prompt.index("About the user:") < prompt.index("The user's message:")
    assert "Work (LinkedIn headline): CTO at a payments company" in prompt and "Austin, United States" in prompt
    await REAL_PICK("my question", "a", [_candidate(1)], user_id=uuid.uuid4(), context=UserMatchContext())
    assert "About the user" not in prompts[1]                       # nothing known: no block at all
