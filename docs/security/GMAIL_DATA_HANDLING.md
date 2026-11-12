# Gmail data handling

How Wi reads, uses, protects and deletes Google user data. Use this to answer
the CASA questionnaire and to write the privacy policy.

## Scopes

| Scope | Why |
|---|---|
| `gmail.readonly` | Read new mail so the assistant can answer questions about it and suggest reminders (deadlines, bills, promises). |
| `gmail.send` | Send an email only when the user asks for it in WhatsApp and confirms the draft. |
| `calendar` | Show upcoming events, and create an event only after the user confirms it. |
| `openid`, `email`, `profile` | Identify the Google account that was connected. |

## Data flow

```
Gmail ──push (Pub/Sub, OIDC-verified)──▶ wi-ingestion
        fetches the new message, cleans it (LLM), then writes:
          • Postgres ingestion_documents: ids only (message id, thread id,
            connection id, received time, content hash). No text, no
            sender, no subject.
          • Postgres outbox row: text + metadata, for seconds only,
            until it is published. Then both columns are set to NULL.
        ──▶ Kafka topic ingestion-events (private network, 1-hour retention)
              ├─▶ wi_rag:   extracts facts into the user's knowledge graph
              ├─▶ wi_nudges: suggests a reminder if the mail has a deadline
              └─▶ wi_personfinder
```

**Email content is not stored.** There is no object storage, no raw copy and
no text in Postgres. Specifically:

- **Kafka:** the message text exists only in the Kafka topic, so the
  consumers can read it. It is kept 1 hour and deleted in 10-minute blocks,
  so every email is gone within 2 hours of arrival.
- **Knowledge graph:** Graphiti keeps the text of each episode for 24 hours
  as context while it extracts facts. A sweep then blanks the episode text
  and subject (`wi_rag/retention.py`). Only the extracted facts remain, for
  example "Electricity bill of ₹1,800 due 16 Nov".
- **Logs:** they never contain email text. Email addresses and phone numbers
  are masked (`wi_common/utils/pii.py`).
- **Dead-letter queue:** failed messages are recorded by id and error only,
  never with their content.

## Processors

Email text is sent to OpenAI (`gpt-4o-mini`, embeddings) for cleaning, fact
extraction and answering. Controls:

- **Gateway allowlist:** every call goes through `llm_gateway.build_client`,
  which refuses any endpoint not in `LLM_ALLOWED_BASE_URLS`.
- **No storage at OpenAI:** requests are sent with `store=False`, and the
  agent uses Chat Completions, not the stateful Responses API.
- **Owner action:** sign OpenAI's DPA and get Zero Data Retention enabled on
  the organization. ZDR is granted by OpenAI per organization; code alone
  cannot turn it on.

## Retention

| Data | Kept |
|---|---|
| Email text and metadata in Kafka | 1 hour (deleted within 2 hours) |
| Email text in the graph | 24 hours, then blanked |
| Facts extracted from email | Until the user deletes their account |
| Message ids, used to avoid fetching a message twice | Until the user disconnects and deletes their account |
| Encrypted Google refresh token | Until disconnect or account deletion |

## Disconnect and deletion

- **Disconnect** (website): stops the sync and the Gmail watch, revokes the
  grant at Google (`oauth2.googleapis.com/revoke`), and forgets the refresh
  token. The knowledge graph is kept, so reconnecting resumes.
- **Delete account** (website, `DELETE /api/me`):
  1. Ends every Google connection as above.
  2. Deletes the WhatsApp conversation history.
  3. Deletes the whole knowledge graph.
  4. Deletes the user row, which removes every Postgres row tied to the
     account.

  If any step fails, the user sees an error and can retry. The account is
  never left half-deleted.
- **Deletion request by message or email:** an operator runs
  `make delete-account PHONE=<number>` (scripts/delete_account.sh). It calls
  `DELETE /internal/ops/accounts/by-phone/{phone}` on wi-web-service with the
  service token, which does exactly what the user's own Delete account does
  (watch stopped, Google revoked, everything deleted) and reports whether
  anything is left.

## Protection

- **Refresh tokens:** encrypted at rest with Fernet. The key can be rotated
  (MultiFernet, `scripts/rotate_encryption_key.py`) and is held in Railway's
  secret variables.
- **Transport:** TLS on every public endpoint, with HSTS.
- **Internal traffic:** Railway's private network (encrypted WireGuard
  tunnels), plus the service token.
- **At rest:** Railway encrypts all stored data with AES-256, including the
  queue's disk while an email waits there.
- **Pub/Sub:** every push must carry a Google-signed OIDC token for our
  audience and service account.

## Limited Use

Wi's use of information received from Google APIs will adhere to the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements. Gmail data is used only to provide
the user-facing features above. It is not used for advertising, not sold,
not used to train generalized models, and not read by humans except with the
user's consent, for security, or to comply with law.
