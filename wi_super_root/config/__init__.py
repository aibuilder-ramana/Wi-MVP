"""wi_super_root's own local settings - Postgres/Neo4j config comes from
wi_data_access, this is just what's specific to this service.
"""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class TwilioConfig(BaseSettings):
    """auth_token is used only to verify that an incoming webhook request
    genuinely came from Twilio (HMAC signature check) - this service never
    calls Twilio's REST API outbound, it replies inline via TwiML in the
    same webhook response, so no account_sid/client is needed.
    """

    model_config = SettingsConfigDict(env_prefix="TWILIO_", extra="ignore")

    auth_token: str = Field(default="")
    # Skips signature verification when unset - convenient for local dev
    # against a plain `curl`, but leave auth_token set in any real
    # deployment or every request is accepted as genuine.
    validate_signatures: bool = Field(default=True)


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
    # call before giving up on a NOT_FOUND verdict. 2 catches most of the
    # sampling-noise NOT_FOUNDs observed above without masking a genuine
    # one (which would need to reproduce twice in a row to still show).
    synthesize_max_attempts: int = Field(default=2, ge=1)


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
    app: AppConfig = AppConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
