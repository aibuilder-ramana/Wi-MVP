# wi-expert

The Expert server: everything about experts - onboarding, the twin and its training, the expert <-> user
chat, Calendar and consultations - lives here, behind wi-web-service. It was moved out of `wi_web_service` in
stages (S00-S04, December 2026); see `martin-docs/plan-expert-server/` (private) and D33.

`expert_onboarding/`, `twin_training/`, `expert_chats/` and `expert_calendar/` came from `wi_web_service` with the
same paths and routers (only the imports and the signing key changed). Since S04 they exist only here: the web
keeps no copy and no switch, and every expert route reaches this service through the web's gate. Two routes are
for the gate itself: `links.py` answers its `/c/{token}` lookup and `summary.py` gives the `expert` of the web's
`GET /api/me`.

## How it is reached

```
browser --> wi-web-service (sessions, CSRF, screens) --gate--> wi-expert --> Postgres / Redis
```

- **Private.** No public domain; only wi-web-service and wi-super-root call it, over Railway's private
  network. Every path except `GET /health` needs `X-Service-Token` (`INTERNAL_SERVICE_TOKEN`), checked for
  all routes in one middleware, so a router added later cannot forget it. With no token configured it
  refuses everything outside `APP_ENV=development`.
- **Who the user is.** wi-expert authenticates no browser. For a signed-in route the gate sends the user
  it resolved from the session in `X-Wi-User-Id`; `auth.py` trusts it only with a valid token and reads
  the `User` row. Use `CurrentUser` (required) or `get_signed_in_user_or_none` (Google's return trip).
- **What it calls.** wi-super-root's `GET /internal/web/messages/{user_id}` (service token,
  `ADMIN_SUPER_ROOT_URL`), to read the user's conversation with Wi before the twin's first reply
  (`expert_chats/wi_history.py`, D35; off unless `EXPERT_HANDOFF_HISTORY_ENABLED`).
- **Request id.** The gate's `X-Request-Id` is on every log line of that request (`request_id.py`) and the
  OpenTelemetry trace propagates, so one id finds the request in both services.

## Settings and secrets

- The `EXPERT_*` settings (except `EXPERT_FRONT_*`, which serve the front from the web) and `PUBLIC_BASE_URL`
  are read only here (`config.py`), with the names and defaults they had on the web; the shared ones (Postgres, Redis, Google, encryption, the LLM keys, the service token) come from
  `wi_common`. The variable list for Railway is in `martin-docs/plan-expert-server/etapas/S03-mudanza.md`.
- **`EXPERT_SIGNING_KEY`** signs the expert's Google state and the twin's challenge tokens. It is wi-expert's own:
  the service never receives `SESSION_SECRET_KEY` (with it, it could forge a session for any user). Outside
  development it refuses to start without it. The allowed secrets are in `llm_gateway/secret_policy.py`.
- **Never imports `wi_web_service`** (`tests/test_expert_server_isolation.py`).

## The gate (in wi-web-service)

`wi_web_service/experts/gate/`: `table.py` lists every expert route (a test fails when it and the routes
wi-expert serves differ), `proxy.py` forwards them, always; `links.py` is `GET /c/{token}` (the lookup is
here, the session cookie is issued there) and `summary.py` asks for `GET /api/me`'s `expert` (null, and an
error in the log, if wi-expert does not answer: `/api/me` never fails because of it). One setting:
`EXPERT_SERVER_URL` (default `http://wi-expert.railway.internal:8000`). If wi-expert is down, every expert route
answers 502 and `/c/` links sign no one in; the rest of the web works.

**Adding an expert route:** write it here, add its row to `table.py`, and nothing else (the web needs no code).
A route the gate calls for itself (not forwarded from a browser) gets its path and models in
`wi_common/security/gate.py`.

## Run it locally

```bash
make infra && make migrate
uvicorn wi_expert.main:app --reload --port 8006          # or: docker compose --profile services up wi-expert
# the gate, in the web service's environment (anything expert needs wi-expert running):
#   EXPERT_SERVER_URL=http://localhost:8006
```

Tests (a disposable Postgres, never a real database): `NUDGES_TEST_DATABASE_URL=... pytest wi_expert/tests
wi_common/tests/test_expert_gate*.py` (`test_expert_gate_links.py` runs the gate in front of this app). `tests/support.py` has the fixtures: `client` calls the app the way the gate
does (service token, and the user id after `sign_in`).

Dependencies are pinned in `requirements.lock` (`scripts/lock_deps.sh wi_expert`).
