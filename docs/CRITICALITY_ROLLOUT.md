# Turning on the criticality check

Code for steps 0 to 3 of
[the plan](WI_INTELLIGENCE_GATEWAY_PROPOSED_PLAN.md). How to verify it on
production: [CRITICALITY_PRODUCTION_TEST_CASES.md](CRITICALITY_PRODUCTION_TEST_CASES.md).

## State on 2026-11-26

- Merged (#158, `b802bcf`) and deployed; `wi-criticality` is live.
- `wi-super-root`: `FEATURE_CRITICALITY_MODE=gate` and
  `FEATURE_CRITICALITY_SHOW_SCORE=true`, so numbers on `DEMO_PHONE_ALLOWLIST`
  only.
- Turned on for testing on the owner's decision, **without** the shadow period or
  the evidence listed under [Gate](#gate).
- Still open: seal `JEV_API_KEY` and `CRITICALITY_LOG_HMAC_KEY` in Railway;
  TypeSafe AI's data terms; turn the score off when testing ends; Gourav's
  review.

## Before merging

1. **Check that GitHub Actions ran on the pull request.** On 2026-11-25 jobs
   were refused with "recent account payments have failed or your spending
   limit needs to be increased". If that still happens, no check gates the
   merge and nothing deploys automatically: run the checks locally and deploy
   with `make deploy`.
2. **Create the Railway service `wi-criticality`** in production. `make deploy`
   and CI now deploy it, and fail if it does not exist.
3. On that service set (the secrets sealed, as in
   [security/SECRETS.md](security/SECRETS.md), and recorded in
   [security/ACCESS_LOG.md](security/ACCESS_LOG.md); `llm_gateway/secret_policy.py`
   allows this service exactly `JEV_API_KEY`, `CRITICALITY_LOG_HMAC_KEY`,
   `INTERNAL_SERVICE_TOKEN` and `OTEL_EXPORTER_OTLP_HEADERS`):
   - `RAILWAY_DOCKERFILE_PATH=wi_criticality/Dockerfile` (match how the other
     services choose their Dockerfile);
   - `PORT=8000`;
   - `APP_ENV=production`;
   - `INTERNAL_SERVICE_TOKEN` (the same value the other services use);
   - `JEV_API_KEY` (a production key, not one that has been shared in chat or
     email);
   - `CRITICALITY_LOG_HMAC_KEY` (any long random string);
   - `OTEL_EXPORTER_OTLP_ENDPOINT` (plus its headers) and `SENTRY_DSN` as on
     the other services.
   - No public domain.
4. In the service's settings set the **healthcheck path to `/ready`**. A deploy
   then succeeds only once the new build has the key and token and has
   classified a made-up request through Jev. Without this, Railway reports a
   service with a missing or refused key as live.
5. If wi-super-root cannot reach it on the private network, set `HOST=::` and
   check that the healthcheck still passes.

## Deploy with the check off

`make deploy` (from an up-to-date `main`) now waits until Railway reports every
service live, runs the smoke tests, and only then moves the `production` tag
the migration check relies on. Notes:

- It takes as long as the slowest build, up to 15 minutes before giving up.
- Smoke tests need `pytest` and `httpx` for `python3`; without them it says so
  and relies on Railway's status.
- Deploying only some services (`make deploy SERVICES=...`) no longer moves the
  tag. After applying a migration, deploy all services.
- If Jev is down, `wi-criticality` cannot become ready, so a full deploy is not
  marked done even though the other services are live.

The one behaviour change with the check off: for demo numbers the answer is now
sent **before** recommendations are computed, so reply time for those numbers
drops and `wi.agent.reply.duration` no longer includes that work.

Redeploy the `grafana` service (not part of `make deploy`) to load the two new
alerts.

## Check the path, still off

On `wi-super-root` set
`CRITICALITY_URL=http://wi-criticality.railway.internal:8000`. This sends no
user data: it starts a canary that asks a made-up question 30 seconds after
start-up and then every 5 minutes. Wait for the log line
`criticality canary ok`. `criticality canary failed` gives the status:

| Status | Look at |
|---|---|
| `unavailable` | the URL, `INTERNAL_SERVICE_TOKEN` on both services, the private network |
| `timeout`, `provider_error` | wi-criticality's logs: Jev key, egress, Jev itself |
| `breaker_open` | repeated failures just before |

Alerts (both silent while `CRITICALITY_URL` is unset):

- no good canary answer for over 15 minutes;
- over 20% of checks on real demo turns failing in an hour (at least 3).

The canary adds about 290 requests a day to wi-criticality's own request and
token metrics. For real traffic use the agent's
`wi.agent.criticality.decisions`.

## Shadow

**First settle the data terms** (plan section 11, decision 1): demo users'
messages go to TypeSafe AI, in the United States. See the vendor row in
[security/POLICIES.md](security/POLICIES.md).

Set `FEATURE_CRITICALITY_MODE=shadow`. Send test messages from a demo number,
then look for:

- log lines `criticality decision` with `status=ok`;
- `wi.criticality.provider.duration` against the 500 ms timeout;
- `wi.agent.criticality.shadow_disagreements`: carousels `gate` would have
  removed. Review each one, and add the boundary cases to the dataset as your
  own anonymised rewrite.

## Gate

The current results are a smoke test, not proof: the examples are synthetic,
unreviewed and written alongside the question wording. Before `gate`:

1. **Independent labels.** At least two people who wrote neither the examples
   nor the wording label them blind (`wi_criticality.tools.review`), then
   adjudicate the disagreements. Record the agreement figures.
2. **A blind test set** written by someone who has not seen the bundle, kept
   outside the repository until the evaluation (`evaluate --data-dir`).
3. **Targets agreed and committed first**, overall and for health, safety,
   money and legal, housing and service searches (`evaluate --targets`). They
   apply to the upper bound: showing a false suppression rate under 2% with no
   misses takes 149 critical examples, and 5% takes 59, per category if the
   target is per category. Housing and service searches need their own
   categories to be judged separately.

Then set `FEATURE_CRITICALITY_MODE=gate`. In this mode a request scored below
the suppression line gets no carousels; everything else, including any failure,
behaves as before.

## Showing the score while testing

`FEATURE_CRITICALITY_SHOW_SCORE=true` on `wi-super-root` puts a line under each
checked reply (demo numbers, mode `shadow` or `gate`):

    [test] Jev criticality: 0.98 (critical) · cards follow if there are any

The reply then waits for the verdict. The check runs alongside the assistant,
so it is normally ready already; the wait is bounded by the history read (1 s)
and `CRITICALITY_TIMEOUT_MS`. The line is only sent, never added to the
conversation. Set it back to `false` when testing ends.

## Roll back

`FEATURE_CRITICALITY_MODE=off` on `wi-super-root` (unset `CRITICALITY_URL` too
to stop the canary). To return to an earlier classifier, set
`CRITICALITY_BUNDLE` on `wi-criticality`. No migration is involved.

## Not built

Dashboards for the new metrics; plan step 5 (letting critical requests bypass
Circle's relevance check) and everything in plan section 12.
