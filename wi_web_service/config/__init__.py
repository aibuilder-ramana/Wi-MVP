"""Configuration local to wi-web-service itself.

Google OAuth client config, the database, and encryption all live in
wi_data_access - this only covers the service's own host/port/logging.
"""
import re
from functools import lru_cache
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8003, alias="PORT")
    # Total active-account ceiling for signup (see auth/invites.py) - a
    # config value rather than hardcoded like the initial cohort, since
    # this is the number you'll actually want to tune without a redeploy.
    max_users: int = Field(default=200, alias="MAX_USERS")
    # The Google account new users can try instead of connecting their own
    # (see /api/connectors/google/connect-demo) - whichever GoogleConnection
    # row currently holds this email, ACTIVE, is the one cloned. Empty means
    # the "use a demo account" option is unavailable, not silently broken.
    demo_google_email: str = Field(default="", alias="DEMO_GOOGLE_EMAIL")
    # Which domain gets the demo-only connector experience (see
    # host_mode.is_demo_host) - every other domain (beta.getwi.app today)
    # gets the real-only one. One service, one deploy; the domain alone
    # decides, so there's no "pick one" page for a visitor to see.
    demo_hostname: str = Field(default="demo.getwi.app", alias="DEMO_HOSTNAME")
    # Circle Intelligence (wi_web_service/circle/) has real Expertise* data
    # for exactly one account today - every OTHER demo-flagged account
    # (see GoogleConnection.is_demo) shares that one account's data as a
    # read-only view instead of seeing its own empty network, so "connect
    # via demo" gives the same Circle Intelligence experience irrespective
    # of which phone number connected. This is a SHARED view, not a private
    # per-demo-user copy like wi_producer's sample-episode seeding gives -
    # deliberately simpler for now (see circle/demo.py). Empty disables the
    # substitution entirely, so a demo user just sees their own empty graph.
    circle_demo_template_user_id: str = Field(default="", alias="CIRCLE_DEMO_TEMPLATE_USER_ID")
    # Lets specific phone numbers see the shared demo Circle Intelligence
    # graph (circle_demo_template_user_id above) on beta.getwi.app itself,
    # without needing demo_hostname - see circle/demo.py's
    # resolve_circle_user_id, the only place this should be read from.
    # Deliberately NOT a general "is this account demo-eligible" switch:
    # OTP and the Google connection (api/workspace.py's connect_demo_google)
    # stay strictly host-gated - an allowlisted number keeps real OTP and
    # whatever real Google connection it has. Only Circle visibility
    # follows this allowlist. Closed by default (empty = nobody) - unlike
    # the open-by-default phone allowlists in wi_data_access/config (this
    # is additive to demo_hostname, not a master on/off switch).
    demo_phone_allowlist: str = Field(default="", alias="DEMO_PHONE_ALLOWLIST")

    def is_demo_phone(self, phone_number: str | None) -> bool:
        if not phone_number:
            return False
        # national_number (last 10 digits) rather than a raw digit match -
        # the number arriving here has a country code (Meta/WhatsApp always
        # sends full E.164, e.g. "918307952536"; the web login form
        # prepends the selected dial code too - see app_ui.py's fullPhone),
        # while an allowlist entry typed by hand often won't. Same lenient
        # match wi_data_access.utils.phone.find_user_by_phone already uses
        # for exactly this reason - confirmed live (2026-11-02): an entry
        # of "8307952536" silently never matched "918307952536" with a
        # plain full-digit comparison.
        from wi_data_access.utils.phone import national_number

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


_DEV_PLACEHOLDER_SECRET_KEY = "dev-only-change-me"
_DEV_PLACEHOLDER_OTP_SECRET_KEY = "dev-only-change-me-otp"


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


class InternalDashboardConfig(BaseSettings):
    """The /internal/dashboard ops page - no real admin-role system, since
    this is read-only-mostly monitoring for the team, not a feature end
    users ever see. Two ways in: phone_number, matched against the
    caller's own signed-in Wi session (auth/session.py) - open the page
    while already logged in, no token to copy/mistype - or token, a
    shared secret for non-browser callers (this codebase's own automated
    admin calls) that have no session cookie to present. Service URLs
    default to Railway's private-networking hostnames
    (<service>.railway.internal), the same pattern wi_data_access.config's
    IngestionConfig.pipeline_url already uses - no public domain
    dependency, no extra latency/cost from routing through the edge.
    """

    model_config = SettingsConfigDict(env_prefix="ADMIN_", extra="ignore")

    # Empty by default so the dashboard is refused, not silently open, on
    # any deployment that hasn't set at least one of these.
    token: str = Field(default="")
    phone_number: str = Field(default="", alias="ADMIN_PHONE_NUMBER")
    ingestion_url: str = Field(default="http://wi-producer.railway.internal:8000")
    super_root_url: str = Field(default="http://wi-super-root.railway.internal:8000")
    llm_gateway_url: str = Field(default="http://llm-gateway.railway.internal:8000")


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
    admin: InternalDashboardConfig = InternalDashboardConfig()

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
