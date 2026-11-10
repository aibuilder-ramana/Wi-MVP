"""The Wi Expert pages on wi-web-service: profile, digital twin answer and
the mock payment, with the database faked."""
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("wi_web_service")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from wi_common.db.models import ExpertRecommendation  # noqa: E402
from wi_web_service import expert as pages  # noqa: E402


@pytest.fixture
def rows(monkeypatch):
    store = {}

    class _Session:
        async def get(self, model, key):
            assert model is ExpertRecommendation
            return store.get(key)

    class _Ctx:
        async def __aenter__(self):
            return _Session()

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(pages, "db_manager", SimpleNamespace(session=lambda: _Ctx()))
    return store


def _row(store, token="tok123", expert_id="priya-raman", question="How much should I raise for my seed round?",
         expires_in=timedelta(hours=1), reason="Has helped 80+ founders raise a seed round like yours"):
    store[token] = ExpertRecommendation(
        token=token, user_id=uuid.uuid4(), expert_id=expert_id, question=question, reason=reason,
        paid_at=None, expires_at=datetime.now(timezone.utc) + expires_in,
    )
    return store[token]


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(pages.router)
    return TestClient(app)


def test_profile_shows_the_expert_and_why_they_were_picked(rows, client):
    _row(rows)
    html = client.get("/expert/tok123").text
    assert "Priya Raman" in html and "Startup fundraising advisor" in html
    assert "Why Wi recommends Priya" in html
    assert "Has helped 80+ founders raise a seed round like yours" in html
    assert 'href="/expert/tok123/answer"' in html
    assert "Talk to Priya" in html and "$59" in html


def test_answer_page_shows_the_question_and_the_twins_answer(rows, client):
    _row(rows)
    html = client.get("/expert/tok123/answer").text
    assert "How much should I raise for my seed round?" in html
    assert "Digital twin" in html
    assert "post-money SAFE" in html
    assert "<ul>" in html and "<li>" in html
    assert "isn't Priya personally" in html


def test_user_text_is_escaped(rows, client):
    _row(rows, question="<script>alert(1)</script>", reason="<b>x</b>")
    for path in ("/expert/tok123", "/expert/tok123/answer"):
        html = client.get(path).text
        assert "<script>alert(1)</script>" not in html and "<b>x</b>" not in html
        assert "&lt;script&gt;" in html or "&lt;b&gt;" in html


@pytest.mark.parametrize("token", ["missing", "x" * 40])
def test_unknown_tokens_are_not_found(rows, client, token):
    response = client.get(f"/expert/{token}")
    assert response.status_code == 404 and "expired" in response.text


def test_expired_links_are_not_found(rows, client):
    _row(rows, expires_in=timedelta(seconds=-1))
    assert client.get("/expert/tok123").status_code == 404
    assert client.get("/expert/tok123/answer").status_code == 404
    assert client.post("/expert/tok123/pay").status_code == 404


def test_paying_unlocks_the_whatsapp_chat(rows, client):
    row = _row(rows)
    response = client.post("/expert/tok123/pay")
    assert response.status_code == 200
    data = response.json()
    assert data["paid"] is True
    assert data["chat_url"].startswith(f"https://wa.me/{pages.DEMO_CONTACT_NUMBER}?text=")
    assert row.paid_at is not None
    assert 'class="card is-paid"' in client.get("/expert/tok123").text


def test_paying_twice_keeps_the_first_payment_time(rows, client):
    row = _row(rows)
    client.post("/expert/tok123/pay")
    first = row.paid_at
    client.post("/expert/tok123/pay")
    assert row.paid_at == first


def test_every_expert_has_an_image_file_and_the_page_and_whatsapp_card_use_the_same_one(rows, client):
    from pathlib import Path

    from wi_common.experts import EXPERTS, avatar_url
    from wi_super_root.agent.channel.carousel_cards import build_expert_cards

    static = Path(pages.__file__).parent / "static" / "experts"
    for expert in EXPERTS:
        image = static / f"{expert.id}.png"
        assert image.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", expert.id

        _row(rows, token=f"t-{expert.id}", expert_id=expert.id)
        page = client.get(f"/expert/t-{expert.id}").text
        assert f'src="/static/experts/{expert.id}.png"' in page
        card = build_expert_cards([{"token": "x", "expert_id": expert.id, "reason": ""}], "https://beta.getwi.app")[0]
        assert card["image_url"] == "https://beta.getwi.app" + avatar_url(expert)
