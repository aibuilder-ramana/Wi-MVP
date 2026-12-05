import pytest

from llm_gateway.api_docs import api_docs_kwargs

_OFF = {"docs_url": None, "redoc_url": None, "openapi_url": None}


@pytest.mark.parametrize("env", [None, "", "production", "staging", "PRODUCTION"])
def test_docs_are_off_unless_explicitly_development(monkeypatch, env):
    if env is None:
        monkeypatch.delenv("APP_ENV", raising=False)
    else:
        monkeypatch.setenv("APP_ENV", env)
    assert api_docs_kwargs() == _OFF


@pytest.mark.parametrize("env", ["development", " Development "])
def test_docs_are_on_in_development(monkeypatch, env):
    monkeypatch.setenv("APP_ENV", env)
    assert api_docs_kwargs() == {}
