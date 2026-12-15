"""The real expert after a researched WhatsApp answer (agent/answers/expert_offer.py
and turns._offer_expert): only on research turns, the listed expert wi-expert
picks, a link into the user's chat with them; any failure is no message."""
import json
import uuid
from functools import partial
from types import SimpleNamespace

import httpx
import pytest

from wi_common.security.gate import EXPERT_SUGGEST_PATH
from wi_super_root.agent.answers import expert_offer
from wi_super_root.whatsapp import turns

# The real offer, kept before the conftest's autouse stub replaces it per test.
REAL_OFFER = expert_offer.offer
CHAT = uuid.uuid4()
CARD = {"expert_id": str(uuid.uuid4()), "name": "Laura Smith", "first_name": "Laura",
        "headline": "Skincare · acne, pigmentation and practical routines", "initials": "LS",
        "reason": "Acne on the cheeks is what she treats most.", "price": "$60", "duration_minutes": 30,
        "answer_digest": "d" * 64, "chat_id": str(CHAT)}


@pytest.fixture
def expert_server(monkeypatch):
    state = SimpleNamespace(card=CARD, link_status=200, seen=[])

    def answer(request: httpx.Request) -> httpx.Response:
        state.seen.append((request.url.path, request.headers.get("x-wi-user-id"), json.loads(request.content or b"{}")))
        if request.url.path == EXPERT_SUGGEST_PATH:
            # wi-expert answers JSON null when nobody fits.
            return httpx.Response(200, content=json.dumps(state.card).encode(), headers={"content-type": "application/json"})
        if request.url.path == f"/internal/expert-chats/{CHAT}/link":
            return httpx.Response(state.link_status, json={"url": "https://beta.getwi.app/c/token123"})
        return httpx.Response(404)

    real = httpx.AsyncClient
    monkeypatch.setattr(expert_offer.httpx, "AsyncClient", partial(real, transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(expert_offer, "service_headers", lambda: {"X-Service-Token": "t"})
    return state


async def test_a_fitting_expert_becomes_a_message_with_a_link_into_their_chat(expert_server):
    user = uuid.uuid4()
    text = await REAL_OFFER(user, "acne on my cheeks for 3 months; tried salicylic", "Here is a routine...")
    assert text is not None and text.startswith("*Best match: Laura Smith*")
    assert "Why for you: Acne on the cheeks" in text and "$60 · 30 min call" in text
    assert text.endswith("Chat with Laura free: https://beta.getwi.app/c/token123")
    suggest, link = expert_server.seen
    assert suggest[0] == EXPERT_SUGGEST_PATH and suggest[1] == str(user)
    assert suggest[2]["question"] == "acne on my cheeks for 3 months; tried salicylic"
    assert link[2] == {"for": "user"}


async def test_no_fitting_expert_says_stay_tuned(expert_server):
    """Owner, 2026-12-15: important enough for an expert, but nobody listed fits."""
    from wi_common.security.gate import NO_EXPERT_YET

    expert_server.card = None
    assert await REAL_OFFER(uuid.uuid4(), "q", "a") == NO_EXPERT_YET
    assert len(expert_server.seen) == 1                      # no chat, no link asked for


@pytest.mark.parametrize("change", ["no_chat", "link_refused"])
async def test_no_chat_or_no_link_is_no_message(expert_server, change):
    if change == "no_chat":
        expert_server.card = {**CARD, "chat_id": None}
    else:
        expert_server.link_status = 500
    assert await REAL_OFFER(uuid.uuid4(), "q", "a") is None


async def test_an_unreachable_expert_server_is_no_message(monkeypatch):
    def down(request):
        raise httpx.ConnectError("no route")
    monkeypatch.setattr(expert_offer.httpx, "AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(down)))
    assert await REAL_OFFER(uuid.uuid4(), "q", "a") is None


@pytest.fixture(autouse=True)
def kept(monkeypatch):
    """What _offer_expert keeps in the WhatsApp conversation (never the real thread here)."""
    found: list[tuple[uuid.UUID, str, str]] = []

    async def record(user_id, from_number, text):
        found.append((user_id, from_number, text))

    monkeypatch.setattr(turns, "record_assistant_message", record)
    return found


def _turn(sent):
    return turns._Turn("+14155550100", "3 months, tried salicylic", lambda to, text: sent.append(text) or "wamid")


@pytest.mark.parametrize(("status", "researched", "expected"), [
    ("SUCCESS", True, ["*Best match: Laura*"]),
    ("SUCCESS", False, []),          # the quick answer: no expert
    ("FAILED", True, []),
])
async def test_the_offer_follows_only_a_researched_answer(monkeypatch, status, researched, expected):
    asked = []

    async def offer(user_id, question, answer):
        asked.append(question)
        return "*Best match: Laura*"

    monkeypatch.setattr(expert_offer, "offer", offer)
    sent: list[str] = []
    outcome = turns._Outcome(status=status, answer="Here is a routine", user_id=uuid.uuid4(),
                             researched=researched, question="acne on my cheeks; 3 months; tried salicylic")
    await turns._offer_expert(_turn(sent), outcome, None)
    assert sent == expected
    assert asked == (["acne on my cheeks; 3 months; tried salicylic"] if expected else [])


async def test_a_failing_offer_never_fails_the_turn(monkeypatch):
    async def broken(*_a):
        raise RuntimeError("boom")
    monkeypatch.setattr(expert_offer, "offer", broken)
    outcome = turns._Outcome(answer="x", user_id=uuid.uuid4(), researched=True)
    await turns._offer_expert(_turn([]), outcome, None)


async def test_the_offer_is_kept_in_the_whatsapp_conversation_without_its_link(monkeypatch, kept):
    """Owner, 2026-12-15: saved in WhatsApp as on the website; the link carries a sign-in token."""
    sent_text = "*Best match: Laura*\n\nChat with Laura free: https://beta.getwi.app/c/secret-token"

    async def offer(*_a):
        return sent_text

    monkeypatch.setattr(expert_offer, "offer", offer)
    sent: list[str] = []
    user = uuid.uuid4()
    await turns._offer_expert(_turn(sent), turns._Outcome(answer="x", user_id=user, researched=True, question="q"), None)
    assert sent == [sent_text]
    assert kept == [(user, "+14155550100", "*Best match: Laura*\n\nChat with Laura free: (link sent)")]


async def test_the_no_expert_note_is_kept_as_sent(monkeypatch, kept):
    from wi_common.security.gate import NO_EXPERT_YET

    async def offer(*_a):
        return NO_EXPERT_YET

    monkeypatch.setattr(expert_offer, "offer", offer)
    await turns._offer_expert(_turn([]), turns._Outcome(answer="x", user_id=uuid.uuid4(), researched=True, question="q"), None)
    assert [text for _, _, text in kept] == [NO_EXPERT_YET]


async def test_nothing_is_kept_when_nothing_is_sent(kept):
    await turns._offer_expert(_turn([]), turns._Outcome(answer="x", user_id=uuid.uuid4(), researched=True, question="q"), None)
    assert kept == []
