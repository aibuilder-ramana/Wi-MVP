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
    # A real SMS-capable Twilio number (a purchased long code, toll-free,
    # or 10DLC-registered number) - deliberately separate from from_number
    # above, which is the WhatsApp sandbox number and cannot send plain
    # SMS. Used by sms_sender.py; unset means the SMS channel just logs
    # and no-ops, same as from_number being unset does for WhatsApp.
    sms_from_number: str = Field(default="")
    # Skips signature verification when unset - convenient for local dev
    # against a plain `curl`, but leave auth_token set in any real
    # deployment or every request is accepted as genuine.
    validate_signatures: bool = Field(default=True)


class MetaWhatsAppConfig(BaseSettings):
    """Direct Meta Graph API WhatsApp credentials - separate from and
    independent of TwilioConfig above. This is for the "View Briefs"
    interactive-list flow (business-initiated template -> quick-reply
    button tap -> list message -> list-item reply -> answer), which uses
    Meta's own webhook JSON shape and REST send endpoint, not Twilio's.

    webhook_verify_token is the arbitrary string you set in the Meta App
    Dashboard's webhook subscription config - Meta's GET verification
    handshake echoes hub.challenge back only if hub.verify_token matches
    this exactly.
    """

    model_config = SettingsConfigDict(env_prefix="META_WHATSAPP_", extra="ignore")

    access_token: str = Field(default="")
    phone_number_id: str = Field(default="")
    webhook_verify_token: str = Field(default="")
    api_version: str = Field(default="v24.0")
    # Meta App Dashboard -> Settings -> Basic -> App Secret. Signs every
    # inbound webhook POST (X-Hub-Signature-256) - without checking it,
    # the webhook URL is an open relay that lets anyone trigger paid
    # outbound sends from your number with a forged payload. Mirrors
    # TwilioConfig.validate_signatures: same default-on, same local-dev
    # escape hatch.
    app_secret: str = Field(default="")
    validate_signatures: bool = Field(default=True)
    # The approved "Group invite link" utility template's name (created
    # via WhatsApp Manager's Template Library -> "Group invite link" ->
    # "Group invite upon request" - a pre-made template, not something
    # written from scratch, see groups/reference's "Send group invite
    # link template message"). Empty means the group-chat feature is
    # skipped rather than attempt a send with no template to use (same
    # "empty means not configured yet" pattern as every other field here).
    group_invite_template_name: str = Field(default="")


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
    # Structured-intent classification (does this need a code-computed
    # count/sum/comparison, not free-text synthesis?) - small JSON object,
    # same budget class as classify_max_tokens.
    classify_structured_max_tokens: int = Field(default=120, ge=1)
    # Phrasing an already-exact, code-computed result needs less room than
    # full free-text synthesis (synthesize_max_tokens) - it's never asked
    # to enumerate/count anything itself, only word an answer it's given.
    synthesize_structured_max_tokens: int = Field(default=200, ge=1)
    # Raised from 40: EXTRACT_TOPIC_SYSTEM_PROMPT now also asks for a
    # couple of synonyms per common-noun keyword (e.g. "statement" ->
    # also "summary", "bill"), so a multi-name question's reply is longer
    # than just the literal names.
    extract_topic_max_tokens: int = Field(default=80, ge=1)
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


class DemoConfig(BaseSettings):
    """Controls how a demo account's people-recommendation addendum
    (wi_super_root/expertise/) is produced - see
    wi_super_root/expertise/demo_mock.py's module docstring for the full
    reasoning. Only affects accounts whose active GoogleConnection has
    is_demo=True; a real connected account is never touched by this.
    """

    model_config = SettingsConfigDict(env_prefix="DEMO_", extra="ignore")

    # "persisted": run the real recommendation pipeline (expertise/steps)
    #   against real Expertise* rows seeded for that demo user - use once
    #   a demo account has been seeded with a synthetic expertise dataset.
    # "improvised": no expertise data needed - an LLM writes a
    #   recommendation on the fly, constrained to roster_user_id's
    #   ExpertisePerson rows, cached by cosine similarity for consistency.
    # "off": today's default - no addendum for a demo account either.
    recommendation_mode: str = Field(default="off")

    # The one real User row whose ExpertisePerson rows make up the fixed,
    # shared "who's allowed to be recommended" roster for "improvised"
    # mode - not a real person's own network, just a small hand-curated
    # cast every demo login draws from, so the same names recur
    # consistently across different investors' sessions instead of each
    # session's LLM calls inventing their own.
    roster_user_id: str = Field(default="")

    # Cosine similarity above which an incoming question reuses a cached
    # answer instead of generating a new one - see demo_mock.py.
    cache_similarity_threshold: float = Field(default=0.85, ge=0.0, le=1.0)

    # The one account whose real Expertise* rows (2000+ people, real
    # claims/evidence) EVERY demo-flagged account's recommendation
    # addendum should read from - a shared view, not "persisted" mode's
    # per-demo-user seeded copy, since only this one account actually has
    # real data today. Decoupled from recommendation_mode/"improvised" on
    # purpose: a demo account's MAIN answer can stay LLM-improvised (see
    # demo_mock.get_mock_answer) while its people-recommendation still
    # runs the real classify/resolve/retrieve/rerank pipeline against real
    # data - "who to ask" should never be weaker than what the underlying
    # network actually supports just because the main answer is a mock.
    # Empty falls back to recommendation_mode's existing behavior.
    expertise_template_user_id: str = Field(default="")


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8002, alias="PORT")
    # This service's own public URL (e.g. the Railway domain), not
    # wi_web_service's (see web_service_url below) - needed to build a
    # publicly-fetchable image URL for the avatars.py route, which the
    # Meta Carousel API's card header requires (see meta_whatsapp_webhook.
    # py's carousel building). Same "no hardcoded fallback" reasoning as
    # web_service_url: empty means the carousel feature is skipped rather
    # than ever construct a URL pointing at the wrong environment.
    public_base_url: str = Field(default="", alias="PUBLIC_BASE_URL")
    # Shown to a WhatsApp sender whose number isn't linked to any account
    # yet, so they know where to go register instead of just being told no.
    # No hardcoded fallback on purpose - a literal production domain baked
    # into source would silently point a new/staging environment at
    # production if this env var were ever left unset there. Empty just
    # means not_linked_message() omits the URL (see query/__init__.py)
    # rather than risk pointing someone at the wrong deployment.
    web_service_url: str = Field(default="", alias="WEB_SERVICE_URL")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    twilio: TwilioConfig = TwilioConfig()
    meta_whatsapp: MetaWhatsAppConfig = MetaWhatsAppConfig()
    query: QueryConfig = QueryConfig()
    llm: LLMConfig = LLMConfig()
    app: AppConfig = AppConfig()
    demo: DemoConfig = DemoConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
