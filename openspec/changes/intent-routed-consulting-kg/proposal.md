# Proposal

## Why

In [Wi-MVP](https://github.com/aibuilder-ramana/Wi-MVP), when a user connects Gmail (`wi_connectors` -> Kafka `ingestion-events`), `wi_rag` builds a personal-facts graph via multi-call frontier LLMs while the people/consulting graph (`wi_common/db/models/expertise.py` and `wi_personfinder/ingestion_consumer.py`) has **no real builder job**—only a `TODO` stub and hardcoded demo rows. Hosting a dedicated **Intent & Criticality Router** alongside a **Connected-Email Consulting KG Builder & Scoring Job** (powered by deterministic thread math + a knowledge-distilled SLM, with the public Enron corpus used strictly for POC distillation and automated evaluation) lets `Wi` route non-critical consulting questions to real contacts in a user's connected mailbox ranked by proximity and verified expertise.

## What Changes

- Introduce a self-hosted **Intent & Criticality Router** (`POST /v1/route`) that classifies inbound user turns into `critical`, `consulting_question`, or `standard_question` with calibrated confidence and hard deterministic safety overrides (never routing external write actions, financial execution, security incidents, or medical/legal emergencies to peer consulting).
- Enrich **Connected Mailbox Ingestion** (`wi_connectors` Gmail/IMAP/OAuth event contract) so every `ingestion-events` message carries structured `sender`, `to`, `cc`, `in_reply_to`, `thread_id`, `internal_date`, automated-list flags, and quote-stripped authored body before ephemeral raw content expires on Kafka.
- Implement the **Consulting KG Builder & Scoring Job** (`wi_consulting_kg`, replacing `Wi-MVP`'s `wi_personfinder` `TODO` consumer) that consumes a user's connected email stream (both live incremental Kafka events and initial catch-up syncs) to compute and persist:
  - **User Proximity Score** (`[0, 1]`): deterministic function of interaction frequency, two-way reply reciprocity, recency decay, recipient intimacy (`1:1` vs mass CC), and mutual co-participants.
  - **Person-Topic Expertise Score** (`[0, 1]`): mined from authored email bodies by a **knowledge-distilled SLM** (`1.5B–3B`, constrained JSON), verified via exact substring quote matching, and rolled up with `advisor` / `practitioner` / `peer_endorsed` weighting (`seeker` = `0`), thread deduplication, and shrinkage confidence.
- Persist the Consulting KG per `user_id` across **Neo4j** (ego proximity + multi-hop mutual `CO_PARTICIPATED` / `HAS_EXPERTISE` edges) and `Wi-MVP`'s **Postgres rollup tables** (`expertise_topics`, `expertise_persons`, `expertise_source_objects`, `expertise_claims`, `expertise_claim_evidence`, `expertise_person_topic_scores`), including clean cascade wipe on account/connector deletion.
- Provide an offline **POC & Distillation Harness** using public Enron mailboxes replayed through a `FakeConnector` into the exact same `IngestionEvent` contract to distill the student SLM and enforce CI/TDD regression gates without touching private user OAuth data.
- Integrate across `Wi` APIs: `POST /v1/route` (`wi_router`), pre-agent turn routing in `wi_super_root`, `/api/circle/*` in `wi_web_service`, and `/internal/jobs/kg-build/*` in `wi_consulting_kg`.

## Capabilities

### New Capabilities

- `intent-criticality-router`: Hosted low-latency router model and deterministic safety policy (`POST /v1/route`) separating `critical`, `consulting_question`, and `standard_question` turns.
- `connected-email-ingestion`: Structured header/recipient (`from`, `to`, `cc`, `thread_id`, `in_reply_to`, automated-sender flags) and quote-stripped body contract for user-connected mailboxes (`Gmail` OAuth / IMAP) plus offline `FakeConnector` replay for POC/testing.
- `proximity-expertise-scoring`: Real-time `ingestion-events` consumer and catch-up/recompute job that mines user-connected emails with deterministic thread analysis + a knowledge-distilled SLM to compute proximity and expertise scores.
- `consulting-knowledge-graph`: Per-user Neo4j + Postgres consulting graph storage, topic resolution, combined proximity-expertise candidate ranking, exact-quote evidence APIs, dispute handling, and account-disconnect cleanup.

### Modified Capabilities

- _(none — greenfield specification in the separate `Wi` codebase.)_

## Impact

- **Separate Codebase (`C:\Users\meetm\OneDrive\Documents\code\Wi`)**: `wi_common/`, `wi_connectors/`, `wi_router/`, `wi_consulting_kg/`, `wi_web_service/`, `wi_super_root/`, plus `poc/enron/` (offline distillation & TDD fixtures) and `tests/`.
- **APIs**:
  - Router: `POST /v1/route`
  - User Mailbox Connect & Sync: `GET /api/connectors/google/connect`, `POST /webhooks/gmail-pubsub`, `POST /api/connectors/google/disconnect`
  - Consulting KG Query & Feedback: `POST /api/circle/ask`, `GET /api/circle/overview`, `GET /api/circle/topic/{topic_id}/best`, `GET /api/circle/person/{person_id}`, `POST /api/circle/person/{person_id}/topic/{topic_id}/dispute`
  - KG Builder & Recompute Job: Kafka `ingestion-events` consumer (`consumer_name="wi_consulting_kg"`), `POST /internal/jobs/kg-build/recompute/{user_id}`, `GET /internal/jobs/kg-build/{job_id}`
- **Models & Infra**: Hosted distilled router (`DeBERTa-v3-small` ONNX), hosted distilled claim extractor SLM (`Qwen2.5-1.5B-Instruct` quantized/vLLM), Postgres, Neo4j, and Redpanda/Kafka.
