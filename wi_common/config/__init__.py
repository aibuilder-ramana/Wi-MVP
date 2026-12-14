"""Configuration for the storage backends wi-common owns: Postgres, Neo4j, encryption."""
import re
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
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


class KafkaConfig(BaseSettings):
    """Connection to the self-hosted Redpanda broker (wi_common/
    event_log.py's producer/consumer system).
    """
    model_config = SettingsConfigDict(env_prefix="KAFKA_", env_file=_ENV_FILE, extra="ignore")

    bootstrap_servers: str = Field(default="localhost:9092")


# Committed to git: never a real key. TokenEncryption refuses it outside development.
PLACEHOLDER_ENCRYPTION_KEY = "your-32-byte-encryption-key-here"


class EncryptionConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ENCRYPTION_", env_file=_ENV_FILE, extra="ignore")

    # ENCRYPTION_KEY: one key, or several comma-separated for rotation.
    # The FIRST key encrypts; every key decrypts (MultiFernet). To rotate:
    # put the new key first, deploy, run scripts/rotate_encryption_key.py,
    # then drop the old key. Store it in the platform's secret store,
    # never in git.
    key: str = Field(default=PLACEHOLDER_ENCRYPTION_KEY)
    algorithm: str = Field(default="Fernet")

    @field_validator("key")
    @classmethod
    def validate_key(cls, v: str) -> str:
        for part in v.split(","):
            if len(part.strip()) not in (32, 44):
                raise ValueError("Each encryption key must be 32 bytes or 44 chars base64")
        return v

    @property
    def keys(self) -> list[str]:
        return [part.strip() for part in self.key.split(",") if part.strip()]


class GoogleConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GOOGLE_", env_file=_ENV_FILE, extra="ignore")

    client_id: str = Field(default="")
    client_secret: str = Field(default="")
    redirect_uri: str = Field(default="http://localhost:8003/auth/callback")


class SwiggyConfig(BaseSettings):
    """Builders Club MCP client identity - client_id comes from the
    one-time Dynamic Client Registration done by
    scripts/register_swiggy_client.py, not minted per-request. No
    client_secret field: the registered client uses
    token_endpoint_auth_method "none" (a PKCE public client), so none is
    needed - see wi_common/swiggy/oauth.py.
    """
    model_config = SettingsConfigDict(env_prefix="SWIGGY_", env_file=_ENV_FILE, extra="ignore")

    client_id: str = Field(default="")
    redirect_uri: str = Field(default="http://localhost:8003/auth/swiggy/callback")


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
    # wi_connectors/connectors/gmail.py's _classify_with_llm) rather than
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
    wi_connectors's Gmail content cleaning) - one named provider, not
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
    """Where wi_connectors is, and how far back Gmail ingestion reaches when
    it has no usable checkpoint.

    wi_connectors is Gmail-push only: a Pub/Sub notification triggers an
    incremental history.list sync from the stored historyId. There is no
    scheduled sweep and no on-demand date-range backfill.

    gmail_catchup_days (env INGESTION_GMAIL_CATCHUP_DAYS): the one place a
    date-window fetch still happens - when a connection has no checkpoint
    yet (first connect) or Gmail rejects the stored one as too old
    (history.list 404/410, e.g. the watch lapsed for about a week). The
    connector then fetches this many days of mail and resumes from the
    mailbox's current historyId.

    gmail_content_ttl_hours (env INGESTION_GMAIL_CONTENT_TTL_HOURS): how
    long an email's text may still exist anywhere we hold it, 24 by
    default. New email text is never stored - it lives only in the
    ingestion-events Kafka topic, whose retention must match this.
    """

    model_config = SettingsConfigDict(env_prefix="INGESTION_", env_file=_ENV_FILE, extra="ignore")

    pipeline_url: str = Field(default="http://localhost:8004")
    gmail_catchup_days: int = Field(default=3, ge=1)
    # Email text reaches consumers only inside the Kafka event (1h topic
    # retention, gone within 2 hours). After this many hours the graph's episode text is blanked
    # (wi_rag.retention). Extracted facts and ids stay.
    gmail_content_ttl_hours: int = Field(default=24, ge=1)
    retention_sweep_interval_seconds: int = Field(default=3600, ge=60)


class SecurityConfig(BaseSettings):
    """Service-to-service auth and the public-facing hardening (CASA / OWASP ASVS).

    internal_service_token (env INTERNAL_SERVICE_TOKEN): the shared secret
    every internal/admin route requires in the X-Service-Token header
    (wi_common.security.service_auth). Empty means those routes refuse
    every caller - except with APP_ENV=development, for local runs.

    cors_allowed_origins (env CORS_ALLOWED_ORIGINS): comma-separated
    browser origins allowed to make credentialed requests.

    gmail_pubsub_audience / gmail_pubsub_service_account (env
    GMAIL_PUBSUB_AUDIENCE / GMAIL_PUBSUB_SERVICE_ACCOUNT): what the Google
    OIDC token on every Pub/Sub push must carry - the push subscription's
    configured audience and the service account it signs as.
    """

    model_config = SettingsConfigDict(env_prefix="", env_file=_ENV_FILE, extra="ignore")

    internal_service_token: str = Field(default="", alias="INTERNAL_SERVICE_TOKEN")
    cors_allowed_origins: str = Field(
        default="https://beta.getwi.app,https://demo.getwi.app,https://getwi.app", alias="CORS_ALLOWED_ORIGINS",
    )
    gmail_pubsub_audience: str = Field(default="", alias="GMAIL_PUBSUB_AUDIENCE")
    gmail_pubsub_service_account: str = Field(default="", alias="GMAIL_PUBSUB_SERVICE_ACCOUNT")

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]


DEV_PLACEHOLDER_SECRET_KEY = "dev-only-change-me"  # noqa: S105 - dev placeholder; production refuses to start with it
DEV_PLACEHOLDER_OTP_SECRET_KEY = "dev-only-change-me-otp"  # noqa: S105 - dev placeholder; production refuses to start with it


class SessionConfig(BaseSettings):
    """Session/OTP secrets, shared since S01: the expert server uses the same
    state tokens and challenge JWTs as wi-web-service."""

    model_config = SettingsConfigDict(env_prefix="SESSION_", extra="ignore")

    secret_key: str = Field(default=DEV_PLACEHOLDER_SECRET_KEY)
    max_age_days: int = Field(default=30, ge=1)
    otp_secret_key: str = Field(default=DEV_PLACEHOLDER_OTP_SECRET_KEY)
    # Empty for local dev; ".getwi.app" in production (the two subdomains
    # share the session cookie).
    cookie_domain: str = Field(default="")


class RedisConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", env_file=_ENV_FILE, extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_format: str = Field(default="json", alias="LOG_FORMAT")
    # Signup cap, same MAX_USERS env var wi_web_service's own local
    # AppConfig.max_users reads - duplicated here (not imported) since
    # wi_super_root can't import wi_web_service at all, and both already
    # read this shared env var independently rather than one depending on
    # the other. See onboarding.py's _signup_cap_reached.
    max_users: int = Field(default=200, alias="MAX_USERS")
    # Same SESSION_OTP_SECRET_KEY env var wi_web_service's SessionConfig
    # reads for its own stateless HMAC OTP login codes - duplicated here
    # (not imported) for the same cross-package reason as max_users
    # above. Used by whatsapp_signing.py to mint/verify stateless
    # WhatsApp connect/link tokens with the exact same technique,
    # without needing a new secret provisioned anywhere.
    whatsapp_signing_key: str = Field(default="", alias="SESSION_OTP_SECRET_KEY")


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
    # _safe_circle_result/_safe_expert_result/_send_chunked,
    # query/helpers.py's answer_from_general_knowledge, and
    # meta/webhook.py's _wait_for_delivery for exactly where
    # each is checked.
    circle_recommendations_enabled: bool = Field(default=True)
    expert_recommendations_enabled: bool = Field(default=True)
    web_search_enabled: bool = Field(default=True)
    chunked_delivery_enabled: bool = Field(default=True)
    delivery_confirmation_enabled: bool = Field(default=True)
    groups_enabled: bool = Field(default=True)

    # PersonFinder v1 is a new real-user capability. Keep it default-off
    # and allowlistable independently of the main LangGraph agent so its
    # routing and evidence quality can be audited on a small cohort first.
    personfinder_enabled: bool = Field(default=False)
    personfinder_phone_allowlist: str = Field(default="")

    def personfinder_enabled_for(self, phone_number: str) -> bool:
        if not self.personfinder_enabled:
            return False
        # national_number (last 10 digits), not just digits-only - a
        # leading "+" was the originally found mismatch (2026-10-27), but
        # a missing/extra country code is the same class of bug (confirmed
        # live 2026-11-02 for the sibling nudges_enabled_for/is_demo_phone
        # checks) and plain digit-stripping doesn't fix that one.
        from ..utils.phone import national_number

        normalized_target = national_number(phone_number)
        allowlist = {national_number(p) for p in self.personfinder_phone_allowlist.split(",") if p.strip()}
        return not allowlist or normalized_target in allowlist

    # Swiggy food ordering (Builders Club MCP) is a brand-new capability
    # that spends real money on the user's real Swiggy account the moment
    # confirm_place_food_order is called - default-off and allowlistable
    # independently of the rest of the agent, same reasoning and same
    # shape as personfinder_enabled above, until it's been exercised for
    # real on a small, known cohort first.
    swiggy_connectors_enabled: bool = Field(default=False)
    swiggy_phone_allowlist: str = Field(default="")

    def swiggy_enabled_for(self, phone_number: str) -> bool:
        if not self.swiggy_connectors_enabled:
            return False
        from ..utils.phone import national_number

        normalized_target = national_number(phone_number)
        allowlist = {national_number(p) for p in self.swiggy_phone_allowlist.split(",") if p.strip()}
        return not allowlist or normalized_target in allowlist

    # Nudges (typed reminders) has THREE independent switches, all default-off
    # or inert so a build containing it behaves exactly like the old build
    # until they are turned on:
    #
    #   nudges_plumbing_enabled  - the master switch for every shared code path
    #       the feature touches for ALL users: durable inbound-message dedupe,
    #       delivery-status handling, per-message 24h-window tracking and
    #       failed-delivery disclosure, nudge button-tap routing, and the
    #       email/calendar "yes" arbitration including reminder questions.
    #       Off = the webhook and pipeline run the pre-Nudges code paths.
    #   nudges_enabled + nudges_allowlist - who may CREATE and manage
    #       reminders. Only an allowlisted number is given the manage_reminders
    #       tool and its prompt text at all (see graph.get_agent_graph), so
    #       everyone else talks to the unchanged agent. Needs plumbing on.
    #       An empty allowlist means nobody.
    #   nudges_delivery_enabled  - pauses outbound reminder sends (the worker
    #       also honors a DB override row, see NudgeRuntimeFlag). Nothing is
    #       dropped.
    #
    # Neither the creation flag nor the allowlist stops delivery of reminders
    # already promised or their button taps - turning creation off must not
    # strand existing reminders. Turning the plumbing off does (it is the
    # full "dark" switch).
    nudges_plumbing_enabled: bool = Field(default=False)
    # THE allowlist: comma-separated phone numbers that get every Nudges feature
    # (reminders, deadline suggestions, promise suggestions) - each still needs its own
    # switch below to be on. Empty means nobody; a single "*" means everyone (a deliberate, explicit
    # choice - it is never the default). Env: FEATURE_NUDGES_ALLOWLIST.
    nudges_allowlist: str = Field(default="")
    nudges_enabled: bool = Field(default=False)
    nudges_delivery_enabled: bool = Field(default=True)

    def _on_nudges_allowlist(self, phone_number: str) -> bool:
        """national_number (last 10 digits), not a raw digit match: an inbound number carries its
        country code (Meta sends "918307952536") while a hand-typed list entry often does not.
        An empty list, or an empty number, matches nobody."""
        from ..utils.phone import national_number

        target = national_number(phone_number or "")
        entries = [p.strip() for p in self.nudges_allowlist.split(",") if p.strip()]
        if "*" in entries:
            return bool(target)             # "*" = everyone with a phone number: the list is the only thing it replaces
        return bool(target) and target in {national_number(p) for p in entries}

    def nudges_enabled_for(self, phone_number: str) -> bool:
        if not (self.nudges_plumbing_enabled and self.nudges_enabled):
            return False
        # national_number (last 10 digits), not a raw digit-stripped match -
        # an inbound number almost always has a country code baked in
        # (Meta/WhatsApp sends bare digits with one included, e.g.
        # "918307952536"), while an allowlist entry typed by hand often
        # won't ("8307952536") - confirmed live (2026-11-02) as the reason
        # an allowlisted number's manage_reminders tool never actually
        # unlocked. Same fix as config.AppConfig.is_demo_phone elsewhere
        # in this codebase for the identical bug.
        from ..utils.phone import national_number

        return self._on_nudges_allowlist(phone_number)

    # Nudges Phase 2.a (deadline reminders found in email) - independent of
    # the switches above, and stricter because it is the one part of Nudges
    # that contacts people about something they did not type:
    #
    #   nudges_deadlines_enabled + nudges_deadlines_phone_allowlist - who is
    #       scanned and asked. Unlike the flags above, an EMPTY allowlist
    #       means nobody, so turning the flag on can never reach everyone by
    #       mistake. Needs the plumbing flag and the ingestion consumer on.
    #   nudges_deadlines_send_enabled - off = shadow mode: deadlines are
    #       detected and stored but no question is ever sent.
    nudges_deadlines_enabled: bool = Field(default=False)
    nudges_deadlines_send_enabled: bool = Field(default=False)

    def nudges_deadlines_enabled_for(self, phone_number: str) -> bool:
        if not (self.nudges_plumbing_enabled and self.nudges_deadlines_enabled):
            return False
        if not phone_number:
            return False
        # national_number, not a raw digit-stripped match - same bug/fix
        # as nudges_enabled_for just above.
        from ..utils.phone import national_number

        return self._on_nudges_allowlist(phone_number)

    # Nudges Phase 2.b (promises the user made in SENT email) - the same rules as
    # the deadline switches above: an EMPTY allowlist means nobody, and send off
    # is shadow mode (detect and store, never message).
    nudges_commitments_enabled: bool = Field(default=False)
    nudges_commitments_send_enabled: bool = Field(default=False)

    def nudges_commitments_enabled_for(self, phone_number: str) -> bool:
        if not (self.nudges_plumbing_enabled and self.nudges_commitments_enabled):
            return False
        if not phone_number:
            return False
        from ..utils.phone import national_number

        return self._on_nudges_allowlist(phone_number)

    # Gates the new LangGraph-based agent path (wi_super_root/agent/,
    # dispatched from main.py's whatsapp_webhook/sms_webhook) - the one
    # exception to this class's own "all default True" convention above,
    # since this isn't an opt-out of existing behavior, it's a brand new,
    # unproven orchestration layer running alongside (never replacing)
    # the existing answer_pipeline._answer_and_reply flow. Defaults off
    # everywhere until verified via the direct-script harness (see
    # wi_consumers/wi_rag/wi_rag_testing/real_user_data/test_agent.py), then flipped on for a handful of
    # real test numbers via the allowlist below before any wider rollout.
    langgraph_agent_enabled: bool = Field(default=False)
    langgraph_agent_phone_allowlist: str = Field(default="")

    def agent_enabled_for(self, phone_number: str) -> bool:
        if not self.langgraph_agent_enabled:
            return False
        # national_number, not raw equality - same country-code/formatting
        # mismatch bug as the other *_enabled_for checks in this class
        # (confirmed live 2026-11-02), just never noticed here since this
        # allowlist is normally empty (open to everyone) in production.
        from ..utils.phone import national_number

        allowlist = {national_number(p) for p in self.langgraph_agent_phone_allowlist.split(",") if p.strip()}
        return not allowlist or national_number(phone_number) in allowlist

    # Gates the WhatsApp-first cold-start onboarding path (a brand-new,
    # unrecognized phone number getting auto-onboarded entirely in-chat -
    # see wi_super_root/onboarding/) - same off-by-default +
    # allowlist convention as langgraph_agent_enabled above, since this
    # creates real User rows from unauthenticated inbound WhatsApp
    # traffic and this app has had real incidents from under-gated
    # changes. A phone number not on the allowlist keeps getting the old
    # not_linked_message() dead end unchanged.
    whatsapp_onboarding_enabled: bool = Field(default=False)
    whatsapp_onboarding_phone_allowlist: str = Field(default="")

    def whatsapp_onboarding_enabled_for(self, phone_number: str) -> bool:
        if not self.whatsapp_onboarding_enabled:
            return False
        # national_number, not raw equality - same fix as agent_enabled_for
        # just above, for the same reason.
        from ..utils.phone import national_number

        allowlist = {national_number(p) for p in self.whatsapp_onboarding_phone_allowlist.split(",") if p.strip()}
        return not allowlist or national_number(phone_number) in allowlist

    # Lets a specific WhatsApp number get the demo Circle "people you
    # might ask" carousel tacked onto its real agent answer (see
    # wi_super_root/whatsapp/turns.py's _answer_via_agent) - additive
    # only, never a branch that routes the number away from the real
    # agent (that would silently break Nudges and every other real tool
    # for it - confirmed live as a real risk before this shipped,
    # 2026-11-02, back when a GoogleConnection.is_demo branch still
    # existed to route demo-cloned accounts away from the real agent;
    # that branch is gone now too - every account always gets the real
    # agent, this allowlist only adds the carousel on top). Same Railway
    # env var (DEMO_PHONE_ALLOWLIST) as wi_web_service's own Circle
    # Intelligence allowlist, kept as a separate config field here rather
    # than a cross-package import (wi_web_service and wi_common are
    # otherwise fully separate, see this class's own docstring) - both
    # read the identical env var, so they can't drift apart in practice.
    # Closed by default (empty = nobody), same reasoning as the other
    # allowlists' own exceptions to this class's open-by-default norm.
    demo_phone_allowlist: str = Field(default="", alias="DEMO_PHONE_ALLOWLIST")

    def is_demo_phone(self, phone_number: str | None) -> bool:
        if not phone_number:
            return False
        # national_number (last 10 digits), not a raw digit match - the
        # number arriving here almost always has a country code baked in
        # (Meta/WhatsApp sends bare digits with one included), while an
        # allowlist entry typed by hand often won't.
        from ..utils.phone import national_number

        allowlist = {national_number(p) for p in self.demo_phone_allowlist.split(",") if p.strip()}
        return national_number(phone_number) in allowlist

    # Whether the wi-criticality service helps decide if a demo number's
    # turn gets the Circle and Expert carousels (wi_super_root/agent/
    # criticality_gate.py). "off" (default): no user message is sent. "shadow": called
    # and recorded, nothing changes. "gate": a confident "not critical" skips
    # the carousels. Anything else reads as off, so a typo can't stop a
    # service starting. Only messages from DEMO_PHONE_ALLOWLIST numbers are
    # ever sent. (criticality_canary.py's made-up question is separate.)
    criticality_mode: str = Field(default="off")

    # Testing aid: replies on checked turns (so demo numbers only, mode not
    # "off") carry the score. Turn off once testing is over.
    criticality_show_score: bool = Field(default=False)

    # The mode applies to every user, website and WhatsApp alike, instead of
    # only the demo allowlist (owner, 2026-12-14: "both are same").
    criticality_all_users: bool = Field(default=False)

    def criticality_mode_for(self, phone_number: str | None) -> str:
        mode = self.criticality_mode.strip().lower()
        if mode not in ("shadow", "gate"):
            return "off"
        return mode if self.criticality_all_users or self.is_demo_phone(phone_number) else "off"

    # One switch per ingestion-event consumer (see wi_common.events.log) -
    # each a fully independent on/off, not an allowlist (these gate a
    # background worker loop, not per-user behavior). Off just pauses that
    # consumer; its Kafka consumer-group offset isn't touched, so turning it
    # back on resumes from where it left off (within the topic's 1-hour
    # retention) - no replay, no reprocessing.
    nudges_ingestion_consumer_enabled: bool = Field(default=False)
    personfinder_ingestion_consumer_enabled: bool = Field(default=False)
    # wi_rag's consumer is the only writer of email into the graph (and the
    # most LLM-expensive step: Graphiti extraction). On by default; off
    # pauses graph building only - the 24h graph retention sweep keeps
    # running. Kafka keeps events 1 hour, so anything older than that when
    # it is turned back on is not graphed.
    rag_ingestion_consumer_enabled: bool = Field(default=True)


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
    kafka: KafkaConfig = KafkaConfig()
    encryption: EncryptionConfig = EncryptionConfig()
    google: GoogleConfig = GoogleConfig()
    swiggy: SwiggyConfig = SwiggyConfig()
    redis: RedisConfig = RedisConfig()
    session: SessionConfig = SessionConfig()
    llm: LLMConfig = LLMConfig()
    ingestion: IngestionConfig = IngestionConfig()
    app: AppConfig = AppConfig()
    security: SecurityConfig = SecurityConfig()
    feature_flags: FeatureFlags = FeatureFlags()


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
