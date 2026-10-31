"""extract_fields' own contract: never raise, return the safe-empty
shape on any failure (malformed LLM response, client error, or empty
input text) - the rest of the package relies on this to keep service.py
free of its own try/except.
"""
from wi_linkedin.extractor import _EMPTY_RESULT, extract_fields


async def test_empty_input_text_returns_safe_empty_without_calling_llm(monkeypatch):
    called = False

    def fail_if_called(*a, **k):
        nonlocal called
        called = True

    monkeypatch.setattr("wi_linkedin.extractor.build_client", fail_if_called)

    fields = await extract_fields("")

    assert fields == _EMPTY_RESULT
    assert called is False


async def test_malformed_llm_response_returns_safe_empty(monkeypatch):
    class _BrokenClient:
        def complete(self, system, user_prompt, max_tokens, response_format, temperature):
            return "not valid json"

    monkeypatch.setattr("wi_linkedin.extractor.build_client", lambda *a, **k: _BrokenClient())

    fields = await extract_fields("Jane Doe is an engineer.")

    assert fields == _EMPTY_RESULT


async def test_well_formed_response_is_parsed(monkeypatch):
    class _WorkingClient:
        def complete(self, system, user_prompt, max_tokens, response_format, temperature):
            return (
                '{"name": "Jane Doe", "headline": "Engineer at Acme", "location": "SF",'
                ' "work_experience": [{"company": "Acme", "title": "Engineer", "dates": "2020-present"}],'
                ' "education": [], "skills": ["Python"], "summary": "An engineer."}'
            )

    monkeypatch.setattr("wi_linkedin.extractor.build_client", lambda *a, **k: _WorkingClient())

    fields = await extract_fields("Jane Doe is an engineer at Acme.")

    assert fields["name"] == "Jane Doe"
    assert fields["headline"] == "Engineer at Acme"
    assert fields["work_experience"] == [{"company": "Acme", "title": "Engineer", "dates": "2020-present"}]
    assert fields["skills"] == ["Python"]
