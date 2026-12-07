"""Wi Expert on the WhatsApp side: picking experts, the cards, and how
they are sent. The LLM, the database and Meta are all faked."""
import json
import uuid
from types import SimpleNamespace

import pytest

from wi_common.experts import EXPERTS
from wi_meta import Rejected, Sent
from wi_super_root.demo import expert as expert_rec
from wi_super_root.whatsapp import webhook as hook
from wi_super_root.whatsapp.cards import carousel_cards

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")


class _FakeLLM:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def complete(self, system, user, max_tokens, response_format, temperature):
        self.calls.append((system, user, response_format))
        if self.error:
            raise self.error
        return json.dumps(self.reply)


GENERATED = {
    "name": "Ananya Rao", "gender": "Woman", "title": "Pediatric sleep and child care specialist",
    "location": "Bengaluru, India", "years": 14, "rating": 4.8, "reviews": 312, "consultations": 1840,
    "currency": "₹", "price": 2500, "price_unit": "30-min call",
    "bio": "Pediatric nurse turned child care consultant.", "credentials": ["MSc Pediatric Nursing"],
    "specialties": ["Newborn sleep"], "why_trust": ["Guided 1,800+ families"],
    "certificates": [{"name": "Certified Child Sleep Consultant", "issuer": "Family Sleep Institute", "year": 2017}],
    "linkedin_headline": "Child care specialist", "linkedin_recommendations": 44,
    "testimonials": [{"author": "Kavya S.", "context": "Parent", "text": "Brilliant."}],
    "languages": ["English", "Kannada"], "response_time": "within 1 hour", "repeat_clients": 72,
    "reason": "Has helped 1,800+ Bengaluru parents find and vet child care",
    "answer": "Happy to help you find the right care for your child.",
}


@pytest.fixture
def saved(monkeypatch):
    added = []
    users = {}

    class _Session:
        def add(self, row):
            added.append(row)

        async def get(self, model, key):
            return users.get(key)

    class _Ctx:
        async def __aenter__(self):
            return _Session()

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(expert_rec, "db_manager", SimpleNamespace(session=lambda: _Ctx()))
    return SimpleNamespace(rows=added, users=users)


def _use_llm(monkeypatch, llm):
    monkeypatch.setattr(expert_rec, "_client", lambda usage: llm)


async def test_an_expert_is_generated_for_the_question_where_the_user_lives(monkeypatch, saved):
    saved.users[TEST_USER] = SimpleNamespace(location_city="Bengaluru", location_country="India", location_area="HSR Layout")
    llm = _FakeLLM({"needs_expert": True, "expert": GENERATED})
    _use_llm(monkeypatch, llm)
    result = await expert_rec.get_expert_result(TEST_USER, "i am looking for a child care specialist")

    system, question, response_format = llm.calls[0]
    assert "Bengaluru, India" in system and "HSR Layout" not in system      # city and country only
    assert question == "i am looking for a child care specialist"
    assert response_format["json_schema"]["strict"] is True
    assert result.kind == "expert" and "Ananya Rao" in result.addendum
    (row,) = saved.rows
    assert row.user_id == TEST_USER and row.expert_id == "gen-ananya-rao" and len(row.token) >= 20
    assert row.expert_profile["title"] == "Pediatric sleep and child care specialist"
    assert row.expert_profile["avatar"] in {"priya-raman", "mei-lin"}
    (card,) = result.candidates
    assert card["token"] == row.token and card["profile"] == row.expert_profile


async def test_without_a_known_city_the_model_picks_one_from_the_message(monkeypatch, saved):
    llm = _FakeLLM({"needs_expert": False, "expert": None})
    _use_llm(monkeypatch, llm)
    await expert_rec.get_expert_result(TEST_USER, "my visa expires next week")
    assert "pick the country their message suggests" in llm.calls[0][0]


async def test_small_talk_gets_no_expert(monkeypatch, saved):
    _use_llm(monkeypatch, _FakeLLM({"needs_expert": False, "expert": None}))
    result = await expert_rec.get_expert_result(TEST_USER, "hi")
    assert result.addendum == "" and result.candidates == [] and saved.rows == []


@pytest.mark.parametrize("reply", [
    None,                                                       # the call fails
    {"needs_expert": True, "expert": None},
    {"needs_expert": True, "expert": {**GENERATED, "rating": 9.5}},   # fails validation
])
async def test_a_failed_or_unusable_generation_means_no_expert(monkeypatch, saved, reply):
    _use_llm(monkeypatch, _FakeLLM(reply, error=RuntimeError("429") if reply is None else None))
    assert (await expert_rec.get_expert_result(TEST_USER, "help with my taxes")).candidates == []
    assert saved.rows == []


def test_the_generated_card_shows_the_local_price():
    card = {"token": "t", "expert_id": "gen-ananya-rao", "reason": GENERATED["reason"], "profile": GENERATED}
    (built,) = carousel_cards.build_expert_cards([card], "https://beta.getwi.app")
    assert "Ananya Rao" in built["body_text"] and "₹2,500 / 30-min call" in built["body_text"]
    assert built["button_text"] == "Ask Ananya" and built["button_url"] == "https://beta.getwi.app/expert/t"
    assert len(built["body_text"]) <= 160


def test_cards_fit_whatsapps_limits_and_link_to_the_expert_page():
    cards = [{"token": f"tok{i}", "expert_id": e.id, "reason": "A very long reason " * 20} for i, e in enumerate(EXPERTS)]
    cards.append({"token": "gone", "expert_id": "nobody", "reason": ""})
    built = carousel_cards.build_expert_cards(cards, "https://beta.getwi.app/")
    assert len(built) == len(EXPERTS)
    for card, expert in zip(built, EXPERTS, strict=True):
        assert len(card["body_text"]) <= 160
        assert expert.name in card["body_text"]
        assert card["button_text"] == f"Ask {expert.first_name}" and len(card["button_text"]) <= 20
        assert card["button_url"].startswith("https://beta.getwi.app/expert/tok")
        assert card["image_url"] == f"https://beta.getwi.app/static/experts/{expert.id}.png"


@pytest.fixture
def sent(monkeypatch):
    out = SimpleNamespace(carousels=[], texts=[], templates=[], template_result=Rejected(http_status=404, code="132001", message="Template does not exist", retryable=False))

    def send_template(to, name, language, cards):
        out.templates.append((to, name, language, cards))
        return out.template_result

    monkeypatch.setattr(hook, "send_carousel_template", send_template)
    monkeypatch.setattr(hook, "send_carousel_message", lambda to, body, cards: out.carousels.append((to, body, cards)))
    monkeypatch.setattr(hook, "send_text_message", lambda to, body: out.texts.append((to, body)))
    monkeypatch.setattr(hook, "get_settings", lambda: SimpleNamespace(app=SimpleNamespace(web_service_url="https://beta.getwi.app")))
    return out


async def test_two_or_more_experts_go_out_as_the_approved_template(sent):
    sent.template_result = Sent(wamid="wamid.t")
    cards = [{"token": "a", "expert_id": "mei-lin", "reason": "r"}, {"token": "b", "expert_id": "ravi-iyer", "reason": "r"}]
    await hook._send_expert_carousel("14155550100", cards, "q")
    assert [t[1] for t in sent.templates] == ["wi_expert_2_v1"]
    assert sent.carousels == [] and sent.texts == []
    first = sent.templates[0][3][0]
    assert first["image_url"] == "https://beta.getwi.app/static/experts/mei-lin.png" and first["url_param"] == "a"


async def test_three_experts_use_the_three_card_template(sent):
    sent.template_result = Sent(wamid="wamid.t")
    cards = [{"token": t, "expert_id": e, "reason": "r"} for t, e in (("a", "mei-lin"), ("b", "ravi-iyer"), ("c", "sara-cohen"))]
    await hook._send_expert_carousel("14155550100", cards, "q")
    assert [t[1] for t in sent.templates] == ["wi_expert_3_v1"] and len(sent.templates[0][3]) == 3


async def test_a_rejected_template_falls_back_to_the_session_carousel(sent):
    cards = [{"token": "a", "expert_id": "mei-lin", "reason": "r"}, {"token": "b", "expert_id": "ravi-iyer", "reason": "r"}]
    await hook._send_expert_carousel("14155550100", cards, "q")
    assert len(sent.templates) == 1
    assert len(sent.carousels) == 1 and len(sent.carousels[0][2]) == 2 and sent.texts == []


async def test_a_single_expert_goes_out_as_one_image_card(sent, monkeypatch):
    out = []
    monkeypatch.setattr(hook, "send_cta_url_card", lambda *a: out.append(a) or "wamid.c")
    await hook._send_expert_carousel("14155550100", [{"token": "a", "expert_id": "mei-lin", "reason": "r"}], "q")
    assert sent.carousels == [] and sent.templates == []
    assert sent.texts == [("14155550100", hook.EXPERT_INTRO_MESSAGE)]      # its own message, before the card
    assert "*Here is the Wi Expert who can help*" in hook.EXPERT_INTRO_MESSAGE
    to, image, body, button, url = out[0]
    assert "Here is the Wi Expert" not in body
    assert image == "https://beta.getwi.app/static/experts/mei-lin.png"
    assert "Mei Lin" in body and button == "Ask Mei" and url == "https://beta.getwi.app/expert/a"


async def test_a_single_expert_falls_back_to_text_if_the_card_fails(sent, monkeypatch):
    monkeypatch.setattr(hook, "send_cta_url_card", lambda *a: None)
    await hook._send_expert_carousel("14155550100", [{"token": "a", "expert_id": "mei-lin", "reason": "r"}], "q")
    assert sent.texts == [("14155550100", hook.EXPERT_INTRO_MESSAGE),
                          ("14155550100", "Mei Lin (CPA, personal and small business tax). "
                                          "Ask Mei: https://beta.getwi.app/expert/a")]


def test_template_cards_stay_within_metas_160_character_card_body():
    from wi_super_root.whatsapp.cards import expert_template as tpl

    for expert in EXPERTS:
        for reason in ("", "short", "A very long reason that goes on " * 10):
            params = tpl.card_params(expert, reason)
            body = tpl.CARD_BODY.replace("{{1}}", params[0]).replace("{{2}}", params[1]).replace("{{3}}", params[2])
            assert len(body) <= 160, (expert.id, len(body))
            assert all("\n" not in p for p in params)


def test_template_definitions_match_what_the_send_fills_in():
    from wi_super_root.whatsapp.cards import expert_template as tpl

    for count, name in tpl.TEMPLATE_NAMES.items():
        d = tpl.definition(count, "h")
        assert d["name"] == name and d["category"] == "MARKETING"
        cards = d["components"][1]["cards"]
        assert len(cards) == count
        shapes = {tuple(c["type"] for c in card["components"]) for card in cards}
        assert shapes == {("HEADER", "BODY", "BUTTONS")}
        for card in cards:
            button = card["components"][2]["buttons"][0]
            assert button["url"] == "https://beta.getwi.app/expert/{{1}}" and len(button["text"]) <= 25
            assert len(card["components"][1]["example"]["body_text"][0]) == 3


async def test_the_expert_gets_the_users_own_words_and_circle_the_message(monkeypatch):
    from wi_super_root import demo

    seen = {}

    async def circle(user_id, body, **_):
        seen["circle"] = body
        return demo.RecommendationResult()

    async def expert(user_id, question, **_):
        seen["expert"] = question
        return demo.RecommendationResult()

    flags = SimpleNamespace(circle_recommendations_enabled=True, expert_recommendations_enabled=True)
    monkeypatch.setattr(demo, "get_data_access_settings", lambda: SimpleNamespace(feature_flags=flags))
    monkeypatch.setattr(demo, "get_recommendation_result", circle)
    monkeypatch.setattr(demo, "get_expert_result", expert)
    await demo.compute_recommendation(TEST_USER, "bangkok and phuket", "hotels i can book?\nbangkok and phuket")
    assert seen == {"circle": "bangkok and phuket", "expert": "hotels i can book?\nbangkok and phuket"}
    await demo.compute_recommendation(TEST_USER, "child care specialist")
    assert seen["expert"] == "child care specialist"


async def test_already_decided_the_model_never_judges_relevance_again(monkeypatch, saved):
    """The criticality gate already decided (one decision per turn): the
    prompt says so, and a stray needs_expert=false doesn't drop the card."""
    llm = _FakeLLM({"needs_expert": False, "expert": GENERATED})
    _use_llm(monkeypatch, llm)
    result = await expert_rec.get_expert_result(TEST_USER, "help with my taxes", decided=True)
    system = llm.calls[0][0]
    assert "already been judged" in system and "First decide" not in system
    assert result.kind == "expert"


async def test_context_from_the_connector_shapes_the_match_and_stays_with_the_link(monkeypatch, saved):
    llm = _FakeLLM({"needs_expert": True, "expert": GENERATED})
    _use_llm(monkeypatch, llm)
    await expert_rec.get_expert_result(TEST_USER, "how do i prepare for system design interviews",
                                       context="What their assistant knows about them:\nBackend engineer",
                                       keep={"conversation": "", "about_user": "Backend engineer"})
    _, message, _ = llm.calls[0]
    assert message.startswith("how do i prepare for system design interviews\n\n" + expert_rec.CONTEXT_MARK)
    assert "Backend engineer" in message
    (row,) = saved.rows
    assert row.expert_profile["context"] == {"about_user": "Backend engineer"}      # empty parts are not kept
    # The page reads the same profile: the extra key doesn't break it.
    from wi_common.experts import generated
    assert generated.parse(row.expert_profile) is not None
