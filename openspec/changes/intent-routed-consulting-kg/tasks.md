# Tasks

## 1. `Wi` Codebase Foundation, Schemas & Privacy-Safe Persistence

- [ ] 1.1 Initialize the standalone `Wi` Python workspace (`pyproject.toml`, `docker-compose.yml` for Postgres + Neo4j + Redpanda, `.env.example`, and packages `wi_common`, `wi_connectors`, `wi_router`, `wi_consulting_kg`, `wi_web_service`, `wi_super_root`) and verify `pytest --collect-only` succeeds.
- [ ] 1.2 Implement `wi_common` SQLAlchemy models + Alembic migration for `users`, `google_connections`, `ingestion_events` / `ingestion_event_cursors`, `expertise_*` tables (including compact per-contact interaction counters and snippet-only evidence spans), and `kg_build_jobs` with a disposable-test-DB guard; verify `pytest tests/common/test_models_and_schema_guard.py` passes.

## 2. Connected User Mailbox Ingestion Contract (`wi_connectors`, TDD)

- [ ] 2.1 Write unit tests first and implement `GmailProcessor` header/recipient normalization (`sender`, `to[]`, `cc[]`, `message_id`, `thread_id`, `in_reply_to`, `internal_date`, `is_automated` detection) plus deterministic reply-quote stripping; verify `pytest tests/connectors/test_gmail_processor_contract.py` confirms `cc` arrays are preserved, automated/list emails set `is_automated=True`, and quoted reply blocks are stripped.
- [ ] 2.2 Implement the `ingestion-events` outbox emitter, independent per-consumer cursor loop (`consumer_name="wi_consulting_kg"`), and pluggable `FakeConnector` replay adapter (`wi_connectors/replay.py`) with `wi_connectors/README.md` docs; verify `pytest tests/connectors/test_event_cursor_and_replay.py` confirms live events and replayed events emit identical schemas and clear ephemeral Postgres content after relay.

## 3. Consulting KG Builder & Proximity/Expertise Scoring Job (`wi_consulting_kg`, TDD)

- [ ] 3.1 Write failing invariant tests first and implement Stage A deterministic proximity calculator (`wi_consulting_kg/proximity.py`: multi-alias self-exclusion, bot filtering, `1:1` vs mass-CC intimacy weight, 90-day half-life decay, two-way reciprocity, and co-participant `known_person_ids`); verify `pytest tests/consulting_kg/test_proximity_scoring.py` passes all `[0, 1]` bounds and ordering scenarios.
- [ ] 3.2 Write failing tests first and implement Stage B knowledge-distilled SLM extractor client, strict JSON schema & verbatim substring quote validator, peer-referral target linker, and embedding/alias topic deduplicator (`wi_consulting_kg/extractor.py` & `wi_consulting_kg/topics.py`); verify `pytest tests/consulting_kg/test_slm_claim_extractor.py` rejects paraphrased/hallucinated quotes and credits `peer_endorsed` contacts accurately.
- [ ] 3.3 Write failing tests first and implement the thread-deduplicated expertise rollup (`advisor` / `peer_endorsed` / `practitioner` vs `seeker=0`, diversity, shrinkage) plus idempotent Neo4j + Postgres persistence and time-decay recompute job (`wi_consulting_kg/rollup.py` & `wi_consulting_kg/service.py`); verify `pytest tests/consulting_kg/test_expertise_rollup_and_idempotency.py` confirms answerers beat seekers, duplicate Kafka redeliveries are no-ops, and user `circle_override` / `disputed` states survive recomputation.
- [ ] 3.4 Expose `wi_consulting_kg`'s live Kafka consumer loop and internal operational endpoints (`POST /internal/jobs/kg-build/recompute/{user_id}`, `GET /internal/jobs/kg-build/{job_id}`) with `wi_consulting_kg/README.md`; verify `pytest tests/consulting_kg/test_consumer_and_recompute_api.py` passes.

## 4. Hosted Intent & Criticality Router (`wi_router`, TDD)

- [ ] 4.1 Write unit tests first and implement deterministic critical pre-rules (`external_write_action`, `financial_transfer`, `security_incident`, `medical_emergency`, `legal_deadline`) and post-model asymmetric threshold / fail-closed fallback policy (`wi_router/policy.py`); verify `pytest tests/router/test_router_safety_policy.py` proves polite write commands and emergencies always return `critical` and never route to `consulting_kg`.
- [ ] 4.2 Implement the hosted ONNX distilled classifier wrapper with startup SHA-256 manifest verification and temperature-scaled probabilities (`wi_router/classifier.py`); verify `pytest tests/router/test_classifier_manifest.py` refuses corrupted manifests at startup and runs inference within latency bounds.
- [ ] 4.3 Expose `POST /v1/route` and `GET /health` (`wi_router/app.py`) with `wi_router/README.md` contract docs; verify `pytest tests/router/test_route_endpoint.py` checks `model_version`, `policy_version`, `target_pipeline`, and degraded-mode fallback when the model errors.

## 5. API Integration Across `wi_web_service` & `wi_super_root` (TDD)

- [ ] 5.1 Write tests first and implement tenant-isolated topic resolution (with lexical alias fallback), combined proximity + expertise SQL ranking, Neo4j 2-hop mutual-connector lookup, dispute filtering, and account-deletion graph purge (`wi_web_service/circle/ranking.py` & `delete_user_kg`); verify `pytest tests/circle/test_ranking_isolation_and_deletion.py` passes.
- [ ] 5.2 Wire `POST /api/circle/ask`, `GET /api/circle/overview`, `GET /api/circle/topic/{topic_id}/best`, `GET /api/circle/person/{person_id}`, and `POST /api/circle/person/{person_id}/topic/{topic_id}/dispute` in `wi_web_service`, calling `POST /v1/route` at `/api/circle/ask` entry so critical turns return a structured `critical_escalation` response instead of peer matches; verify `pytest tests/circle/test_circle_http_api.py` passes.
- [ ] 5.3 Wire the feature-flagged pre-agent router hook into `wi_super_root/pipeline.py` (`FEATURE_INTENT_ROUTER_ENABLED`, `FEATURE_CONSULTING_KG_ENABLED`) and connect `find_people` to the Consulting KG service, documented in `docs/API_INTEGRATION.md`; verify `pytest tests/super_root/test_intent_routed_agent.py` confirms `critical` turns enforce confirmation gates, `consulting_question` returns grounded peer recommendations, and `standard_question` routes to personal RAG.

## 6. Offline Distillation & Enron POC Validation Harness (`poc/enron/`)

- [ ] 6.1 Implement the optional POC Enron mailbox-to-`FakeConnector` replay script and teacher-to-SLM distillation dataset builder (`poc/enron/replay.py`, `poc/distill/build_dataset.py`, `poc/README.md`) with thread-disjoint splits and exact-quote filtering; verify `pytest tests/poc/test_enron_poc_pipeline.py` replays a sample custodian mailbox through the unmodified production `wi_consulting_kg` consumer and passes critical-recall (`>= 0.98`) and consulting ranking (`NDCG@5`) gates.

## Workflow follow-up

- Review artifacts and run `/opsx-apply` when ready to begin TDD implementation in `Wi`.
- Archive `intent-routed-consulting-kg` via `/opsx-archive` once all verification suites pass.
