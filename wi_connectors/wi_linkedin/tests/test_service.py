"""Covers lookup_linkedin_profile's two real branches - no usable
research text at all, versus text that gets extracted - without a real
LLM call. search.broad_search and extractor.extract_fields are each
tested for their own narrow responsibility in test_search.py/
test_extractor.py; this file only checks that service.py wires them
together correctly.
"""
import uuid

from wi_connectors.wi_linkedin import LinkedInProfile, lookup_linkedin_profile

USER = uuid.UUID("00000000-0000-0000-0000-000000000001")


async def test_no_research_text_returns_found_false(monkeypatch):
    async def fake_search(url, **kwargs):
        return ""

    monkeypatch.setattr("wi_connectors.wi_linkedin.service.broad_search", fake_search)

    profile = await lookup_linkedin_profile("https://linkedin.com/in/nobody", user_id=USER)

    assert isinstance(profile, LinkedInProfile)
    assert profile.found is False
    assert profile.name is None
    assert profile.source == "llm_search_v2"


async def test_research_text_gets_extracted_into_the_profile(monkeypatch):
    raw_text = "Jane Doe is a Software Engineer at Acme Corp in San Francisco."

    async def fake_search(url, **kwargs):
        assert url == "https://linkedin.com/in/janedoe"
        return raw_text

    async def fake_extract(text, **kwargs):
        assert text == raw_text
        return {
            "name": "Jane Doe", "headline": "Software Engineer at Acme Corp", "location": "San Francisco",
            "work_experience": [{"company": "Acme Corp", "title": "Software Engineer", "dates": None}],
            "education": [], "skills": [], "summary": "An engineer at Acme.",
        }

    monkeypatch.setattr("wi_connectors.wi_linkedin.service.broad_search", fake_search)
    monkeypatch.setattr("wi_connectors.wi_linkedin.service.extract_fields", fake_extract)

    profile = await lookup_linkedin_profile("https://linkedin.com/in/janedoe", user_id=USER)

    assert profile.found is True
    assert profile.name == "Jane Doe"
    assert profile.headline == "Software Engineer at Acme Corp"
    assert profile.work_experience[0].company == "Acme Corp"
    assert profile.raw_snippet == raw_text


async def test_extraction_failure_still_returns_a_found_profile(monkeypatch):
    """extract_fields' own contract is "never raise, return empty on
    failure" - this confirms service.py doesn't need its own try/except
    on top of that, since research text with nothing extractable is
    still a valid, found=True profile."""
    async def fake_search(url, **kwargs):
        return "some unparseable text"

    async def fake_extract(text, **kwargs):
        return {
            "name": None, "headline": None, "location": None,
            "work_experience": [], "education": [], "skills": [], "summary": None,
        }

    monkeypatch.setattr("wi_connectors.wi_linkedin.service.broad_search", fake_search)
    monkeypatch.setattr("wi_connectors.wi_linkedin.service.extract_fields", fake_extract)

    profile = await lookup_linkedin_profile("https://linkedin.com/in/x", user_id=USER)

    assert profile.found is True
    assert profile.name is None
