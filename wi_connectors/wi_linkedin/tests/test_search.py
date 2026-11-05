"""broad_search's own narrow responsibility: return the LLM client's raw
text, or "" (not raise) on any failure. Never makes a real network call
in this file.
"""
from wi_connectors.wi_linkedin.search import broad_search


async def test_a_successful_call_returns_the_raw_text(monkeypatch):
    class _WorkingClient:
        def complete(self, system, user_prompt, max_tokens):
            assert "https://linkedin.com/in/janedoe" in user_prompt
            return "Jane Doe is a Software Engineer at Acme Corp."

    monkeypatch.setattr("wi_connectors.wi_linkedin.search.build_client", lambda *a, **k: _WorkingClient())

    result = await broad_search("https://linkedin.com/in/janedoe")

    assert result == "Jane Doe is a Software Engineer at Acme Corp."


async def test_a_client_failure_returns_empty_string_not_raise(monkeypatch):
    class _BrokenClient:
        def complete(self, system, user_prompt, max_tokens):
            raise RuntimeError("provider down")

    monkeypatch.setattr("wi_connectors.wi_linkedin.search.build_client", lambda *a, **k: _BrokenClient())

    result = await broad_search("https://linkedin.com/in/x")

    assert result == ""


async def test_a_none_response_returns_empty_string(monkeypatch):
    class _NoneClient:
        def complete(self, system, user_prompt, max_tokens):
            return None

    monkeypatch.setattr("wi_connectors.wi_linkedin.search.build_client", lambda *a, **k: _NoneClient())

    result = await broad_search("https://linkedin.com/in/x")

    assert result == ""
