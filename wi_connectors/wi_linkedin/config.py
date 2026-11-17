"""No package-local credentials any more (V1's Google Custom Search keys
are gone with it - see search.py) - V2 uses the same shared LLM
provider/key wi_common already configures everywhere else, just a
different model name for the search-grounded step. search_model reads
the same LLM_SEARCH_MODEL env var wi_rag.answer's own config already
uses for the identical purpose (see that package's config.py), so
setting it once covers both.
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


@lru_cache
def get_linkedin_settings() -> LinkedInConfig:
    return LinkedInConfig()
