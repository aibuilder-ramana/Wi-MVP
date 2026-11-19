"""Configuration local to the LLM gateway service itself."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    host: str = Field(default="0.0.0.0", alias="HOST")  # noqa: S104  # nosec B104 - must listen on all interfaces inside its container
    port: int = Field(default=8000, alias="PORT")


class LLMConfig(BaseSettings):
    """This process's own default backend, used when a caller doesn't
    bring its own key (see main.py's _resolve_client) - one named
    provider, not inferred from which of several possible provider keys
    happens to be set.

    Only `provider`/`model` are new pass-through config - the key itself
    stays on each provider's own existing variable (OPENAI_API_KEY,
    ANTHROPIC_API_KEY) rather than a new generic one, so no secret value
    ever needs to be copied into a second variable.
    """

    model_config = SettingsConfigDict(extra="ignore")

    provider: str = Field(default="offline", alias="LLM_PROVIDER")
    model: str = Field(default="", alias="LLM_MODEL")
    base_url: str = Field(default="", alias="LLM_BASE_URL")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    embedding_model: str = Field(default="text-embedding-3-small", alias="OPENAI_EMBEDDING_MODEL")

    @property
    def api_key(self) -> str:
        return self.anthropic_api_key if self.provider == "anthropic" else self.openai_api_key

    @property
    def embedding_api_key(self) -> str:
        return self.openai_api_key


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app: AppConfig = AppConfig()
    llm: LLMConfig = LLMConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
