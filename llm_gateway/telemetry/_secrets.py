"""Startup record of the secrets this process was given (llm_gateway/
secret_policy.py, CASA 6.7.1): one "secret loaded" log line per secret,
an error per policy violation, and two gauges for Grafana. Names only:
no value, length or hash of a secret is ever logged or exported."""
import logging
import os
from collections.abc import Iterable

from opentelemetry import metrics
from opentelemetry.metrics import CallbackOptions, Observation

from llm_gateway.secret_policy import SecretAudit, audit

logger = logging.getLogger("wi.security.secrets")


def record_secret_audit(service: str) -> SecretAudit:
    result = audit(service)
    where = {
        "service": service,
        "deployment": os.environ.get("RAILWAY_DEPLOYMENT_ID", ""),
        "replica": os.environ.get("RAILWAY_REPLICA_ID", ""),
    }
    for name in result.loaded:
        logger.info("secret loaded", extra={**where, "secret": name})
    for name in result.not_permitted:
        logger.error("secret not permitted for this service", extra={**where, "secret": name})
    for name in result.unlisted:
        logger.error("secret not in the access policy", extra={**where, "secret": name})

    def _loaded(_options: CallbackOptions) -> Iterable[Observation]:
        return [Observation(1, {"secret": name}) for name in result.loaded]

    def _violations(_options: CallbackOptions) -> Iterable[Observation]:
        return [Observation(len(result.violations))]

    meter = metrics.get_meter("wi.security")
    meter.create_observable_gauge(
        "wi.secrets.loaded", callbacks=[_loaded], unit="1", description="1 per secret this process was given",
    )
    meter.create_observable_gauge(
        "wi.secrets.policy_violations", callbacks=[_violations], unit="{secret}",
        description="Secrets this process holds that the access policy doesn't give it",
    )
    return result
