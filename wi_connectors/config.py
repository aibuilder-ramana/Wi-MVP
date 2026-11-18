"""Configuration local to the ingestion pipeline.

Google OAuth client config, Postgres, Kafka and encryption all live
in wi_common, shared with the other services.
This only covers the service's own host/port/logging plus connector tuning.
"""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from wi_meta import MetaWhatsAppConfig


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_format: str = Field(default="json", alias="LOG_FORMAT")
    host: str = Field(default="0.0.0.0", alias="HOST")  # nosec B104 - must listen on all interfaces inside its container
    port: int = Field(default=8004, alias="PORT")

    # Full Pub/Sub topic resource name ("projects/<project>/topics/<topic>")
    # that push_gmail.register_watch tells Gmail's users.watch() to publish
    # to - the same topic the console-created push subscription forwards
    # to /webhooks/gmail-pubsub. Empty by default so a deploy without this
    # set fails loudly (register_watch raises) rather than silently calling
    # watch() with an empty topicName.
    gmail_pubsub_topic: str = Field(default="", alias="GMAIL_PUBSUB_TOPIC")

    # Public HTTPS address of this service's /webhooks/google-calendar, which
    # Calendar's events.watch() posts change notifications to (Calendar has
    # no Pub/Sub). Empty = Calendar push is off: no channel is registered,
    # and Gmail is unaffected.
    calendar_webhook_url: str = Field(default="", alias="CALENDAR_WEBHOOK_URL")


class SyncTuningConfig(BaseSettings):
    """Every hardcoded number/limit in the actual sync/fetch path
    (scheduler.py, connectors/base.py, connectors/gmail.py, sync/
    connections.py, processors/gmail.py) - moved here so each can be
    tuned per-deployment without a code change. See each field's use site
    for why its default is what it is.
    """

    model_config = SettingsConfigDict(env_prefix="SYNC_", extra="ignore")

    # How many items within ONE connector's own stream (core/runner.py)
    # process concurrently, instead of strictly one at a time. Each item
    # pays for the noise-filter and cleaning LLM calls plus a cold-storage
    # upload, so overlapping them is what keeps a catch-up fast.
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
