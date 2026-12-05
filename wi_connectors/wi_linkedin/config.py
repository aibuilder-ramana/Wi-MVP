"""V2 (llm_search) has no package-local credentials (V1's Google Custom
Search keys are gone with it - see search.py): it uses the same shared
LLM provider/key wi_common already configures everywhere else, just a
different model name for the search-grounded step. search_model reads
the same LLM_SEARCH_MODEL env var wi_rag.answer's own config already
uses for the identical purpose (see that package's config.py), so
setting it once covers both.

V3 (datamagnet, see providers.py) reads a profile by URL from DataMagnet,
with Reverse Contact as the hedge/fallback. It has its own two API keys.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_env_file() -> Path:
    """The nearest .env walking up from this file (the repo root locally).
    In a container there usually is none; the non-existent path is then
    simply ignored and settings come from real environment variables."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ".env").exists():
            return parent / ".env"
    return here.parents[-1] / ".env"


_ENV_FILE = _find_env_file()


class LinkedInConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore")

    search_model: str = Field(default="gpt-5-search-api", alias="LLM_SEARCH_MODEL")

    # Which implementation lookup_linkedin_profile runs: "llm_search" (V2,
    # the default: search.py + extractor.py), "datamagnet" (V3: providers.py)
    # or "mock" (local: no network, no credits, a labelled fake profile).
    # Anything else falls back to "llm_search" (see service.py).
    provider: str = Field(default="llm_search", alias="LINKEDIN_PROVIDER")
    datamagnet_api_key: str = Field(default="", alias="LINKEDIN_DATAMAGNET_API_KEY")
    reverse_contact_api_key: str = Field(default="", alias="LINKEDIN_REVERSE_CONTACT_API_KEY")
    # DataMagnet gets this head start; past it Reverse Contact starts too,
    # DataMagnet keeps running, and the first one to bring a profile wins.
    hedge_after_seconds: float = Field(default=10.0, alias="LINKEDIN_HEDGE_AFTER_SECONDS")
    # The whole lookup's ceiling. Past it the lookup gives up with
    # LinkedInLookupUnavailable (retryable), not with "not found".
    lookup_timeout_seconds: float = Field(default=30.0, alias="LINKEDIN_LOOKUP_TIMEOUT_SECONDS")


@lru_cache
def get_linkedin_settings() -> LinkedInConfig:
    return LinkedInConfig()
