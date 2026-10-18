"""wi_demo's own local settings - the simple, non-agent WhatsApp demo
(answer_query + Circle/Social recommendation, no LangGraph). Postgres/
Neo4j config comes from wi_data_access.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class MetaWhatsAppConfig(BaseSettings):
    """Direct Meta Graph API WhatsApp credentials - the sole WhatsApp
    channel (Twilio was removed repo-wide, 2026-10)."""

    model_config = SettingsConfigDict(env_prefix="META_WHATSAPP_", env_file=_ENV_FILE, extra="ignore")

    access_token: str = Field(default="")
    phone_number_id: str = Field(default="")
    webhook_verify_token: str = Field(default="")
    api_version: str = Field(default="v24.0")
    app_secret: str = Field(default="")
    validate_signatures: bool = Field(default=True)


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", env_file=_ENV_FILE, extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8005, alias="PORT")


class LLMConfig(BaseSettings):
    """For circle/llm.py's own fast-model calls - a separate config
    namespace from wi_demo.answer.config.LLMConfig (the RAG answer
    pipeline's), moved here from wi_people_recommendation (2026-10,
    that package was deleted and folded into wi_demo). Same shape, same
    env vars, kept deliberately un-shared per this monorepo's per-
    service/per-concern config convention.
    """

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
    """Circle's own temperature knob - moved here alongside LLMConfig."""

    model_config = SettingsConfigDict(env_prefix="QUERY_", env_file=_ENV_FILE, extra="ignore")

    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)


class DemoConfig(BaseSettings):
    """Tuning knobs for the demo answer pipeline - moved here from
    wi_answer_query (2026-10), which should have no demo-specific logic
    at all now that demo routing happens before wi_answer_query is ever
    called (see wi_super_root/agent/pipeline.py's early is_demo_user
    branch, and this package's own pipeline.py).
    """

    model_config = SettingsConfigDict(env_prefix="DEMO_", env_file=_ENV_FILE, extra="ignore")

    # The one account whose real data EVERY demo user's compute_answer
    # call should read from instead of its own (possibly empty) data.
    # Empty means a demo account runs against its own id, same as any
    # real account would.
    expertise_template_user_id: str = Field(default="")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    meta_whatsapp: MetaWhatsAppConfig = MetaWhatsAppConfig()
    app: AppConfig = AppConfig()
    demo: DemoConfig = DemoConfig()
    llm: LLMConfig = LLMConfig()
    query: QueryConfig = QueryConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
