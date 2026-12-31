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
| beta.getwi.app / demo.getwi.app | wi-web-service | User session (single-use WhatsApp code login); cross-site state changes refused; CORS allowlist, CSP, HSTS; per-IP and per-phone rate limits in Postgres |
| Grafana (`grafana-production-…up.railway.app`) | grafana | Google sign-in only (Google 2-step verification), no password form; see observability/README.md step 6 |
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
   - With no token, `/internal/*` and `/sync/cancel/*` return 401.
   - Pushes are reaching wi-ingestion.
   - A test email produces a nudge.
7. **Remove leftovers.**
   - Delete the `minio` service and its volume. Doing so deletes the
     email copies stored there before this change.
   - Remove the `S3_*` variables.
   - Run OWASP ZAP against beta.getwi.app.

## Sign-in hardening (CASA ASVS, 2026-11-23)

- **Login codes:** 6 random digits (`secrets`), stored as an HMAC in
  `auth_login_codes`, valid 5 minutes, deleted on first use or after 5
  wrong guesses. A new request replaces the previous code.
- **WhatsApp connect links:** `/connect/whatsapp#<token>`. The token is
  in the URL fragment, which browsers never send to a server, so it is
  never in a request line, access log, proxy or Referer. The page copies it
  into a form, clears it from the address bar, and the Continue button
  POSTs it. The POST uses the token once (recorded in `auth_used_tokens`),
  so a link preview can't spend it and a copied link can't be replayed.
- **Repeated query parameters** (`?a=1&a=2`) are refused with 400 by every
  service before any route runs (HTTP parameter pollution).
- **Output encoding:** page scripts build HTML only through `escapeHtml`
  (text and attributes), `jsArg` (handler arguments) and `safeUrl`
  (`href`/`src`) in `wi_web_service/legacy/pages/common.js`; server pages use
  `html.escape` and `urllib.parse.quote`.
- **Secrets:** each service may hold only the secrets in
  [SECRETS.md](SECRETS.md); every start logs which ones it got and alerts
  on any outside the policy.
- **Rate limits:** stored in `auth_rate_limits`, so they're shared by every
  replica and kept across redeploys. Keys are HMACs, never the phone
  number or IP.
- **Deleting an account** needs a fresh WhatsApp code, not just the session.
- **CSRF:** on top of the `SameSite=Lax` cookie, a browser POST, PATCH or
  DELETE from another site is refused (`Sec-Fetch-Site` / `Origin`).
- **Logs and traces:** query strings are cut from every logged URL. The
  `/expert/…` share links (a 24-hour id for one expert card, not a sign-in)
  and any old-style `/connect/…/<token>` path are redacted in-process and
  again in the collector.
- **Placeholder encryption key:** refused outside development.

## Sign-in by WhatsApp link (2026-12-31, off until enabled)

The owner asked to replace the 6-digit code with a link sent on WhatsApp
(`wi_web_service/auth/link_signin.py`). It stays off (`SIGNIN_LINK_ENABLED`
unset) until the owner's Meta template `wi_signin_link_v1` is approved. Until
then the code is the way in, and both rest on the same sign-up rules.

- The link is `https://<site>/l/<token>`. The token is Fernet-encrypted
  (`ENCRYPTION_KEY`), so the number inside can't be read. It works once
  (`auth_used_tokens`) for 10 minutes. Up to 5 links per number per hour,
  plus the per-IP limit on `/l/` and `/auth/`.
- A GET never signs in. Link scanners and previews fetch links, so `/l/<token>`
  only redirects to `/signin/link#<token>`. The page then sends the token in a
  POST. The `#fragment` never reaches a server or a Referer, and `/l/<token>`
  is masked in logs and traces (`llm_gateway.pii`). Responses are `no-store`
  and `no-referrer`.
- The device that opens the link is signed in. The browser where the number
  was typed is signed in too: it holds a 10-minute httpOnly "waiting" cookie
  (also Fernet, and not usable as a link). While "Check WhatsApp" is on screen,
  it asks `/auth/link/status` every 4 seconds. The link being opened is a
  single-use mark in `auth_login_codes` under `link:<number>`.
- Tests: `wi_common/tests/test_web_link_signin.py`.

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

## Production status (2026-11-25)

- CASA ASVS gaps closed and live: single-use login codes and connect links,
  rate limits in Postgres, CSRF check, token redaction in logs and traces,
  account deletion needs a fresh code, placeholder encryption key refused.
- Grafana is Google sign-in only; password login and basic auth are off.
- Conversations with Wi are kept until account deletion; Gmail and Calendar content in them is cleared after 30 days (`wi_super_root/agent/memory/chat/retention.py`).
- Postgres monitored in Grafana (Platform dashboard), volume 5 GB.
- GitHub Actions is not running (billing). The checks run locally before
  each merge; the last secret scan (gitleaks, all 411 commits, 2026-11-25)
  found nothing.

## Owner actions (not code)

- Get OpenAI ZDR enabled and the DPA signed.
- Add the Limited Use and retention wording from GMAIL_DATA_HANDLING.md to
  the public privacy policy.
