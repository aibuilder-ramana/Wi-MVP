import json
from datetime import UTC, datetime

import pytest

from wi_personfinder.ranking import rank_candidates
from wi_personfinder.signals import CandidateSignals, EvidenceSignal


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


@pytest.mark.asyncio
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
        candidates, "seed fundraising", None, 3, client=client
    )
    assert ranked == [
        {
            "candidate_id": "a@example.com",
            "reasons": ["Discussed seed fundraising"],
        }
    ]


@pytest.mark.asyncio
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
        candidates, "seed fundraising", None, 1, client=client
    )
    assert [item["candidate_id"] for item in ranked] == ["a@example.com"]
