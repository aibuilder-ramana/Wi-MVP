"""wi_people_recommendation's own local settings. Previously part of
wi_super_root/config/__init__.py - split out (2026-10) when people/
became its own top-level package, so wi_super_root could contain only
the LangGraph agent. Only the settings Circle/Social actually touch are
here (LLMConfig, QueryConfig, DemoConfig).
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class LLMConfig(BaseSettings):
    """Same shape as wi_answer_query.config.LLMConfig - deliberately not
    shared across these two now-separate top-level packages (each owns
    its own local config, consistent with this monorepo's existing
    per-service config convention)."""

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore")

    provider: str = Field(default="offline", alias="LLM_PROVIDER")
    model: str = Field(default="", alias="LLM_MODEL")
    fast_model: str = Field(default="", alias="LLM_FAST_MODEL")
    search_model: str = Field(default="gpt-5-search-api", alias="LLM_SEARCH_MODEL")
    base_url: str = Field(default="", alias="LLM_BASE_URL")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")

    @property
    def api_key(self) -> str:
        return self.anthropic_api_key if self.provider == "anthropic" else self.openai_api_key


class QueryConfig(BaseSettings):
    """Circle reuses a couple of the same token/temperature tunables
    wi_answer_query.config.QueryConfig defines - same env vars
    (QUERY_*), same values, just its own local copy."""

    model_config = SettingsConfigDict(env_prefix="QUERY_", env_file=_ENV_FILE, extra="ignore")

    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_facts_in_reply: int = Field(default=20, ge=1)


class DemoConfig(BaseSettings):
    """Tuning knobs for a demo account's recommendation pipeline. Only
    affects demo accounts; a real connected account is never touched."""

    model_config = SettingsConfigDict(env_prefix="DEMO_", env_file=_ENV_FILE, extra="ignore")

    expertise_template_user_id: str = Field(default="")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    llm: LLMConfig = LLMConfig()
    query: QueryConfig = QueryConfig()
    demo: DemoConfig = DemoConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
