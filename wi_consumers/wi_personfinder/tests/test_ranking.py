import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from llm_gateway.usage import Feature, LLMUsage
from wi_personfinder import ranking
from wi_personfinder.ranking import rank_candidates
from wi_personfinder.signals import CandidateSignals, EvidenceSignal

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")


class FakeClient:
    def __init__(self, payload):
        self.payload = payload

    def complete(self, *args, **kwargs):
        return json.dumps(self.payload)


def _candidate(candidate_id: str, topical_hits: int = 1) -> CandidateSignals:
    return CandidateSignals(
        candidate_id=candidate_id,
        display_name=candidate_id,
        email=candidate_id,
        interaction_count=4,
        last_interaction=datetime(2026, 10, 1, tzinfo=UTC),
        topical_hit_count=topical_hits,
        signal_score=0.7,
        evidence=[
            EvidenceSignal(
                source_type="gmail",
                reference_id="msg-1",
                observed_at=datetime(2026, 10, 1, tzinfo=UTC),
                summary="Email subject: Seed fundraising",
                searchable_text="Seed fundraising",
            )
        ],
    )


async def test_ranker_rejects_unknown_and_duplicate_candidate_ids():
    candidates = [_candidate("a@example.com"), _candidate("b@example.com")]
    client = FakeClient(
        {
            "matches": [
                {"candidate_id": "missing@example.com", "reasons": ["invented"]},
                {
                    "candidate_id": "a@example.com",
                    "reasons": ["Discussed seed fundraising"],
                },
                {"candidate_id": "a@example.com", "reasons": ["duplicate"]},
            ]
        }
    )
    ranked = await rank_candidates(
        candidates, "seed fundraising", None, 3, client=client, user_id=TEST_USER
    )
    assert ranked == [
        {
            "candidate_id": "a@example.com",
            "reasons": ["Discussed seed fundraising"],
        }
    ]


async def test_ranker_honors_max_results():
    candidates = [_candidate("a@example.com"), _candidate("b@example.com")]
    client = FakeClient(
        {
            "matches": [
                {"candidate_id": "a@example.com", "reasons": ["one"]},
                {"candidate_id": "b@example.com", "reasons": ["two"]},
            ]
        }
    )
    ranked = await rank_candidates(
        candidates, "seed fundraising", None, 1, client=client, user_id=TEST_USER
    )
    assert [item["candidate_id"] for item in ranked] == ["a@example.com"]


# --- failures and the deterministic fallback ----------------------------------------



class FailingClient:
    def complete(self, *args, **kwargs):
        raise RuntimeError("provider down")


async def test_no_candidates_needs_no_call():
    assert await rank_candidates([], "anything", None, 3, client=FailingClient(), user_id=TEST_USER) == []


async def test_a_failed_call_falls_back_to_topical_candidates_only():
    topical, other = _candidate("a@example.com", topical_hits=2), _candidate("b@example.com", topical_hits=0)
    ranked = await rank_candidates([topical, other], "seed fundraising", None, 3, client=FailingClient(), user_id=TEST_USER)
    assert ranked == [{"candidate_id": "a@example.com", "reasons": [
        "Their recent interactions include the topic you asked about", "You have 4 recorded interactions with them",
    ]}]


async def test_the_fallback_without_keywords_lists_everyone_up_to_the_limit():
    one = _candidate("a@example.com", topical_hits=0)
    one.interaction_count = 1
    ranked = await rank_candidates([one, _candidate("b@example.com", topical_hits=0)], "who?", None, 1,
                                   client=FakeClient(["not an object"]), user_id=TEST_USER)
    assert ranked == [{"candidate_id": "a@example.com", "reasons": ["You have 1 recorded interaction with them"]}]


async def test_matches_without_usable_reasons_are_dropped_and_reasons_are_capped():
    client = FakeClient({"matches": [
        {"candidate_id": "a@example.com", "reasons": ["  ", ""]},
        {"candidate_id": "b@example.com", "reasons": [" one ", "two", "three", "four"]},
        {"reasons": ["no id"]},
    ]})
    ranked = await rank_candidates([_candidate("a@example.com"), _candidate("b@example.com")], "seed", None, 3, client=client, user_id=TEST_USER)
    assert ranked == [{"candidate_id": "b@example.com", "reasons": ["one", "two", "three"]}]


async def test_the_prompt_carries_only_the_email_domain_and_evidence(monkeypatch):
    seen = {}

    class Recording:
        def complete(self, system, prompt, max_tokens, response_format, temperature):
            seen.update(prompt=json.loads(prompt), max_tokens=max_tokens, format=response_format, temperature=temperature)
            return json.dumps({"matches": []})

    monkeypatch.setattr(ranking, "_client", lambda user_id: Recording())
    candidate = _candidate("jane@example.com")
    candidate.last_interaction = None
    candidate.evidence[0] = candidate.evidence[0].__class__(**{**candidate.evidence[0].__dict__, "observed_at": None})
    assert await rank_candidates([candidate], "seed", {"goal": "raise"}, 2, user_id=TEST_USER) == []
    payload = seen["prompt"]["candidates"][0]
    assert payload["email_domain"] == "jane@example.com".rpartition("@")[2]
    assert "email" not in payload and payload["last_interaction"] is None
    assert payload["evidence"][0]["observed_at"] is None
    assert seen["prompt"]["conversation_context"] == {"goal": "raise"} and seen["prompt"]["max_results"] == 2
    assert seen["format"]["json_schema"]["strict"] is True and seen["temperature"] == 0.0


def test_the_default_client_uses_the_configured_provider(monkeypatch):
    settings = SimpleNamespace(llm=SimpleNamespace(provider="openai", model="m", api_key="test-key", base_url="b"))
    monkeypatch.setattr(ranking, "get_settings", lambda: settings)
    monkeypatch.setattr(ranking, "build_client", lambda *args, **kwargs: (*args, kwargs["usage"]))
    assert ranking._client(TEST_USER) == ("openai", "m", "test-key", "b", LLMUsage(Feature.PERSONFINDER_RANK, TEST_USER))
