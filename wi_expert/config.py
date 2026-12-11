"""Configuration local to wi-expert: host, port and logging.

Postgres, Google, encryption, the service token and the LLM keys live in
wi_common, shared with the other services. S03 copies the EXPERT_* settings
of wi_web_service/config here under the same names.
"""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    host: str = Field(default="0.0.0.0", alias="HOST")  # noqa: S104  # nosec B104 - must listen on all interfaces inside its container
    port: int = Field(default=8006, alias="PORT")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore")

    app: AppConfig = AppConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
