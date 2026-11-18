"""Settings for Circle and Wi Expert recommendations (moved from wi_demo/config.py
with the code that reads them). Same env vars as before, so no deploy
config changes: LLM_PROVIDER / LLM_MODEL / LLM_FAST_MODEL / LLM_BASE_URL /
OPENAI_API_KEY / ANTHROPIC_API_KEY, QUERY_LLM_TEMPERATURE, and
DEMO_EXPERTISE_TEMPLATE_USER_ID.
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


class LLMConfig(BaseSettings):
    """For circle/llm.py's and expert.py's own fast-model calls."""

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore")

    provider: str = Field(default="offline", alias="LLM_PROVIDER")
    model: str = Field(default="", alias="LLM_MODEL")
    fast_model: str = Field(default="", alias="LLM_FAST_MODEL")
    base_url: str = Field(default="", alias="LLM_BASE_URL")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")

    @property
    def api_key(self) -> str:
        return self.anthropic_api_key if self.provider == "anthropic" else self.openai_api_key


class QueryConfig(BaseSettings):
    """Circle's temperature knob."""

    model_config = SettingsConfigDict(env_prefix="QUERY_", env_file=_ENV_FILE, extra="ignore")

    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)


class DemoConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DEMO_", env_file=_ENV_FILE, extra="ignore")

    # The one account whose expertise data Circle's relevance step reads
    # instead of the asking user's own (possibly empty) data. Empty means
    # the user's own id.
    expertise_template_user_id: str = Field(default="")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    demo: DemoConfig = DemoConfig()
    llm: LLMConfig = LLMConfig()
    query: QueryConfig = QueryConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
