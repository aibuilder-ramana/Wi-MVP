# Security and CASA readiness

| Doc | What it covers |
|---|---|
| [GMAIL_DATA_HANDLING.md](GMAIL_DATA_HANDLING.md) | Scopes, data flow, retention, deletion, Limited Use (questionnaire answers) |
| [POLICIES.md](POLICIES.md) | Access control, secrets, secure development, retention, incident response, vendors |
| [ACCESS_LOG.md](ACCESS_LOG.md) | Every direct access to production data |

## Public surface

These are the only things reachable from the internet. Each one is
authenticated.

| Endpoint | Service | Protection |
|---|---|---|
| beta.getwi.app / demo.getwi.app | wi-web-service | User session (OTP login); CORS allowlist, CSP, HSTS, per-IP rate limit on unauthenticated routes |
| `/webhooks/whatsapp-meta` | wi-super-root | Meta `X-Hub-Signature-256` |
| `/webhooks/gmail-pubsub` | wi-ingestion | Google OIDC token (audience and service account) |
| `/health` | all | Returns no data |
| everything under `/internal/*`, `/sync/*`, `/push/gmail/*` | super-root, ingestion | `X-Service-Token` (fails closed) |

## Production rollout checklist

Do these in this order.

1. **Set the service token.** Use one value for all four services:
   wi-super-root, wi-ingestion, wi-web-service and wi-nudges-worker.
   Generate it with `secrets.token_urlsafe(48)` and set it as
   `INTERNAL_SERVICE_TOKEN`.
2. **Set Pub/Sub OIDC on wi-ingestion (Google Cloud and Railway).**
   1. In Google Cloud, edit the Gmail push subscription and enable
      authentication with a dedicated service account.
   2. Set the audience to
      `https://wi-ingestion-production.up.railway.app/webhooks/gmail-pubsub`.
   3. On wi-ingestion, set `GMAIL_PUBSUB_AUDIENCE` to that same audience,
      and `GMAIL_PUBSUB_SERVICE_ACCOUNT` to the service account's email.

   Until both variables are set, Gmail pushes are refused.
3. **Kafka retention.** Run
   `rpk topic alter-config ingestion-events --set retention.ms=3600000 --set segment.ms=600000`
   (1 hour; every email is gone within 2 hours).
4. **Migrate.** Run `alembic upgrade head`, which applies `c5f2a7e9d1b3`.
5. **Deploy** all four services, plus llm-gateway, from main.
6. **Verify.**
   - With no token, `/internal/*` and `/sync/status/*` return 401.
   - Pushes are reaching wi-ingestion.
   - A test email produces a nudge.
7. **Remove leftovers.**
   - Delete the `minio` service and its volume. Doing so deletes the
     email copies stored there before this change.
   - Remove the `S3_*` variables.
   - Run OWASP ZAP against beta.getwi.app.

## Deleting a user's data

`make delete-account PHONE=<number>` (country code optional). Same steps
as the user's own Delete account: Gmail watch stopped, Google access
revoked, WhatsApp history, knowledge graph, nudges and every other row
deleted. It prints how many accounts were deleted and whether anything is
left (`"complete": true`). Needs the Railway CLI, logged in; the service
token is read from Railway and never printed. No ACCESS_LOG entry is
needed: this is the application's own authenticated path, not direct
database access.

## Production status (2026-11-12)

- Service token set on all four services; every `/internal/*`, `/sync/*`
  and `/push/gmail/*` route returns 401 without it (verified from outside).
- `APP_ENV=production` on wi-super-root, wi-nudges-worker and wi-ingestion.
- Pub/Sub OIDC on: subscription `gmail-events-prod` signs every push as
  `gmail-push@wi-connector-508319.iam.gserviceaccount.com` with the webhook
  URL as audience; wi-ingestion checks both. Unsigned or forged pushes get
  401 (verified); a real signed test push was accepted.

## Owner actions (not code)

- Get OpenAI ZDR enabled and the DPA signed.
- Turn on MFA on Railway, GitHub and Google Cloud.
- Set Railway log retention.
- Confirm the Railway volumes are encrypted.
- Create the security@getwi.app mailbox.
- Add the Limited Use and retention wording from GMAIL_DATA_HANDLING.md to
  the public privacy policy.
