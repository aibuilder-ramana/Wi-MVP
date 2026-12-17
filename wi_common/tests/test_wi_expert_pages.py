"""The Wi Expert pages on wi-web-service: the chat with the expert's
digital twin, the profile, and booking a call (slot + mock payment). The
database, the model and wi-super-root are faked."""
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from html import escape
from types import SimpleNamespace

import pytest

pytest.importorskip("wi_web_service")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from wi_common.db.models import ExpertRecommendation, User
from wi_common.experts import EXPERTS, get_expert
from wi_common.experts.profiles import PROFILES
from wi_web_service.experts import whatsapp_pages as pages
from wi_web_service.experts import whatsapp_twin as expert_twin


@pytest.fixture
def rows(monkeypatch):
    store = {}

    class _Session:
        async def get(self, model, key):
            if model is User:
                return store.get(("user", key))
            assert model is ExpertRecommendation
            return store.get(key)

    class _Ctx:
        async def __aenter__(self):
            return _Session()

        async def __aexit__(self, *exc):
            return False

    async def mark_paid(token):
        row = store.get(token)
        if row is None or row.paid_at is not None:
            return False
        row.paid_at = datetime.now(UTC)
        return True

    monkeypatch.setattr(pages, "db_manager", SimpleNamespace(session=lambda: _Ctx()))
    monkeypatch.setattr(pages, "_mark_paid", mark_paid)
    pages._asked.clear()
    return store


def _row(store, token="tok123", expert_id="priya-raman", question="How much should I raise for my seed round?",
         expires_in=timedelta(hours=1), reason="Has helped 80+ founders raise a seed round like yours"):
    store[token] = ExpertRecommendation(
        token=token, user_id=uuid.uuid4(), expert_id=expert_id, question=question, reason=reason,
        paid_at=None, expires_at=datetime.now(UTC) + expires_in,
    )
    return store[token]


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(pages.router)
    return TestClient(app)


@pytest.fixture
def notified(monkeypatch):
    calls = []

    async def notify(token, slot, tz):
        calls.append((token, slot, tz))
        return {"sent": True, "reminder": True, "when": "tomorrow at 4:00 PM IST"}

    monkeypatch.setattr(pages, "_notify_booked", notify)
    return calls


def _cfg(html):
    return json.loads(re.search(r'<script type="application/json" id="cfg">(.*?)</script>', html, re.S).group(1))


# --- the chat ---------------------------------------------------------------------

def test_the_chat_opens_with_the_question_and_a_highlighted_schedule_button_on_top(rows, client):
    _row(rows)
    html = client.get("/expert/tok123").text
    assert _cfg(html)["question"] == "How much should I raise for my seed round?"
    assert "Digital twin" in html and "Priya Raman" in html
    assert html.index("Book consultation") < html.index('id="thread"')        # above the chat
    assert "Talk to Priya live" in html and "30-minute consultation" in html and "with Priya personally" in html
    assert 'href="/expert/tok123/profile"' in html
    assert "Ask Priya a follow-up" in html
    assert "A consultation is a live call with Priya personally" in html


def test_old_answer_links_open_the_chat(rows, client):
    _row(rows)
    response = client.get("/expert/tok123/answer", follow_redirects=False)
    assert response.status_code == 307 and response.headers["location"] == "/expert/tok123"


def test_user_text_cannot_break_out_of_the_page(rows, client):
    _row(rows, question="</script><script>alert(1)</script>", reason="<b>x</b>")
    for path in ("/expert/tok123", "/expert/tok123/profile"):
        html = client.get(path).text
        assert "<script>alert(1)</script>" not in html and "<b>x</b>" not in html
    assert _cfg(client.get("/expert/tok123").text)["question"] == "</script><script>alert(1)</script>"


async def _fake_reply(expert, profile, history, message, *, user_id):
    return expert_twin.Answer(f"twin:{expert.id}:{len(history)}:{message}", {"summary": "s"})


def test_asking_returns_the_twins_reply_with_the_conversation(rows, client, monkeypatch):
    _row(rows)
    monkeypatch.setattr(pages.expert_twin, "reply", _fake_reply)
    first = client.post("/expert/tok123/ask", json={"message": "How much should I raise?"}).json()
    assert first == {"answer": "twin:priya-raman:0:How much should I raise?", "reply": {"summary": "s"}}
    history = [{"role": "user", "text": "How much?"}, {"role": "twin", "text": "Depends."}]
    follow = client.post("/expert/tok123/ask", json={"message": "We have $20k MRR", "history": history}).json()
    assert follow["answer"] == "twin:priya-raman:2:We have $20k MRR"


def test_asking_is_capped_per_link(rows, client, monkeypatch):
    _row(rows)
    monkeypatch.setattr(pages.expert_twin, "reply", _fake_reply)
    monkeypatch.setattr(pages, "MAX_QUESTIONS_PER_LINK", 2)
    for _ in range(2):
        assert client.post("/expert/tok123/ask", json={"message": "q"}).json()["answer"].startswith("twin:")
    assert "Book a consultation" in client.post("/expert/tok123/ask", json={"message": "q"}).json()["answer"]


def test_bad_ask_requests_are_refused(rows, client):
    _row(rows)
    assert client.post("/expert/tok123/ask", json={"message": ""}).status_code == 422
    assert client.post("/expert/tok123/ask", json={"message": "x" * 1001}).status_code == 422
    assert client.post("/expert/tok123/ask", json={"message": "q", "history": [{"role": "system", "text": "x"}]}).status_code == 422


# --- the profile ---------------------------------------------------------------------

def test_the_profile_shows_consultations_trust_certificates_linkedin_and_testimonials(rows, client):
    _row(rows)
    html = client.get("/expert/tok123/profile").text
    profile = PROFILES["priya-raman"]
    assert "640" in html and "consultations" in html
    assert "Why Wi recommends Priya" in html and "Has helped 80+ founders" in html
    assert "Why you can trust Priya" in html and profile.why_trust[0] in html
    assert all(escape(c.name) in html and escape(c.issuer) in html for c in profile.certificates)
    assert profile.linkedin.headline in html and "linkedin.com" not in html     # a summary, never a link
    assert all(t.author in html for t in profile.testimonials)
    assert 'href="/expert/tok123"' in html and "Schedule" in html


def test_every_expert_has_a_full_profile():
    assert set(PROFILES) == {e.id for e in EXPERTS}
    for profile in PROFILES.values():
        assert len(profile.why_trust) >= 3 and len(profile.certificates) >= 3 and len(profile.testimonials) >= 3


# --- booking ---------------------------------------------------------------------------

def _slot(hours=3):
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


def test_booking_records_the_payment_and_confirms_on_whatsapp(rows, client, notified):
    row = _row(rows)
    slot = _slot()
    data = client.post("/expert/tok123/book", json={"slot_utc": slot, "browser_tz": "Asia/Kolkata"}).json()
    assert data == {"booked": True, "already": False, "sent": True, "reminder": True, "when": "tomorrow at 4:00 PM IST"}
    assert row.paid_at is not None
    assert notified[0][0] == "tok123" and notified[0][1] == datetime.fromisoformat(slot) and notified[0][2] == "Asia/Kolkata"
    html = client.get("/expert/tok123").text
    assert "Consultation booked with Priya" in html and _cfg(html)["paid"] is True


def test_booking_twice_sends_one_confirmation(rows, client, notified):
    _row(rows)
    client.post("/expert/tok123/book", json={"slot_utc": _slot()})
    again = client.post("/expert/tok123/book", json={"slot_utc": _slot()}).json()
    assert again["already"] is True and len(notified) == 1


@pytest.mark.parametrize("slot", [
    (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
    (datetime.now(UTC) + timedelta(minutes=5)).isoformat(),
    (datetime.now(UTC) + timedelta(days=30)).isoformat(),
])
def test_a_slot_too_soon_past_or_far_off_is_refused(rows, client, notified, slot):
    row = _row(rows)
    response = client.post("/expert/tok123/book", json={"slot_utc": slot})
    assert response.status_code == 422 and row.paid_at is None and notified == []


def test_a_slot_without_a_zone_is_read_as_utc(rows, client, notified):
    _row(rows)
    naive = (datetime.now(UTC) + timedelta(hours=2)).replace(tzinfo=None, microsecond=0)
    assert client.post("/expert/tok123/book", json={"slot_utc": naive.isoformat()}).json()["booked"] is True
    assert notified[0][1] == naive.replace(tzinfo=UTC)


async def test_the_booking_notification_goes_to_super_root_with_the_service_token(monkeypatch):
    seen = {}

    class _Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"sent": True, "reminder": False, "when": "today at 5:00 PM"}

    class _Client:
        def __init__(self, timeout, headers):
            seen["headers"] = headers

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json):
            seen.update(url=url, json=json)
            return _Response()

    monkeypatch.setattr(pages.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(pages, "service_headers", lambda: {"X-Service-Token": "t"})
    slot = datetime(2026, 12, 3, 10, 30, tzinfo=UTC)
    result = await pages._notify_booked("tok", slot, "Asia/Kolkata")
    assert result["sent"] is True and seen["headers"] == {"X-Service-Token": "t"}
    assert seen["url"].endswith("/internal/expert-booked")
    assert seen["json"] == {"token": "tok", "slot_utc": slot.isoformat(), "browser_tz": "Asia/Kolkata"}


async def test_a_failed_notification_still_counts_as_booked(monkeypatch):
    class _Broken:
        def __init__(self, **_k):
            raise pages.httpx.ConnectError("down")

    monkeypatch.setattr(pages.httpx, "AsyncClient", _Broken)
    assert await pages._notify_booked("tok", datetime.now(UTC), None) == {"sent": False, "reminder": False}


async def test_mark_paid_only_counts_the_first_payment(monkeypatch):
    results = iter([1, 0])

    class _Session:
        async def execute(self, statement):
            assert "paid_at IS NULL" in str(statement)
            return SimpleNamespace(rowcount=next(results))

    class _Ctx:
        async def __aenter__(self):
            return _Session()

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(pages, "db_manager", SimpleNamespace(session=lambda: _Ctx()))
    assert await pages._mark_paid("tok") is True
    assert await pages._mark_paid("tok") is False


# --- links that don't work ---------------------------------------------------------------

@pytest.mark.parametrize("token", ["missing", "x" * 40])
def test_unknown_tokens_are_not_found(rows, client, token):
    response = client.get(f"/expert/{token}")
    assert response.status_code == 404 and "expired" in response.text


def test_expired_links_are_not_found(rows, client, notified):
    _row(rows, expires_in=timedelta(seconds=-1))
    assert client.get("/expert/tok123").status_code == 404
    assert client.get("/expert/tok123/profile").status_code == 404
    assert client.post("/expert/tok123/ask", json={"message": "q"}).status_code == 404
    assert client.post("/expert/tok123/book", json={"slot_utc": _slot()}).status_code == 404
    assert notified == []


def test_every_expert_has_an_image_file_and_the_page_and_whatsapp_card_use_the_same_one(rows, client):
    from pathlib import Path

    from wi_common.experts import avatar_url
    from wi_super_root.whatsapp.cards.carousel_cards import build_expert_cards

    static = Path(pages.__file__).parent.parent / "static" / "experts"
    for expert in EXPERTS:
        image = static / f"{expert.id}.png"
        assert image.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", expert.id

        _row(rows, token=f"t-{expert.id}", expert_id=expert.id)
        page = client.get(f"/expert/t-{expert.id}/profile").text
        assert f'src="/static/experts/{expert.id}.png"' in page
        card = build_expert_cards([{"token": "x", "expert_id": expert.id, "reason": ""}], "https://beta.getwi.app")[0]
        assert card["image_url"] == "https://beta.getwi.app" + avatar_url(expert)


# --- the twin ---------------------------------------------------------------------------

class _FakeLLM:
    def __init__(self, reply="", error=None):
        self.reply, self.error, self.calls = reply, error, []

    def complete(self, system, user, max_tokens, response_format, temperature):
        self.calls.append((system, user))
        if self.error:
            raise self.error
        return self.reply


REPLY = {
    "summary": "Raise for 18 months of runway.", "points_title": "How to size the round",
    "points": [{"title": "Start from the milestone", "detail": "Work out what you must prove next."}],
    "next_step": {"heading": "Let's make this specific", "text": "We can size it together.", "question": "What's your burn?",
                  "options": ["Under $50k", "$50k+"]},
    "sources": [{"label": "SEC - Regulation D", "url": "https://www.sec.gov/"}, {"label": "bad", "url": "javascript:alert(1)"}],
    "suggestions": ["How much dilution is normal?"], "booking": "Discuss your raise with Priya",
}


async def test_the_twin_answers_in_the_experts_voice_with_the_conversation(monkeypatch):
    llm = _FakeLLM(json.dumps(REPLY))
    monkeypatch.setattr(expert_twin, "_client", lambda usage: llm)
    expert = get_expert("priya-raman")
    history = [expert_twin.ChatMessage(role="user", text="How much should I raise?"),
               expert_twin.ChatMessage(role="twin", text="What's your traction?")]
    answer = await expert_twin.reply(expert, PROFILES[expert.id], history, "$20k MRR", user_id=uuid.uuid4())
    assert answer.structured["summary"] == "Raise for 18 months of runway."
    assert [s["url"] for s in answer.structured["sources"]] == ["https://www.sec.gov/"]      # only https links
    assert answer.text.startswith("Raise for 18 months of runway.") and "- Start from the milestone:" in answer.text
    system, prompt = llm.calls[0]
    assert "digital twin of Priya Raman" in system and "Accuracy first" in system
    assert PROFILES["priya-raman"].why_trust[0] in system
    assert "User: How much should I raise?" in prompt and "Priya: What's your traction?" in prompt
    assert prompt.rstrip().endswith("Reply as Priya.") and "User: $20k MRR" in prompt


async def test_the_twin_only_sees_the_last_turns(monkeypatch):
    llm = _FakeLLM(json.dumps(REPLY))
    monkeypatch.setattr(expert_twin, "_client", lambda usage: llm)
    history = [expert_twin.ChatMessage(role="user", text=f"m{i}") for i in range(30)]
    await expert_twin.reply(get_expert("mei-lin"), None, history, "now", user_id=uuid.uuid4())
    prompt = llm.calls[0][1]
    assert "m29" in prompt and "m17" not in prompt


async def test_a_failed_first_answer_falls_back_to_the_prewritten_one(monkeypatch):
    monkeypatch.setattr(expert_twin, "_client", lambda usage: _FakeLLM(error=RuntimeError("budget")))
    expert = get_expert("priya-raman")
    assert await expert_twin.reply(expert, None, [], "How much?", user_id=uuid.uuid4()) == expert_twin.Answer(expert.answer)
    follow = await expert_twin.reply(expert, None, [expert_twin.ChatMessage(role="user", text="x")], "y", user_id=uuid.uuid4())
    assert follow == expert_twin.Answer(expert_twin.FOLLOW_UP_FAILED)


async def test_an_empty_model_reply_is_treated_as_a_failure(monkeypatch):
    monkeypatch.setattr(expert_twin, "_client", lambda usage: _FakeLLM(json.dumps({**REPLY, "summary": ""})))
    expert = get_expert("ravi-iyer")
    assert await expert_twin.reply(expert, None, [], "q", user_id=uuid.uuid4()) == expert_twin.Answer(expert.answer)


def test_the_twin_is_attributed_to_its_own_feature(monkeypatch):
    seen = {}
    monkeypatch.setattr(expert_twin, "build_client", lambda *a, usage: seen.setdefault("usage", usage))
    expert_twin._client(expert_twin.LLMUsage(expert_twin.Feature.EXPERT_TWIN, None))
    assert seen["usage"].feature == "expert.twin"


# --- a generated expert (wi_common.experts.generated) ------------------------------------

GENERATED = {
    "name": "Ananya Rao", "gender": "Woman", "title": "Pediatric sleep and child care specialist",
    "location": "Bengaluru, India", "years": 14, "rating": 4.87, "reviews": 312, "consultations": 1840,
    "currency": "₹", "price": 2500, "price_unit": "30-min call",
    "bio": "Pediatric nurse turned child care consultant helping Bengaluru parents with sleep, routines and care.",
    "credentials": ["MSc Pediatric Nursing", "Ex-Rainbow Children's Hospital", "1,800+ families"],
    "specialties": ["Newborn sleep", "Choosing a nanny", "Daycare readiness"],
    "why_trust": ["Guided 1,800+ Bengaluru families", "14 years in pediatric care", "Vets nannies and daycares herself"],
    "certificates": [{"name": "Certified Child Sleep Consultant", "issuer": "Family Sleep Institute", "year": 2017},
                     {"name": "Pediatric First Aid", "issuer": "Indian Red Cross Society", "year": 2023}],
    "linkedin_headline": "Child care & pediatric sleep specialist | Bengaluru", "linkedin_recommendations": 44,
    "testimonials": [{"author": "Kavya S.", "context": "Mother of a 6-month-old", "text": "Our baby sleeps through the night after two weeks."}],
    "languages": ["English", "Kannada", "Hindi"], "response_time": "within 1 hour", "repeat_clients": 72,
    "reason": "Has helped 1,800+ Bengaluru parents find and vet child care",
    "answer": "Happy to help you find the right care.\n\n- First decide: nanny, daycare or both.\n- Visit two daycares this week.",
}


def _generated_row(store, token="gen1", **overrides):
    row = _row(store, token=token, expert_id="gen-ananya-rao", question="i am looking for a child care specialist",
               reason=GENERATED["reason"])
    row.expert_profile = {**GENERATED, **overrides}
    return row


def test_a_generated_expert_gets_the_same_chat_and_profile(rows, client):
    _generated_row(rows)
    chat = client.get("/expert/gen1").text
    assert "Ananya Rao" in chat and "Pediatric sleep and child care specialist" in chat
    assert "₹2,500" in chat and _cfg(chat)["price"] == "₹2,500"
    profile = client.get("/expert/gen1/profile").text
    assert "1,840" in profile and "Guided 1,800+ Bengaluru families" in profile
    assert "Certified Child Sleep Consultant" in profile and "Kavya S." in profile
    assert "Child care &amp; pediatric sleep specialist | Bengaluru" in profile
    assert 'src="/static/experts/' in profile


def test_the_first_answer_of_a_generated_expert_is_instant(rows, client, monkeypatch):
    _generated_row(rows)

    async def no_model(*_a, **_k):
        raise AssertionError("the first answer was written with the expert")

    monkeypatch.setattr(pages.expert_twin, "reply", no_model)
    answer = client.post("/expert/gen1/ask", json={"message": "i am looking for a child care specialist"}).json()
    assert answer == {"answer": GENERATED["answer"], "reply": None}


def test_follow_ups_to_a_generated_expert_go_to_the_twin_with_its_profile(rows, client, monkeypatch):
    _generated_row(rows)
    seen = {}

    async def reply(expert, profile, history, message, *, user_id):
        seen.update(name=expert.name, trust=profile.why_trust[0], message=message)
        return expert_twin.Answer("ok")

    monkeypatch.setattr(pages.expert_twin, "reply", reply)
    history = [{"role": "user", "text": "q"}, {"role": "twin", "text": "a"}]
    assert client.post("/expert/gen1/ask", json={"message": "how much is a nanny?", "history": history}).json() == {"answer": "ok", "reply": None}
    assert seen == {"name": "Ananya Rao", "trust": "Guided 1,800+ Bengaluru families", "message": "how much is a nanny?"}


def test_a_broken_stored_expert_is_not_found(rows, client):
    _generated_row(rows, rating="very good")
    assert client.get("/expert/gen1").status_code == 404


def test_a_generated_experts_structured_first_reply_comes_back_instantly(rows, client):
    _generated_row(rows, first_reply=REPLY, answer="")
    data = client.post("/expert/gen1/ask", json={"message": "i am looking for a child care specialist"}).json()
    assert data["reply"]["summary"] == "Raise for 18 months of runway." and data["answer"].startswith("Raise for 18")
    assert [s["label"] for s in data["reply"]["sources"]] == ["SEC - Regulation D"]


def test_the_askers_first_name_is_shown_over_their_messages(rows, client):
    row = _row(rows)
    rows[("user", row.user_id)] = SimpleNamespace(name="Asha Rao")
    assert _cfg(client.get("/expert/tok123").text)["asker"] == "Asha"
    rows[("user", row.user_id)] = SimpleNamespace(name=None)
    assert _cfg(client.get("/expert/tok123").text)["asker"] == ""          # the page says "You"
