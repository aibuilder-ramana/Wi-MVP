# Nudges — production test and rollback plan

Test the uncommitted Phase 1 build on production Railway, with a way back at every step. After it passes
you raise the PR. Companion docs: [NUDGES_RUNBOOK.md](NUDGES_RUNBOOK.md) (what each switch does) and
[NUDGES_PHASE1_DESIGN.md](NUDGES_PHASE1_DESIGN.md).

## Status log

| When | What | Result |
|---|---|---|
| 2026-10-29 20:21 EDT | **Phase 1 done**: `railway up --service wi-super-root` of the uncommitted working tree, every `FEATURE_NUDGES_*` variable unset (dark). | Build succeeded; new deployment **`f64ba359-0fec-49c6-a5f2-1390aecd5142`**: `SUCCESS`, container started cleanly (`checkpointer initialized`, `Application startup complete`), no `ERROR` lines. Other services untouched. |
| — | **Rollback target** if anything looks wrong: **`d1631b76-808d-4073-bfd3-57dc78147182`** (the deployment that was live before) — dashboard → `wi-super-root` → Deployments → ⋯ → Rollback. | |
| 2026-10-29 | **Step 0.3 baseline: NOT `a48f18e9a9bd`.** Production `alembic_version` is **`997d258a6a7a`** (origin/main, Gourav Singal: `drop_short_links` 265fdf60d6d8 → `drop_endpoint_check_events` 997d258a6a7a; `drop_oauth_events` 1f6be6daa45d is *not* applied yet). | **Do not run `nudges-migration-up.sql`** (its stamp `WHERE version_num='a48f18e9a9bd'` matches nothing). Use `~/Downloads/nudges-tables-only-up.sql` (same 10 tables, no stamp, leaves `alembic_version` alone). Before the PR: merge origin/main and re-point `c3e5a7b9d104` at `1f6be6daa45d`. origin/main also moved `meta_webhook.py`/`_pending_actions.py`/`meta_tool.py` etc. (agent/ reorg), so the PR will conflict. No `UndefinedTable` errors in the live `wi-super-root` logs after the dark deploy. |
| 2026-10-29 ~22:55 EDT | **Phase 2 done (by the user, dashboard Data → Query)**: `nudges-tables-only-up.sql`. The dashboard Query box keeps one connection, so the `BEGIN`/`COMMIT` script left it "transaction aborted" until `ROLLBACK;`. | Verified afterwards: 10 tables, **24** indexes, no `idle in transaction` sessions. `alembic_version` left at `997d258a6a7a` on purpose. `nudges-tables-only-up-rerunnable.sql` (no BEGIN/COMMIT, `IF NOT EXISTS`) is the safe variant for the Query box. |
| 2026-10-29 22:59 EDT | **Phase 3 done**: `railway add --service wi-nudges-worker` (reference variables, `NUDGES_TEMPLATES_APPROVED=false`) then `railway up`. | Deployment `57f36823-482e-4b83-a956-85165b7dba67` SUCCESS; heartbeat every minute, `claimed=0 sent=0`, no errors. Region/restart policy left at the Railway defaults (not verified against the plan's `ams`). |
| 2026-10-29 23:02 EDT | **Phase 4a**: `FEATURE_NUDGES_PLUMBING_ENABLED=true` on `wi-super-root` → deployment `d0365424…`. | Clean start, no errors. |
| 2026-10-29 23:04 EDT | **Phase 4b**: `FEATURE_NUDGES_PHONE_ALLOWLIST=16509247693` + `FEATURE_NUDGES_ENABLED=true` in one command → deployment **`fb05ad12-af0b-48de-9365-62b7a2d16d37`** (live). | Clean start, no errors. Test script T1–T14 is next. |
| 2026-10-29 23:52 EDT | **Routing fix deployed** → `wi-super-root` deployment **`d77d36d2-9b05-47b9-aafb-7c5c41939359`** (live). During T1–T3 "what reminders do I have" came back as "nothing waiting on a yes or no": button taps never enter the agent's thread, so it still ended on the answered permission question and gpt-4o sent the next message as `confirm`/`decline` (measured: 3 of 6 with the original prompt). Fix = write the tap's reply into the thread (`graph.record_assistant_message`, called from `_handle_nudge_tap`) + a list-question guard in `wi_nudges.commands.dispatch` + one prompt sentence. | With the tap recorded: 78/78 correct against real gpt-4o across list/cancel/snooze/done phrasings. Clean start, no errors, worker heartbeat normal. Rollback target if needed: `fb05ad12-af0b-48de-9365-62b7a2d16d37`. |
| 2026-10-30 | **Snooze no longer moved by quiet hours** (found in T4: "In 1 hour" at 11:59 PM was pushed to 8 AM). `apply_snooze` honours the time exactly, button or typed. Derived times from other sources keep the 10 PM–8 AM rule (none can trigger it in Phase 1: defaults are 9 AM/3 PM/6 PM). | **Deployed** → `wi-super-root` deployment **`6a763592-c549-4dcd-8bda-7359f63e2207`** (00:04 EDT, live), clean start, no errors; 427 tests pass. Rollback target: `d77d36d2-9b05-47b9-aafb-7c5c41939359`. |
| 2026-10-30 | **PR prepared** (`feat/nudges-phase1`, rebased on origin/main `3b45712`). The migration's parent is now `1f6be6daa45d` (single head). **Production already has the 10 tables** (applied by hand, no version stamp), and `alembic_version` is `997d258a6a7a`. After `1f6be6daa45d` (drop oauth_events) is applied, record this migration with `UPDATE alembic_version SET version_num='c3e5a7b9d104' WHERE version_num='1f6be6daa45d';` - do not run it as an upgrade. | |
| 2026-10-30 11:38 EDT | **Second number added to the allowlist** (`FEATURE_NUDGES_PHONE_ALLOWLIST` now lists two numbers) → `wi-super-root` deployment **`14f01e27-cfd4-480d-8f2e-5eba71d49830`** (variable redeploy of the same build as `6a763592…`; the rebased branch was NOT uploaded - it carries the agent/ reorg and the oauth change, which needs migration `1f6be6daa45d` first). | Clean start, no errors. Rollback target: `6a763592-c549-4dcd-8bda-7359f63e2207`. |
| — | Not done by me (production reads/writes are blocked for me): step 0.3 baseline check, step 0.4 live-vs-main comparison, the migration, the worker service, enabling the flags, and the WhatsApp-side verification below. | Phases 2-4 and the test script are yours. |

Nothing was committed or pushed to GitHub. The deployed code is the working tree as it was at upload; only docs
changed after.

## 0. What I found about your production setup

Read-only inspection of the Railway project (`wi-platform`):

| Fact | Consequence |
|---|---|
| One environment only: `production`. Services: `wi-super-root`, `wi-web-service`, `wi-connectors` (+2 crons), `llm-gateway`, `Postgres`, `minio`. | There is no staging. The test is in production, so exposure is controlled by flags, and the *webhook* change (below) is the part flags cannot protect. |
| Deployments carry no repo/commit metadata, so they were `railway up` uploads from a working tree, not GitHub auto-deploys. | `railway up` of an uncommitted tree is exactly how you already deploy. **Merging the PR deploys nothing**; someone must `railway up` afterwards. |
| `wi-super-root` builds `wi_super_root/Dockerfile`, **no healthcheck**, restart policy `ON_FAILURE` (10 tries), 15 s overlap. | Railway can't tell a *logically* broken build from a good one — a build that starts and misbehaves still replaces the old one. Rollback must be manual and quick; the plan checks health by hand. |
| Live `wi-super-root` deployment is `d1631b76-808d-4073-bfd3-57dc78147182` (2026-10-28 17:09). Last commit on `main` is 2026-10-27 00:18. | The live image is **newer than main**. Variable changes also create deployments, so it is probably the same code — but you must confirm (step 0.4) before trusting "rebuild from main" as a rollback. |
| Migrations run by hand (no auto-migrate on start). | The migration is its own step, as plain reviewable SQL. |
| `.env.bak.1789273727` in the repo root is **not** git-ignored. | `railway up` would have uploaded it. I added a `.railwayignore`. |

**Flag protection.** `FEATURE_NUDGES_PLUMBING_ENABLED` is a master switch for everything this build adds to paths
every user passes through (durable message dedupe, delivery-status handling, 24-hour-window tracking, nudge taps,
reminder questions in the "yes" arbitration). **With it off — the default — the build is behaviour-neutral:** the
webhook and pipeline run the pre-Nudges code, the agent has the original 12 tools and the original prompt
(fingerprinted by a test), and the new tables are never touched. Only an allowlisted number is ever given the
`manage_reminders` tool. So the plan deploys **dark** first, then turns things on in small steps.

## 1. Rollback ladder (fastest first — each works on its own)

| # | Action | Takes effect | Stops |
|---|---|---|---|
| L0a | `railway variable set FEATURE_NUDGES_ENABLED=false --service wi-super-root` | ~1 min (redeploy) | New reminders (and the reminder tool for everyone). Existing reminders still deliver; taps still work. |
| L0b | `railway variable set FEATURE_NUDGES_PLUMBING_ENABLED=false --service wi-super-root` | ~1 min (redeploy) | **Everything dark**: the webhook and agent go back to the pre-Nudges behaviour for all users. Taps/statuses stop being handled, so also do L1 or L2 so the worker doesn't keep sending reminders whose buttons are now dead. |
| L1 | Pause delivery in SQL (below) | next poll, seconds, no deploy | All outbound reminder sends. Nothing is dropped. |
| L2 | `railway down --service wi-nudges-worker --yes` | seconds | The worker entirely. |
| L3 | **Roll back `wi-super-root`**: dashboard → `wi-super-root` → Deployments → `d1631b76…` → ⋯ → **Rollback**. Fallback if that isn't offered: step 0.4's saved copy of the live code, or `railway up` from a clean `main` **only if step 0.4 showed live == main**. | build/boot time | The new webhook and tool. Also do L2 (the old webhook ignores template taps and statuses). |
| L4 | Leave the new tables in place. They are additive and ignored by old code. | — | Run `~/Downloads/nudges-migration-down.sql` only if you want them gone; it **deletes reminder data**. |

L1:
```sql
INSERT INTO nudge_runtime_flags (key, bool_value) VALUES ('delivery_paused', true)
ON CONFLICT (key) DO UPDATE SET bool_value = true, updated_at = now();
-- resume:
UPDATE nudge_runtime_flags SET bool_value = false, updated_at = now() WHERE key = 'delivery_paused';
```
Run with: `echo "<sql>" | railway connect Postgres`.

## 2. Phase 0 — pre-flight (nothing in production changes)

**0.1 Local tests.** `pytest wi_nudges wi_meta wi_super_root wi_personfinder wi_common` (database tests
skip without `NUDGES_TEST_DATABASE_URL`; the suite refuses to run destructive tests against anything that
doesn't look disposable).

**0.2 Freeze the tree.** Don't edit files between deploying and opening the PR, so what you tested is what is
reviewed. Optional fingerprint to compare later:
`git ls-files -co --exclude-standard -z | xargs -0 shasum | shasum`.

**0.3 Check the migration baseline — must print `a48f18e9a9bd`:**
```bash
echo "SELECT version_num FROM alembic_version;" | railway connect Postgres
```
If it prints anything else, **stop** and tell me: my SQL only moves `a48f18e9a9bd → c3e5a7b9d104`.

**0.4 Confirm live code == main.** (Production reads are blocked for me, and I could not test this script, so
read its output with care.) It compares SHA-256 hashes of the `.py` files running in production with `main` for
the three packages this build changes — text only, no files are copied out of production:
```bash
cd "/Users/swapna/Wi-MVP(ramana)/Wi-MVP" && mkdir -p ~/nudges-rollout
for pair in "app:wi_super_root" "wi_common:wi_common" "wi_meta:wi_meta"; do
  remote=${pair%%:*}; dir=${pair##*:}
  railway ssh --service wi-super-root -- sh -c "cd /$remote && find . -name '*.py' -not -path '*egg-info*' | sort | xargs sha256sum" \
    | tr -d '\r' > ~/nudges-rollout/live-$dir.sha
  mkdir -p ~/nudges-rollout/main-$dir && git archive main $dir | tar -x -C ~/nudges-rollout/main-$dir
  (cd ~/nudges-rollout/main-$dir/$dir && find . -name '*.py' -not -path '*egg-info*' | sort | xargs shasum -a 256) > ~/nudges-rollout/main-$dir.sha
  if diff -q ~/nudges-rollout/live-$dir.sha ~/nudges-rollout/main-$dir.sha >/dev/null; then echo "$dir: live == main"
  else echo "$dir: DIFFERS from main:"; diff ~/nudges-rollout/live-$dir.sha ~/nudges-rollout/main-$dir.sha | head; fi
done
```
All three say `live == main` → rebuilding from a clean `main` is an exact rollback. Any `DIFFERS` → production holds
code that isn't in git: **rollback must be the dashboard Rollback to `d1631b76…` (L3), never a rebuild from
main**, and tell me what differs. If `railway ssh` can't run the command, skip this step and treat the
dashboard Rollback as your only code rollback.

**0.5 Back up.** Postgres service → Backups (if available on your plan). The migration is additive, so this is
belt-and-braces. Save `SELECT * FROM alembic_version;` output.

**0.6 Baseline health.** `railway logs --service wi-super-root -n 100` shows no errors; note the current
`QueryEvent` success rate on the internal dashboard; send yourself one normal question and confirm a reply.

**0.7 Meta console.** Check the WhatsApp app's webhook subscription includes `messages` (delivery statuses
arrive on the same field).

### Handy check queries (ids and states only — never reminder text)

Run any of them with `echo "<sql>" | railway connect Postgres`.
```sql
SELECT id FROM users WHERE phone_number LIKE '%<your digits>';          -- your user id
SELECT state, channel, wamid IS NOT NULL AS has_wamid, wa_status, error_code
  FROM nudge_delivery_attempts ORDER BY created_at DESC LIMIT 5;        -- T2/T3: sent? delivered/read?
SELECT state, due_at, next_fire_at, fire_count, not_delivered, not_delivered_reason
  FROM nudge_occurrences WHERE user_id = '<your id>' ORDER BY due_at DESC LIMIT 5;
SELECT timezone, timezone_source, opted_in_at, opted_out_at, last_inbound_at
  FROM nudge_preferences WHERE user_id = '<your id>';
SELECT event, actor, before_state, after_state, created_at
  FROM nudge_audit_events WHERE user_id = '<your id>' ORDER BY created_at DESC LIMIT 15;
SELECT wamid, status, error_code, applied_at, received_at
  FROM nudge_status_events ORDER BY received_at DESC LIMIT 5;             -- any failed delivery status; applied_at set once matched
```

## 3. Phase 1 — deploy `wi-super-root` DARK (behaviour-neutral)

None of the `FEATURE_NUDGES_*` variables set on the service. From the repo root:
```bash
railway up --service wi-super-root --environment production --ci
```
This needs **no migration first** — dark, nothing reads the new tables. **Verify nothing changed (10 minutes):**
1. The build succeeded and `railway logs --service wi-super-root -n 100` shows a clean start, no `ERROR`.
2. A normal question from your number gets its normal reply with the typing indicator.
3. A demo-account message and a Social carousel tap still work.
4. `"remind me to call mom tomorrow"` behaves as it did **before** (no "reminders aren't available" message —
   the model doesn't know the tool exists).
5. No new log line types; `QueryEvent` success rate unchanged on the internal dashboard.

**Roll back (L3) if** the service crash-loops, a normal message gets no reply within ~30 s, or the success rate
drops. A *build failure* alone is safe — the old deployment keeps serving.

## 4. Phase 2 — migration (additive, atomic, reversible)

Only after step 0.3 printed `a48f18e9a9bd`:
```bash
railway connect Postgres < ~/Downloads/nudges-migration-up.sql
```
Expect `BEGIN`, ten `CREATE TABLE`, `CREATE INDEX…`, **`UPDATE 1`**, `COMMIT`. One transaction: any error means
nothing is applied. Verify:
```bash
echo "SELECT version_num FROM alembic_version; SELECT count(*) FROM information_schema.tables WHERE table_name LIKE 'nudge%' OR table_name='inbound_messages';" | railway connect Postgres
```
Expect `c3e5a7b9d104` and `10`. (`UPDATE 0` means the baseline wasn't what step 0.3 said — stop.) Regenerate the SQL
any time: `cd wi_common/db && alembic upgrade a48f18e9a9bd:c3e5a7b9d104 --sql`. No user impact: the dark build never
reads these tables.

## 5. Phase 3 — create and start the worker (no user impact)

```bash
railway add --service wi-nudges-worker
```
Dashboard → `wi-nudges-worker` → Variables (reference the web service's values instead of copying secrets):

| Variable | Value |
|---|---|
| `RAILWAY_DOCKERFILE_PATH` | `wi_consumers/wi_nudges/Dockerfile` |
| `DATABASE_URL` | `${{wi-super-root.DATABASE_URL}}` |
| `META_WHATSAPP_ACCESS_TOKEN` | `${{wi-super-root.META_WHATSAPP_ACCESS_TOKEN}}` |
| `META_WHATSAPP_PHONE_NUMBER_ID` | `${{wi-super-root.META_WHATSAPP_PHONE_NUMBER_ID}}` |
| `FEATURE_NUDGES_DELIVERY_ENABLED` | `true` |
| `NUDGES_TEMPLATES_APPROVED` | `false` (until Meta approves both templates) |
| `NUDGES_SEND_CONCURRENCY` (optional) | `8` — sends in flight at once; leave the default |

Settings: region `ams`, no public domain, restart on failure. Then:
```bash
railway up --service wi-nudges-worker --environment production --ci
```
Verify: `railway logs --service wi-nudges-worker -n 50` shows `nudges worker starting`, then a heartbeat each minute:
`paused=False claimed=0 sent=0 …`. Needs the Phase 2 migration (the worker queries the new tables). Rollback: L2.

## 6. Phase 4 — turn it on, in two steps

**4a — plumbing on, nobody can create reminders yet.**
```bash
railway variable set FEATURE_NUDGES_PLUMBING_ENABLED=true --service wi-super-root
```
Every user's webhook now runs the new paths, so re-check what Phase 1 checked: normal questions, demo, Social
taps, no new errors. New evidence it is on: `SELECT status, count(*) FROM inbound_messages GROUP BY 1;` fills
with `DONE`; delivery statuses are handled. Rollback: L0b.

**4b — enable creation for your number only.** Set the allowlist **in the same command** as the flag (an empty
allowlist means *everyone*):
```bash
railway variable set FEATURE_NUDGES_PHONE_ALLOWLIST=<your number, digits only> FEATURE_NUDGES_ENABLED=true --service wi-super-root
```
Only your number is now served by the agent that has the reminder tool. Rollback: L0a.

## 7. Phase 5 — the production test script (from your number)

| # | Do | Expect | Check |
|---|---|---|---|
| T1 | "remind me in 3 minutes to test nudges" | Asks your time zone (or uses Calendar's and says so) → answer it → "Reminder set - I'll remind you about \"test nudges\" today at h:mm PM ZZZ." plus, the first time, the line about "stop messaging me" | `nudge_preferences` has tz + source + `opted_in_at`; one `nudges` and one `SCHEDULED` occurrence |
| T2 | Wait for it to fire | Within ~30 s of the due time: "⏰ Reminder: test nudges" with **Done · Snooze · Ask Wi** | `nudge_delivery_attempts`: `SENT`/`session` with a wamid |
| T3 | Statuses | Within a minute the attempt's `wa_status` becomes `delivered`/`read` | **If it stays NULL, statuses aren't reaching the webhook — stop and fix before going further** |
| T4 | Tap **Snooze → In 1 hour** | "Snoozed \"test nudges\" until …"; occurrence `SNOOZED`, `due_at` unchanged | |
| T5 | Tap **Done** on the *original* message | "Marked \"test nudges\" as done." with **Undo**; state `DONE` | old tap still works |
| T6 | Tap **Undo** | "Back on your list…(I won't re-send it)"; state `OPEN` | no second notification arrives |
| T7 | "what reminders do I have" → "cancel 1" → tap **Yes, cancel** → "undo" | numbered list; confirmation buttons; cancelled; restored | |
| T8 | "remind me every day at <4 min from now> to test recurring" | Confirms "every day, starting today…"; fires; tap Done → "Next: tomorrow…" | next occurrence exists |
| T9 | "cancel it" → **All future** | series ended | `nudges.state = ENDED` |
| T10 | Pause test: run L1's pause SQL, create a reminder due in 2 min | Nothing is sent; after the resume SQL it sends within ~20 s | |
| T11 | "stop messaging me", then a reminder comes due | Nothing sent; it appears in "what reminders do I have" as "not marked done yet"; then "turn reminders back on" | |
| T12 | Window test (templates are not approved yet): create a reminder, then `UPDATE nudge_preferences SET last_inbound_at = now() - interval '25 hours' WHERE user_id = '<your id>';` | Not sent; occurrence `OPEN`, `not_delivered`, reason `template_unavailable`; your next message is preceded by "I tried to remind you about…" | proves the 24 h rule and the failed-delivery disclosure |
| T13 | Regression with a **non-allowlisted** number (a teammate, or temporarily another test number) | Normal Q&A works and "remind me…" behaves exactly as before Nudges (that number is served by the unchanged agent, which has no reminder tool) | `inbound_messages` still records its messages (plumbing is global); no reminder rows are created for it |
| T14 | Metrics | `railway ssh --service wi-nudges-worker -- python -m wi_nudges.metrics --hours 2` shows the events above; `fire_lag_seconds.p95` under 60; `overdue_unsent` 0 | |

**Cannot be tested until Meta approves the two templates:** a template-button tap arriving as `type: "button"`
(the payload shape the webhook assumes — the one genuinely unverified assumption), and outside-window sends.
Submit the templates now (see the runbook); until then the plan above covers everything else.

**Pass:** T1–T14 as expected; no new error types in either service's logs; `QueryEvent` success rate unchanged;
worker `max_lag_seconds` under 60. **Fail → roll back per section 1** and send me the logs plus the attempt/audit
rows (ids only, no reminder text).

## 8. After it passes

1. Leave it running on your number for ~24 h; run T14 daily.
2. Raise the PR from the tested tree (`git switch -c nudges-phase1`, commit, push). Include the design doc,
   runbook and this plan, or drop the plan — your call. Mention the migration is already applied in production.
3. **Because deploys are CLI uploads, merging deploys nothing.** Either keep the tested deployment (identical
   code), or `railway up` from the merged `main`. Anyone who `railway up`s from a checkout that lacks this PR
   will silently remove Nudges and the new webhook handling — tell the team to merge first.
4. Widen: add numbers to the allowlist; submit/approve the templates, set `NUDGES_TEMPLATES_APPROVED=true`,
   then repeat T2/T3 with a template tap.
