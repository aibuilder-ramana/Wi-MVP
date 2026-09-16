"""Configuration local to wi-web-service itself.

Google OAuth client config, the database, and encryption all live in
wi_data_access - this only covers the service's own host/port/logging.
"""
from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8003, alias="PORT")


class TwilioConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TWILIO_", extra="ignore")

    # Twilio's shared WhatsApp Sandbox number, the same for every account -
    # only used to build a wa.me deep link on the "you're all set" page.
    # Override once this moves off the sandbox onto a real WhatsApp
    # Business number.
    whatsapp_number: str = Field(default="+14155238886")

    # Real outbound-send credentials, needed for OTP delivery (auth/otp.py)
    # - distinct from wi_super_root's TWILIO_AUTH_TOKEN, which only verifies
    # *inbound* webhook signatures and never calls Twilio's REST API. These
    # three together are what let this service actually send an SMS;
    # from_number must be a real Twilio SMS-capable number (an account
    # provisioning step outside this codebase, not just an env var).
    account_sid: str = Field(default="")
    auth_token: str = Field(default="")
    from_number: str = Field(default="")


class RedisConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    # Already provisioned to this service in docker-compose.yml - nothing
    # in this codebase used it until OTP codes and rate-limit counters
    # (auth/otp.py, auth/rate_limit.py) needed somewhere to keep short-lived
    # state without a Postgres migration/cleanup job for data that's
    # supposed to expire in minutes anyway.
    url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")


class SessionConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SESSION_", extra="ignore")

    # Signs the JWT session cookie (auth/session.py) - must be set to a
    # real secret in any real deployment, same "must be set for real use"
    # expectation as wi_super_root's TWILIO_AUTH_TOKEN. The default here is
    # deliberately obviously-a-placeholder rather than silently insecure.
    secret_key: str = Field(default="dev-only-change-me")
    max_age_days: int = Field(default=30, ge=1)
    # Signs the stateless HMAC OTP codes (auth/otp.py) - deliberately a
    # separate secret from secret_key above, so a compromise of one
    # doesn't also compromise the other. Same "must be set for real use"
    # expectation.
    otp_secret_key: str = Field(default="dev-only-change-me-otp")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app: AppConfig = AppConfig()
    twilio: TwilioConfig = TwilioConfig()
    redis: RedisConfig = RedisConfig()
    session: SessionConfig = SessionConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
