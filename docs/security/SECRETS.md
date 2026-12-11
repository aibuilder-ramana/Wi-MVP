# Production secrets: who may access each one

CASA 6.7.1. This is the least-privilege access policy for every production
secret. The enforced copy is `llm_gateway/secret_policy.py`; a test fails if
the two disagree.

## Where secrets live

- **Storage:** every production secret is a Railway variable, encrypted at rest by Railway.
  - Every secret in the tables below is **sealed** in Railway: the service still receives it, but no person can view its value again, in the dashboard, the CLI or the API. A sealed secret can only be replaced with a new value.
  - A secret used by several services is one sealed **shared variable** (project level); each allowed service references it (`${{shared.OPENAI_API_KEY}}`). A shared variable reaches only the services that reference it, so the table below still holds, and rotating it is one change.
  - Operator scripts never read a secret out of Railway. `make delete-account` runs its call inside the wi-web-service container, which already holds the service token.
  - None are in source code, the git history (gitleaks scan, 411 commits, no findings), container images or GitHub.
- **Delivery:** a service receives its secrets as environment variables when it starts. Each service gets only the variables set on it in Railway.
- **Rule:** a secret is set only on the services in the table below.

## Application services

| Secret | Services allowed | Used for |
|---|---|---|
| `DATABASE_URL` | wi-web-service, wi-super-root, wi-ingestion, wi-nudges-worker, llm-gateway, wi-expert | Postgres connection (includes the password) |
| `CRITICALITY_LOG_HMAC_KEY` | wi-criticality | HMAC key for the prompt hash in classification logs |
| `DATABASE_URL_SYNC` | wi-ingestion | Postgres connection for migrations at deploy |
| `ENCRYPTION_KEY` | wi-web-service, wi-super-root, wi-ingestion, wi-expert | Encrypts / decrypts stored Google and Swiggy OAuth tokens |
| `EXPERT_SIGNING_KEY` | wi-expert | Signs the expert's Google state and the twin's challenge tokens (its own key: wi-expert never holds `SESSION_SECRET_KEY`) |
| `EXA_API_KEY` | wi-super-root | Exa web search for research questions, under the $5/day budget |
| `GOOGLE_CLIENT_SECRET` | wi-web-service, wi-super-root, wi-ingestion, wi-expert | Google OAuth code exchange and token refresh |
| `INTERNAL_SERVICE_TOKEN` | wi-web-service, wi-super-root, wi-ingestion, wi-nudges-worker, llm-gateway, wi-criticality, wi-expert | Service-to-service calls (`X-Service-Token`) |
| `JEV_API_KEY` | wi-criticality | Calls to TypeSafe AI's Jev model (criticality score) |
| `LINKEDIN_DATAMAGNET_API_KEY` | wi-web-service, wi-super-root, wi-expert | LinkedIn profile lookup by URL (DataMagnet, the main provider) |
| `LINKEDIN_REVERSE_CONTACT_API_KEY` | wi-web-service, wi-super-root, wi-expert | LinkedIn profile lookup by URL (Reverse Contact, the backup when DataMagnet is slow or down) |
| `META_WHATSAPP_ACCESS_TOKEN` | wi-web-service, wi-super-root, wi-nudges-worker | Sending WhatsApp messages (login codes, replies, reminders) |
| `META_WHATSAPP_APP_SECRET` | wi-super-root | Verifying the signature on Meta's webhook calls |
| `META_WHATSAPP_WEBHOOK_VERIFY_TOKEN` | wi-super-root | Meta's webhook subscription handshake |
| `NEO4J_PASSWORD` | wi-super-root, wi-ingestion | Knowledge-graph database (Neo4j Aura) |
| `OPENAI_API_KEY` | wi-web-service, wi-super-root, wi-ingestion, wi-nudges-worker, llm-gateway, wi-expert | LLM calls, under the $5/day budget |
| `OTEL_EXPORTER_OTLP_HEADERS` | wi-web-service, wi-super-root, wi-ingestion, wi-nudges-worker, llm-gateway, wi-criticality, wi-expert | Ingest token for our own telemetry collector |
| `SESSION_OTP_SECRET_KEY` | wi-web-service, wi-super-root, wi-expert | HMAC key for one-time WhatsApp links and login-code records (wi-expert holds its **own** value, not the one the others share: it only marks its Google round-trip state as used, and with the shared value it could mint login codes and WhatsApp links) |
| `MCP_TOKEN_SECRET` | wi-web-service | Signs the Claude connector's OAuth tokens (wi_web_service/mcp_connector) |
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

- **Access:** because the secrets are sealed, nobody can read their values. Only Railway workspace members with access to the `wi-platform` project can replace a secret or add one.
- **Sign-in:** Railway sign-in requires two-step verification.
- **Logging:** each time a person changes a production secret, the reason is recorded in `ACCESS_LOG.md`.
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

## Rotation and revocation

| Secret | How to rotate | When |
|---|---|---|
| `ENCRYPTION_KEY` | No downtime: set `"<new>,<old>"`, run `scripts/rotate_encryption_key.py` (re-encrypts every stored token), then set `"<new>"` | Yearly, or at once if exposed (last: 2026-11-20) |
| `INTERNAL_SERVICE_TOKEN` | Generate in the shell, set the same new value on every service that holds it in one change | Yearly, on offboarding, or at once if exposed |
| `SESSION_SECRET_KEY` | Set a new value: every session cookie becomes invalid and users sign in again | Yearly, or at once if exposed |
| `SESSION_OTP_SECRET_KEY` | Set a new value: open one-time links and login codes stop working (they last minutes) | Yearly, or at once if exposed |
| `MCP_TOKEN_SECRET` | Set a new value: every Claude connection must sign in again (Allow once more) | Yearly, or at once if exposed |
| `OPENAI_API_KEY`, `META_WHATSAPP_*`, `GOOGLE_CLIENT_SECRET`, `NEO4J_PASSWORD`, `JEV_API_KEY` | Create a new key at the vendor, set it on the allowed services, then revoke the old one at the vendor | Yearly, or at once if exposed |
| Database and monitoring passwords | `ALTER ROLE ... PASSWORD` with a value generated in the shell, set on the allowed services | Yearly, or at once if exposed |

- **Generating values:** new values are generated in a shell and written straight to Railway. They are never printed, pasted in chat, or written to a file.
- **An exposed secret** is rotated and the old value revoked at once. See *Incident response* in `POLICIES.md`; the rotation is recorded in `ACCESS_LOG.md`.
- **A secret no longer used** is deleted from Railway and revoked at its vendor. For example, on 2026-11-26 the old Twilio, test OpenAI and control-plane credentials were removed.

## Changing this policy

1. Add or change the row in `llm_gateway/secret_policy.py` and in this file, in the same pull request.
2. Set the variable on the allowed services only.
3. To remove a secret, delete the variable from Railway. If the secret is still valid at its vendor, revoke it there too.
