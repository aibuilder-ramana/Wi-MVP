# Production secrets: who may access each one

CASA 6.7.1. This is the least-privilege access policy for every production
secret. The enforced copy is `llm_gateway/secret_policy.py`; a test fails if
the two disagree.

## Where secrets live

- **Storage:** every production secret is a Railway variable, encrypted at rest by Railway.
  - None are in source code, the git history (gitleaks scan, 411 commits, no findings), container images or GitHub.
- **Delivery:** a service receives its secrets as environment variables when it starts. Each service gets only the variables set on it in Railway.
- **Rule:** a secret is set only on the services in the table below.

## Application services

| Secret | Services allowed | Used for |
|---|---|---|
| `DATABASE_URL` | wi-web-service, wi-super-root, wi-ingestion, wi-nudges-worker, llm-gateway | Postgres connection (includes the password) |
| `DATABASE_URL_SYNC` | wi-ingestion | Postgres connection for migrations at deploy |
| `ENCRYPTION_KEY` | wi-web-service, wi-super-root, wi-ingestion | Encrypts / decrypts stored Google and Swiggy OAuth tokens |
| `GOOGLE_CLIENT_SECRET` | wi-web-service, wi-super-root, wi-ingestion | Google OAuth code exchange and token refresh |
| `INTERNAL_SERVICE_TOKEN` | wi-web-service, wi-super-root, wi-ingestion, wi-nudges-worker, llm-gateway | Service-to-service calls (`X-Service-Token`) |
| `META_WHATSAPP_ACCESS_TOKEN` | wi-web-service, wi-super-root, wi-nudges-worker | Sending WhatsApp messages (login codes, replies, reminders) |
| `META_WHATSAPP_APP_SECRET` | wi-super-root | Verifying the signature on Meta's webhook calls |
| `META_WHATSAPP_WEBHOOK_VERIFY_TOKEN` | wi-super-root | Meta's webhook subscription handshake |
| `NEO4J_PASSWORD` | wi-super-root, wi-ingestion | Knowledge-graph database (Neo4j Aura) |
| `OPENAI_API_KEY` | wi-web-service, wi-super-root, wi-ingestion, wi-nudges-worker, llm-gateway | LLM calls, under the $5/day budget |
| `OTEL_EXPORTER_OTLP_HEADERS` | wi-web-service, wi-super-root, wi-ingestion, wi-nudges-worker, llm-gateway | Ingest token for our own telemetry collector |
| `SESSION_OTP_SECRET_KEY` | wi-web-service, wi-super-root | HMAC key for one-time WhatsApp links and login-code records |
| `SESSION_SECRET_KEY` | wi-web-service | Signs browser session cookies |

## Infrastructure services

These run vendor images, not our code, so they are checked by review against this table rather than by the startup check.

| Secret | Service | Used for |
|---|---|---|
| `POSTGRES_PASSWORD`, `PGPASSWORD`, `DATABASE_URL` | Postgres | The database's own superuser (Railway-managed) |
| `GF_AUTH_GOOGLE_CLIENT_SECRET` | grafana | Google sign-in to Grafana (the only way in) |
| `GF_SECURITY_ADMIN_PASSWORD` | grafana | Break-glass admin; the login form is disabled |
| `GRAFANA_PG_PASSWORD` | grafana | Grafana's read-only database role (`wi_grafana_ro`) |
| `OTEL_INGEST_TOKEN` | otel-collector | Checks the ingest token the services send |
| `POSTGRES_MONITOR_PASSWORD` | otel-collector | `wi_pgmon` role (`pg_monitor`: statistics only, no table data) |

## People

- **Access:** only Railway workspace members with access to the `wi-platform` project can read secrets, in the Railway dashboard or CLI.
- **Sign-in:** Railway sign-in requires two-step verification.
- **Logging:** each time a person reads or changes a production secret, the reason is recorded in `ACCESS_LOG.md`.
- **On change:** changing a variable redeploys the service. Railway's deployment history records who triggered the redeploy and when. The next start of that service logs the secrets it received (below).

## Monitoring of every retrieval by a service

Every application service checks its own environment against the policy each time it starts (`llm_gateway/telemetry/_secrets.py`, run from `init_telemetry`).

- **Retrieval record:** one log line, `secret loaded`, per secret the process was given. The line names the service, the Railway deployment and replica, and the secret.
  - It never contains the value, its length, or any hash of it.
  - These lines go to Loki and are kept for 14 days. They are shown in Grafana under *Wi · Platform → Secret retrievals*.
- **Violations:** a secret the policy doesn't give that service is logged as an error, `secret not permitted for this service`. So is any secret-looking variable the policy doesn't list at all, `secret not in the access policy`.
  - Violations are counted in the `wi_secrets_policy_violations` metric.
  - That metric pages through the Grafana alert **wi-secret-policy**: "A service holds a secret it shouldn't".

## Monitoring of use

How we see each secret being used, and what alerts on misuse:

- **`INTERNAL_SERVICE_TOKEN`:** every refused call is a logged 401 and counts towards the HTTP error panels.
- **`META_WHATSAPP_APP_SECRET`:** a webhook call with a bad signature is refused and logged.
- **`OPENAI_API_KEY`:** every call is metered per feature (LLM usage dashboard). The daily budget refuses calls past $5. The alerts *LLM budget 80% used* and *LLM budget is refusing calls* page.
- **`ENCRYPTION_KEY`, `GOOGLE_CLIENT_SECRET`:** a failed token refresh moves the connection to `REAUTH_REQUIRED`. The alert *Syncs failing* pages.
- **Database credentials:** the Platform dashboard shows connections and load. A connection spike pages through *Postgres connections above 80%*.

## Changing this policy

1. Add or change the row in `llm_gateway/secret_policy.py` and in this file, in the same pull request.
2. Set the variable on the allowed services only.
3. To remove a secret, delete the variable from Railway. If the secret is still valid at its vendor, revoke it there too.
