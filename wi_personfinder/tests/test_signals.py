from datetime import UTC, datetime, timedelta

from wi_personfinder.signals import (
    CandidateSignals,
    calculate_signal_score,
    frequency_label,
    request_keywords,
    text_matches_keywords,
)


def test_request_keywords_uses_context_but_drops_routing_filler():
    keywords = request_keywords(
        "Who can help me?",
        {"goal": "Raise seed funding", "constraints": ["fintech"]},
    )
    assert keywords == {"raise", "seed", "funding", "fintech"}


def test_keyword_matching_handles_simple_plural_variants():
    assert text_matches_keywords(
        "Introductions to several seed investors", {"investor"}
    )
    assert text_matches_keywords("Fundraising planning", {"fundraise"})


def test_frequency_labels_are_stable():
    assert frequency_label(1) == "low"
    assert frequency_label(3) == "medium"
    assert frequency_label(8) == "high"


def test_signal_score_rewards_topical_and_recent_interactions():
    now = datetime(2026, 10, 26, tzinfo=UTC)
    topical = CandidateSignals(
        candidate_id="a@example.com",
        display_name="A",
        email="a@example.com",
        interaction_count=5,
        topical_hit_count=2,
        last_interaction=now - timedelta(days=5),
    )
    unrelated = CandidateSignals(
        candidate_id="b@example.com",
        display_name="B",
        email="b@example.com",
        interaction_count=5,
        topical_hit_count=0,
        last_interaction=now - timedelta(days=5),
    )
    assert calculate_signal_score(topical, True, now) > calculate_signal_score(
        unrelated, True, now
    )
