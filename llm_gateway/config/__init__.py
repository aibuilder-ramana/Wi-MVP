"""Configuration local to the LLM gateway service itself.

Backend selection (Anthropic/Bridge/ControlPlane/offline) is read directly
from environment variables by clients/llm_client.py's get_default_client() -
unchanged from how it worked in applications/wi_agent, kept as-is here too.
This module only covers the service's own host/port/logging.
"""
from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8000, alias="PORT")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app: AppConfig = AppConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
