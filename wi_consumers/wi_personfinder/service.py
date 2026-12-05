"""PersonFinder's public orchestration function."""

from __future__ import annotations

import uuid

from .ranking import rank_candidates
from .schemas import (
    Evidence,
    FindPeopleRequest,
    FindPeopleResponse,
    PersonMatch,
    Relationship,
)
from .signals import retrieve_candidate_signals


async def find_people(
    user_id: uuid.UUID, query: FindPeopleRequest
) -> FindPeopleResponse:
    candidates = await retrieve_candidate_signals(
        user_id,
        query.request,
        query.conversation_context,
    )
    if not candidates:
        return FindPeopleResponse(status="no_data")

    ranked = await rank_candidates(
        candidates,
        query.request,
        query.conversation_context,
        query.max_results,
        user_id=user_id,
    )
    if not ranked:
        return FindPeopleResponse(status="no_match")

    by_id = {candidate.candidate_id: candidate for candidate in candidates}
    matches = []
    for selected in ranked:
        candidate = by_id.get(selected["candidate_id"])
        if candidate is None:
            continue
        matches.append(
            PersonMatch(
                display_name=candidate.display_name,
                match_score=candidate.signal_score,
                reasons=selected["reasons"],
                relationship=Relationship(
                    last_interaction=candidate.last_interaction,
                    frequency=candidate.frequency,
                ),
                evidence=[
                    Evidence(
                        source_type=item.source_type,
                        reference_id=item.reference_id,
                        observed_at=item.observed_at,
                    )
                    for item in candidate.evidence
                ],
            )
        )

    if not matches:
        return FindPeopleResponse(status="no_match")
    return FindPeopleResponse(status="matched", matches=matches)
