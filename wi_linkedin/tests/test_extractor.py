"""extract_fields' own contract: never raise, return {"name": None,
"headline": None} on any failure (a malformed LLM response, a client
error) - the rest of the package relies on this to keep service.py
free of its own try/except.
"""
from wi_linkedin.extractor import extract_fields
from wi_linkedin.search import SearchResult


async def test_malformed_llm_response_returns_safe_nones(monkeypatch):
    class _BrokenClient:
        def complete(self, system, user_prompt, max_tokens, response_format, temperature):
            return "not valid json"

    monkeypatch.setattr("wi_linkedin.extractor.build_client", lambda *a, **k: _BrokenClient())

    fields = await extract_fields(SearchResult(title="t", link="l", snippet="s"))

    assert fields == {"name": None, "headline": None}


async def test_well_formed_response_is_parsed(monkeypatch):
    class _WorkingClient:
        def complete(self, system, user_prompt, max_tokens, response_format, temperature):
            return '{"name": "Jane Doe", "headline": "Engineer"}'

    monkeypatch.setattr("wi_linkedin.extractor.build_client", lambda *a, **k: _WorkingClient())

    fields = await extract_fields(SearchResult(title="t", link="l", snippet="s"))

    assert fields == {"name": "Jane Doe", "headline": "Engineer"}
