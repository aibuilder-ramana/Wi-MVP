"""Direct Meta Graph API WhatsApp send credentials - the one real
WhatsApp Business number, shared by every service that sends through it
(wi_connectors's proactive notifications, wi_demo's and wi_super_root's
reply sends). Each service still reads its own copy of these env vars
(same env prefix everywhere, since it's genuinely the same number) -
this class just stops that shape from being redefined three times.

webhook_verify_token/app_secret/validate_signatures are only meaningful
for a service that receives inbound webhooks (wi_demo, wi_super_root) -
wi_connectors never does, so it just leaves them at their defaults, same
as any other unused optional field.

env_file is a plain relative ".env" (not computed from __file__, unlike
each service's own config) - this package has no fixed install location
of its own (copied fresh into each service's Docker image), so a
__file__-relative path would resolve differently, and often brokenly,
per service. A relative path is resolved against the process's cwd
instead, which is the repo root in local dev and simply finds nothing in
a container (real env vars take over there anyway) - same convention
llm_gateway's own config already uses for this exact reason.
"""
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MetaWhatsAppConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="META_WHATSAPP_", env_file=".env", env_file_encoding="utf-8", extra="ignore",
    )

    access_token: str = Field(default="")
    phone_number_id: str = Field(default="")
    webhook_verify_token: str = Field(default="")
    api_version: str = Field(default="v24.0")
    app_secret: str = Field(default="")
    validate_signatures: bool = Field(default=True)
