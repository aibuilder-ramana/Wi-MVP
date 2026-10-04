"""Configuration local to wi-web-service itself.

Google OAuth client config, the database, and encryption all live in
wi_data_access - this only covers the service's own host/port/logging.
"""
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
    # Circle Intelligence (wi_web_service/circle/) has real Expertise* data
    # for exactly one account today - every OTHER demo-flagged account
    # (see GoogleConnection.is_demo) shares that one account's data as a
    # read-only view instead of seeing its own empty network, so "connect
    # via demo" gives the same Circle Intelligence experience irrespective
    # of which phone number connected. This is a SHARED view, not a private
    # per-demo-user copy like wi_ingestion's sample-episode seeding gives -
    # deliberately simpler for now (see circle/demo.py). Empty disables the
    # substitution entirely, so a demo user just sees their own empty graph.
    circle_demo_template_user_id: str = Field(default="", alias="CIRCLE_DEMO_TEMPLATE_USER_ID")


class TwilioConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TWILIO_", extra="ignore")

    # Twilio's shared WhatsApp Sandbox number, the same for every account -
    # used to build the wa.me deep link opened from the workspace page's
    # WhatsApp channel toggle. Override once this moves off the sandbox
    # onto a real WhatsApp Business number.
    whatsapp_number: str = Field(default="+14155238886")

    # The Sandbox's own per-account opt-in phrase (Twilio console: Messaging
    # > Try it out > Send a WhatsApp message - "join <two-words>"). A brand
    # new WhatsApp number MUST send exactly this as their first message or
    # Twilio silently never forwards anything else they send to our
    # webhook - not a Wi bug, a sandbox requirement. Pre-filling it in the
    # wa.me deep link (see openWhatsapp() in app_ui.py) means a new user
    # only has to tap Send, not know this phrase exists at all. Empty once
    # this moves off the sandbox onto a real WhatsApp Business number,
    # which has no such opt-in step.
    sandbox_join_code: str = Field(default="", alias="TWILIO_WHATSAPP_SANDBOX_JOIN_CODE")

    # A real SMS-capable number (not the WhatsApp sandbox number above) -
    # used to build the sms: deep link opened from the workspace page's
    # Messages channel toggle. Same env var name as wi_super_root's
    # TwilioConfig.sms_from_number, which is what actually sends/receives
    # on this number; this is just the web UI's own copy of the same
    # value, needed because the two are separate Railway services with
    # independent variables. Empty until a real number is provisioned and
    # set here too - the Messages row still saves the preference either
    # way, it just has no number to deep-link to yet.
    sms_number: str = Field(default="", alias="TWILIO_SMS_FROM_NUMBER")

    # Real outbound-send credentials, needed for OTP delivery (auth/otp.py)
    # - distinct from wi_super_root's TWILIO_AUTH_TOKEN, which only verifies
    # *inbound* webhook signatures and never calls Twilio's REST API.
    account_sid: str = Field(default="")
    auth_token: str = Field(default="")
    # Unused by the OTP flow itself now (Verify's WhatsApp channel sends
    # from whatever WhatsApp sender is attached to the Verify Service in
    # the Twilio console, not this number) - kept for any other direct-SMS
    # sends this service might add later.
    from_number: str = Field(default="")

    # A Twilio Verify Service SID (see auth/otp.py) - Verify owns code
    # generation/expiry/matching itself instead of this codebase's old
    # stateless HMAC scheme, and its WhatsApp channel sends through
    # Twilio's pre-approved authentication template rather than a freeform
    # message, which WhatsApp would otherwise reject for a first-contact
    # OTP. Empty means "Verify isn't configured" - otp.py then falls back
    # to the old HMAC dev-mode code instead of actually sending anything.
    verify_service_sid: str = Field(default="")
    # "whatsapp" or "sms" - which channel Verify sends the code through.
    # A pure config flip, not a code change, since the plan is WhatsApp now
    # and possibly SMS (or a per-user choice) later.
    otp_channel: str = Field(default="whatsapp")


class MetaWhatsAppConfig(BaseSettings):
    """The direct Meta Graph API WhatsApp number's own display number -
    kept entirely separate from TwilioConfig above (which stays wired for
    OTP delivery and remains available to switch back to). This only
    covers what the website itself needs: the real E.164 digits for the
    wa.me deep link built in openWhatsapp() (see app_ui.py) - the
    messaging/webhook side of this number lives in wi_super_root, not here.
    """

    model_config = SettingsConfigDict(env_prefix="META_WHATSAPP_", extra="ignore")

    # E.164 digits, no "+" (matches wa.me's own format) - the real WhatsApp
    # Business number backing wi_super_root's direct Meta integration, not
    # the Twilio sandbox number above. Empty means "not configured yet":
    # workspace.py falls back to twilio.whatsapp_number in that case rather
    # than deep-linking to a blank number.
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
    # real secret in any real deployment, same "must be set for real use"
    # expectation as wi_super_root's TWILIO_AUTH_TOKEN. The default here is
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
    ingestion_url: str = Field(default="http://wi-ingestion.railway.internal:8000")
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
    twilio: TwilioConfig = TwilioConfig()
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
