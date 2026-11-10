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
