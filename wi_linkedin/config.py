"""No package-local credentials any more (V1's Google Custom Search keys
are gone with it - see search.py) - V2 uses the same shared LLM
provider/key wi_data_access already configures everywhere else, just a
different model name for the search-grounded step. search_model reads
the same LLM_SEARCH_MODEL env var wi_answer_query's own config already
uses for the identical purpose (see that package's config.py), so
setting it once covers both.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class LinkedInConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore")

    search_model: str = Field(default="gpt-5-search-api", alias="LLM_SEARCH_MODEL")


@lru_cache
def get_linkedin_settings() -> LinkedInConfig:
    return LinkedInConfig()
