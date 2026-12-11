# wi-expert

The Expert server: everything about experts - onboarding, the twin and its training, the expert <-> user
chat, Calendar and consultations - is meant to live here, behind wi-web-service. It is being moved out of
`wi_web_service` in stages (S00-S04); see `martin-docs/plan-expert-server/` (private) and D33.

**Today (S03)** everything about experts runs here: `expert_onboarding/`, `twin_training/`, `expert_chats/` and
`expert_calendar/` are copies of the packages in `wi_web_service` (same paths, same routers; only the imports and the
signing key changed) and `links.py` answers the gate's `/c/{token}` lookup. The old code stays in wi-web-service
until S04 so the move can be undone: with `EXPERT_SERVER_ENABLED` off (the default) wi-expert gets no traffic and
nothing changes; on, the gate forwards every expert route here.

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
- **Request id.** The gate's `X-Request-Id` is on every log line of that request (`request_id.py`) and the
  OpenTelemetry trace propagates, so one id finds the request in both services.

## Settings and secrets

- The `EXPERT_*` settings are read here under the same names and defaults as in `wi_web_service/config`
  (`config.py`); the shared ones (Postgres, Redis, Google, encryption, the LLM keys, the service token) come from
  `wi_common`. The variable list for Railway is in `martin-docs/plan-expert-server/etapas/S03-mudanza.md`.
- **`EXPERT_SIGNING_KEY`** signs the expert's Google state and the twin's challenge tokens. It is wi-expert's own:
  the service never receives `SESSION_SECRET_KEY` (with it, it could forge a session for any user). Outside
  development it refuses to start without it. The allowed secrets are in `llm_gateway/secret_policy.py`.
- **Never imports `wi_web_service`** (`tests/test_expert_server_isolation.py`).

## The gate (in wi-web-service)

`wi_web_service/expert_gate/`: `table.py` lists every expert route (a test fails when it and the routes
the expert packages register differ), `proxy.py` forwards them while `EXPERT_SERVER_ENABLED` is on,
`links.py` is the `/c/{token}` lookup. Settings: `EXPERT_SERVER_ENABLED` (default off) and
`EXPERT_SERVER_URL` (default `http://wi-expert.railway.internal:8000`). Not a hot switch: a change restarts
the service.

## Run it locally

```bash
make infra && make migrate
uvicorn wi_expert.main:app --reload --port 8006          # or: docker compose --profile services up wi-expert
# the gate, in the web service's environment:
#   EXPERT_SERVER_ENABLED=true EXPERT_SERVER_URL=http://localhost:8006
```

Tests (a disposable Postgres, never a real database): `NUDGES_TEST_DATABASE_URL=... pytest wi_expert/tests
wi_common/tests/test_expert_gate*.py`. `tests/support.py` has the fixtures: `client` calls the app the way the gate
does (service token, and the user id after `sign_in`).

Dependencies are pinned in `requirements.lock` (`scripts/lock_deps.sh wi_expert`).
