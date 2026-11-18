"""wi_rag.answer's own local settings (this package was wi_answer_query
until 2026-11-06, when it moved into wi_rag). Previously part of
wi_super_root/config/__init__.py - split out (2026-10) when query/ became
its own top-level package, so wi_super_root could contain only the
LangGraph agent. Only the settings this package's own code actually
touches are here (LLMConfig, QueryConfig, AppConfig) -
MetaWhatsAppConfig/AgentConfig stayed behind in wi_super_root/agent/
config.py since nothing here needs them. Postgres/
Neo4j config still comes from wi_common, same as before.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# Each nested *Config class below is its own independent BaseSettings, so
# Settings' own env_file=".env" (below) never applies to them - pydantic-
# settings does not propagate a parent's env_file to nested BaseSettings
# fields. Every one of them needs env_file set directly, and as an
# ABSOLUTE path (not ".env") so it resolves the same regardless of the
# process's cwd.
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
    """Explicit LLM backend choice for this package's pipeline - one named
    provider, not inferred from which of several possible provider keys
    happens to be set (see llm_gateway.clients.llm_client for why that
    guessing was removed). fast_model is a second, cheaper model on the
    same provider/key for the pipeline's small classification/extraction
    calls (see helpers.py) - synthesis and graph extraction use `model`
    instead.

    Only `provider`/`model`/`fast_model` are new pass-through config - the
    key itself stays on each provider's own existing variable
    (OPENAI_API_KEY, ANTHROPIC_API_KEY) rather than a new generic one, so
    no secret value ever needs to be copied into a second variable.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore")

    provider: str = Field(default="offline", alias="LLM_PROVIDER")
    model: str = Field(default="", alias="LLM_MODEL")
    fast_model: str = Field(default="", alias="LLM_FAST_MODEL")
    # A third model, specifically for GENERAL_QUESTION answers (see
    # helpers.py's answer_from_general_knowledge) - OpenAI's search-
    # capable Chat Completions model lets the model decide per-question
    # whether to actually search the live web before answering, through
    # the exact same OpenAIChatLLMClient code path every other call here
    # already uses - no separate provider/API key, just a different model
    # name for this one purpose. Falls back to `model` when unset.
    search_model: str = Field(default="gpt-5-search-api", alias="LLM_SEARCH_MODEL")
    base_url: str = Field(default="", alias="LLM_BASE_URL")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")

    @property
    def api_key(self) -> str:
        return self.anthropic_api_key if self.provider == "anthropic" else self.openai_api_key


class QueryConfig(BaseSettings):
    """Every tunable in the answer_query path - token limits, retry
    counts, search breadth, sampling temperature. Kept here instead of as
    module-level constants so any of them can be adjusted per-deployment
    without a code change/redeploy.
    """

    model_config = SettingsConfigDict(env_prefix="QUERY_", env_file=_ENV_FILE, extra="ignore")

    # How many results to pull per type (edges/nodes/episodes/communities)
    # from the ranked cross-encoder search.
    max_facts_in_reply: int = Field(default=20, ge=1)

    # Sampling temperature for every LLM call in this path (classify,
    # extract-topic, synthesize) - 0.0 for consistency on what should be
    # factual/repeatable judgments, not creative ones.
    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)

    classify_max_tokens: int = Field(default=10, ge=1)
    extract_topic_max_tokens: int = Field(default=80, ge=1)
    extract_date_range_max_tokens: int = Field(default=20, ge=1)
    extract_comparison_periods_max_tokens: int = Field(default=60, ge=1)
    # Raised from 300: BuildContextSections no longer truncates retrieved
    # facts/entities/messages to max_facts_in_reply before synthesis (per
    # explicit user direction, 2026-10 - don't let a fixed retrieval cap
    # decide what the LLM gets to see).
    synthesize_max_tokens: int = Field(default=1200, ge=1)
    general_knowledge_max_tokens: int = Field(default=300, ge=1)

    # Total attempts (not retries - includes the first) at the synthesize
    # call before giving up on a NOT_FOUND verdict.
    synthesize_max_attempts: int = Field(default=4, ge=1)


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", env_file=_ENV_FILE, extra="ignore")

    # Shown to a WhatsApp sender whose number isn't linked to any account
    # yet, so they know where to go register instead of just being told
    # no. No hardcoded fallback on purpose - empty just means
    # not_linked_message() omits the URL rather than risk pointing
    # someone at the wrong deployment.
    web_service_url: str = Field(default="", alias="WEB_SERVICE_URL")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    query: QueryConfig = QueryConfig()
    llm: LLMConfig = LLMConfig()
    app: AppConfig = AppConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
