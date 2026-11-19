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
| 2026-11-17 | Engineer (via Claude Code), requested by owner | Test-number deletion | +91…2536 (re-signed up): full account deletion via `make delete-account` |
| 2026-11-17 | Engineer (via Claude Code), approved by owner | Deploy PR #86 (LinkedIn on users, stored time zone) | Ran migrations `a8c4e2f6b1d9` (create `email_triage`) and `b3d7f1c9e2a4` (LinkedIn columns on `users`; copied 2 `user_linkedin_profiles` rows, verified 2 after; dropped the old table) in one transaction via `railway ssh` into wi-super-root; then deployed all five services from main `596e80d` |
| 2026-11-18 | Engineer (via Claude Code), approved by owner | Deploy PR #88 (one time zone on users) | Ran migration `c5e9a2d4f7b1` in one transaction via `railway ssh` into wi-super-root: added `users.timezone`/`timezone_source`, filled 14 of 32 accounts (3 user-chosen, 11 from phone code, 18 left empty), removed the `timezone` keys from `users.preferences`, dropped `nudge_preferences.timezone`/`timezone_source`; read back the zone for +91…2536; then deployed all five services from main `575c3d4` |
| 2026-11-19 | Engineer (via Claude Code), approved by owner | Deploy Swiggy food ordering (PR #101/#104) | Read-only via `railway ssh` into wi-super-root: alembic version (`d8a1f3c7b562`) and whether `swiggy_connections` exists (yes). The migration had already been applied by a teammate during the first live Swiggy test (see PR #105); nothing written |
| 2026-11-20 | Engineer (via Claude Code), approved by owner | Deploy PR #134 (server-side sign-out, CASA prep) | Ran migration `e4b7c1a9d2f3` in one transaction via `railway ssh` into wi-super-root: added nullable `users.sessions_revoked_at` (no data changed); moved alembic from `d8a1f3c7b562` to `e4b7c1a9d2f3`; then deployed all five services from main `25f0034` |
