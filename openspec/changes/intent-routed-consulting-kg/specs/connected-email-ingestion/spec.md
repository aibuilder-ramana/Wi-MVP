# Spec Delta

## Purpose

Normalizes emails from a user's connected mailbox (such as Gmail OAuth push/catch-up sync or IMAP) into structured, quote-stripped ingestion events carrying complete participant and threading metadata, while supporting an identical `FakeConnector` replay interface for offline POC datasets.

## ADDED Requirements

### Requirement: Emit complete participant and threading metadata for connected user emails
When a user connects an email account and `wi_connectors` processes new or catch-up messages, each emitted `IngestionEvent` MUST include structured `sender`, `to` list, `cc` list, `message_id`, `thread_id`, `in_reply_to`, `internal_date`, `is_automated` header signal, and the user's connected mailbox address (`account_email`) alongside the quote-stripped authored body.

#### Scenario: Connected Gmail message preserves To and Cc lists in event metadata
- **WHEN** a connected user receives or sends a Gmail message with 1 `To` address and 3 `Cc` addresses
- **THEN** `GmailProcessor` emits normalized `to` (`1` entry) and `cc` (`3` entries) arrays in `event_metadata` rather than dropping `cc`

#### Scenario: Automated bulk or list mail is flagged upstream
- **WHEN** an inbound connected email carries `Auto-Submitted` (not `"no"`), `Precedence: bulk|list`, `List-Unsubscribe`, or a `noreply`/`mailer-daemon` sender
- **THEN** `event_metadata.is_automated` is set to `true` so downstream consulting KG consumers can skip peer extraction cheaply

### Requirement: Strip quoted history and boilerplate before emitting authored text
The connector processor MUST strip quoted reply blocks (`On ... wrote:`, `-----Original Message-----`, `>`-prefixed lines, forwarded headers) before emitting `IngestionEvent.content` so downstream KG consumers only mine statements authored by `sender` in that message.

#### Scenario: Reply message emits only newly authored lines
- **WHEN** a contact replies `"Use partitioned tables by tenant_id."` above a 50-line quoted thread
- **THEN** the emitted authored body contains `"Use partitioned tables by tenant_id."` and excludes the quoted 50-line history

### Requirement: Keep raw mailbox bodies ephemeral while feeding independent consumer cursors
Connected email bodies MUST travel through the `ingestion-events` outbox/Kafka stream without permanently storing full raw mailbox bodies in Postgres, and `wi_consulting_kg` SHALL maintain its own independent `IngestionEventCursor` so slowness or restarts in other consumers (`wi_rag`, `wi_nudges`) never drop consulting KG updates.

#### Scenario: Independent consulting KG cursor resumes cleanly after downtime
- **WHEN** `wi_consulting_kg` is paused while 25 connected Gmail events arrive and is then re-enabled within the stream retention window
- **THEN** `wi_consulting_kg` resumes from its saved `last_processed_event_id` and processes all 25 events in order

### Requirement: Support pluggable offline replay through the exact production event contract
For POC validation, model distillation, and CI regression tests, an offline mbox/maildir adapter (such as an Enron custodian mailbox slice) SHALL emit the exact same `IngestionEvent` schema as a live connected mailbox without requiring special-case branches inside the KG builder or scoring job.

#### Scenario: Offline POC mailbox replays through production consumer handler
- **WHEN** the POC replay runner feeds a custodian mailbox folder for a test `user_id`
- **THEN** `wi_consulting_kg`'s standard event handler builds the user's graph using the identical code path used for live Gmail OAuth events
