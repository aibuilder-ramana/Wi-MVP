"""Configuration local to the ingestion pipeline.

Google OAuth client config, Neo4j/Graphiti, and encryption all live in
wi_data_access - GoogleOAuthManager and GraphService (also in
wi_data_access) are what actually use them, shared with wi_web_service.
This only covers the service's own host/port/logging plus connector tuning.
"""
from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_format: str = Field(default="json", alias="LOG_FORMAT")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8004, alias="PORT")


class MetaWhatsAppConfig(BaseSettings):
    """Direct Meta Graph API WhatsApp send credentials - this service's own
    small copy (see wi_super_root/agent/tools/meta_tool.py and
    wi_demo/meta_sender.py for the identical pattern elsewhere), used only
    for proactive notifications wi_ingestion itself needs to send (e.g.
    "please reconnect your Google account" when a refresh token fails
    during a sync - see sync/connections.py). Same env vars as those other
    services, since it's the same real WhatsApp Business number.
    """

    model_config = SettingsConfigDict(env_prefix="META_WHATSAPP_", extra="ignore")

    access_token: str = Field(default="")
    phone_number_id: str = Field(default="")
    api_version: str = Field(default="v24.0")


class SyncTuningConfig(BaseSettings):
    """Every hardcoded number/limit in the actual sync/fetch path
    (scheduler.py, connectors/base.py, connectors/gmail.py, sync/
    connections.py, processors/gmail.py) - moved here so each can be
    tuned per-deployment without a code change. See each field's use site
    for why its default is what it is.
    """

    model_config = SettingsConfigDict(env_prefix="SYNC_", extra="ignore")

    # How many (user, connector) syncs run at once in one scheduler sweep -
    # bounded so a sweep over many connections doesn't overwhelm Google's
    # per-user API quota or exhaust the Postgres/Neo4j connection pools.
    max_concurrent_syncs: int = Field(default=5, ge=1)

    # How many items within ONE connector's own stream (sync/runner.py)
    # process concurrently, instead of strictly one at a time. Each item
    # pays for a cold-storage upload plus Graphiti's ~5-10 sequential LLM
    # calls, so a large backfill for one account was the single biggest
    # latency lever left after max_concurrent_syncs already parallelizes
    # across accounts - bounded independently from it since it's throttling
    # a different resource (one account's own item stream, not how many
    # accounts run at once).
    item_concurrency: int = Field(default=4, ge=1)

    max_results_per_page: int = Field(default=100, ge=1, le=500)
    batch_size: int = Field(default=50, ge=1)

    # Connector retry policy (connectors/base.py ConnectorConfig, threaded
    # through to connectors/retry.py's call_with_retry).
    rate_limit_per_minute: int = Field(default=100, ge=1)
    max_retries: int = Field(default=3, ge=0)
    retry_backoff_base: float = Field(default=2.0, gt=0)
    retry_max_backoff: float = Field(default=60.0, gt=0)

    # Gmail categories excluded at the Gmail search level (via -category:x
    # in the query string) - comma-separated. "promotions" and "social" by
    # default; "updates"/"forums" stay in since real transactional mail
    # (order confirmations, bank alerts) lives in "updates" too.
    exclude_gmail_categories: str = Field(default="promotions,social")

    # LLM-based noise classification (see connectors/gmail.py's
    # _classify_with_llm) - catches promotional/newsletter/low-value-
    # automated mail that isn't already excluded by category (an OTP or
    # delivery-tracking email rarely lands in Gmail's Promotions tab).
    # Judges each email directly rather than via a keyword list - a prior
    # keyword-based version was replaced after live data proved it
    # unreliable in both directions. Runs after the message is fetched,
    # since it needs the body/sender, not just the category label - a
    # toggle here lets it be turned off without a redeploy if it ever
    # proves too aggressive (or too costly).
    enable_gmail_noise_filter: bool = Field(default=True)

    # Below this length, skip the LLM cleaning pass entirely (see
    # processors/gmail.py's _clean_content) - a short email has little to
    # no boilerplate worth removing, so the extra LLM call would just be
    # latency and cost for no benefit.
    gmail_content_clean_min_chars: int = Field(default=200, ge=0)

    # Above this length, skip the LLM cleaning pass entirely instead of
    # risking a truncated response or exceeding a smaller self-hosted
    # model's context window (see _clean_content) - a noisier-but-complete
    # email is safer than a clean-but-cut-off one for content this large.
    gmail_content_clean_max_chars: int = Field(default=20000, ge=0)

    # Ceiling on max_tokens for the cleaning call - the actual per-call
    # value is sized proportionally to the input instead of using this
    # fixed constant directly (see _clean_content), since a fixed value
    # silently truncated the response mid-sentence for any email whose
    # cleaned text ran longer than it - real content loss with no error or
    # log. The model still won't invent length since the prompt requires
    # copying text verbatim rather than generating new text.
    gmail_content_clean_max_tokens: int = Field(default=4000, ge=1)

    @property
    def exclude_gmail_categories_list(self) -> list[str]:
        return [c.strip() for c in self.exclude_gmail_categories.split(",") if c.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app: AppConfig = AppConfig()
    sync: SyncTuningConfig = SyncTuningConfig()
    meta_whatsapp: MetaWhatsAppConfig = MetaWhatsAppConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
