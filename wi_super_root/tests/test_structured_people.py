"""Covers wi_super_root/query/structured/people.py's pure merging/
dedup logic - the part of this session's fixes most exposed to a subtle
regression (a real bug shipped here today: count=44 for a set that only
actually had 42 distinct names, because the same person survived under
two different identity keys - see test_same_person_under_two_keys_is_not_
double_counted, which is a direct regression test for that).

Graph/DB calls (_people_for_topic) are monkeypatched rather than hit for
real - this tests compute_people_result's own merge/intersection/dedup
logic in isolation, independent of Neo4j/Postgres availability.
"""
from wi_super_root.query.structured import people as people_module
from wi_super_root.query.structured._shared import identity_key


def test_identity_key_prefers_email_over_name():
    assert identity_key("Person@Example.com", "Ignored Name") == "email:person@example.com"


def test_identity_key_falls_back_to_name_when_no_email():
    assert identity_key(None, "Some Name") == "name:some name"


async def test_same_person_under_two_keys_is_not_double_counted(monkeypatch):
    """Regression test for the 44-vs-42 bug this session found: the same
    real person can appear under two different identity keys (e.g. one
    source had their email, another didn't) - the final result must
    still count them once.
    """
    async def fake_lookup(user_id, keywords, category, source):
        return {
            "email:a@example.com": "Ava Walker",
            "name:ava walker": "Ava Walker",  # same person, different key
            "email:b@example.com": "Ben Smith",
        }

    monkeypatch.setattr(people_module, "_people_for_topic", fake_lookup)

    result = await people_module.compute_people_result(None, ["childcare"], intersection=False)

    assert result["count"] == 2
    assert sorted(result["names"]) == ["Ava Walker", "Ben Smith"]


async def test_intersection_only_keeps_people_matching_every_keyword(monkeypatch):
    """Regression test for the fixed topic_intersection bug: someone who
    matches only ONE of the named topics must not appear in the result."""
    async def fake_lookup(user_id, keywords, category, source):
        return {
            "interior design": {"email:a@example.com": "Ava Walker", "email:c@example.com": "Only Design"},
            "travel": {"email:a@example.com": "Ava Walker", "email:b@example.com": "Only Travel"},
        }[keywords[0]]

    monkeypatch.setattr(people_module, "_people_for_topic", fake_lookup)

    result = await people_module.compute_people_result(
        None, ["interior design", "travel"], intersection=True,
    )

    assert result["names"] == ["Ava Walker"]


async def test_no_keywords_or_category_returns_empty_result():
    result = await people_module.compute_people_result(None, [], intersection=False)
    assert result == {"count": 0, "names": []}


async def test_category_alone_without_keywords_still_queries(monkeypatch):
    """A category-wide question (e.g. "how many people emailed about
    health") has no specific topic_keywords at all - must not be treated
    as "nothing to search for" just because the keyword list is empty."""
    async def fake_lookup(user_id, keywords, category, source):
        assert category == "health"
        return {"email:a@example.com": "Ava Walker"}

    monkeypatch.setattr(people_module, "_people_for_topic", fake_lookup)

    result = await people_module.compute_people_result(None, [], intersection=False, category="health")

    assert result == {"count": 1, "names": ["Ava Walker"]}
