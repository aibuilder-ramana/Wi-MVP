"""wi_super_root's own local settings - Postgres/Neo4j config comes from
wi_data_access, this is just what's specific to this service.
"""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class TwilioConfig(BaseSettings):
    """auth_token verifies that an incoming webhook request genuinely came
    from Twilio (HMAC signature check). account_sid/from_number are for the
    *outbound* REST send used to deliver the real answer asynchronously
    (see main.py's whatsapp_webhook) - a synchronous TwiML reply within the
    webhook response was the original design, but a real graph+LLM answer
    routinely takes well past Twilio's synchronous webhook window, so the
    webhook now acks immediately and the real answer is sent as a separate
    outbound message once it's ready.
    """

    model_config = SettingsConfigDict(env_prefix="TWILIO_", extra="ignore")

    account_sid: str = Field(default="")
    auth_token: str = Field(default="")
    # WhatsApp-enabled sender, e.g. "+14155238886" for Twilio's sandbox
    # number - the "whatsapp:" wire prefix is added at send time, not
    # stored here, so this stays a plain E.164 number like every other
    # phone field in this codebase.
    from_number: str = Field(default="")
    # Skips signature verification when unset - convenient for local dev
    # against a plain `curl`, but leave auth_token set in any real
    # deployment or every request is accepted as genuine.
    validate_signatures: bool = Field(default=True)


class LLMConfig(BaseSettings):
    """Explicit LLM backend choice for this service's query pipeline - one
    named provider, not inferred from which of several possible provider
    keys happens to be set (see llm_gateway.clients.llm_client for why that
    guessing was removed). fast_model is a second, cheaper model on the
    same provider/key for the pipeline's small classification/extraction
    calls (see query/helpers.py) - synthesis and graph extraction use
    `model` instead.

    Only `provider`/`model`/`fast_model` are new pass-through config - the
    key itself stays on each provider's own existing variable
    (OPENAI_API_KEY, ANTHROPIC_API_KEY) rather than a new generic one, so
    no secret value ever needs to be copied into a second variable.
    """

    model_config = SettingsConfigDict(extra="ignore")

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
    """Every tunable in the answer_query path (query.py) - token limits,
    retry counts, search breadth, sampling temperature. Kept here instead
    of as module-level constants in query.py so any of them can be
    adjusted per-deployment without a code change/redeploy.
    """

    model_config = SettingsConfigDict(env_prefix="QUERY_", extra="ignore")

    # How many results to pull per type (edges/nodes/episodes/communities)
    # from the ranked cross-encoder search. Verified against real data: at
    # 5, a real fact known to exist still didn't rank into the top
    # candidates for a broadly-phrased question; at 20, it did, for ~6s of
    # added search latency - an acceptable trade for a WhatsApp reply given
    # this replaced a search that was silently missing real facts.
    max_facts_in_reply: int = Field(default=20, ge=1)

    # Sampling temperature for every LLM call in this path (classify,
    # extract-topic, synthesize) - 0.0 for consistency on what should be
    # factual/repeatable judgments, not creative ones. Five identical
    # synthesize calls (same prompt, same context) were observed returning
    # a correct answer three times and a false "not found" twice at the
    # provider default - this is what fixed most of that.
    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)

    classify_max_tokens: int = Field(default=10, ge=1)
    extract_topic_max_tokens: int = Field(default=40, ge=1)
    extract_date_range_max_tokens: int = Field(default=20, ge=1)
    synthesize_max_tokens: int = Field(default=300, ge=1)
    general_knowledge_max_tokens: int = Field(default=300, ge=1)

    # Total attempts (not retries - includes the first) at the synthesize
    # call before giving up on a NOT_FOUND verdict. Bumped from 2 to 4
    # after live tracing (2026-09) showed real, present facts still
    # occasionally getting a NOT_FOUND verdict at attempt 2 - the model's
    # literal-vs-lenient read of a request naming a document/format (e.g.
    # "statement") isn't perfectly consistent call-to-call even at
    # llm_temperature=0.0. A genuine NOT_FOUND still needs to reproduce on
    # every attempt to surface, so this only spends more retries on
    # borderline cases, not a blanket slowdown.
    synthesize_max_attempts: int = Field(default=4, ge=1)


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8002, alias="PORT")
    # Shown to a WhatsApp sender whose number isn't linked to any account
    # yet, so they know where to go register instead of just being told no.
    web_service_url: str = Field(
        default="https://wi-web-service-production.up.railway.app",
        alias="WEB_SERVICE_URL",
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    twilio: TwilioConfig = TwilioConfig()
    query: QueryConfig = QueryConfig()
    llm: LLMConfig = LLMConfig()
    app: AppConfig = AppConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
