import uuid
from datetime import UTC, datetime

import pytest

import wi_personfinder.service as service_module
from wi_personfinder.schemas import FindPeopleRequest
from wi_personfinder.signals import CandidateSignals, EvidenceSignal


@pytest.mark.asyncio
async def test_service_returns_no_data_when_no_real_participants(monkeypatch):
    async def no_candidates(*args, **kwargs):
        return []

    monkeypatch.setattr(service_module, "retrieve_candidate_signals", no_candidates)
    result = await service_module.find_people(
        uuid.uuid4(), FindPeopleRequest(request="Who can help with fundraising?")
    )
    assert result.status == "no_data"
    assert result.matches == []


@pytest.mark.asyncio
async def test_service_assembles_only_ranked_real_candidate(monkeypatch):
    observed_at = datetime(2026, 10, 2, tzinfo=UTC)
    candidate = CandidateSignals(
        candidate_id="jane@example.com",
        display_name="Jane Smith",
        email="jane@example.com",
        interaction_count=9,
        last_interaction=observed_at,
        topical_hit_count=2,
        signal_score=0.74,
        evidence=[
            EvidenceSignal(
                source_type="gmail",
                reference_id="thread-123",
                observed_at=observed_at,
                summary="Email subject: Seed fundraising",
                searchable_text="Seed fundraising",
            )
        ],
    )

    async def candidates(*args, **kwargs):
        return [candidate]

    async def ranking(*args, **kwargs):
        return [
            {
                "candidate_id": candidate.candidate_id,
                "reasons": ["A recent thread mentions fundraising"],
            }
        ]

    monkeypatch.setattr(service_module, "retrieve_candidate_signals", candidates)
    monkeypatch.setattr(service_module, "rank_candidates", ranking)
    result = await service_module.find_people(
        uuid.uuid4(), FindPeopleRequest(request="Who can help with fundraising?")
    )

    assert result.status == "matched"
    assert len(result.matches) == 1
    assert result.matches[0].display_name == "Jane Smith"
    assert result.matches[0].relationship.frequency == "high"
    assert result.matches[0].evidence[0].reference_id == "thread-123"


@pytest.mark.asyncio
async def test_service_reports_no_match_when_ranking_selects_nobody(monkeypatch):
    candidate = CandidateSignals(candidate_id="a@example.com", display_name="A", email="a@example.com")

    async def candidates(*args, **kwargs):
        return [candidate]

    rankings = [[], [{"candidate_id": "invented@example.com", "reasons": ["made up"]}]]

    async def ranking(*args, **kwargs):
        return rankings.pop(0)

    monkeypatch.setattr(service_module, "retrieve_candidate_signals", candidates)
    monkeypatch.setattr(service_module, "rank_candidates", ranking)
    for _ in range(2):   # nothing ranked, then only an id that was never a candidate
        result = await service_module.find_people(uuid.uuid4(), FindPeopleRequest(request="Who?"))
        assert result.status == "no_match" and result.matches == []
