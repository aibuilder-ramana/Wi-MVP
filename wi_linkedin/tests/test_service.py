"""Covers lookup_linkedin_profile's two real branches - no search result
at all, versus a result that gets extracted - without a real Google API
call or a real LLM call. search.google_search and extractor.extract_fields
are each tested for their own narrow responsibility in test_search.py/
test_extractor.py; this file only checks that service.py wires them
together correctly.
"""
from wi_linkedin import LinkedInProfile, lookup_linkedin_profile
from wi_linkedin.search import SearchResult


async def test_no_search_result_returns_found_false(monkeypatch):
    async def fake_search(query, num_results=1):
        return []

    monkeypatch.setattr("wi_linkedin.service.google_search", fake_search)

    profile = await lookup_linkedin_profile("https://linkedin.com/in/nobody")

    assert isinstance(profile, LinkedInProfile)
    assert profile.found is False
    assert profile.name is None
    assert profile.source == "google_search_v1"


async def test_a_search_result_gets_extracted_into_the_profile(monkeypatch):
    result = SearchResult(
        title="Jane Doe - Software Engineer at Acme - LinkedIn",
        link="https://linkedin.com/in/janedoe",
        snippet="Jane Doe. Software Engineer at Acme Corp. San Francisco Bay Area.",
    )

    async def fake_search(query, num_results=1):
        assert "https://linkedin.com/in/janedoe" in query
        return [result]

    async def fake_extract(search_result):
        assert search_result is result
        return {"name": "Jane Doe", "headline": "Software Engineer at Acme Corp"}

    monkeypatch.setattr("wi_linkedin.service.google_search", fake_search)
    monkeypatch.setattr("wi_linkedin.service.extract_fields", fake_extract)

    profile = await lookup_linkedin_profile("https://linkedin.com/in/janedoe")

    assert profile.found is True
    assert profile.name == "Jane Doe"
    assert profile.headline == "Software Engineer at Acme Corp"
    assert profile.raw_snippet == result.snippet


async def test_extraction_failure_still_returns_a_found_profile(monkeypatch):
    """extract_fields' own contract is "never raise, return Nones on
    failure" (see extractor.py) - this confirms service.py doesn't need
    its own try/except on top of that, since a found search result with
    nothing extractable is still a valid, found=True profile."""
    result = SearchResult(title="", link="https://linkedin.com/in/x", snippet="")

    async def fake_search(query, num_results=1):
        return [result]

    async def fake_extract(search_result):
        return {"name": None, "headline": None}

    monkeypatch.setattr("wi_linkedin.service.google_search", fake_search)
    monkeypatch.setattr("wi_linkedin.service.extract_fields", fake_extract)

    profile = await lookup_linkedin_profile("https://linkedin.com/in/x")

    assert profile.found is True
    assert profile.name is None
    assert profile.headline is None
