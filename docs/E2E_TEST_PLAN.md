# End-to-End / Integration Test Plan

This is a **list of tests to write**, not test code yet. Each service's
section lists integration-level tests for that service in isolation;
section 9 lists true end-to-end tests that span multiple real services;
section 10 lists edge cases most likely to actually bite in production;
section 11 lists infra/config sanity checks. Review and prioritize this
list first - we write the actual test files next, service by service.

## Test environment (read before writing anything)

**Never point any of these tests at the real production Postgres or
Neo4j.** This is not a hypothetical risk - it's exactly what went wrong
earlier in this project: a local script believed to be hitting
production was actually against a local Docker Postgres, while Neo4j
calls went to the real Aura instance, causing a real prod/local split.

Required for a safe test run:
- A dedicated test Postgres (the existing `docker-compose.yml` one is
  fine) with migrations applied fresh per run.
- A dedicated test Neo4j instance - **either** a second local Neo4j
  container (not the dev one data gets poked into by hand) **or** a
  disposable Aura free-tier instance - never the real `*.databases.neo4j.io`
  production host.
- A dedicated test S3/MinIO bucket (the local `minio` container is fine).
- Real Google/Meta/LLM calls: either (a) recorded-fixture replay
  (VCR-style cassettes) for CI, or (b) a dedicated test Google account +
  test WhatsApp number for the handful of tests that need a genuinely
  live round trip. Flag each test below with which mode it needs.
- Every test file should assert its `DATABASE_URL`/`NEO4J_URI` env vars
  match the expected test values before running anything, and refuse to
  run otherwise - a hard safety check, not just a README note.

## 1. wi_common (GraphService + shared layer)

1. `add_episode` writes a real episode and triggers Graphiti extraction
   (entities/edges appear for known content shapes).
2. `search` / `search_by_keyword` / `search_by_date_range` return the
   expected episodes/entities for seeded fixture content.
3. `get_graph_stats` reflects real counts after seeding N episodes.
4. `get_ontology_gaps` surfaces an entity seeded with no matching type.
5. `delete_user` wipes exactly one user's `group_id` and leaves a
   second seeded user's data untouched (tenant isolation - the most
   important one to get right, given today's incident).
6. `delete_episodes_before(cutoff)` removes only episodes older than
   cutoff, keeps newer ones, cleans up orphaned entities but not
   entities still referenced by a kept episode.
7. `delete_episodes_by_source_description` removes only that exact
   source_description's episodes, nothing else.
8. `reclassify_entities` moves entities to the new label and rejects an
   unknown type.
9. `known_topic_categories` returns the distinct set of seeded
   `Topic.category` values for one user, empty for a user with none.
10. `write_supersedes_edge` finds the right prior episode by matching
    start_time in content and creates the edge; returns `False` (no
    exception) when no match exists.
11. `write_attends_edges` creates one edge per attendee with a known
    Person node; silently skips attendees with no matching Person node.
12. `resolution_backfill.find_duplicate_groups` / `run_backfill` merge
    same-corroborating-value duplicates for one label, idempotent on a
    second run (no-op if already merged), never crosses `group_id`.
13. Dedup patches (ingestion-time) never merge two `Person` nodes with
    different emails even if names match.
14. `add_episode` retries on a provider rate-limit error
    (`_retry_on_rate_limit`) up to its configured attempt count, then
    raises - confirm it actually waits between attempts, not a
    tight-loop retry that just burns the same limit immediately again.
15. Two `add_episode` calls for the **same user**, overlapping in time,
    each mentioning the same real-world entity (e.g. the same person's
    email) - confirm entity resolution doesn't create two fragmented
    nodes for one real entity under concurrent writes (the exact
    fragmentation class `resolution_backfill` exists to clean up after
    the fact - this test checks it doesn't happen in the first place
    for the straightforward case).
16. `get_graph_stats`'s `embedding_dims_consistent` correctly flags a
    seeded mix of two different embedding dimensions as inconsistent.
17. `search`/`build_communities` against a `group_id` with **zero**
    episodes returns an empty, non-erroring result - not an exception
    from an empty-input edge case in the underlying Graphiti call.
18. A Neo4j connection that's gone idle long enough to be dropped by
    Aura gets transparently replaced on next use (the
    `liveness_check_timeout=30` behavior in `GraphService.__init__`)
    rather than surfacing a "defunct connection" error to the caller -
    *(this is the exact error we actually saw live during today's
    manual test; worth a real regression test rather than assuming the
    mitigation works)*.

## 2. wi_connectors

### Connectors (mocked Google API responses - no live calls)
19. Gmail `fetch_new_items_since_checkpoint`: valid `historyId` → only
    new messages returned, checkpoint advances to the latest `historyId`.
20. Gmail incremental with **no** checkpoint → falls back to
    `_fallback_fetch_and_reset_checkpoint`, plants a fresh checkpoint
    read *before* the fallback fetch runs.
21. Gmail incremental with an **expired** checkpoint (mocked 404/410) →
    same fallback path, not a retry.
22. Gmail incremental on a genuine other error (e.g. 403 quota) →
    propagates, checkpoint untouched.
23. Gmail `fetch_all_items_in_date_range` walks the window day-by-day,
    newest day first, paginating within each day.
24. Calendar incremental with no `syncToken` → Google-style "full list +
    fresh token" path (no explicit fallback branch taken).
25. Calendar incremental with expired `syncToken` (mocked 404/410) →
    `_fetch_recent_events` fallback.
26. `_already_ingested_ids` / Calendar's equivalent dedup correctly
    skips already-fully-graphed items in a batch, re-includes items
    whose `graphiti_episode_uuid` is still null (crash-recovery case).
27. Gmail noise classifier tags `skip_reason` without dropping the item
    from the pipeline.
28. A connection whose granted scopes don't match a connector type's
    `REQUIRED_SCOPES` at all (e.g. user denied Calendar entirely during
    consent) → `connector_types_for_connection` excludes it,
    `initialize_connectors` simply never creates that connector - no
    crash, no partial/half-built connector object.
29. Empty mailbox / empty calendar (API returns zero items) → sync
    completes as a real success with `records_processed == 0`, not an
    error or a hang.
30. Two messages in a brand-new thread processed in the same
    `item_concurrency` batch (both see "no existing thread row," both
    attempt the insert) → the `SAVEPOINT`/`IntegrityError` retry path in
    `persist_gmail_message` resolves the race; both messages end up
    linked to **one** thread row, never two.
31. A Google API 429 mid-sync → `call_with_retry` backs off and retries
    within `max_retries`, eventually succeeds; exhausting retries
    propagates as a real failure (not a silently-partial "success").

### Sync orchestration (real local Postgres + test Neo4j, mocked connectors)
32. `sync_lock`: a second sync for the same (user, connector_type)
    returns "skipped", does not run concurrently with the first.
33. `sync_lock` releases automatically if the holding connection drops
    (simulate a crash mid-sync, confirm the lock is free afterward).
34. `/sync/trigger` resolves `max_days` into an absolute window at the
    API boundary, runs in the background, returns immediately (202-style).
35. `/sync/cancel` sets `cancel_requested`; a running `sync_connector`
    stops pulling new items after the next poll, lets in-flight items finish.
36. Token refresh failure during `initialize_connectors` flips the
    connection to `REAUTH_REQUIRED` exactly once (not re-flipped on a
    second failed attempt) and fires `notify_reconnect_required`.
37. `notify_reconnect_required` for a user with **no phone_number on
    file** logs a warning and returns cleanly - never raises, never
    fails the sync pass that triggered it.
38. `run_due_syncs` sweeps every `ACTIVE` connection, bounded by
    `max_concurrent_syncs`; one connection raising doesn't stop the rest.
39. `rebuild_communities` covers every user with an active connection.

### Per-item pipeline (steps.py, real test Postgres/Neo4j/MinIO)
40. A new item flows through every step and ends with `ctx.result.status
    == "ingested"` and a real `graphiti_episode_uuid`.
41. Re-ingesting the identical content (same `content_hash`) short-circuits
    at `PersistSourceRow` with `status == "unchanged"`, skips cold storage
    and the graph write entirely.
42. Changed content (same source, new `content_hash`) re-runs the full
    pipeline and bumps `IngestionDocument.version`.
43. A crash between `upsert_ingestion_document` and `mark_graphiti_episode_synced`
    (simulate by raising after the first, before the second) leaves
    `graphiti_episode_uuid` null - confirm the *next* run correctly
    treats it as not-yet-graphed, not already-done.
44. `ExtractTopics` failure (simulate a DB error) doesn't fail the item -
    `ctx.result` still ends up set by `BuildIngestedResult`.
45. A rescheduled calendar event produces a real `SUPERSEDES` edge via
    `WriteSupersedesEdge`.
46. A multi-attendee calendar event produces one `ATTENDS` edge per
    attendee with a known Person node, correctly attributed (the exact
    misattribution bug found earlier - a regression test for it).
47. Cold storage (S3/MinIO) upload failure during `UploadToColdStorage`
    doesn't corrupt Postgres state and doesn't mark the item ingested -
    fails that one item cleanly, leaves it safely resumable on retry.

### Admin/dashboard routes
48. `/admin/seed-sample-data` + `/admin/undo-seed-sample-data` round-trip:
    undo removes exactly what seed added, nothing else, even with real
    unrelated episodes present for the same user.
49. `/graph/stats`, `/graph/ontology-gaps`, `/graph/reclassify` return
    sane shapes against a seeded graph.

## 3. wi_meta (shared client)

50. `send_text_message` builds the exact expected Graph API payload
    (mock `httpx.post`, assert on the request body/headers).
51. `mark_read_with_typing_indicator` / `send_carousel_message` /
    `send_reply_carousel_message` - same, assert exact payload shapes
    per Meta's documented contract (card count limits, button type
    consistency across cards).
52. Missing `access_token`/`phone_number_id` → logs a warning and
    returns `None`, never raises.
53. A non-2xx response from Meta is logged with status+body and
    returns `None` (text) or doesn't raise (typing indicator).

## 4. llm_gateway

54. `/v1/chat/completions` returns a completion for the configured
    default provider.
55. BYOK override (`api_key`/`base_url`/`provider` in the request) uses
    a one-off client instead of the configured default.
56. `/v1/embeddings` returns real OpenAI-shaped embeddings when
    `OPENAI_API_KEY` is set, deterministic feature-hash fallback
    otherwise - same response shape either way.
57. Streaming endpoint (`stream: true`) produces well-formed SSE chunks
    ending in `data: [DONE]`, and surfaces a mid-stream provider error
    as an `error` chunk rather than silently dropping the connection.
58. Missing provider API key entirely → a clean 4xx/5xx with a readable
    `detail` message, never an unhandled exception leaking a raw
    traceback to the caller.

## 5. wi_rag.answer (real-user RAG pipeline)

59. A date-bearing personal question ("what's on my calendar next
    Tuesday") correctly extracts the date range and triggers the
    structured calendar path, not free-text search.
60. A category-count question ("how many people emailed me about
    recruiting") triggers the structured topic-count path (the gap that
    motivated `topics.py`/`TopicLink` existing at all).
61. A general-knowledge question never touches the personal graph.
62. Query-extraction/synthesis calls land on the configured model tier
    (gpt-4o for synthesis/tool-decision/extraction, per the explicit
    tiering policy) - inspect the actual client call, not just the result.

## 6. wi_demo (independent demo pipeline)

63. `compute_answer` substitutes the demo template user correctly and
    never imports or calls anything from `wi_rag.answer` (a static/lint
    check on the module's own import graph, not just a runtime test).
64. `compute_recommendation` returns both Circle and Wi Expert results
    independently; a forced failure in one (e.g. mock Circle to raise)
    doesn't prevent the other from returning.
65. Circle's full step chain (classify_relevance → resolve_topics →
    retrieve_candidates → rerank → fetch_evidence → build_context_pack →
    write_recommendation) produces a `RecommendationResult` with
    `kind in {"circle_people", "circle_external", ""}`.
66. Wi Expert produces `candidates` with `kind == "expert"`, picks only
    experts from the pool (at most 3), saves one `expert_recommendations`
    row per pick, and returns nothing for small talk.

## 7. wi_super_root (agent + WhatsApp)

67. Inbound webhook with an invalid Meta signature is rejected when
    `validate_signatures` is on.
68. A message from a demo-flagged user never enters the LangGraph agent
    - goes straight to `wi_demo`'s pipeline (assert the agent graph is
    never invoked, not just that the right answer came back).
69. A message from a real (non-demo) user does enter the agent, and the
    agent resolves its configured LLM provider/model correctly (the
    exact missing-`ANTHROPIC_API_KEY` crash found earlier - a regression
    test: with `AGENT_LLM_PROVIDER=openai` set, a real tool call succeeds).
70. `mark_read_with_typing_indicator` fires before any reply is sent,
    for every inbound message, demo or real.
71. Circle recommendation with ≥2 finalists sends a carousel; with 0-1
    finalists, falls back to plain text instead.
72. Wi Expert with ≥2 experts sends a URL-button carousel ("See their
    answer" → `/expert/{token}`); with 1, a text message with the link.
    The page shows why the expert was picked, the digital twin answer,
    and the mock "Talk to them · $X" payment that unlocks the WhatsApp
    chat. An expired or unknown token shows "This link has expired".
73. An agent tool call raises mid-conversation (e.g. the Gmail API is
    down) → the user gets a graceful "something went wrong" reply, not
    a crash with no reply at all sent back.
74. The same inbound webhook delivery (same `wamid`) arrives twice -
    Meta's own at-least-once delivery guarantee - the message is not
    processed or answered to twice.
75. `create_event`/`send_email`-style agent actions require a drafted,
    user-confirmed step before actually executing (the existing eval
    cases `create_event_requires_draft_first`/
    `send_email_confirm_after_draft`, promoted here as real integration
    tests, not just LLM-judged evals).

## 8. wi_web_service (web app + OAuth)

76. `is_demo_host` correctly branches on `X-Forwarded-Host`/`Host`.
77. `/connect/google` on the demo host redirects to `connect_demo_google`
    instead of real OAuth; on the real host, the reverse.
78. First-ever Google connect (`is_new=True`) auto-fires the backfill
    call to `wi_connectors`; a reconnect of an existing connection
    (`is_new=False`) does **not** (the exact behavior clarified this
    session, worth locking in as a regression test).
79. Connecting a real Google account disconnects any other active demo
    connection for the same user, never touches a second real connection.
80. Session cookie (`wi_session`): valid JWT round-trips through
    `issue_session_cookie` → `get_current_user`; expired/tampered token
    is rejected, not silently accepted.
81. Account deletion removes the real Neo4j graph data for that user
    (calls `wi_connectors`'s `DELETE /users/{id}/graph`) in addition to
    whatever Postgres cleanup it does.
82. Internal ops dashboard auth: signed-in admin phone number succeeds;
    correct shared token succeeds; neither configured → refused, not
    silently open.
83. Missing or mismatched PKCE code verifier on the OAuth callback →
    clean error page, not a raw crash.
84. Missing or mismatched OAuth `state` cookie (the CSRF check) → clean
    "invalid or expired" error page.
85. **Regression**: replaying an already-exchanged OAuth `code` (e.g. a
    browser refresh of the callback URL) → a clean "that link expired,
    please reconnect" response, not a raw 500 from an uncaught
    `oauthlib.oauth2.rfc6749.errors.InvalidGrantError` *(the exact bug
    hit live this session)*.
86. **Regression**: completing the OAuth flow while signed in as a
    *different* account than the one that already owns the Google
    account's email → a clean, actionable error ("this Google account
    is already linked to a different Wi account"), not a raw 500 from
    an uncaught `UniqueViolationError` on `ix_users_email` *(the exact
    bug hit live this session, caused by a stale session cookie)*.

## 9. True end-to-end (multiple real services, the expensive/slow tier)

These need the full local stack running together (`wi_web_service`,
`wi_connectors`, `wi_super_root`/`wi_demo`, `llm_gateway`, test Postgres,
test Neo4j, test MinIO) - run these last, and run them least often.

87. **New user, first connect, first query**: sign up → connect a real
    (test) Google account → confirm `/sync/trigger` actually runs and
    populates both Postgres and the test graph → send a WhatsApp-shaped
    query → confirm a grounded, correct answer referencing real content
    from the test account. *(This is exactly the manual flow attempted
    earlier this session - worth automating precisely because it kept
    surfacing real bugs by hand.)*
88. **Reconnect after a revoked token**: force a connection into
    `REAUTH_REQUIRED` → reconnect the same Google account → confirm
    `is_new=False` → confirm *no* auto-backfill fires → confirm the
    *next* scheduler sweep only does the bounded fallback catch-up, not
    a full resync.
89. **Demo number, full round trip**: WhatsApp message in on a
    demo-flagged number → confirm the agent is never invoked → confirm
    a Circle or Wi Expert carousel (or plain-text fallback) comes back.
90. **Real number, full round trip**: WhatsApp message in on a real
    number → agent runs → correct tool selected → graph queried →
    correct, grounded answer sent back, with a typing indicator having
    fired first.
91. **Full account deletion**: delete an account with real synced data →
    confirm Postgres rows AND graph nodes for that user are gone →
    confirm a second, untouched test user's data is unaffected.
92. **Ops dashboard reflects reality**: after running #87-#91, confirm
    `/internal/dashboard`'s summary/ingestion/endpoints tabs show the
    real `SyncJob`/`QueryEvent`/`OAuthEvent`/`EndpointCheckEvent` rows
    those flows actually generated.
93. **Concurrent sync safety**: trigger a manual `/sync/trigger` for a
    user while the scheduler's `run_due_syncs` is also mid-sweep for the
    same user - confirm `sync_lock` prevents a duplicate episode, not
    just that it logs a skip.

## 10. Edge cases: auth recovery, unauthenticated queries, in-flight/interrupted ingestion, demo-beta isolation

These are the ones most likely to actually bite in production - each
is a distinct failure mode, not a variation of an existing test.

### Auth failure → recovery (two genuinely different scenarios)

94. **Natural recovery (the common case)**: a connection's refresh
    token fails (flips to `REAUTH_REQUIRED`, per #36) - but its
    `connector_sync_state` checkpoint row is **still intact**, untouched
    by the failure. User reconnects the same Google account through the
    real OAuth flow → `is_new=False` (existing `GoogleConnection` row
    found) → **no auto-trigger fires at all**. Assert that the *next*
    incremental sync (cron or manual) uses the still-valid checkpoint
    and resumes normally with zero gap - no manual intervention,
    no resync, required by design.
95. **Natural recovery, but the outage lasted too long**: same as #94,
    except the connection was broken long enough that the checkpoint
    itself aged out of Google's retention window. Next incremental sync
    hits the existing 404/410 fallback (#21/#25) - a bounded catch-up,
    **not** a full resync. Assert this is the actual (if imperfect)
    behavior, so the gap is documented and intentional, not silently
    discovered later. Document in the test the exact boundary: data
    created during the outage but outside the fallback's bounded window
    is permanently missed.
96. **Destructive-reset recovery (the manual-ops case)**: distinguish
    this explicitly from #94/#95 - if a connection's checkpoint *and*
    Postgres rows are deleted outright (e.g. an admin-triggered full
    reset), reconnecting still yields `is_new=False` if the `User`/
    `GoogleConnection` row lookup key didn't change, **unless** the
    `GoogleConnection` row itself was also deleted (then `is_new=True`,
    real auto-backfill fires - this is the path we exercised by hand
    this session, and the one place a manual `trigger_sync` call is
    actually required if the auto-trigger's HTTP hop is itself
    unreachable, e.g. when testing from outside Railway's network).

### Unauthenticated / unprovisioned queries

97. WhatsApp message from a phone number with **no `User` row at all**
    (never signed up) → correct "please sign up" response; confirm this
    read-only query path never *creates* a `User` row as a side effect.
98. WhatsApp message from a signed-up `User` with **no Google
    connection at all** → correct "please connect your Google account"
    response (`google_not_connected_message`), not a crash or an empty
    "no results" answer that looks like a real negative.
99. WhatsApp message from a `User` whose only connection is
    `REAUTH_REQUIRED` → same "please reconnect" framing as #98, not
    treated as "connected but no data."

### Querying while ingestion is incomplete or actively running

100. Query arrives while `/sync/trigger`'s background backfill is
     **still running** for this exact user (the real first-connect
     race) → assert it doesn't crash and doesn't falsely assert "you
     have no such data" as a confident negative over data that just
     hasn't synced yet. This is the one place the day-count/
     processing-status-aware "still processing, check back" message
     (identified earlier as **not yet built**) would close the gap -
     until then, this test documents the actual current behavior as a
     known limitation (`xfail` with a clear reason, not silently
     skipped).
101. Query about a date range **outside any sync's coverage window** at
     all (e.g. asking about 6 months ago when only 30 days were ever
     synced) → same as #100: document current behavior, `xfail` until
     the targeted range-fetch / coverage-aware messaging feature exists.
102. Query arrives for a user whose ingestion crashed/was killed mid-run
     (see #103) and never completed - assert the answer only reflects
     what's actually fully graphed (partial data is fine and correct to
     answer from), never a stale claim that a connector "has no data"
     when it simply hasn't finished its first pass yet.

### Ingestion interrupted mid-way

103. **Process killed mid-`fetch_all_items_in_date_range`** (simulate:
     kill the task partway through the day-by-day walk). Assert: (a)
     the `SyncJob` row is left `RUNNING`, never falsely marked
     `COMPLETED`; (b) the checkpoint is **not** advanced (the normal
     "only save checkpoint on full success" rule, #35's cousin); (c)
     items already fully pushed through the pipeline before the kill
     keep their `graphiti_episode_uuid` - a restart doesn't re-fetch or
     re-process them, only continues with what's left (content-hash/
     already-graphed dedup, #41, carries the interruption correctly).
104. **Stuck-job detection**: a `SyncJob` left `RUNNING` with no update
     for longer than `STUCK_JOB_THRESHOLD_MINUTES` is surfaced as
     "possibly stuck" by the ops dashboard (`_stuck_jobs`), and a fresh
     successful sync afterward is what actually resolves it - confirm
     the dashboard doesn't just silently hide a genuinely stuck job.
105. **Crash between cold-storage upload and the Postgres write that
     records it** (kill between `UploadToColdStorage` and
     `RecordIngestionDocument`): restart re-runs `UploadToColdStorage`
     again rather than assuming the first upload's content_location is
     valid - confirm no orphaned/unreferenced S3 object problem, and no
     crash from re-uploading.

### Two ingestions racing for the same (user, connector_type)

106. **Manual `trigger_sync` and the daily cron's `run_due_syncs` fire
     for the exact same (user, connector_type) at the same instant**
     (not just "around the same time" - genuinely concurrent, both
     past the lock-acquisition line before either finishes): assert
     exactly one proceeds, the other gets `{"skipped": "another sync...
     in progress"}` immediately (no blocking/waiting), and the graph
     ends up with **no duplicate episode** for any item both would have
     processed.
107. **Same scenario, but for *different* connector_types on the same
     connection** (e.g. gmail incremental + calendar incremental for
     the same user at the same time): assert both proceed concurrently
     without interfering - `sync_lock` is scoped per connector_type,
     not per connection, so this should **not** be serialized.
108. **The losing sync's own cleanup**: when `sync_lock` reports "not
     acquired," confirm the caller never touches `SyncJob`/checkpoint
     state for that attempt at all - the skip is a true no-op, not a
     partial write followed by an early return.

### Demo / beta host isolation

109. Same phone number connects a real Google account on
     `beta.getwi.app`, then separately visits `demo.getwi.app` → the
     demo host must never show that real connection as already-
     connected, never offer anything but the synthetic demo-connect
     path, and demo queries from this number must never reach the real
     account's graph data.
110. Reverse of #109: a number uses the demo flow first (synthetic demo
     Google identity attached), then connects a *real* Google account
     on `beta.getwi.app` → `_disconnect_other_demo_connections`
     correctly deactivates the demo connection, the real connection
     becomes the only active one, and no demo data leaks into or
     blocks the real account's answers afterward.
111. A query from a phone number simultaneously eligible for both paths
     (shouldn't be possible, but assert it defensively) always
     resolves to exactly one branch - demo or real, never both, never
     neither.

### Two different phone numbers connecting the same Google account

This is explicitly allowed by the schema - `GoogleConnection`'s unique
constraint is `(user_id, google_subject_id)`, not `google_subject_id`
alone - so the same real Gmail/Calendar account legitimately being
connected under two separate Wi identities isn't a bug to prevent, it's
a supported case to get right.

112. Phone number A connects `real@gmail.com`, then phone number B
     (a different `User`/`GoogleConnection` row entirely) connects the
     **same** `real@gmail.com` → both succeed independently - no
     unique-constraint collision, two separate `GoogleConnection` rows
     with two separate `encrypted_refresh_token`s, each its own
     `is_new=True` backfill.
113. **Zero cross-contamination**, even though both are syncing the
     literal same mailbox content: each connection gets its own
     `connector_sync_state` checkpoint, its own Postgres source rows
     (`connection_id`-scoped), and its own Neo4j `group_id` (scoped by
     Wi `user_id`, not by the underlying Google account) - a query from
     phone A must never surface an answer, entity, or fact that only
     ever came in through phone B's sync, or vice versa.
114. **Shared Google-side quota, not independent capacity**: Google
     scopes some quota (e.g. Gmail's per-user-per-project limit) to the
     *authenticated Google account*, not to each separate OAuth grant -
     syncing both connections concurrently draws from the **same**
     per-user quota pool underneath, unlike two connections to two
     genuinely different Gmail accounts. Document this as a known
     resource-sharing characteristic (a burst sync on phone A's
     connection can visibly slow or rate-limit phone B's concurrent
     sync of the same underlying account), not assume the two
     connections have independent capacity just because they're
     separate `GoogleConnection` rows.
115. Disconnecting phone A's connection to the shared Google account
     (status → `DISCONNECTED`, or a full delete) leaves phone B's
     independent connection, checkpoint, and synced data completely
     untouched - confirm no accidental cascade through the shared
     `google_subject_id`.

## 11. Infra & config sanity checks

These aren't functional tests of business logic - they're the category
of bug that twice took down a real service this session (a stale
Dockerfile `CMD`, a packaging-list gap) and never once required a
behavioral mistake to cause. Cheap to write, cheap to run, high
signal-to-noise.

116. For every service with a Dockerfile (`wi_connectors`,
     `wi_super_root`, `wi_web_service`, `llm_gateway`), its `CMD` points
     at a module path that actually exists and actually matches that
     service's real app object - build the real image and start the
     real container, don't just `grep` the Dockerfile text.
117. Each service boots and **fails fast with a clear error** if a
     required credential/env var is missing, rather than starting
     successfully and only crashing on the first real request that
     needs it (the exact shape of the missing-`ANTHROPIC_API_KEY`
     incident found earlier this session).
118. Each service's `pyproject.toml` `packages` list actually matches
     every module genuinely imported somewhere in that service - build
     the real Docker image and import every module inside the
     container, don't just trust the local dev environment (which may
     have packages installed differently than a fresh container would)
     - the exact shape of the `wi_connectors.topics` packaging gap found
     earlier this session.

---

**Next step**: review this list, cut/add/reprioritize, then we write the
actual test files - recommend starting with section 1 (`wi_common`,
no external APIs needed, fastest feedback loop) before the expensive
section 9/10 end-to-end and edge-case tiers, with section 11's infra
checks as a cheap, high-value addition early on.
