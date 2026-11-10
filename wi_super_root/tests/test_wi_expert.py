"""Wi Expert on the WhatsApp side: picking experts, the cards, and how
they are sent. The LLM, the database and Meta are all faked."""
import json
import uuid
from types import SimpleNamespace

import pytest

from wi_common.experts import EXPERTS
from wi_super_root.agent.channel import carousel_cards
from wi_super_root.agent.channel import meta_webhook as hook
from wi_super_root.agent.recommendations import expert as expert_rec


class _FakeLLM:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def complete(self, system, user, max_tokens, response_format, temperature):
        self.calls.append((system, user, response_format))
        if self.error:
            raise self.error
        return json.dumps(self.reply)


def _use_llm(monkeypatch, llm):
    monkeypatch.setattr(expert_rec, "_fast_client", lambda: llm)


async def test_picks_keep_known_experts_in_order_without_duplicates(monkeypatch):
    long_reason = "x" * 500
    _use_llm(monkeypatch, _FakeLLM({"experts": [
        {"id": "priya-raman", "reason": "Raised seed rounds like yours"},
        {"id": "not-an-expert", "reason": "?"},
        {"id": "priya-raman", "reason": "again"},
        {"id": "mei-lin", "reason": long_reason},
        {"id": "ravi-iyer", "reason": "Plans finances"},
        {"id": "sara-cohen", "reason": "one too many"},
    ]}))
    picks = await expert_rec.pick_experts("how do I raise a seed round?")
    assert [p[0] for p in picks] == ["priya-raman", "mei-lin", "ravi-iyer"]
    assert picks[0][1] == "Raised seed rounds like yours"
    assert len(picks[1][1]) == 140


async def test_small_talk_gets_no_experts(monkeypatch):
    _use_llm(monkeypatch, _FakeLLM({"experts": []}))
    assert await expert_rec.pick_experts("hi") == []
    result = await expert_rec.get_expert_result(uuid.uuid4(), "hi")
    assert result.addendum == "" and result.candidates == []


async def test_an_llm_failure_means_no_experts(monkeypatch):
    _use_llm(monkeypatch, _FakeLLM(error=RuntimeError("429")))
    assert await expert_rec.pick_experts("help with my taxes") == []


async def test_the_llm_can_only_choose_ids_from_the_pool(monkeypatch):
    llm = _FakeLLM({"experts": []})
    _use_llm(monkeypatch, llm)
    await expert_rec.pick_experts("help with my visa")
    schema = llm.calls[0][2]["json_schema"]["schema"]
    assert schema["properties"]["experts"]["items"]["properties"]["id"]["enum"] == [e.id for e in EXPERTS]


async def test_each_pick_is_saved_with_its_own_unguessable_token(monkeypatch):
    added = []

    class _Session:
        def add(self, row):
            added.append(row)

    class _Ctx:
        async def __aenter__(self):
            return _Session()

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(expert_rec, "db_manager", SimpleNamespace(session=lambda: _Ctx()))
    _use_llm(monkeypatch, _FakeLLM({"experts": [
        {"id": "daniel-okafor", "reason": "Handles H-1B transfers"},
        {"id": "aisha-khan", "reason": "Helps with job changes"},
    ]}))
    user_id = uuid.uuid4()
    result = await expert_rec.get_expert_result(user_id, "can I switch jobs on an H-1B?")

    assert result.kind == "expert" and len(result.candidates) == 2
    assert [r.expert_id for r in added] == ["daniel-okafor", "aisha-khan"]
    tokens = {r.token for r in added}
    assert len(tokens) == 2 and all(len(t) >= 20 for t in tokens)
    assert {c["token"] for c in result.candidates} == tokens
    assert all(r.user_id == user_id and r.question == "can I switch jobs on an H-1B?" for r in added)
    assert "Daniel Okafor" in result.addendum


def test_cards_fit_whatsapps_limits_and_link_to_the_expert_page():
    cards = [{"token": f"tok{i}", "expert_id": e.id, "reason": "A very long reason " * 20} for i, e in enumerate(EXPERTS)]
    cards.append({"token": "gone", "expert_id": "nobody", "reason": ""})
    built = carousel_cards.build_expert_cards(cards, "https://beta.getwi.app/")
    assert len(built) == len(EXPERTS)
    for card, expert in zip(built, EXPERTS):
        assert len(card["body_text"]) <= 160
        assert expert.name in card["body_text"]
        assert len(card["button_text"]) <= 20
        assert card["button_url"].startswith("https://beta.getwi.app/expert/tok")
        assert card["image_url"] == f"https://beta.getwi.app/static/experts/{expert.id}.png"


@pytest.fixture
def sent(monkeypatch):
    out = SimpleNamespace(carousels=[], texts=[])
    monkeypatch.setattr(hook, "send_carousel_message", lambda to, body, cards: out.carousels.append((to, body, cards)))
    monkeypatch.setattr(hook, "send_text_message", lambda to, body: out.texts.append((to, body)))
    monkeypatch.setattr(hook, "get_settings", lambda: SimpleNamespace(app=SimpleNamespace(web_service_url="https://beta.getwi.app")))
    return out


async def test_two_or_more_experts_go_out_as_a_carousel(sent):
    cards = [{"token": "a", "expert_id": "mei-lin", "reason": "r"}, {"token": "b", "expert_id": "ravi-iyer", "reason": "r"}]
    await hook._send_expert_carousel("14155550100", cards, "q")
    assert len(sent.carousels) == 1 and len(sent.carousels[0][2]) == 2 and sent.texts == []


async def test_a_single_expert_goes_out_as_a_text_with_the_link(sent):
    await hook._send_expert_carousel("14155550100", [{"token": "a", "expert_id": "mei-lin", "reason": "r"}], "q")
    assert sent.carousels == []
    assert sent.texts == [("14155550100", "Mei Lin (CPA, personal and small business tax) can help with this. "
                                          "See how they'd answer: https://beta.getwi.app/expert/a")]
