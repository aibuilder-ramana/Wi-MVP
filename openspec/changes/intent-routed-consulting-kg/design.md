# Design

## Context

See `proposal.md` for motivation. Inspecting [Wi-MVP](https://github.com/aibuilder-ramana/Wi-MVP) shows how live user email flows today and the exact gaps `Wi` fills:

1. **How user-connected email already works in `Wi-MVP` (`wi_connectors`)**:
   - A user connects Google OAuth (`/api/connectors/google/connect` -> `/auth/callback`), which registers a Gmail Pub/Sub watch (`POST /push/gmail/watch/{user_id}`) and queues an initial catch-up sync (`GmailConnector`), followed by incremental `history.list` syncs on every push notification.
   - `GmailProcessor` (`wi_connectors/wi_google/processor.py`) already strips quoted replies (`_strip_quoted_content`), cleans boilerplate, writes an IDs-only `IngestionDocument`, and emits an `IngestionEvent` onto Kafka (`ingestion-events`). Once relayed to Kafka, `IngestionEvent.content` and `event_metadata` are cleared to `NULL` in Postgres so raw mailbox bodies are never stored long-term.
   - **Connector gap found in `Wi-MVP`**: `GmailProcessor` formats `Cc:` into text headers yet omits `'cc'`, `'in_reply_to'`, and `'is_automated'` from `event_metadata`. Adding those structured fields lets downstream proximity math distinguish `1:1` threads from 30-person CC blasts cleanly.
2. **Where the KG Builder job was missing**:
   - `wi_rag` consumes `ingestion-events` to build a *personal-facts* Graphiti graph (4–5 frontier LLM calls per email), while `wi_personfinder/ingestion_consumer.py` is an unimplemented `TODO` stub and `wi_common/db/models/expertise.py` relies on hardcoded demo rows (`seed_demo_roster.py`).
   - Meanwhile, the read-side schema (`expertise_*` tables) and deterministic SQL ranker (`wi_web_service/circle/ranking.py`) already exist and are well-designed.

## Goals / Non-Goals

**Goals:**
- **Connected-mailbox first**: Build and continuously update each user's Consulting KG (`proximity_score` + `expertise_score`) directly from their connected Gmail/email `ingestion-events` stream.
- **Hosted low-latency Intent & Criticality Router (`POST /v1/route`)**: Separate `critical` turns (writes, financial execution, security/medical/legal emergencies) from `consulting_question` and `standard_question` in `<20ms` on CPU with deterministic safety overrides.
- **Zero frontier-LLM email mining at runtime**: Combine deterministic header/thread topology math (for **Proximity**) with a **knowledge-distilled SLM** (`1.5B–3B`) + verbatim quote verification (for **Expertise**).
- **Pluggable POC & CI evaluation**: Isolate Enron solely as a `FakeConnector` replay & distillation dataset (`poc/enron/`) that feeds the exact production `IngestionEvent` schema for POC demos and TDD gates.

**Non-Goals:**
- Storing full raw user emails permanently in Postgres (only contact metadata, interaction counters, and short verified evidence spans are persisted, honoring `Wi-MVP`'s ephemeral body design).
- Automatically messaging or emailing recommended contacts on the user's behalf.
- Routing critical, medical, legal-deadline, security, or external write-action turns to peer consulting.

## End-to-End Architecture & API Integration Map

```text
  [1. INGESTION & KG BUILDER PATH (Connected User Mailbox -> Consulting KG)]

  User connects Gmail / Email OAuth (wi_web_service -> wi_connectors)
        |  (initial catch-up sync + live Gmail Pub/Sub push)
        v
  wi_connectors (GmailProcessor v3)
    - strips quoted replies & boilerplate
    - emits structured metadata: sender, to[], cc[], thread_id, in_reply_to, is_automated
        |
        v  Kafka topic: `ingestion-events` (keyed by user_id)
  wi_consulting_kg consumer + scheduled decay job
    |-- Stage A (Deterministic, 0 LLM):
    |     ego/bot filter -> thread intimacy + reciprocity + recency -> User Proximity Score
    |-- Stage B (Knowledge-Distilled SLM 1.5B, JSON schema + exact-quote check):
    |     authored body -> (topic, role: advisor|practitioner|peer_endorsed|seeker, quote)
    |     -> thread-deduped rollup + shrinkage -> Person-Topic Expertise Score
    v
  Dual Store per user_id:
    - Postgres: expertise_topics, expertise_persons, expertise_source_objects (spans/meta),
                expertise_claims, expertise_claim_evidence, expertise_person_topic_scores
    - Neo4j:    (:User)-[:INTERACTED_WITH {proximity}]->(:Person)-[:CO_PARTICIPATED]->(:Person),
                (:Person)-[:HAS_EXPERTISE {score, confidence}]->(:Topic)

  (Offline POC / Test Adapter: `poc/enron_replay.py` -> emits identical `IngestionEvent`s)

  -------------------------------------------------------------------------------------

  [2. ONLINE QUERY & ROUTING PATH (WhatsApp / Web API)]

  Inbound User Message (WhatsApp webhook in `wi_super_root` OR Web UI in `wi_web_service`)
        |
        v
  wi_router: POST /v1/route
    1. Deterministic safety pre-rules (write actions, transfers, security/medical/legal)
    2. Hosted Distilled Classifier (ONNX DeBERTa-v3-small)
    3. Asymmetric critical floor (P(critical) >= 0.30 -> critical) & confidence gate
        |
        +---> [label == "critical"] ------------> `wi_super_root` Critical Agent Path
        |                                         (explicit draft/confirm/cancel gates;
        |                                          NEVER routed to peer consulting)
        |
        +---> [label == "standard_question"] ---> `wi_rag` Personal Knowledge / Search Path
        |
        +---> [label == "consulting_question"] -> Consulting KG Service (`/api/circle/ask`
                                                  & `wi_super_root` consulting responder)
                                                  Resolves user's topics -> SQL + Neo4j
                                                  proximity*expertise rank -> returns top
                                                  contacts + verbatim email evidence
```

### API Integration Points Across `Wi`

| Service | Endpoint / Integration Hook | Exact Responsibility |
|---|---|---|
| `wi_router` (mounted in `llm_gateway` or `:8005`) | `POST /v1/route` | Classifies `{user_id, message, conversation_summary?}` -> `{label, is_critical, critical_reason, confidence, scores, target_pipeline, model_version, policy_version}`. |
| `wi_connectors` | `POST /push/gmail/watch/{user_id}`, `POST /webhooks/gmail-pubsub` | Existing Gmail OAuth connect + Pub/Sub incremental sync, enriched to emit `to[]`, `cc[]`, `in_reply_to`, and `is_automated` in `IngestionEvent.event_metadata`. |
| `wi_consulting_kg` | Kafka consumer (`wi_consulting_kg`) + `POST /internal/jobs/kg-build/recompute/{user_id}` + `GET /internal/jobs/kg-build/{job_id}` | Consumes live `ingestion-events` per user to update proximity & expertise incrementally; internal endpoint runs periodic time-decay score refreshes (e.g., nightly cron) without re-calling Gmail or the SLM. |
| `wi_super_root` | `agent/pipeline.py` (`_answer_via_agent` entry) & `agent/tools/personfinder_tool.py` | Calls `POST /v1/route` before spinning up the general ReAct loop: `consulting_question` queries the Consulting KG directly (and backs `find_people` when invoked mid-conversation); `critical` enforces confirmation-gated tools. |
| `wi_web_service` | `POST /api/circle/ask`, `GET /api/circle/overview`, `GET /api/circle/topic/{topic_id}/best`, `GET /api/circle/person/{person_id}`, `POST /api/circle/person/{person_id}/topic/{topic_id}/dispute` | Synchronous JSON API for web/app clients. `POST /api/circle/ask` calls `wi_router` first (refusing critical turns with a structured `critical_escalation` payload) and otherwise returns ranked contacts, proximity/expertise breakdown, 2-hop warm-intro paths, and exact quote evidence. |
| `wi_web_service` + `wi_super_root` | `DELETE /api/me` -> `DELETE /internal/users/{user_id}` | Extends `delete_account_everywhere` to wipe the user's Consulting KG nodes/edges in Neo4j alongside Postgres `ON DELETE CASCADE`. |

## Decisions

### Decision 1: Hosted Distilled Encoder + Deterministic Safety Envelope for `POST /v1/route`
- **Choice**: Host a quantized ONNX `DeBERTa-v3-small` classifier (`<15ms` CPU inference) distilled from teacher-labeled assistant + consulting + critical turns, wrapped in deterministic pre/post guardrails and SHA-256 manifest verification.
- **Why**: Every inbound WhatsApp and `/api/circle/ask` turn hits the router synchronously; a local encoder avoids 500ms+ LLM latency and API cost while deterministic pre-rules guarantee external write actions (`send email`, `book meeting`, `wire money`) and emergencies never leak into peer recommendations.

### Decision 2: Deterministic Stage A (Proximity) + Knowledge-Distilled SLM Stage B (Expertise)
- **Choice**:
  - **Stage A (No model)**: Compute proximity strictly from structured email headers and thread participation (`From`, `To`, `Cc`, `thread_id`, `internal_date`). LLMs are neither needed nor reliable for counting decay-weighted interaction graphs.
  - **Stage B (Knowledge-Distilled `Qwen2.5-1.5B-Instruct`)**: A compact student SLM fine-tuned via LoRA knowledge distillation (using Enron + synthetic multi-domain email threads offline) extracts structured JSON claims `{topic_label, category, claim_role, target_person_hint, confidence, evidence_quote}` from quote-stripped human emails (`not is_automated` and `len(authored_body) >= 40`). Python code verifies `evidence_quote in authored_body` verbatim before storing.
- **Why**: Gives near-frontier claim extraction quality (including implicit practitioner statements and `"talk to Priya"` peer endorsements) at a fraction of a cent per thousand user emails, completely self-hosted.

### Decision 3: Proximity & Expertise Scoring Math
- **User Proximity Score (`proximity_score` in `[0, 1]`)** for user `u` and contact `p` at time `T`:
  - Per message `m` with recipient count `R_m = |To| + |Cc|`:
    - Intimacy weight: `w_intimacy(R_m) = 1.0 / log2(1 + max(1, R_m))` (`1:1` = `1.0`, 31 recipients = `0.20`).
    - Recency decay: `w_recency(d_m) = exp(-ln(2) * d_m / 90.0)` (90-day half-life).
  - Weighted volume `S_vol = min(1.0, log1p(sum_m w_intimacy * w_recency) / log1p(15.0))`.
  - Reciprocity `S_recip = (2 * min(n_sent, n_received)) / max(1, n_sent + n_received)` if `n_sent > 0 and n_received > 0` else `0.15`.
  - Latest contact recency `S_recent = exp(-ln(2) * days_since_last / 120.0)`.
  - Mutual co-participants `S_mutual = min(1.0, |co_participants(u, p)| / 10.0)` (from threads with `<= 10` humans).
  - `proximity_score = 0.40 * S_vol + 0.25 * S_recip + 0.20 * S_recent + 0.15 * S_mutual`.
- **Person-Topic Expertise Score (`expertise_score` & `confidence` in `[0, 1]`)** for `(p, topic)`:
  - Role weights: `advisor = 1.0`, `peer_endorsed = 0.90`, `practitioner = 0.75`, `seeker = 0.0`.
  - Per-thread max claim value `V_th = max_{c in th} (role_weight(c) * c.confidence * exp(-ln(2) * age_days(c) / 180.0))` so one noisy thread cannot inflate expertise.
  - Across `N` distinct threads: `Q = mean(top_k(V_th, k=5))`, `source_diversity_score = min(1.0, log1p(N) / log1p(5.0))`, `confidence = (N / (N + 2.0)) * mean_confidence`.
  - `expertise_score = clamp(0.65 * Q + 0.20 * source_diversity_score + 0.15 * latest_claim_recency, 0.0, 1.0) * (N / (N + 1.5))`.

### Decision 4: Storage Privacy & Incremental State
- **Choice**: Store lightweight per-person interaction aggregates (`sent_count`, `received_count`, `decayed_volume`, `last_interaction_at`) so incremental events update proximity in `O(1)` without keeping full raw emails, and store only the verified quote snippet (capped at `<= 300` chars) + Gmail `message_id`/`thread_id` reference on `ExpertiseSourceObject` / `ExpertiseClaimEvidence`.
- **Why**: Preserves `Wi-MVP`'s Gmail data-handling policy (no permanent full-body mirror in Postgres) while still supporting exact-quote evidence display and fast nightly time-decay recomputation.

## Risks / Trade-offs

- **[Cold-start when a user first connects Gmail]** → Initial `INGESTION_GMAIL_CATCHUP_DAYS` (configurable, e.g., 30–90 days for Consulting KG catch-up) processes asynchronously via `ingestion-events`; `/api/circle/ask` returns explicit `status: "building" | "no_data"` until initial claims land.
- **[Topic drift across incremental emails]** → Resolve newly extracted topic labels against the user's existing `ExpertiseTopic` rows by normalized alias + embedding cosine similarity (`>= 0.82`) before minting a new topic row.
- **[Under-triaging a critical request]** → Pre-model deterministic rules + `P(critical) >= 0.30` override + fail-closed fallback away from `consulting_kg`.

## Rollout Plan

1. Stand up core schemas, production `IngestionEvent` processor contract, Consulting KG builder, Router service, and API routes in `Wi` with unit + integration tests.
2. Use the Enron `FakeConnector` POC harness (`poc/enron/`) to distill initial SLM/router checkpoints and prove end-to-end metrics before switching on live Google OAuth traffic behind `FEATURE_INTENT_ROUTER_ENABLED` and `FEATURE_CONSULTING_KG_ENABLED`.
