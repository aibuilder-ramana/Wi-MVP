"""Google Custom Search credentials - kept local to this package (not
wi_data_access) since nothing else in the codebase needs them. A Custom
Search Engine (CSE) has to be created once in Google's console; its ID
and an API key are what's configured here.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class LinkedInConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore")

    google_cse_api_key: str = Field(default="", alias="GOOGLE_CSE_API_KEY")
    google_cse_engine_id: str = Field(default="", alias="GOOGLE_CSE_ENGINE_ID")


@lru_cache
def get_linkedin_settings() -> LinkedInConfig:
    return LinkedInConfig()
