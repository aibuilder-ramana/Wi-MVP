"""Covers the size-guard fix in processors/gmail.py's _clean_content:
previously a fixed max_tokens=4000 silently truncated the cleaning LLM
call's response for any email whose cleaned text ran longer than that -
real content loss with no error or log. Now: skip cleaning above a max
char threshold entirely, and size max_tokens proportionally to input
otherwise.
"""
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

from wi_connectors.wi_google import processor as gmail_module

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")


def _settings(min_chars=200, max_chars=20000, max_tokens_ceiling=4000):
    return SimpleNamespace(
        sync=SimpleNamespace(
            gmail_content_clean_min_chars=min_chars,
            gmail_content_clean_max_chars=max_chars,
            gmail_content_clean_max_tokens=max_tokens_ceiling,
        )
    )


async def test_short_text_skips_cleaning_without_calling_the_llm(monkeypatch):
    monkeypatch.setattr(gmail_module, "get_settings", lambda: _settings())
    fake_client = SimpleNamespace(complete=AsyncMock())
    monkeypatch.setattr(gmail_module, "build_client", lambda *a, **k: fake_client)

    text = "short email"
    result = await gmail_module._clean_content(text, user_id=TEST_USER)

    assert result == text
    fake_client.complete.assert_not_called()


async def test_oversized_text_skips_cleaning_instead_of_risking_truncation(monkeypatch):
    monkeypatch.setattr(gmail_module, "get_settings", lambda: _settings(max_chars=100))
    fake_client = SimpleNamespace(complete=AsyncMock(return_value="should not be called"))
    monkeypatch.setattr(gmail_module, "build_client", lambda *a, **k: fake_client)

    text = "x" * 500  # over the 100-char max
    result = await gmail_module._clean_content(text, user_id=TEST_USER)

    assert result == text
    fake_client.complete.assert_not_called()


async def _fake_to_thread(fn, *args):
    return fn(*args)


async def test_normal_text_sizes_max_tokens_proportionally_to_input(monkeypatch):
    monkeypatch.setattr(gmail_module, "get_settings", lambda: _settings(max_tokens_ceiling=4000))
    captured = {}

    def fake_complete(system, text, max_tokens):
        captured["max_tokens"] = max_tokens
        return "cleaned text"

    fake_client = SimpleNamespace(complete=fake_complete)
    monkeypatch.setattr(gmail_module, "build_client", lambda *a, **k: fake_client)
    monkeypatch.setattr(gmail_module.asyncio, "to_thread", _fake_to_thread)

    text = "word " * 500  # 2500 chars, well within min/max bounds
    result = await gmail_module._clean_content(text, user_id=TEST_USER)

    assert result == "cleaned text"
    # Proportional to input (2500 chars // 3 + 200 = ~1033), not the old
    # fixed 4000 - and well under the ceiling, proving it scales down for
    # smaller input rather than always maxing out.
    assert captured["max_tokens"] < 4000
    assert captured["max_tokens"] == len(text) // gmail_module._CHARS_PER_TOKEN_ESTIMATE + 200


async def test_max_tokens_never_exceeds_the_configured_ceiling(monkeypatch):
    monkeypatch.setattr(gmail_module, "get_settings", lambda: _settings(max_chars=50000, max_tokens_ceiling=500))
    captured = {}

    def fake_complete(system, text, max_tokens):
        captured["max_tokens"] = max_tokens
        return "cleaned"

    fake_client = SimpleNamespace(complete=fake_complete)
    monkeypatch.setattr(gmail_module, "build_client", lambda *a, **k: fake_client)
    monkeypatch.setattr(gmail_module.asyncio, "to_thread", _fake_to_thread)

    text = "word " * 5000  # large enough that the proportional estimate would exceed the ceiling
    await gmail_module._clean_content(text, user_id=TEST_USER)

    assert captured["max_tokens"] == 500
