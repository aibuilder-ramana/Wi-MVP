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


@lru_cache
def get_settings() -> Settings:
    return Settings()
