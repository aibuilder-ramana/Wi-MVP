"""Configuration local to wi-web-service itself.

Google OAuth client config, the database, and encryption all live in
wi_common - this only covers the service's own host/port/logging.
"""
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    host: str = Field(default="0.0.0.0", alias="HOST")  # noqa: S104  # nosec B104 - must listen on all interfaces inside its container
    port: int = Field(default=8003, alias="PORT")
    # Total active-account ceiling for signup (see auth/invites.py) - a
    # config value rather than hardcoded like the initial cohort, since
    # this is the number you'll actually want to tune without a redeploy.
    max_users: int = Field(default=200, alias="MAX_USERS")
    # Wi's listing in ChatGPT's app directory: the welcome page's ChatGPT
    # choice opens it. Empty until listed - the page then shows the
    # connector address to add by hand.
    chatgpt_app_url: str = Field(default="", alias="CHATGPT_APP_URL")
    # Circle Intelligence (wi_web_service/circle/) has real Expertise* data
    # for exactly one account today - an allowlisted phone number (see
    # demo_phone_allowlist below) shares that one account's data as a
    # read-only view instead of seeing its own empty network. This is a
    # SHARED view, not a private per-demo-user copy like wi_connectors's
    # sample-episode seeding gives - deliberately simpler for now (see
    # circle/demo.py). Empty disables the substitution entirely.
    circle_demo_template_user_id: str = Field(default="", alias="CIRCLE_DEMO_TEMPLATE_USER_ID")
    # Lets specific phone numbers see the shared demo Circle Intelligence
    # graph (circle_demo_template_user_id above) - see circle/demo.py's
    # resolve_circle_user_id, the only place this should be read from.
    # OTP and the Google connection (2026-11-02: no longer host-gated
    # either, demo.getwi.app's special behavior was removed entirely) are
    # always real for everyone - this allowlist is the one remaining place
    # "demo" means anything, and it's additive to the real pipeline, never
    # a branch away from it (see wi_super_root/whatsapp/turns.py's own
    # copy of this same check for the WhatsApp side). Closed by default
    # (empty = nobody) - unlike the open-by-default phone allowlists in
    # wi_common/config, this is a narrow, deliberate allowlist, not a
    # master on/off switch for existing behavior.
    demo_phone_allowlist: str = Field(default="", alias="DEMO_PHONE_ALLOWLIST")
    # Wi Experts onboarding (/api/me/expert, expert_onboarding/). Off by
    # default: every route answers 404 and /api/me carries no expert.
    expert_onboarding_enabled: bool = Field(default=False, alias="EXPERT_ONBOARDING_ENABLED")
    # Markets an expert can sign up from, comma-separated: "IN,US". Closed
    # by default (empty = nobody), like every new allowlist.
    expert_markets: str = Field(default="", alias="EXPERT_MARKETS")
    # The model for the onboarding's AI steps (OpenAI only; other providers
    # use LLM_MODEL). gpt-6-luna with reasoning "none": the demo's tuned
    # setup. Empty effort = the model's default reasoning.
    expert_llm_model: str = Field(default="gpt-6-luna", alias="EXPERT_LLM_MODEL")
    expert_llm_reasoning_effort: str = Field(default="none", alias="EXPERT_LLM_REASONING_EFFORT")
    # Voice notes in "Tell us about you" (OpenAI only). Compared in the demo
    # (2026-11-29): same accuracy as larger models on English, twice as fast.
    expert_transcribe_model: str = Field(default="gpt-4o-mini-transcribe", alias="EXPERT_TRANSCRIBE_MODEL")

    # The real-person check (/api/me/expert/identity-check). The method is
    # still being chosen (contract §7.1), so there is no "live" yet:
    # "off" (default) answers 503; "mock" decides from the file name and is
    # refused when APP_ENV=production, so it can never verify a real expert.
    expert_identity_mode: str = Field(default="off", alias="EXPERT_IDENTITY_MODE")

    # "Sign in with Google" for the expert's name and verified email
    # (/api/me/expert/google/connect). "off" (default): 503. "live": Google,
    # identity scopes only, through EXPERT_GOOGLE_REDIRECT_URI (register it
    # in the Google client). "mock": no Google, a fixed identity; ignored in
    # production. After the callback the browser goes to
    # EXPERT_ONBOARDING_RETURN_URL (the front's onboarding).
    # "Continue with Google" - the website's sign-in (auth/google_signin.py).
    # "off" (default): 503. "live": Google, identity scopes only, through
    # GOOGLE_SIGNIN_REDIRECT_URI (register it in the Google OAuth client).
    # "mock": a fixed identity, no Google; ignored in production.
    google_signin_mode: str = Field(default="off", alias="GOOGLE_SIGNIN_MODE")
    google_signin_redirect_uri: str = Field(
        default="http://localhost:8003/auth/google/callback", alias="GOOGLE_SIGNIN_REDIRECT_URI",
    )

    expert_google_mode: str = Field(default="off", alias="EXPERT_GOOGLE_MODE")
    expert_google_redirect_uri: str = Field(
        default="http://localhost:8003/auth/expert-google/callback", alias="EXPERT_GOOGLE_REDIRECT_URI",
    )
    expert_onboarding_return_url: str = Field(
        default="http://localhost:3000/onboarding", alias="EXPERT_ONBOARDING_RETURN_URL",
    )

    # The Wi Experts front (static export) served under /experts. Off by
    # default; when off, those paths are a plain 404. EXPERT_FRONT_DIR is
    # where the Docker build copies out/ (outside /app, which the compose
    # volume would shadow).
    expert_front_enabled: bool = Field(default=False, alias="EXPERT_FRONT_ENABLED")
    expert_front_dir: str = Field(default="/srv/experts_front", alias="EXPERT_FRONT_DIR")

    # Wi Experts chats (wi_web_service/expert_chats/):
    # a user talks to an expert's AI twin, and to the expert in person, inside
    # the Wi app. Off by default: the chat API, the short links and the
    # realtime stream all answer 404, and production behaves exactly as before.
    expert_chats_enabled: bool = Field(default=False, alias="EXPERT_CHATS_ENABLED")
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
    # The Wi agent's chat inside the chat list. Off: that row shows a
    # placeholder instead of the WhatsApp agent's conversation.
    expert_chat_wi_agent_enabled: bool = Field(default=False, alias="EXPERT_CHAT_WI_AGENT_ENABLED")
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

    def google_signin(self) -> str:
        """"live", "mock" or "off" (anything else, and mock in production)."""
        mode = self.google_signin_mode.strip().lower()
        if mode == "mock" and self.env == "production":
            return "off"
        return mode if mode in ("live", "mock") else "off"

    def expert_google(self) -> str:
        """"live", "mock" or "off" (anything else, and mock in production)."""
        mode = self.expert_google_mode.strip().lower()
        if mode == "mock" and self.env == "production":
            return "off"
        return mode if mode in ("live", "mock") else "off"

    def public_link(self, path: str) -> str:
        """An absolute link to `path` (starting with "/") on PUBLIC_BASE_URL."""
        return self.public_base_url.strip().rstrip("/") + path

    def expert_twin_live(self) -> bool:
        return self.expert_twin_mode.strip().lower() == "live"

    def expert_twin_model_name(self) -> str:
        return self.expert_twin_model.strip() or self.expert_llm_model

    def expert_identity_mock(self) -> bool:
        return self.expert_identity_mode.strip().lower() == "mock" and self.env != "production"

    def expert_markets_open(self) -> frozenset[str]:
        return frozenset(m.strip().upper() for m in self.expert_markets.split(",") if m.strip())

    def is_demo_phone(self, phone_number: str | None) -> bool:
        if not phone_number:
            return False
        # national_number (last 10 digits) rather than a raw digit match -
        # the number arriving here has a country code (Meta/WhatsApp always
        # sends full E.164, e.g. "918307952536"; the web login form
        # prepends the selected dial code too - see app_ui.py's fullPhone),
        # while an allowlist entry typed by hand often won't. Same lenient
        # match wi_common.utils.phone.find_user_by_phone already uses
        # for exactly this reason - confirmed live (2026-11-02): an entry
        # of "8307952536" silently never matched "918307952536" with a
        # plain full-digit comparison.
        from wi_common.utils.phone import national_number

        allowlist = {national_number(p) for p in self.demo_phone_allowlist.split(",") if p.strip()}
        return national_number(phone_number) in allowlist


class MetaWhatsAppConfig(BaseSettings):
    """The direct Meta Graph API WhatsApp number's own display number -
    Meta is the sole WhatsApp channel (2026-10, Twilio removed). This only
    covers what the website itself needs: the real E.164 digits for the
    wa.me deep link built in openWhatsapp() (see app_ui.py) - the
    messaging/webhook side of this number lives in wi_super_root, not here.
    """

    model_config = SettingsConfigDict(env_prefix="META_WHATSAPP_", extra="ignore")

    # E.164 digits, no "+" (matches wa.me's own format). Empty means "not
    # configured yet" - workspace.py omits the WhatsApp deep link in that
    # case rather than deep-linking to a blank number.
    display_number: str = Field(default="")


class RedisConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    # Already provisioned to this service in docker-compose.yml - nothing
    # in this codebase used it until OTP codes and rate-limit counters
    # (auth/otp.py, auth/rate_limit.py) needed somewhere to keep short-lived
    # state without a Postgres migration/cleanup job for data that's
    # supposed to expire in minutes anyway.
    url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")


_DEV_PLACEHOLDER_SECRET_KEY = "dev-only-change-me"  # noqa: S105 - dev placeholder; production refuses to start with it
_DEV_PLACEHOLDER_OTP_SECRET_KEY = "dev-only-change-me-otp"  # noqa: S105 - dev placeholder; production refuses to start with it


class SessionConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SESSION_", extra="ignore")

    # Signs the JWT session cookie (auth/session.py) - must be set to a
    # real secret in any real deployment. The default here is
    # deliberately obviously-a-placeholder rather than silently insecure -
    # Settings._require_real_secrets_outside_dev below refuses to start
    # outside development if this default is ever actually still in effect,
    # since a session-cookie secret leaking into source control on GitHub
    # is a forgeable-login bug, not just a config nit.
    secret_key: str = Field(default=_DEV_PLACEHOLDER_SECRET_KEY)
    max_age_days: int = Field(default=30, ge=1)
    # Signs the stateless HMAC OTP codes (auth/otp.py) - deliberately a
    # separate secret from secret_key above, so a compromise of one
    # doesn't also compromise the other. Same "must be set for real use"
    # expectation, enforced the same way.
    otp_secret_key: str = Field(default=_DEV_PLACEHOLDER_OTP_SECRET_KEY)
    # This service answers on two custom domains (beta.getwi.app and
    # demo.getwi.app - same backend, same user DB, same JWT secret).
    # Without this, set_cookie's default (no Domain attribute at all) is
    # a host-only cookie - confirmed live as a real bug: a session
    # established on one subdomain is invisible on the other, so
    # /circle (demo.getwi.app) looked "broken" (redirected to /login)
    # for someone already signed in on beta.getwi.app. Empty default is
    # correct for local dev (plain localhost, no subdomain to share
    # across); set to ".getwi.app" in production.
    cookie_domain: str = Field(default="")


class ServiceUrlsConfig(BaseSettings):
    """Private-network URLs of the other services this one calls (account
    deletion, ops, and the post-Google-connect calls). Env names keep their
    historical ADMIN_ prefix (e.g. ADMIN_INGESTION_URL)."""

    model_config = SettingsConfigDict(env_prefix="ADMIN_", extra="ignore")

    ingestion_url: str = Field(default="http://wi-ingestion.railway.internal:8000")
    super_root_url: str = Field(default="http://wi-super-root.railway.internal:8000")


class McpConfig(BaseSettings):
    """The Claude connector (wi_web_service/mcp_connector/): an MCP server plus the
    OAuth sign-in Claude uses to reach one Wi account. Off until MCP_ENABLED
    is true and MCP_TOKEN_SECRET is a real secret."""

    model_config = SettingsConfigDict(env_prefix="MCP_", extra="ignore")

    enabled: bool = Field(default=False)
    # Where the connector lives: Claude is given f"{public_url}/mcp". It
    # answers only its own paths there (mcp_connector/server.ConnectorPaths), so it
    # shares beta.getwi.app with the web app - no extra custom domain.
    public_url: str = Field(default="https://beta.getwi.app")
    # Signs the connector's access and refresh tokens - its own secret, so
    # a leak of the session secret doesn't also open the connector.
    token_secret: str = Field(default="")
    access_token_minutes: int = Field(default=60, ge=5, le=24 * 60)
    refresh_token_days: int = Field(default=30, ge=1, le=90)
    # Where Claude or ChatGPT may send the user back after "Allow" (exact
    # match), plus loopback addresses for desktop clients (RFC 8252) and
    # ChatGPT's per-connection callbacks (provider.CHATGPT_CALLBACK).
    allowed_redirect_uris: str = Field(
        default="https://claude.ai/api/mcp/auth_callback,https://claude.com/api/mcp/auth_callback,"
                "https://chatgpt.com/connector_platform_oauth_redirect",
    )
    allow_loopback_redirects: bool = Field(default=True)

    @property
    def host(self) -> str:
        return self.public_url.split("://", 1)[-1].split("/", 1)[0]

    def redirect_allowlist(self) -> set[str]:
        return {uri.strip() for uri in self.allowed_redirect_uris.split(",") if uri.strip()}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app: AppConfig = AppConfig()
    meta_whatsapp: MetaWhatsAppConfig = MetaWhatsAppConfig()
    redis: RedisConfig = RedisConfig()
    session: SessionConfig = SessionConfig()
    admin: ServiceUrlsConfig = ServiceUrlsConfig()
    mcp: McpConfig = McpConfig()

    @model_validator(mode="after")
    def _require_real_secrets_outside_dev(self) -> "Settings":
        """Fails startup, rather than running insecurely, if a real
        deployment (APP_ENV != "development") ever forgets to set
        SESSION_SECRET_KEY / SESSION_OTP_SECRET_KEY - both defaults are
        placeholder strings committed to source control on a public repo,
        so silently accepting them in production would mean anyone can
        forge a session cookie or OTP code.
        """
        if self.app.env == "development":
            return self
        leaked = []
        if self.session.secret_key == _DEV_PLACEHOLDER_SECRET_KEY:
            leaked.append("SESSION_SECRET_KEY")
        if self.session.otp_secret_key == _DEV_PLACEHOLDER_OTP_SECRET_KEY:
            leaked.append("SESSION_OTP_SECRET_KEY")
        if self.mcp.enabled and len(self.mcp.token_secret) < 32:
            leaked.append("MCP_TOKEN_SECRET (32+ characters, with MCP_ENABLED)")
        if leaked:
            raise RuntimeError(
                f"{' and '.join(leaked)} must be set to a real secret when APP_ENV "
                "is not 'development' - the default value is a known placeholder "
                "committed to source control."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
