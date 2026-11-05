"""wi_super_root's own local settings - now scoped to just the agent and
its webhook transport, since the RAG pipeline moved out to its own
top-level package (wi_answer_query) and wi_super_root contains only the
LangGraph agent. Postgres/Neo4j config still comes from wi_data_access.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from wi_meta import MetaWhatsAppConfig

# Each nested *Config class below is its own independent BaseSettings, so
# Settings' own env_file=".env" (below) never applies to them - pydantic-
# settings does not propagate a parent's env_file to nested BaseSettings
# fields. ABSOLUTE path (not ".env") so it resolves the same regardless
# of the process's cwd.
_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class AgentConfig(BaseSettings):
    """The LangGraph-based agent's own config - a fully separate LLM
    config namespace from wi_answer_query's/wi_demo's own LLMConfig on
    purpose. Those packages' internal narrow LLM calls
    (classify, extract, synthesize) run their own backend; this is the
    central tool-calling orchestrator sitting on top of them, and is
    allowed to run a different provider/model without either affecting
    the other. Gated behind wi_data_access.config.FeatureFlags.
    langgraph_agent_enabled.
    """

    model_config = SettingsConfigDict(env_prefix="AGENT_", env_file=_ENV_FILE, extra="ignore")

    provider: str = Field(default="anthropic", alias="AGENT_LLM_PROVIDER")
    model: str = Field(default="claude-sonnet-5", alias="AGENT_LLM_MODEL")
    # A second, cheaper/faster model for narrow single-purpose calls that
    # don't need the main tool-calling model's full capability - see
    # _confirmation_classifier.py. Same convention as
    # wi_answer_query.config.LLMConfig.fast_model. Empty (default) means
    # "use `model`" - falls back automatically rather than requiring a
    # second model to be configured before this works at all.
    fast_model: str = Field(default="", alias="AGENT_LLM_FAST_MODEL")
    max_tool_iterations: int = Field(default=6, ge=1)
    # How long a drafted write action (send_email/create_event) stays
    # confirmable before it's treated as expired - see tools/email_tool.py
    # and tools/calendar_tool.py.
    pending_action_ttl_minutes: int = Field(default=60, ge=1)

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")

    @property
    def api_key(self) -> str:
        return self.anthropic_api_key if self.provider == "anthropic" else self.openai_api_key


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", env_file=_ENV_FILE, extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8002, alias="PORT")
    # Needed to build a publicly-fetchable image URL for the avatars
    # route, if/when the agent regains carousel support. Empty means that
    # feature stays skipped rather than ever construct a URL pointing at
    # the wrong environment.
    public_base_url: str = Field(default="", alias="PUBLIC_BASE_URL")
    web_service_url: str = Field(default="", alias="WEB_SERVICE_URL")
    # Same private-network hostname wi_web_service's own AppConfig
    # (ADMIN_INGESTION_URL) points at - confirmed live (2026-11-05) that
    # "wi-producer.railway.internal" doesn't resolve; the Railway service
    # is named wi-ingestion, and that's what its internal DNS alias uses
    # too, regardless of wi_producer being the underlying package name.
    # Used only by the test-only full-wipe endpoint (internal_api.py) to
    # clear a user's Graphiti graph.
    ingestion_url: str = Field(default="http://wi-ingestion.railway.internal:8000", alias="INGESTION_URL")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    meta_whatsapp: MetaWhatsAppConfig = MetaWhatsAppConfig()
    agent: AgentConfig = AgentConfig()
    app: AppConfig = AppConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
