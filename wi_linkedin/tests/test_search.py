"""google_search's own narrow responsibility: return [] (not raise) when
the CSE isn't configured, and parse a real response's items into
SearchResult when it is. Never makes a real HTTP call in this file.
"""
from wi_linkedin.config import LinkedInConfig
from wi_linkedin.search import google_search


async def test_missing_config_returns_empty_list_with_no_http_call(monkeypatch):
    monkeypatch.setattr(
        "wi_linkedin.search.get_linkedin_settings",
        lambda: LinkedInConfig(google_cse_api_key="", google_cse_engine_id=""),
    )

    results = await google_search("linkedin https://linkedin.com/in/x")

    assert results == []
