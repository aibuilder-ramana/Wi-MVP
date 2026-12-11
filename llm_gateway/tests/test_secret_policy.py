"""The production secret access policy (llm_gateway/secret_policy.py) and the
startup check every service runs against it (CASA 6.7.1)."""
import logging
import re
from pathlib import Path

from llm_gateway import secret_policy
from llm_gateway.secret_policy import APP_SERVICES, POLICY, audit
from llm_gateway.telemetry._secrets import record_secret_audit

DOC = Path(__file__).resolve().parents[2] / "docs" / "security" / "SECRETS.md"
VALUE = "sk-live-THIS-MUST-NEVER-BE-LOGGED"


def test_a_service_given_only_its_own_secrets_has_no_violations():
    env = {name: VALUE for name, secret in POLICY.items() if "wi-web-service" in secret.services}
    env |= {"APP_ENV": "production", "RAILWAY_SERVICE_ID": "x", "LLM_FAST_MODEL": "gpt-4o-mini"}
    result = audit("wi-web-service", env)
    assert result.violations == () and set(result.loaded) == set(env) - {"APP_ENV", "RAILWAY_SERVICE_ID", "LLM_FAST_MODEL"}


def test_a_secret_meant_for_another_service_is_a_violation():
    result = audit("wi-nudges-worker", {"OPENAI_API_KEY": VALUE, "ENCRYPTION_KEY": VALUE, "SESSION_SECRET_KEY": VALUE})
    assert result.loaded == ("OPENAI_API_KEY",)
    assert result.not_permitted == ("ENCRYPTION_KEY", "SESSION_SECRET_KEY")


def test_a_secret_nobody_listed_is_a_violation_everywhere():
    for name in ("TWILIO_AUTH_TOKEN", "ENRON_TEST_OPENAI_API_KEY", "WI_CONTROL_PLANE_MOBILE_TOKEN", "ADMIN_TOKEN",
                 "SOME_NEW_PASSWORD", "STRIPE_PRIVATE_KEY"):
        assert audit("wi-super-root", {name: VALUE}).unlisted == (name,), name


def test_known_non_secrets_found_in_production_images_are_not_flagged():
    assert audit("llm-gateway", {"GPG_KEY": "public-key-fingerprint",
                                 "OAUTHLIB_RELAX_TOKEN_SCOPE": "1"}).violations == ()


def test_empty_variables_are_not_secrets():
    assert audit("wi-nudges-worker", {"ENCRYPTION_KEY": "  "}).violations == ()


def test_every_application_secret_names_only_known_services():
    for name, secret in POLICY.items():
        assert secret.services and secret.services <= set(APP_SERVICES), name
        assert secret.purpose, name


def test_the_document_and_the_code_give_the_same_access():
    rows = {}
    text = DOC.read_text()
    access_table = text[text.index("## Application services"):text.index("## Infrastructure services")]
    for line in access_table.splitlines():
        match = re.match(r"\| `([A-Z0-9_]+)` \| ([^|]+) \|", line)
        if match and match.group(1) in POLICY:
            rows[match.group(1)] = {s.strip() for s in match.group(2).split(",")}
    assert rows == {name: set(secret.services) for name, secret in POLICY.items()}


def test_the_startup_record_names_secrets_but_never_their_values(monkeypatch, caplog):
    for name in list(secret_policy.os.environ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", VALUE)
    monkeypatch.setenv("SESSION_SECRET_KEY", VALUE)       # not for the gateway
    monkeypatch.setenv("RAILWAY_DEPLOYMENT_ID", "dep-1")
    with caplog.at_level(logging.INFO, logger="wi.security.secrets"):
        result = record_secret_audit("llm-gateway")
    assert result.loaded == ("OPENAI_API_KEY",) and result.not_permitted == ("SESSION_SECRET_KEY",)
    records = [(r.levelname, r.getMessage(), r.secret, r.service, r.deployment) for r in caplog.records]
    assert records == [
        ("INFO", "secret loaded", "OPENAI_API_KEY", "llm-gateway", "dep-1"),
        ("ERROR", "secret not permitted for this service", "SESSION_SECRET_KEY", "llm-gateway", "dep-1"),
    ]
    assert VALUE not in caplog.text and all(VALUE not in str(vars(r)) for r in caplog.records)


def test_the_criticality_service_may_hold_exactly_its_own_secrets():
    env = {name: VALUE for name in ("JEV_API_KEY", "CRITICALITY_LOG_HMAC_KEY", "INTERNAL_SERVICE_TOKEN",
                                    "OTEL_EXPORTER_OTLP_HEADERS")}
    assert audit("wi-criticality", env).violations == ()
    assert audit("wi-super-root", {"JEV_API_KEY": VALUE}).not_permitted == ("JEV_API_KEY",)
    assert audit("wi-criticality", {"OPENAI_API_KEY": VALUE}).not_permitted == ("OPENAI_API_KEY",)


def test_the_expert_server_may_hold_exactly_its_own_secrets():
    """S03: what the moved code needs - its database, the service token,
    telemetry, OpenAI, Google, the token encryption (built at import by the
    Google code), LinkedIn, the OTP key (the Google state's single-use nonce)
    and its own signing key - and never the web's session secret."""
    allowed = ("DATABASE_URL", "INTERNAL_SERVICE_TOKEN", "OTEL_EXPORTER_OTLP_HEADERS", "OPENAI_API_KEY",
               "GOOGLE_CLIENT_SECRET", "ENCRYPTION_KEY", "LINKEDIN_DATAMAGNET_API_KEY",
               "LINKEDIN_REVERSE_CONTACT_API_KEY", "SESSION_OTP_SECRET_KEY", "EXPERT_SIGNING_KEY")
    assert audit("wi-expert", {name: VALUE for name in allowed}).violations == ()
    result = audit("wi-expert", {"SESSION_SECRET_KEY": VALUE, "META_WHATSAPP_ACCESS_TOKEN": VALUE, "NEO4J_PASSWORD": VALUE,
                                 "EXA_API_KEY": VALUE, "MCP_TOKEN_SECRET": VALUE})
    assert result.not_permitted == ("EXA_API_KEY", "MCP_TOKEN_SECRET", "META_WHATSAPP_ACCESS_TOKEN", "NEO4J_PASSWORD",
                                    "SESSION_SECRET_KEY")


def test_the_signing_key_belongs_to_the_expert_server_alone():
    for service in ("wi-web-service", "wi-super-root", "wi-ingestion", "llm-gateway"):
        assert audit(service, {"EXPERT_SIGNING_KEY": VALUE}).not_permitted == ("EXPERT_SIGNING_KEY",)
