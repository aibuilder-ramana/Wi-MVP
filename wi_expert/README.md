# wi-expert

The Expert server: everything about experts - onboarding, the twin and its training, the expert <-> user
chat, Calendar and consultations - is meant to live here, behind wi-web-service. It is being moved out of
`wi_web_service` in stages (S00-S04); see `martin-docs/plan-expert-server/` (private) and D33.

**Today (S02) this is the skeleton**: `/health`, the door (service token + the user the gate sends), the
`/c/{token}` lookup as a stub, and nothing else. The expert code still runs in wi-web-service. With
`EXPERT_SERVER_ENABLED` off (the default) wi-expert gets no traffic and nothing changes.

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
wi_common/tests/test_expert_gate*.py`.

Dependencies are pinned in `requirements.lock` (`scripts/lock_deps.sh wi_expert`).
