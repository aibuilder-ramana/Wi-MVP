# Gmail data handling

How Wi reads, uses, protects and deletes Google user data. Use this to answer
the CASA questionnaire and to write the privacy policy.

## Scopes

| Scope | Why |
|---|---|
| `gmail.readonly` | Read new mail so the assistant can answer questions about it and suggest reminders (deadlines, bills, promises). |
| `gmail.send` | Send an email only when the user asks for it in WhatsApp and confirms the draft. |
| `calendar` | Show upcoming events, and create an event only after the user confirms it. Changed events are also passed to Wi's features the same way as new mail (see below). |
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

Calendar changes take the same path to the same topic, as `CALENDAR_EVENT`
events:

```
Google Calendar ──webhook (channel id + secret token)──▶ wi-ingestion
        /webhooks/google-calendar: an unknown channel is ignored, a wrong
        token gets 401. Google's notification has no content; wi-ingestion
        then fetches only what changed (events.list with a syncToken) and
        writes it out as plain text (no LLM call):
          • Postgres ingestion_documents: ids only (event id, connection
            id, content hash).
        ──▶ Kafka topic ingestion-events (same 1-hour retention)
```

The first sync after connecting passes on only events changed in the last
`INGESTION_GMAIL_CATCHUP_DAYS` (3) days. The channel lasts 7 days and is
renewed after each Gmail or Calendar sync. Disconnect and account deletion
stop it at Google before the grant is revoked.

**Email and event content is not stored.** There is no object storage, no raw copy and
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
- **Email triage** was removed on 2026-11-19; its `email_triage` table (ids,
  a decision and an urgent flag only - never text, sender or subject) was
  dropped on 2026-11-20.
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
| Email and calendar event text and metadata in Kafka | 1 hour (deleted within 2 hours) |
| Email text in the graph | 24 hours, then blanked |
| Facts extracted from email | Until the user deletes their account |
| Message and event ids, used to avoid sending the same thing twice | Until the user disconnects and deletes their account |
| Calendar channel id and its secret token | Until disconnect (replaced every few days) |
| Encrypted Google refresh token | Until disconnect or account deletion |
| LLM usage per user: day, feature, model, token counts and estimated cost (`llm_usage`, no prompt or reply text) | Until account deletion (rows cascade with the user) |
| Conversation with Wi (WhatsApp and web chats, agent checkpoints) | Until account deletion (owner decision, 2026-12-30). What Wi read from email or calendar is not kept with it: after 30 days those tool results, and Wi's replies built from them, are replaced by a short note and the older checkpoints that held them are deleted (`wi_super_root/agent/memory/chat/retention.py`, every 6 hours) |
| Memories Wi saves about the user (`user_memories`, `user_preferences`) | Until the user removes them ("forget") or deletes the account. Saved when the user asks, or automatically from the user's own messages only (`wi_super_root/agent/memory/extraction.py`): never from email, calendar or web content, and never codes, account numbers, amounts or addresses |
| Answers to Wi's clarifying questions (`clarification_answers`) | Until account deletion. The user's answer to each question ("Not sure" included), never email or calendar text |
| Search index of chats (`chat_search_entries`) | Until the chat or account is deleted. The user's and Wi's lines from the kept chat, so Wi can find older ones; never email or calendar text: Wi's replies in turns that used a Gmail or Calendar tool are not indexed |
| Drafts waiting for the user's YES (`pending_agent_actions`) | Until they expire (60 minutes), deleted a day later |
| Message log for reply times and errors (`query_events`) | Counts and timings until account deletion; the first 200 characters of the message and any error text, 30 days |

## Disconnect and deletion

- **Disconnect** (website): stops the sync, the Gmail watch and the Calendar
  channel, revokes the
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
