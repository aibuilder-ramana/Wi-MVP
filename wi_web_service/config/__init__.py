"""Configuration local to wi-web-service itself.

Google OAuth client config, the database, and encryption all live in
wi_common - this only covers the service's own host/port/logging.
"""
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from wi_common.config import (
    DEV_PLACEHOLDER_OTP_SECRET_KEY as _DEV_PLACEHOLDER_OTP_SECRET_KEY,
)
from wi_common.config import (
    DEV_PLACEHOLDER_SECRET_KEY as _DEV_PLACEHOLDER_SECRET_KEY,
)
from wi_common.config import SessionConfig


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
    # Sign-in by a link sent on WhatsApp instead of the 6-digit code (owner,
    # 2026-12-31; auth/link_signin.py). Off until the owner's Meta template
    # SIGNIN_LINK_TEMPLATE is approved: its button URL ends in {{1}}, the token.
    signin_link_enabled: bool = Field(default=False, alias="SIGNIN_LINK_ENABLED")
    signin_link_template: str = Field(default="wi_signin_link_v1", alias="SIGNIN_LINK_TEMPLATE")
    signin_link_language: str = Field(default="en", alias="SIGNIN_LINK_LANGUAGE")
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
    # "Continue with Google" - the website's sign-in (auth/google_signin.py).
    # "off" (default): 503. "live": Google, identity scopes only, through
    # GOOGLE_SIGNIN_REDIRECT_URI (register it in the Google OAuth client).
    # "mock": a fixed identity, no Google; ignored in production.
    google_signin_mode: str = Field(default="off", alias="GOOGLE_SIGNIN_MODE")
    google_signin_redirect_uri: str = Field(
        default="http://localhost:8003/auth/google/callback", alias="GOOGLE_SIGNIN_REDIRECT_URI",
    )

    # The short, Google-only expert onboarding (D42): the public config and
    # the Google sign-in routes. Off by default; with it off, nothing changes.
    expert_onboarding_v2_enabled: bool = Field(default=False, alias="EXPERT_ONBOARDING_V2_ENABLED")
    # The sign-up at /expert (wi_expert onboarding v3): Google connects to the
    # account already signed in with WhatsApp, terms come at the end.
    expert_onboarding_v3_enabled: bool = Field(default=False, alias="EXPERT_ONBOARDING_V3_ENABLED")
    # The expert's Google sign-in (D42): off / live / mock. mock is refused in
    # production (like expert_google()); live without GOOGLE_CLIENT_ID is off
    # too. EXPERT_SIGNIN_REDIRECT_URI is registered in the Google OAuth client.
    expert_signin_mode: str = Field(default="off", alias="EXPERT_SIGNIN_MODE")
    expert_signin_redirect_uri: str = Field(
        default="http://localhost:8013/auth/expert-google/signin-callback",
        alias="EXPERT_SIGNIN_REDIRECT_URI",
    )

    # The Wi Experts front (static export) served under /experts. Off by
    # default; when off, those paths are a plain 404. EXPERT_FRONT_DIR is
    # where the Docker build copies out/ (outside /app, which the compose
    # volume would shadow).
    expert_front_enabled: bool = Field(default=False, alias="EXPERT_FRONT_ENABLED")
    expert_front_dir: str = Field(default="/srv/experts_front", alias="EXPERT_FRONT_DIR")

    # The Wi web app for users (wi_web_service/user_front/, static export) served at the site
    # root (user_front.py). On wherever the build is there (the Docker image);
    # without it - local runs, tests - the old app pages are served instead.
    user_front_dir: str = Field(default="/srv/user_front", alias="USER_FRONT_DIR")

    # The Expert server (wi-expert, wi_expert/README.md): the gate
    # (expert_gate/) forwards every expert route there over the private
    # network. Since S04 there is no switch: the expert code lives only there.
    expert_server_url: str = Field(default="http://wi-expert.railway.internal:8000", alias="EXPERT_SERVER_URL")

    # The demo-expert inbox (owner, 2026-12-17; expert_gate/demo_inbox.py): the
    # accounts in DEMO_INBOX_OWNER_IDS (user ids) may open the expert app as one
    # of the demo experts in DEMO_INBOX_EXPERT_IDS (expert ids, each also marked
    # demo in its data), to see and answer the chats users start with them.
    # Both empty (the default): off.
    demo_inbox_owner_ids: str = Field(default="", alias="DEMO_INBOX_OWNER_IDS")
    demo_inbox_expert_ids: str = Field(default="", alias="DEMO_INBOX_EXPERT_IDS")

    # The free messages before signing up (auth/guest.py): a visitor's first
    # message creates a guest account; after GUEST_FREE_MESSAGES Wi asks them
    # to sign up with their WhatsApp number (owner, 2026-12-16: 10 free
    # messages, WhatsApp code is the only way in). One address may start
    # GUEST_ACCOUNTS_PER_IP a day, GUESTS_PER_DAY guests may start in a day
    # in all, and all visitors together may send GUEST_MESSAGES_PER_DAY a day:
    # visitors' own daily cap, so they can't use up the LLM daily budget
    # real users need.
    guest_free_messages: int = Field(default=10, alias="GUEST_FREE_MESSAGES")
    guest_accounts_per_ip: int = Field(default=3, alias="GUEST_ACCOUNTS_PER_IP")
    guests_per_day: int = Field(default=300, alias="GUESTS_PER_DAY")
    guest_messages_per_day: int = Field(default=150, alias="GUEST_MESSAGES_PER_DAY")

    def google_signin(self) -> str:
        """"live", "mock" or "off" (anything else, and mock in production)."""
        mode = self.google_signin_mode.strip().lower()
        if mode == "mock" and self.env == "production":
            return "off"
        return mode if mode in ("live", "mock") else "off"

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


class ServiceUrlsConfig(BaseSettings):
    """Private-network URLs of the other services this one calls (account
    deletion, ops, and the post-Google-connect calls). Env names keep their
    historical ADMIN_ prefix (e.g. ADMIN_INGESTION_URL)."""

    model_config = SettingsConfigDict(env_prefix="ADMIN_", extra="ignore")

    ingestion_url: str = Field(default="http://wi-ingestion.railway.internal:8000")
    super_root_url: str = Field(default="http://wi-super-root.railway.internal:8000")


class McpConfig(BaseSettings):
    """The Claude connector (wi_web_service/connectors/claude_mcp/): an MCP server plus the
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
        if not self.app.expert_server_url.startswith(("http://", "https://")):
            raise RuntimeError("EXPERT_SERVER_URL must be an http(s) URL.")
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
