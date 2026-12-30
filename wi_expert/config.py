"""Configuration local to wi-expert: host, port, logging and the EXPERT_*
settings the moved code reads.

Postgres, Google, encryption, Redis, the service token and the LLM keys live in
wi_common, shared with the other services. The EXPERT_* settings kept the names
and defaults they had in wi_web_service/config before the move (S04 deleted them
there: they are read only here); the moved code reads them through
`get_settings().app`, as it did on the web.
EXPERT_HANDOFF_HISTORY_ENABLED is wi-expert's only.
ADMIN_SUPER_ROOT_URL has wi-web-service's name and default.

The one secret that is its own: EXPERT_SIGNING_KEY signs the Google state and
the twin's challenge tokens. wi-expert never receives SESSION_SECRET_KEY: with
it, it could forge a session cookie for any user.
"""
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from wi_common.security.public_hosts import share_link

# Committed to git: never a real key. Production refuses to start with it.
DEV_PLACEHOLDER_SIGNING_KEY = "dev-only-change-me-expert-signing-key"  # noqa: S105 - dev placeholder


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    host: str = Field(default="0.0.0.0", alias="HOST")  # noqa: S104  # nosec B104 - must listen on all interfaces inside its container
    port: int = Field(default=8006, alias="PORT")

    # Wi Experts onboarding (/api/me/expert, expert_onboarding/). Off by
    # default: every route answers 404 and /api/me carries no expert.
    expert_onboarding_enabled: bool = Field(default=False, alias="EXPERT_ONBOARDING_ENABLED")
    # The short, Google-only expert onboarding (D42). Off by default: the
    # steps, the area and the public config behave exactly as before.
    expert_onboarding_v2_enabled: bool = Field(default=False, alias="EXPERT_ONBOARDING_V2_ENABLED")
    # The sign-up from the "Wi Expert Onboarding" canvas (owner, 2026-12-16):
    # WhatsApp-verified user -> Google -> LinkedIn (optional) -> CV (optional)
    # -> enriched About You review -> name and city -> links -> expertise ->
    # terms. Needs v2 on as well (the Google sign-in).
    expert_onboarding_v3_enabled: bool = Field(default=False, alias="EXPERT_ONBOARDING_V3_ENABLED")
    # Markets an expert can sign up from, comma-separated: "IN,US". Closed
    # by default (empty = nobody), like every new allowlist.
    expert_markets: str = Field(default="", alias="EXPERT_MARKETS")
    # The model for the onboarding's AI steps (OpenAI only; other providers
    # use LLM_MODEL). gpt-6-luna with reasoning "none": the demo's tuned
    # setup. Empty effort = the model's default reasoning.
    expert_llm_model: str = Field(default="gpt-6-luna", alias="EXPERT_LLM_MODEL")
    expert_llm_reasoning_effort: str = Field(default="none", alias="EXPERT_LLM_REASONING_EFFORT")
    # The expert card (expert_chats/suggest.py): the lowest fit (0-1) the matcher's
    # ranking must give an expert to be shown (owner, 2026-12-19).
    expert_match_min_fit: float = Field(default=0.6, ge=0, le=1, alias="EXPERT_MATCH_MIN_FIT")
    # Voice notes in "Tell us about you" (OpenAI only). Compared in the demo
    # (2026-11-29): same accuracy as larger models on English, twice as fast.
    expert_transcribe_model: str = Field(default="gpt-4o-mini-transcribe", alias="EXPERT_TRANSCRIBE_MODEL")

    # The real-person check (/api/me/expert/identity-check). The method is
    # still being chosen (contract §7.1), so there is no "live" yet:
    # "off" (default) answers 503; "mock" decides from the file name and is
    # refused when APP_ENV=production, so it can never verify a real expert.
    expert_identity_mode: str = Field(default="off", alias="EXPERT_IDENTITY_MODE")

    expert_google_mode: str = Field(default="off", alias="EXPERT_GOOGLE_MODE")
    expert_google_redirect_uri: str = Field(
        default="http://localhost:8003/auth/expert-google/callback", alias="EXPERT_GOOGLE_REDIRECT_URI",
    )
    expert_onboarding_return_url: str = Field(
        default="http://localhost:3000/onboarding", alias="EXPERT_ONBOARDING_RETURN_URL",
    )

    # Wi Experts chats (wi_expert/expert_chats/):
    # a user talks to an expert's AI twin, and to the expert in person, inside
    # the Wi app. Off by default: the chat API, the short links and the
    # realtime stream all answer 404, and production behaves exactly as before.
    expert_chats_enabled: bool = Field(default=False, alias="EXPERT_CHATS_ENABLED")
    # The experts the user app's Experts menu lists (expert_chats/directory.py),
    # as expert ids, comma-separated. Matching considers all eligible experts.
    # Empty: no curated menu entries.
    expert_directory_ids: str = Field(default="", alias="EXPERT_DIRECTORY_IDS")
    # How the twin writes its replies. "mock" (default): canned text, no LLM
    # call, safe locally. "live": the model below. Anything else counts as mock.
    expert_twin_mode: str = Field(default="mock", alias="EXPERT_TWIN_MODE")
    # The twin's model (OpenAI only). Empty = the onboarding's EXPERT_LLM_MODEL.
    expert_twin_model: str = Field(default="", alias="EXPERT_TWIN_MODEL")
    # How long a short chat link (/c/{token}) logs a user in. Hours.
    expert_chat_link_ttl_hours: int = Field(default=24, ge=1, alias="EXPERT_CHAT_LINK_TTL_HOURS")
    # This service's public address, the start of every link we hand out
    # (today the short chat links: {PUBLIC_BASE_URL}/c/{token}). Production:
    # https://beta.getwi.app. No trailing slash needed.
    public_base_url: str = Field(default="http://localhost:8003", alias="PUBLIC_BASE_URL")
    # The expert's twin training (D24/D25): the training API under
    # /api/me/expert/twin and the v2 engine in the chats. Off by default.
    expert_twin_training_enabled: bool = Field(default=False, alias="EXPERT_TWIN_TRAINING_ENABLED")
    # Adding links and files as twin sources (X07): it reads the web, so it
    # has its own flag. Off by default.
    expert_twin_sources_enabled: bool = Field(default=False, alias="EXPERT_TWIN_SOURCES_ENABLED")
    # The expert's chat-list Home: the "Needs you" and "Today" sections. Off
    # by default; without it, those fields are not returned.
    expert_home_enabled: bool = Field(default=False, alias="EXPERT_HOME_ENABLED")
    # The expert's Calendar tab (D29/D30): availability, consultations, and
    # the front's four-tab bar. Off by default: the app is the one of today,
    # and the calendar routes answer 404. Requires EXPERT_CHATS_ENABLED.
    expert_calendar_enabled: bool = Field(default=False, alias="EXPERT_CALENDAR_ENABLED")
    # Google Calendar in the expert's Calendar (G01, D37): connect one account,
    # skip its busy times, and add each consultation to it with a Google Meet
    # link. Off by default (D37: only local for now, with a Google OAuth client
    # that has /auth/expert-calendar/callback registered). Also needs
    # EXPERT_CALENDAR_ENABLED and FEATURE_GOOGLE_CONNECTORS_ENABLED.
    expert_google_calendar_enabled: bool = Field(default=False, alias="EXPERT_GOOGLE_CALENDAR_ENABLED")
    # The redesigned availability screen and calendar alerts: "" off, "*" every
    # expert, else the phone numbers or emails that get it, comma separated.
    expert_availability_v2: str = Field(default="", alias="EXPERT_AVAILABILITY_V2")
    # Where Google pushes calendar changes (the web's public /webhooks/expert-calendar).
    # Empty = no push; the periodic check still runs.
    expert_calendar_webhook_url: str = Field(default="", alias="EXPERT_CALENDAR_WEBHOOK_URL")
    expert_calendar_check_seconds: int = Field(default=300, alias="EXPERT_CALENDAR_CHECK_SECONDS")
    # The handoff (D35): the twin reads the user's conversation with Wi
    # (wi-super-root) before its first reply in a chat. Off by default: the
    # twin and its prompt are exactly the ones of before.
    expert_handoff_history_enabled: bool = Field(default=False, alias="EXPERT_HANDOFF_HISTORY_ENABLED")

    def expert_google(self) -> str:
        """"live", "mock" or "off" (anything else, and mock in production)."""
        mode = self.expert_google_mode.strip().lower()
        if mode == "mock" and self.env == "production":
            return "off"
        return mode if mode in ("live", "mock") else "off"

    def public_link(self, path: str) -> str:
        """An absolute link to `path` (starting with "/") on PUBLIC_BASE_URL."""
        return self.public_base_url.strip().rstrip("/") + path

    def public_page_link(self, path: str) -> str:
        """`public_link(path)` on askwi.ai: the address an expert's public page is shared on."""
        return share_link(self.public_link(path))

    def expert_twin_live(self) -> bool:
        return self.expert_twin_mode.strip().lower() == "live"

    def expert_twin_model_name(self) -> str:
        return self.expert_twin_model.strip() or self.expert_llm_model

    def expert_identity_mock(self) -> bool:
        return self.expert_identity_mode.strip().lower() == "mock" and self.env != "production"

    def expert_markets_open(self) -> frozenset[str]:
        return frozenset(m.strip().upper() for m in self.expert_markets.split(",") if m.strip())


class ServiceUrlsConfig(BaseSettings):
    """Private-network URLs of the services wi-expert calls. Same names and
    defaults as wi-web-service's (ADMIN_SUPER_ROOT_URL), so production needs
    no new variable."""

    model_config = SettingsConfigDict(env_prefix="ADMIN_", extra="ignore")

    super_root_url: str = Field(default="http://wi-super-root.railway.internal:8000")


class SigningConfig(BaseSettings):
    """Signs what only wi-expert issues and reads back: the state of the
    expert's Google round trip and the twin's challenge tokens."""

    model_config = SettingsConfigDict(env_prefix="EXPERT_SIGNING_", extra="ignore")

    key: str = Field(default=DEV_PLACEHOLDER_SIGNING_KEY)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore")

    app: AppConfig = AppConfig()
    signing: SigningConfig = SigningConfig()
    admin: ServiceUrlsConfig = ServiceUrlsConfig()

    @model_validator(mode="after")
    def _require_a_real_signing_key_outside_dev(self) -> "Settings":
        """Fails startup rather than signing with a key published in the
        repo: anyone could forge a Google state or a challenge token."""
        if self.app.env != "development" and self.signing.key == DEV_PLACEHOLDER_SIGNING_KEY:
            raise RuntimeError(
                "EXPERT_SIGNING_KEY must be set to a real secret when APP_ENV is not 'development' - "
                "the default value is a known placeholder committed to source control."
            )
        return self

    @model_validator(mode="after")
    def _require_the_expert_model_outside_dev(self) -> "Settings":
        """Fails startup rather than silently matching on the main chat model
        (owner, 2026-12-20: two matches fell back to gpt-4o at ~70x the cost)."""
        if self.app.env != "development" and not self.app.expert_llm_model.strip():
            raise RuntimeError(
                "EXPERT_LLM_MODEL must not be empty when APP_ENV is not 'development' - without it the expert "
                "features (matching, twin, onboarding) fall back to the main chat model at many times the cost."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
