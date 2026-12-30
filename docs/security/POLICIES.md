# Security policies

These are Wi's working policies, written to answer the CASA questionnaire.
Items marked **Owner action** are things code can't do. The owner must
confirm each one before the assessment.

## 1. Access control

- **Who can reach production:** only named engineers, listed in
  `ACCESS.md` (owner keeps it up to date). Today: Railway project
  `wi-platform`, the GitHub repo `aibuilder-ramana/Wi-MVP`, and the Google
  Cloud project that holds the OAuth client and Pub/Sub.
- **MFA:** required on Railway, GitHub and Google Cloud (the Google
  account) for every account with access. Confirmed on 2026-11-12.
- **Least privilege:**
  - Services talk over Railway's private network.
  - Internal and admin HTTP routes need `INTERNAL_SERVICE_TOKEN`.
  - The ops dashboard needs the admin's own signed-in session or the
    admin token.
- **Production data access:**
  - Direct database access (`railway ssh`, SQL) is for incidents and
    user-requested deletion only.
  - Each access is logged in `docs/security/ACCESS_LOG.md`: date, who, why,
    what was read or changed.
  - Routine work uses the application's own endpoints.
- **Offboarding:** on the same day, remove the person's access to Railway,
  GitHub and Google Cloud, then rotate `INTERNAL_SERVICE_TOKEN` and any shared secret they could
  read (see `SECRETS.md`, Rotation and revocation).

## 2. Secrets

- Secrets live only in Railway's service variables, never in git. Which
  service may hold which secret, and how each is rotated: `SECRETS.md`.
- CI runs gitleaks on every push (workflow: .github/workflows/security.yml).
- **Token encryption key:** rotate `ENCRYPTION_KEY` yearly or after
  suspected exposure. Rotation runs with no downtime:
  1. Set `ENCRYPTION_KEY="<new>,<old>"` and deploy.
  2. Run `scripts/rotate_encryption_key.py`.
  3. Set `ENCRYPTION_KEY="<new>"` and deploy again.
- **Service token:** rotate `INTERNAL_SERVICE_TOKEN` yearly and on
  offboarding, by setting the same new value on all four services at once.

## 3. Secure development

- Every change goes through a pull request on GitHub and is reviewed before
  merge.
- **Deploys:** only `make deploy` (scripts/deploy.sh), which refuses unless
  the checkout is a clean `main` identical to `origin/main`. Every service
  also checks at startup that its code knows the database's current
  migration (wi_common/db/schema_guard.py) and refuses to start otherwise,
  so an out-of-date build cannot replace a working one: Railway's health
  check never passes and the previous deployment keeps serving.
- **CI checks** (`.github/workflows/security.yml`):
  - `pip-audit` for known-vulnerable dependencies, per package.
  - `bandit` static analysis, medium and above.
  - `gitleaks` for committed secrets.

  All three run on every PR, and weekly.
- A high or critical finding blocks the merge, or must be fixed within 30
  days with the reason recorded on the PR.

## 4. Data retention and deletion

- See `GMAIL_DATA_HANDLING.md`. In short:
  - Email content is never stored.
  - It is in Kafka for at most 2 hours, and in the graph (when graph
    building is on) for at most 24 hours.
  - Facts are kept until account deletion.
  - Conversations with Wi (WhatsApp and web) are kept until account
    deletion, but what Wi read from email or calendar is cleared from them
    after 30 days, with the replies built from it. The message log keeps
    counts and timings, not text, after 30 days.
  - Memories are saved when the user asks and automatically from the
    user's own messages (never from email, calendar or web content); the
    user sees and removes them with "what do you remember" and "forget".
- **Deletion:** users delete their account from the website settings
  (immediate and complete). A request by WhatsApp or email is completed
  within 30 days, using the authenticated deletion endpoint.
- **Logs:** they contain no email content, and emails and phone numbers are
  masked.
- **LLM usage records:** per user, day, feature and model, only token counts
  and estimated cost, never prompt or reply text. The user id stays inside
  Wi and is never sent to the LLM provider. Deleted with the account.
- **Log retention:** fixed by Railway plan (Hobby 7 days, Pro 30 days), so
  never more than 30 days. Nothing to configure.
- **Telemetry (self-hosted, `observability/`):**
  - Logs in Loki are kept 14 days, traces in Tempo 7 days and metrics in
    Prometheus 15 days.
  - All of it stays in our Railway project.
  - Emails, phone numbers and URL query strings are removed before anything
    is sent, and no message text is recorded.
  - Grafana is the only public part, behind its own login.

## 5. Incident response

1. **Detect:** from Railway alerts, the ops dashboard, user reports, or
   Google or Meta notices.
2. **Contain:** within hours.
   - Rotate any exposed secret.
   - Revoke the affected OAuth grants.
   - Take the affected service down if needed.
3. **Assess:** work out what data was involved, which users, and the time
   window. Record it in an incident note.
4. **Notify:**
   - Affected users without undue delay.
   - Google within 72 hours if Google user data was involved, as the API
     Services User Data Policy requires.
   - Meta, if WhatsApp data was involved.
   - Authorities where the law requires it.
5. **Recover and review:** fix the root cause, add a test or check, and write
   a short post-incident review within 7 days.

**Contacts:** the owner's support email published in the privacy policy
(a dedicated security@ mailbox is optional).

## 6. Vendors (sub-processors)

| Vendor | Purpose | Data |
|---|---|---|
| Railway | Hosting: all services, Postgres, Redpanda (Kafka), the monitoring stack | Everything Wi processes |
| OpenAI | LLM cleaning, extraction, answers, web search, embeddings | Email text, questions (`store=False`; **Owner action:** ZDR and DPA) |
| Meta (WhatsApp Cloud API) | Messaging with the user, and sending login codes | Messages, phone number, login codes |
| Google | OAuth, Gmail, Calendar, Pub/Sub | The user's own Google data |
| Neo4j (Aura, managed) | Knowledge graph of people and topics from email. Graph building is paused; email text in it is blanked after 24 hours | Facts extracted from email |
| Cloudflare | DNS and TLS proxy for getwi.app, beta.getwi.app, demo.getwi.app | Website traffic (no Gmail data) |
| Swiggy | Food ordering, only when the user connects Swiggy and asks | The user's Swiggy account data, delivery address |
| TypeSafe AI (Jev model) | Scoring how critical a request is; demo numbers only (turned on by FEATURE_CRITICALITY_MODE) | The user's current message and up to two earlier ones, with emails, links and long numbers masked; names and details in words are not (**Owner action:** DPA, retention and zero-data-retention terms before any wider use) |

Login codes go only through Meta (WhatsApp); Twilio was removed in October 2026.

**Encryption (confirmed 2026-11-12, Railway docs, "Encryption at rest and in
transit"):** everything Railway stores is encrypted at rest with AES-256:
volumes (Postgres, Redpanda, monitoring), volume backups and environment
variables, with Railway-managed keys. Traffic between services uses
Railway's private network, which runs over encrypted WireGuard tunnels.
Railway is SOC 2 Type II.
