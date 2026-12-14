"""Service settings, from environment variables."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", populate_by_name=True)

    jev_api_key: str = Field(default="", alias="JEV_API_KEY")
    jev_base_url: str = Field(default="https://api.typesafe.ai", alias="JEV_BASE_URL")
    jev_timeout_ms: int = Field(default=500, ge=50, le=10_000, alias="JEV_TIMEOUT_MS")
    bundle: str = Field(default="criticality/v1.1", alias="CRITICALITY_BUNDLE")
    breaker_failures: int = Field(default=5, ge=1, alias="CRITICALITY_BREAKER_FAILURES")
    breaker_cooldown_seconds: float = Field(default=60.0, gt=0, alias="CRITICALITY_BREAKER_COOLDOWN_SECONDS")
    # Keys the prompt hash in logs. Unset: no hash is logged.
    log_hmac_key: str = Field(default="", alias="CRITICALITY_LOG_HMAC_KEY")


@lru_cache
def get_settings() -> Settings:
    return Settings()
