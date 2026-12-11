"""Which Wi service may hold which production secret (CASA 6.7.1).

The least-privilege policy, as code. Production secrets live only in
Railway's encrypted variables and reach a service as environment
variables when it starts; a service holds exactly the secrets listed for
it here. docs/security/SECRETS.md is the readable version of this table
(a test keeps the two in step).

At every start each service checks its own environment against the policy
(audit() below, run from telemetry.init_telemetry):

- each secret it was given is logged as "secret loaded" (name, service,
  deployment - never the value or any hash of it), so Loki holds a record
  of every secret retrieval by every service;
- a secret the policy doesn't give that service, or a secret-looking
  variable the policy doesn't list at all, is logged as an error and
  counted in wi_secrets_policy_violations, which pages through Grafana
  (alert wi-secret-policy).

Lives in llm_gateway, the lowest-level package, so the gateway itself is
checked too.
"""
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

WEB = "wi-web-service"
SUPER_ROOT = "wi-super-root"
INGESTION = "wi-ingestion"
NUDGES = "wi-nudges-worker"
GATEWAY = "llm-gateway"
CRITICALITY = "wi-criticality"
EXPERT = "wi-expert"
APP_SERVICES = (WEB, SUPER_ROOT, INGESTION, NUDGES, GATEWAY, CRITICALITY, EXPERT)


@dataclass(frozen=True)
class Secret:
    services: frozenset[str]
    purpose: str


def _only(*services: str) -> frozenset[str]:
    return frozenset(services)


POLICY: dict[str, Secret] = {
    "DATABASE_URL": Secret(_only(WEB, SUPER_ROOT, INGESTION, NUDGES, GATEWAY, EXPERT), "Postgres connection, including its password"),
    "CRITICALITY_LOG_HMAC_KEY": Secret(_only(CRITICALITY), "HMAC key: the prompt hash in classification logs"),
    "DATABASE_URL_SYNC": Secret(_only(INGESTION), "Postgres connection for migrations at deploy"),
    # wi-expert: the Google OAuth code builds its encryption at import, so the
    # service cannot start without the key (and Calendar will store tokens with it).
    "ENCRYPTION_KEY": Secret(_only(WEB, SUPER_ROOT, INGESTION, EXPERT), "Encrypts / decrypts stored Google and Swiggy OAuth tokens"),
    "EXPERT_SIGNING_KEY": Secret(_only(EXPERT), "Signs the expert's Google state and the twin's challenge tokens"),
    "EXA_API_KEY": Secret(_only(SUPER_ROOT), "Exa web search for research questions, under the daily budget"),
    "GOOGLE_CLIENT_SECRET": Secret(_only(WEB, SUPER_ROOT, INGESTION, EXPERT), "Google OAuth client: code exchange and token refresh"),
    "INTERNAL_SERVICE_TOKEN": Secret(_only(WEB, SUPER_ROOT, INGESTION, NUDGES, GATEWAY, CRITICALITY, EXPERT), "Service-to-service calls (X-Service-Token)"),
    "JEV_API_KEY": Secret(_only(CRITICALITY), "Calls to TypeSafe AI's Jev model (criticality score)"),
    # wi_connectors.wi_linkedin runs in-process wherever a LinkedIn link is
    # pasted: the website (Workspace), the expert onboarding (wi-expert) and
    # the WhatsApp agent.
    "LINKEDIN_DATAMAGNET_API_KEY": Secret(_only(WEB, SUPER_ROOT, EXPERT), "LinkedIn profile lookup by URL (DataMagnet, main)"),
    "LINKEDIN_REVERSE_CONTACT_API_KEY": Secret(_only(WEB, SUPER_ROOT, EXPERT), "LinkedIn profile lookup by URL (Reverse Contact, backup)"),
    "META_WHATSAPP_ACCESS_TOKEN": Secret(_only(WEB, SUPER_ROOT, NUDGES), "Sends WhatsApp messages: login codes, replies, reminders"),
    "META_WHATSAPP_APP_SECRET": Secret(_only(SUPER_ROOT), "Verifies the signature on Meta's webhook calls"),
    "META_WHATSAPP_WEBHOOK_VERIFY_TOKEN": Secret(_only(SUPER_ROOT), "Meta's webhook subscription handshake"),
    "NEO4J_PASSWORD": Secret(_only(SUPER_ROOT, INGESTION), "Knowledge-graph database (Neo4j Aura)"),
    "OPENAI_API_KEY": Secret(_only(WEB, SUPER_ROOT, INGESTION, NUDGES, GATEWAY, EXPERT), "LLM calls, under the daily budget"),
    "OTEL_EXPORTER_OTLP_HEADERS": Secret(_only(WEB, SUPER_ROOT, INGESTION, NUDGES, GATEWAY, CRITICALITY, EXPERT), "Ingest token for our own telemetry collector"),
    "SESSION_OTP_SECRET_KEY": Secret(_only(WEB, SUPER_ROOT, EXPERT), "HMAC key: one-time WhatsApp links and login-code records (wi-expert: the single-use state of the Google round trip)"),
    "MCP_TOKEN_SECRET": Secret(_only(WEB), "signs the Claude connector's OAuth tokens (wi_web_service/mcp_connector)"),
    "SESSION_SECRET_KEY": Secret(_only(WEB), "Signs browser session cookies"),
}

# Variable names that look like a secret. Anything matching that the
# policy doesn't list is reported, so a new secret can't arrive unreviewed.
_SECRET_SHAPED = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|DATABASE_URL", re.IGNORECASE)
# Set by Railway itself, never secrets (RAILWAY_*), or configuration whose
# name merely contains a matching word.
_NOT_SECRETS = re.compile(r"^RAILWAY_|_MODEL$|_KEY_ID$")
# Named exactly, each with the reason it isn't a secret.
KNOWN_NOT_SECRETS = {
    "GPG_KEY": "set by the official Python base image: fingerprint of the public key that signed the Python release",
    "OAUTHLIB_RELAX_TOKEN_SCOPE": "oauthlib on/off flag (the Google OAuth code sets it)",
}


@dataclass(frozen=True)
class SecretAudit:
    service: str
    loaded: tuple[str, ...]          # permitted and present
    not_permitted: tuple[str, ...]   # in the policy, but not for this service
    unlisted: tuple[str, ...]        # secret-shaped, not in the policy at all

    @property
    def violations(self) -> tuple[str, ...]:
        return self.not_permitted + self.unlisted


def audit(service: str, environ: Mapping[str, str] | None = None) -> SecretAudit:
    env = os.environ if environ is None else environ
    present = sorted(name for name, value in env.items() if value.strip())
    loaded: list[str] = []
    not_permitted: list[str] = []
    unlisted: list[str] = []
    for name in present:
        secret = POLICY.get(name)
        if secret is not None:
            (loaded if service in secret.services else not_permitted).append(name)
        elif _SECRET_SHAPED.search(name) and not _NOT_SECRETS.search(name) and name not in KNOWN_NOT_SECRETS:
            unlisted.append(name)
    return SecretAudit(service, tuple(loaded), tuple(not_permitted), tuple(unlisted))
