"""Configuration for the storage backends wi-data-access owns: Postgres, Neo4j, S3, encryption."""
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Each nested *Config class below is its own independent BaseSettings, so
# Settings' own env_file=".env" (below) never applies to them - pydantic-
# settings does not propagate a parent's env_file to nested BaseSettings
# fields. Every one of them needs env_file set directly, and as an
# ABSOLUTE path (not ".env") so it resolves the same regardless of the
# process's cwd - found 2026-09 after scripts run from outside the repo
# root silently fell back to stale hardcoded defaults (an old local-only
# Neo4j instance) instead of the real .env values, with no error.
_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class DatabaseConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DATABASE_", env_file=_ENV_FILE, extra="ignore")

    url: str = Field(default="postgresql+asyncpg://wi_user:wi_password@localhost:5432/wi")
    url_sync: str = Field(default="postgresql+psycopg2://wi_user:wi_password@localhost:5432/wi")
    pool_size: int = Field(default=20, ge=1, le=100)
    max_overflow: int = Field(default=10, ge=0, le=50)
    pool_timeout: int = Field(default=30, ge=1)
    pool_recycle: int = Field(default=3600, ge=300)
    echo: bool = Field(default=False)


class Neo4jConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEO4J_", env_file=_ENV_FILE, extra="ignore")

    uri: str = Field(default="bolt://localhost:7687")
    user: str = Field(default="neo4j")
    password: str = Field(default="password")
    database: str = Field(default="neo4j")
    max_connection_pool_size: int = Field(default=50, ge=1, le=200)
    connection_timeout: int = Field(default=30, ge=5)


class S3Config(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="S3_", env_file=_ENV_FILE, extra="ignore")

    endpoint_url: str = Field(default="http://localhost:9000")
    access_key: str = Field(default="minioadmin")
    secret_key: str = Field(default="minioadmin")
    bucket: str = Field(default="wi-data")
    region: str = Field(default="us-east-1")


class EncryptionConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ENCRYPTION_", env_file=_ENV_FILE, extra="ignore")

    key: str = Field(default="your-32-byte-encryption-key-here")
    algorithm: str = Field(default="Fernet")

    @field_validator("key")
    @classmethod
    def validate_key(cls, v: str) -> str:
        if len(v) not in (32, 44):
            raise ValueError("Encryption key must be 32 bytes or 44 chars base64")
        return v


_DEV_PLACEHOLDER_INTERNAL_AUTH_SECRET = "dev-only-internal-auth-secret-change-in-production"


class InternalAuthConfig(BaseSettings):
    """Signs/verifies the short-lived, audience-bound tokens wi_super_root
    issues per Wi-Bots tool call and wi_web_service's /bots/* routes
    validate - see wi_data_access.utils.internal_auth. A separate key from
    EncryptionConfig's on purpose: that one encrypts stored OAuth tokens at
    rest (different security boundary, different rotation story) - this one
    signs tokens that live for seconds, never touch the database, and carry
    no secret payload of their own (no raw OAuth token ever goes in a
    claim - see internal_auth.py's module docstring).

    The whole credential boundary this exists for depends on this key being
    secret - anyone who knows it can mint their own "wi_super_root says
    this user approved this bot call" token. See Settings.
    _require_real_internal_auth_secret_outside_dev below, which refuses to
    start outside APP_ENV=development if the placeholder default is still
    in use - same pattern wi_web_service.config already uses for
    SESSION_SECRET_KEY/SESSION_OTP_SECRET_KEY.
    """

    model_config = SettingsConfigDict(env_prefix="INTERNAL_AUTH_", env_file=_ENV_FILE, extra="ignore")

    secret_key: str = Field(default=_DEV_PLACEHOLDER_INTERNAL_AUTH_SECRET)
    default_ttl_seconds: int = Field(default=60, ge=1, le=600)


class GoogleConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GOOGLE_", env_file=_ENV_FILE, extra="ignore")

    client_id: str = Field(default="")
    client_secret: str = Field(default="")
    redirect_uri: str = Field(default="http://localhost:8003/auth/callback")


class GraphitiConfig(BaseSettings):
    """Tuning for GraphService's own retrieval calls (graphiti/service.py,
    graphiti/reranker.py) - not Neo4j connection settings, which live in
    Neo4jConfig above.
    """

    model_config = SettingsConfigDict(env_prefix="GRAPHITI_", env_file=_ENV_FILE, extra="ignore")

    # Cap on episodes matched by search_by_keyword's name/content substring
    # search - guards against a keyword broad enough to match a large
    # fraction of a user's episodes (e.g. "bank") ballooning the eventual
    # LLM prompt; a specific merchant/person name won't come close to it.
    keyword_search_episode_limit: int = Field(default=200, ge=1)

    # Minimum cosine similarity (0-1) between a keyword-matched fact/
    # entity/message's embedding and the actual question's embedding for
    # it to survive - not a count cap. search_by_keyword's episode match
    # is a broad recall net (matches anywhere in an episode's content), so
    # a common keyword can pull in a lot of content genuinely unrelated to
    # what's actually being asked (e.g. a bank name appearing once in an
    # unrelated newsletter). Embedding similarity was chosen over an LLM-
    # based relevance score here (see reranker.py, still used by the
    # ranked search() path): one batched embeddings call covers the
    # question plus every candidate at once, versus one-LLM-call-per-
    # passage (or per batch) - far cheaper and faster for what's ultimately
    # a coarse "is this even on-topic" filter, not a fine-grained ranking
    # judgment. Threshold picked empirically against real data with
    # text-embedding-3-small; may need retuning for a different embedding
    # model (see OPENAI_EMBEDDING_MODEL). Verified against a real, noisy
    # inbox: genuinely relevant emails (personal account alerts, statements)
    # scored 0.44-0.65 against a merchant/topic question, while unrelated
    # content sharing surface vocabulary (a newsletter mentioning the same
    # bank as one of many stock tickers) scored 0.23-0.34 - a clear gap.
    # Set to -1 (accepts everything - cosine similarity can't go lower) as
    # of 2026-09: noise exclusion moved to ingestion time instead (see
    # wi_ingestion/connectors/gmail.py's _classify_with_llm) rather than
    # filtering at query time, per "extract more, not less" - a real
    # newsletter/promo email should never reach the graph as an
    # episode in the first place, so retrieval no longer needs its own
    # separate floor to catch what ingestion already should have caught.
    keyword_search_min_cosine_similarity: float = Field(default=-1.0, ge=-1, le=1)

    # Full raw episode text (name + entire body) scores lower on cosine
    # similarity than a short, clean fact/entity summary for the same
    # underlying event, even when genuinely relevant - a long email's
    # signal gets diluted by boilerplate (footers, tool branding) folded
    # into the same embedding. A fixed threshold tuned for facts/entities
    # (see keyword_search_min_cosine_similarity) was verified to reject
    # every one of 5 real, on-topic emails for a real query ("what is the
    # message from Aaron Desai" - scores 0.28-0.39, all below 0.40) even
    # though they were exactly what the question asked about. Episodes
    # use a rank-and-cap policy instead: take the top-N by similarity,
    # not a threshold - still score-ordered (never picks the wrong N out
    # of N), naturally returns fewer than N when fewer episodes exist for
    # a keyword, but unlike a threshold cannot return zero when nothing
    # is actually relevant (see keyword_search_min_cosine_similarity's own
    # verified case: 19 of 22 raw HDFC matches were stock-newsletter noise
    # correctly rejected by the threshold - a top-N with no floor would
    # still have forced 2 of those in).
    # Set very high (effectively no cap) as of 2026-09, same reasoning as
    # keyword_search_min_cosine_similarity above: noise exclusion now
    # happens at ingestion time, so a real, multi-email topic (several
    # transaction alerts, a statement, related notifications) is no
    # longer forced through a small count limit at query time. Kept as a
    # config field (not removed outright) so a real runaway case can
    # still be capped later without a code change.
    keyword_search_episode_top_k: int = Field(default=100000, ge=1)

    # max_tokens allotted per passage within one reranker call - the
    # response for a batch is one number per passage, so this scales with
    # batch size (see rerank_batch_size), not used as a flat per-call cap.
    # Only used by the ranked search() path's cross-encoder reranking
    # (graphiti-core's own recipe) - search_by_keyword uses cosine
    # similarity instead, see keyword_search_min_cosine_similarity above.
    rerank_max_tokens: int = Field(default=5, ge=1)

    # How many passages get scored in a single reranker LLM call, instead
    # of one call per passage - same reasoning as rerank_max_tokens above,
    # only applies to the ranked search() path's reranking.
    rerank_batch_size: int = Field(default=20, ge=1)


class LLMConfig(BaseSettings):
    """Explicit LLM backend choice for GraphService's own calls (extraction
    via graphiti/llm_adapter.py, reranking via graphiti/reranker.py, and
    wi_ingestion's Gmail content cleaning) - one named provider, not
    inferred from which of several possible provider keys happens to be
    set (see llm_gateway.clients.llm_client for why that guessing was
    removed).

    Only `provider`/`model` are new pass-through config - the key itself
    stays on each provider's own existing variable (OPENAI_API_KEY,
    ANTHROPIC_API_KEY) rather than a new generic one, so no secret value
    ever needs to be copied into a second variable.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore")

    provider: str = Field(default="offline", alias="LLM_PROVIDER")
    model: str = Field(default="", alias="LLM_MODEL")
    # Graphiti's own entity/relationship extraction (llm_adapter.py) - errors
    # here propagate into every future query on that data, unlike a one-off
    # call, so it gets its own (better) model instead of riding on `model`.
    extraction_model: str = Field(default="", alias="LLM_EXTRACTION_MODEL")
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


class IngestionConfig(BaseSettings):
    """Shared by every caller that triggers a sync on wi_ingestion directly
    over HTTP (wi_web_service on connect, wi_super_root's future agent
    tools, wi_ingestion's own scheduler) - there is no queue in between,
    so this is both "where is wi_ingestion" and "how many days back does a
    full/backfill sync default to."

    default_full_sync_days is only used at trigger time, by whichever
    caller is resolving a relative request into an explicit
    (from_date, to_date) window - the ingestion pipeline itself never
    reads this, it only ever receives the resulting absolute dates.
    """

    model_config = SettingsConfigDict(env_prefix="INGESTION_", env_file=_ENV_FILE, extra="ignore")

    pipeline_url: str = Field(default="http://localhost:8004")
    default_full_sync_days: int = Field(default=30, ge=1)


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", env_file=_ENV_FILE, extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_format: str = Field(default="json", alias="LOG_FORMAT")


class FeatureFlags(BaseSettings):
    """Global on/off toggles for whole capabilities, read by both
    wi_super_root and wi_web_service - this is the shared home for a
    flag precisely because those two are otherwise fully separate
    packages with zero cross-imports (confirmed: neither can import the
    other), but both already import this module's get_settings()
    directly. A flag here answers "is this capability available at all
    right now," never "which account's data should this touch" - that's
    a completely different question (see utils/demo.py's is_demo_user/
    is_demo_connection for the per-account one, which this intentionally
    does not duplicate).

    All default True (today's existing behavior, unchanged) - flipping
    one off is an explicit, deliberate opt-out, not a new default.
    """

    model_config = SettingsConfigDict(env_prefix="FEATURE_", env_file=_ENV_FILE, extra="ignore")

    # Gates wi_web_service's Google OAuth connect flow (auth/oauth.py's
    # build_authorization_url) - the only on/off control that exists for
    # it today; AVAILABLE_SOURCES there is a hardcoded list, not
    # config-driven, so without this flag there was no way to disable
    # connecting new Google accounts without a code change.
    google_connectors_enabled: bool = Field(default=True)

    # Each of these short-circuits its own pipeline to "nothing to add"
    # immediately when off, rather than running any of the real
    # LLM/retrieval work behind it - see answer_pipeline.py's
    # _safe_recommendation_addendum/_safe_social_addendum/_send_chunked,
    # query/helpers.py's answer_from_general_knowledge, and
    # meta/webhook.py's _wait_for_delivery for exactly where
    # each is checked.
    circle_recommendations_enabled: bool = Field(default=True)
    social_recommendations_enabled: bool = Field(default=True)
    web_search_enabled: bool = Field(default=True)
    chunked_delivery_enabled: bool = Field(default=True)
    delivery_confirmation_enabled: bool = Field(default=True)
    groups_enabled: bool = Field(default=True)

    # Wi-Bots email tool-calling (wi_super_root's pre-classification step,
    # ahead of step01_classify_intent - see query/steps/__init__.py).
    # Unlike every flag above, both default False: this is new capability
    # being introduced, not an existing one being made opt-out-able, so
    # "off" has to be the safe default until proven, not "on".
    #
    # Two flags, not one three-state toggle, because shadow and live are
    # genuinely different blast radii: shadow only classifies-and-logs
    # (see QueryEvent.shadow_tool_decision) and never changes a reply;
    # live actually calls the wi-email MCP bot and uses its result.
    email_tools_shadow_enabled: bool = Field(default=False)
    email_tools_enabled: bool = Field(default=False)

    # Scopes email_tools_enabled to specific accounts while it's unproven,
    # independent of shadow mode (which is safe to run for everyone).
    # Comma-separated E.164 phone numbers; empty means nobody, not everybody
    # - there's no "allow all" shorthand on purpose, so widening the
    # rollout is always an explicit, reviewable list change.
    email_tools_allowlist: str = Field(default="")

    @field_validator("email_tools_allowlist")
    @classmethod
    def _normalize_allowlist(cls, value: str) -> str:
        return ",".join(p.strip() for p in value.split(",") if p.strip())

    @property
    def email_tools_allowed_phones(self) -> frozenset[str]:
        return frozenset(self.email_tools_allowlist.split(",")) if self.email_tools_allowlist else frozenset()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    database: DatabaseConfig = DatabaseConfig()
    neo4j: Neo4jConfig = Neo4jConfig()
    graphiti: GraphitiConfig = GraphitiConfig()
    s3: S3Config = S3Config()
    encryption: EncryptionConfig = EncryptionConfig()
    internal_auth: InternalAuthConfig = InternalAuthConfig()
    google: GoogleConfig = GoogleConfig()
    llm: LLMConfig = LLMConfig()
    ingestion: IngestionConfig = IngestionConfig()
    app: AppConfig = AppConfig()
    feature_flags: FeatureFlags = FeatureFlags()

    @model_validator(mode="after")
    def _require_real_internal_auth_secret_outside_dev(self) -> "Settings":
        """Fails startup, rather than running insecurely, if a real
        deployment (APP_ENV != "development") ever forgets to set
        INTERNAL_AUTH_SECRET_KEY - the default is a placeholder string
        committed to source control on a public repo, so silently
        accepting it in production would mean anyone can forge a Wi-Bots
        internal token (see InternalAuthConfig's docstring for what that
        token guards). Same pattern wi_web_service.config already applies
        to SESSION_SECRET_KEY/SESSION_OTP_SECRET_KEY.
        """
        if self.app.env == "development":
            return self
        if self.internal_auth.secret_key == _DEV_PLACEHOLDER_INTERNAL_AUTH_SECRET:
            raise RuntimeError(
                "INTERNAL_AUTH_SECRET_KEY must be set to a real secret when APP_ENV "
                "is not 'development' - the default value is a known placeholder "
                "committed to source control."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
