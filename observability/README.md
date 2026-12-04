# Observability: metrics, logs and traces

Self-hosted, open source, and inside our own Railway project. No telemetry
goes to a third party.

```
5 Wi services ── OTLP/HTTP + token ──▶ otel-collector ──▶ Prometheus  (metrics, 15 days)
 (traces, metrics, logs; scrubbed                       ├─▶ Loki        (logs, 14 days)
  in-process before sending)                            └─▶ Tempo       (traces, 7 days)
                                                                  ▲
                                         Grafana (login) ─────────┘  + Postgres (read-only: llm_usage)
```

| Folder | Railway service | Volume | Public |
|---|---|---|---|
| `collector/` | `otel-collector` | none | no |
| `prometheus/` | `prometheus` | `/prometheus` | no |
| `loki/` | `loki` | `/loki` | no |
| `tempo/` | `tempo` | `/var/tempo` | no |
| `grafana/` | `grafana` | `/var/lib/grafana` | **yes**, behind Grafana's login |

Each folder's Dockerfile pins an exact image version and bakes in its config.

## What is collected

- **Application code** (`llm_gateway/telemetry`, re-exported as `wi_common.telemetry`):
  - one span per HTTP request, Kafka message, sync run and LLM call;
  - the `X-Request-ID` response header carries the trace id;
  - every JSON log line has `trace_id`, so a log line in Loki opens its trace in Tempo.
- **Metrics:**
  - HTTP traffic by route;
  - LLM tokens and cost by feature and model (per user in Postgres, `llm_usage`);
  - the LLM budget;
  - Kafka outcomes and lag;
  - sync items and runs;
  - agent replies and tool calls;
  - nudge sends and lateness.
- **Privacy:**
  - before anything leaves a service, emails and phone numbers are masked and query strings are cut from URLs (`llm_gateway/pii.py`, `telemetry/_redaction.py`);
  - the collector cuts query strings again (`collector/config.yaml`);
  - no prompt, reply or email text is ever recorded;
  - metric labels never include a user id.

## Dashboards and alerts

- **Dashboards:** `grafana/build_dashboards.py` writes `grafana/dashboards/*.json`. Edit the Python, run it, and commit both. There are five:
  - Overview;
  - LLM usage (our own records per feature, model and user, plus what OpenAI actually billed per project: production and local development);
  - Ingestion;
  - Agent & Nudges;
  - Platform (Postgres: size against the 5 GB volume, connections, load, largest tables, scans, locks).
- **Alerts:** `grafana/provisioning/alerting/rules.yaml` holds 15 rules, emailed to `ALERT_EMAIL`:
  - HTTP 5xx above 2%;
  - a service stopped reporting;
  - LLM budget 80% used;
  - LLM budget refusing calls;
  - Kafka backlog;
  - dead letters;
  - syncs failing;
  - reminders not delivered;
  - reminders late;
  - Postgres volume above 75%;
  - Postgres connections above 80%;
  - Postgres deadlocks;
  - Postgres metrics missing.
- **Read-only in the UI:** dashboards, data sources and rules are provisioned from files, so changes go through review.

## Try it locally

```bash
docker compose -f observability/docker-compose.yml up -d --build
open http://localhost:3300            # admin / admin
# send a service's telemetry here:
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
export OTEL_EXPORTER_OTLP_HEADERS="authorization=Bearer local-dev-token"
```

## Production setup on Railway (one time)

1. **Create the five services.** For each: Railway, New, GitHub repo, this repo, root directory = the folder above. Add the volume where listed. Generate a public domain only for `grafana`.
2. **Set the variables.** Generate the tokens and passwords with `openssl rand -hex 32`.

   | Service | Variable | Value |
   |---|---|---|
   | otel-collector | `OTEL_INGEST_TOKEN` | new random token |
   | | `PROMETHEUS_REMOTE_WRITE_URL` | `http://prometheus.railway.internal:9090/api/v1/write` |
   | | `LOKI_OTLP_URL` | `http://loki.railway.internal:3100/otlp` |
   | | `TEMPO_OTLP_GRPC_ENDPOINT` | `tempo.railway.internal:4317` |
   | | `POSTGRES_MONITOR_ENDPOINT` | `${{Postgres.RAILWAY_PRIVATE_DOMAIN}}:5432` |
   | | `POSTGRES_MONITOR_DATABASE` | `${{Postgres.PGDATABASE}}` |
   | | `POSTGRES_MONITOR_USER` / `POSTGRES_MONITOR_PASSWORD` | `wi_pgmon` and its password (step 3) |
   | grafana | `GF_SECURITY_ADMIN_PASSWORD` | new random password (store in the password manager) |
   | | `GF_SERVER_ROOT_URL` | `https://<grafana domain>` |
   | | `PROMETHEUS_URL` / `LOKI_URL` / `TEMPO_URL` | `http://prometheus.railway.internal:9090`, `http://loki.railway.internal:3100`, `http://tempo.railway.internal:3200` |
   | | `GRAFANA_PG_HOST` | `postgres.railway.internal:5432` |
   | | `GRAFANA_PG_DATABASE` / `GRAFANA_PG_USER` / `GRAFANA_PG_PASSWORD` | the database name, `grafana_ro`, its password (step 3) |
   | | `GRAFANA_PG_SSLMODE` | `disable` (private network) |
   | | `ALERT_EMAIL` | the team's alert address |
   | | `OPENAI_ADMIN_KEY` | an OpenAI **admin key** with read-only usage access (platform.openai.com, Settings, Organization, Admin keys). Only for the OpenAI spend panels; set it on grafana and nowhere else |
   | | `GF_SMTP_ENABLED`, `GF_SMTP_HOST`, `GF_SMTP_USER`, `GF_SMTP_PASSWORD`, `GF_SMTP_FROM_ADDRESS` | the SMTP account alerts are sent from |
   | each of the 5 Wi services | `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://otel-collector.railway.internal:4318` |
   | | `OTEL_EXPORTER_OTLP_HEADERS` | `authorization=Bearer <OTEL_INGEST_TOKEN>` |

3. **Create the read-only database role for Grafana.** It can read only the two usage tables:

   ```sql
   CREATE ROLE grafana_ro LOGIN PASSWORD '<password>';
   GRANT CONNECT ON DATABASE <database> TO grafana_ro;
   GRANT USAGE ON SCHEMA public TO grafana_ro;
   GRANT SELECT ON llm_usage, llm_daily_spend TO grafana_ro;
   ```

   And the monitoring role the collector reads Postgres statistics as. `pg_monitor` covers statistics views only, never table rows:

   ```sql
   CREATE ROLE wi_pgmon LOGIN PASSWORD '<password>' IN ROLE pg_monitor;
   GRANT CONNECT ON DATABASE <database> TO wi_pgmon;
   ```

   Record both in `docs/security/ACCESS_LOG.md`.
4. **Redeploy the five Wi services** so they pick up the OTLP variables. Telemetry starts flowing within a minute. Check that the Overview dashboard shows "Services reporting: 5".
5. **Cap the cost.** Set a memory limit of 512 MB on each new service (256 MB for the collector and Grafana), and a usage alert on the Railway workspace.
6. **Sign in with Google, not a password (CASA 3.3.1: MFA on admin interfaces).** Grafana OSS has no MFA of its own. With these settings, signing in goes through Google, which enforces the account's 2-step verification, and the password form is gone. A second Google account can't get in: `ALLOW_SIGN_UP=false` only admits accounts already in Grafana, matched by email.
   1. In Google Cloud (APIs & Services, Credentials), create an **OAuth client ID** of type *Web application*. Set the authorised redirect URI to `https://<grafana domain>/login/google`. It needs only the `openid email profile` scopes, which are not sensitive and need no review.
   2. Set the variables on grafana:

      | Variable | Value |
      |---|---|
      | `GF_SECURITY_ADMIN_EMAIL` | the owner's Google account email (the admin user it signs in as) |
      | `GF_AUTH_GOOGLE_ENABLED` | `true` |
      | `GF_AUTH_GOOGLE_CLIENT_ID` / `GF_AUTH_GOOGLE_CLIENT_SECRET` | from step 1 |
      | `GF_AUTH_GOOGLE_ALLOW_SIGN_UP` | `false` |
      | `GF_AUTH_OAUTH_ALLOW_INSECURE_EMAIL_LOOKUP` | `true`. This links the Google login to the existing admin by email. That's safe here because Google only returns verified emails and sign-up is off. |
      | `GF_AUTH_DISABLE_LOGIN_FORM` | `true` |
      | `GF_AUTH_BASIC_ENABLED` | `false` |

   3. Grafana's admin user must have that Google email. `GF_SECURITY_ADMIN_EMAIL` only applies when the admin is first created, so change an existing admin's email in Grafana (Administration, Users) or with `PUT /api/users/1`.
   4. Redeploy grafana and sign in with Google. Turn on `GF_AUTH_DISABLE_LOGIN_FORM` and `GF_AUTH_BASIC_ENABLED=false` only after a Google sign-in has worked. If you get locked out, remove them for one deploy.

## Cost

Railway bills by usage. At today's traffic, expect about **$15–25/month** for the five services, mostly memory. What raises it:
- log volume;
- the number of metric series (labels are kept bounded for this reason);
- longer retention.

## Moving off Railway

Nothing here is Railway-specific:
- the images are standard;
- the services only speak OTLP;
- dashboards and rules are files.

To move, run the same five containers elsewhere (docker-compose above, Kubernetes, ECS) and change the addresses in step 2. A managed backend that accepts OTLP (Grafana Cloud, AWS or Google managed Prometheus) also works with no application change.
