# Production data access log

Every direct access to production data outside the application (`railway ssh`,
SQL, the Railway console). One line each. See POLICIES.md §1.

| Date (UTC) | Who | Why | What |
|---|---|---|---|
| 2026-11-09 | Engineer (via Claude Code) | Debug a missing nudge | Read `nudge_preferences` / `deadline_suggestions` for one test account; set `opted_in_at` and timezone on that account |
| 2026-11-09 | Engineer (via Claude Code) | Test-number deletion requested by owner | Stopped the Gmail watch and deleted all data for +91…2536 (storage objects and all rows) |
| 2026-11-10 | Engineer (via Claude Code) | Test-number deletion requested by owner | Deleted all data for +91…2536 again |
| 2026-11-10 | Engineer (via Claude Code) | Debug a missing nudge | Read the intake outcome for one test event |
| 2026-11-10 | Engineer (via Claude Code) | Retention planning | Counted Gmail documents by age (counts only) |
| 2026-11-10 | Engineer (via Claude Code) | Deploy "no stored email content" (migration c5f2a7e9d1b3), phase A | Added `ingestion_events.content` / `event_metadata`, made `content_location` nullable (additive) |
| 2026-11-10 | Engineer (via Claude Code), approved by owner | Same migration, phase B | Dropped `content_location` from 3 tables; stripped 572 Gmail `doc_metadata` rows to ids; set alembic to `c5f2a7e9d1b3` |
| 2026-11-10 | Engineer (via Claude Code), approved by owner | Retention | Set Kafka `ingestion-events` retention to 24h (`retention.ms=86400000`, `segment.ms=3600000`) |
| 2026-11-10 | Engineer (via Claude Code), approved by owner | Deploy Wi Expert | Ran migration `e7a3b9c2f4d6`: created `expert_recommendations`, dropped `social_match_candidates` (43 expired mock Wi Social matches) |
| 2026-11-10 | Engineer (via Claude Code), approved by owner | Post-deploy health check | Read today's counts only: nudges intake outcomes, suggestion statuses, nudge occurrence states, expert rows, alembic version |
| 2026-11-11 | Engineer (via Claude Code), requested by owner | Test-number deletion | +91…2536: revoked Google and stopped the Gmail watch; deleted the user row (cascading to every user-linked table), its LangGraph threads and its Neo4j graph (170 nodes), by direct SQL/Cypher because the live super-root was missing the deletion endpoint |
| 2026-11-11 | Engineer (via Claude Code), requested by owner | Test-number deletion | +91…2536 again (re-signed up 16:00 UTC, no Google connection): user row, threads and graph deleted, verified 0 rows left |
| 2026-11-11 | Engineer (via Claude Code), requested by owner | Test-number deletion | +91…2536 a third time (re-signed up 16:08 UTC, gorspeed06 Gmail connected): full account deletion via the application path (watch stopped, Google revoked, threads, graph and user row deleted), verified 0 rows and 0 graph nodes left |
| 2026-11-11 | Engineer (via Claude Code), approved by owner | Restore production | Redeployed wi-super-root, wi-web-service and wi-nudges-worker from main after an old-code deploy (20:25 UTC 11-10) broke nudges and reopened removed endpoints |
| 2026-11-12 | Engineer (via Claude Code), requested by owner | Test-number deletion | +91…2536 (re-signed up 09:02 UTC, gorspeed06 Gmail connected): full account deletion via the application path (watch stopped, Google revoked, threads, graph and user row deleted), verified 0 rows and 0 graph nodes left |
| 2026-11-12 | Engineer (via Claude Code), approved by owner | Retention | Set Kafka `ingestion-events` retention to 1 hour (`retention.ms=3600000`, `segment.ms=600000`; was 24h): every email is gone from the queue within 2 hours |
| 2026-11-12 | Engineer (via Claude Code), requested by owner | Test-number deletion | +91…2536 again (re-signed up 09:22 UTC, Gmail connected): full account deletion via the application path, verified 0 rows and 0 graph nodes left |
| 2026-11-16 | Engineer (via Claude Code), requested by owner | Test-number deletion | +91…2536: full account deletion via the application path (`make delete-account`), 1 account deleted, verified nothing left |
| 2026-11-16 | Engineer (via Claude Code), requested by owner | Test-number deletion | +91…2536 again (re-signed up): full account deletion via `make delete-account`, 1 account deleted, verified nothing left |
| 2026-11-16 | Engineer (via Claude Code), requested by owner | Test-number deletion | +91…2536 a third time today (re-signed up): full account deletion via `make delete-account`, 1 account deleted, verified nothing left |
| 2026-11-16 | Engineer (via Claude Code), requested by owner | Test-number deletion | +91…2536 a fourth time today (re-signed up): full account deletion via `make delete-account` |
