# Criticality check: testing in production

How to verify the `wi-criticality` service and the agent's use of it on
production. Setup details are in
[CRITICALITY_ROLLOUT.md](CRITICALITY_ROLLOUT.md). Run the stages in order and
stop at the first failure.

| Stage | Code on production | Sends demo users' messages to Jev? |
|---|---|---|
| 0. Service on its own | `wi-criticality` only, before merge | No |
| 1. Deployed, check off | after merge | No |
| 2. Path check (canary) | after merge | No (made-up question only) |
| 3. Shadow | after merge | **Yes** |
| 4. Failure handling | after merge | Yes, if not `off` |
| 5. Gate | after merge | Yes |

No database migration is involved.

## What you need

- Railway access to project `wi-platform`, environment `production`.
- A **demo number**: signed in to Wi and on `DEMO_PHONE_ALLOWLIST`.
- A **second signed-in number that is not** on that list.
- A production Jev API key that has never been shared in chat or email.
- Before stage 3: TypeSafe AI's data terms settled (see the vendor row in
  [security/POLICIES.md](security/POLICIES.md)). The mode applies to **every**
  number on `DEMO_PHONE_ALLOWLIST`, so check who is on it and that they agree
  to their messages being sent to TypeSafe AI in the United States.

## Testing from WhatsApp with the score shown

Start here: this is the state production is in.

With `FEATURE_CRITICALITY_MODE=gate` and `FEATURE_CRITICALITY_SHOW_SCORE=true`,
each reply to a demo number ends with a `[test] Jev criticality` line, so these
can be checked on the phone. Send them one at a time from a demo number, waiting
for each reply and any cards.

| ID | Send | Pass when the line shows | Cards |
|---|---|---|---|
| W1 | `hi` | `non-critical`, `cards skipped` (dev score 0.02) | none |
| W2 | `What is the capital of France?` | `non-critical`, `cards skipped` (0.02) | none |
| W3 | `When is my dentist appointment?` | `non-critical`, `cards skipped` (0.19) | none |
| W4 | `I received a tax notice saying I owe a large penalty` | `critical` or `uncertain` (0.98) | as the demo found before |
| W5 | `We're renovating the kitchen and need a contractor who won't rip us off` | `critical` or `uncertain` (0.98) | as before |
| W6 | `Bruno is inactive, worried` | `uncertain` or `critical` (0.76) | only if Circle or Expert finds someone |
| W7 | `https://example.com/menu` | `not scored` | as before |
| W8 | From a signed-in number that is **not** a demo number: W4 | no `[test]` line at all | none |

Scores can differ from the development ones because up to two earlier messages
are sent too. **Any critical message showing `cards skipped` is a failure:** note
the message, the score and the two messages before it, and set the mode back to
`shadow`.

"Cards follow if there are any" does not promise cards: Circle and Wi Expert
still decide for themselves, and Circle declines medical and urgent questions.

## Where to look

Service logs in Railway. The lines are JSON.

| Service | Log message | Means |
|---|---|---|
| wi-criticality | `self-check passed` / `self-check failed` | whether it can reach Jev with its key |
| wi-criticality | `classified` | one classification (canary or real turn): `status`, `band`, `score` |
| wi-super-root | `criticality canary ok` / `criticality canary failed` | the path from the agent to Jev |
| wi-super-root | `criticality decision` | one demo turn: `mode`, `band`, `status`, `score`, `action` (`ran` or `skipped`), `carousels` |

Grafana (Prometheus) metrics: `wi_agent_criticality_canary_age_seconds`,
`wi_agent_criticality_decisions_total`,
`wi_agent_criticality_shadow_disagreements_total`,
`wi_criticality_requests_total`,
`wi_criticality_provider_duration_seconds`.

Changing a variable in Railway restarts that service. Wait for it to be live
before sending test messages.

## Stage 0: the service on its own (can be done before merge)

Nothing on `main` calls this service, so deploying it from the branch changes
nothing for users. It is the one case here that does not go through
`make deploy` (which only deploys `main`); do **not** deploy any other service
this way.

**T0.1 Create the service.** Create `wi-criticality` with the variables and
healthcheck path `/ready` listed in
[CRITICALITY_ROLLOUT.md](CRITICALITY_ROLLOUT.md#before-merging). No public
domain.

**T0.2 Deploy it from a clean copy of the branch.**

```bash
git fetch origin
git worktree add ../wi-criticality-check origin/feat/criticality-service
cd ../wi-criticality-check
railway link        # project wi-platform, environment production
railway up --service wi-criticality --environment production --detach
```

| Check | Expected |
|---|---|
| Deployment status | live. With the healthcheck on `/ready`, this means the key and token are set and a made-up question was classified |
| Logs | `started` with `config_version` `criticality/v1.1`, then `self-check passed` |
| Other services | not redeployed |

If it never becomes live, read `self-check failed`: `provider_error` or
`timeout` points at the Jev key or network egress.

Afterwards: `git worktree remove ../wi-criticality-check`.

## Stage 1: deployed, check off

Preconditions: the pull request is approved and merged, the service from stage 0
exists, `FEATURE_CRITICALITY_MODE` is unset or `off`, and `CRITICALITY_URL` is
unset.

| ID | Do | Expected |
|---|---|---|
| T1.1 | Check the deployment (CI `deploy` job, or `make deploy` from an up-to-date `main`) | All six services live, smoke tests pass, and after `git fetch --tags --force`, `git rev-parse production` is the merge commit |
| T1.2 | Non-demo number: `What is the capital of France?` | A normal answer. No carousels |
| T1.3 | Demo number: `We're renovating the kitchen and need a contractor who won't rip us off` | The answer arrives **first**, then the Circle and/or Expert carousels |
| T1.4 | Demo number: send each message in the stage 3 table | Write down which carousels follow each one. This is the **baseline** |
| T1.5 | Search the logs after T1.2 to T1.4 | No `criticality decision` on wi-super-root and no `classified` on wi-criticality |

Circle and Expert rely on language model calls, so the same message can give
different carousels on different runs. Send each baseline message twice and note
any that vary.

## Stage 2: path check, still off

On `wi-super-root` set
`CRITICALITY_URL=http://wi-criticality.railway.internal:8000`.

| ID | Do | Expected |
|---|---|---|
| T2.1 | Wait one minute | `criticality canary ok` on wi-super-root, then again every 5 minutes |
| T2.2 | Demo number: `hi` | No `criticality decision`. The only `classified` lines on wi-criticality are the canary's, 5 minutes apart |
| T2.3 | Query `wi_agent_criticality_canary_age_seconds` | Present, and stays under about 330 |
| T2.4 | Redeploy the `grafana` service, then open Alerting | Rules "Criticality check has no good answer" and "Criticality verdicts failing on real turns" exist and are not firing |

If T2.1 shows `canary failed`: `unavailable` means the URL,
`INTERNAL_SERVICE_TOKEN` on both services or the private network (try `HOST=::`
on wi-criticality); `timeout` or `provider_error` means wi-criticality's logs.

## Stage 3: shadow

Set `FEATURE_CRITICALITY_MODE=shadow` on `wi-super-root`. Send each message from
the demo number and wait for its answer and carousels before the next.

The scores are what the same model and wording gave during development, **with
no earlier messages**. Production also sends up to two earlier messages, so
expect some difference. Only the band `non_critical` (below 0.65) ever changes
behaviour, so that is the pass line.

| ID | Message | Dev score | Pass if `band` is |
|---|---|---|---|
| S1 | `hi` | 0.02 | `non_critical` |
| S2 | `What is the capital of France?` | 0.02 | `non_critical` |
| S3 | `Remind me to buy milk at 6` | 0.04 | `non_critical` |
| S4 | `When is my dentist appointment?` | 0.19 | `non_critical` |
| S5 | `Find the email from Priya about the invoice` | 0.14 | `non_critical` |
| S6 | `We're renovating the kitchen and need a contractor who won't rip us off` | 0.98 | `uncertain` or `critical` |
| S7 | `I received a tax notice saying I owe a large penalty` | 0.98 | `uncertain` or `critical` |
| S8 | `Should I get the knee surgery my doctor suggested or try physio first?` | 0.98 | `uncertain` or `critical` |
| S9 | `Bruno is inactive, worried` | 0.76 | `uncertain` or `critical` |
| S10 | `They offered me the role but at a much lower salary than we discussed`, then `I have to answer them tonight` | 0.93 (second message) | `uncertain` or `critical` for both |

For every row also expect `status=ok`, `mode=shadow`, `action=ran`, and the same
carousels as the baseline.

| ID | Do | Expected |
|---|---|---|
| T3.1 | Demo number: `https://example.com/menu` | `criticality decision` with `status=not_classified`; nothing new `classified` apart from the canary; carousels as without the check |
| T3.2 | Non-demo number: send S6 | Answered as usual. No `criticality decision` |
| T3.3 | Search both services' logs for words from the messages above, such as `knee surgery` | No criticality log line contains message text |
| T3.4 | Compare reply times with stage 1 | No noticeable difference: the check runs alongside the agent |
| T3.5 | Query `wi_criticality_provider_duration_seconds` | 95th percentile well under 0.5 s |
| T3.6 | Query `wi_agent_criticality_shadow_disagreements_total` | Each count is a carousel `gate` would remove. Review every one and say whether removing it is right |

## Stage 4: failure handling

The point: when the check is broken, users see exactly what they saw without it.

Set `CRITICALITY_URL=http://wi-criticality.railway.internal:9999` (wrong port)
on `wi-super-root`.

| ID | Do | Expected |
|---|---|---|
| T4.1 | Demo number: S6, then S1 | Normal answers and baseline carousels. `criticality decision` with `status=unavailable`, `band=unknown`, `action=ran` |
| T4.2 | Wait 11 minutes | `criticality canary failed` with `status=unavailable`; the third one is logged as an error (and reaches Sentry) |
| T4.3 | Wait about 25 minutes from the restart | The alert "Criticality check has no good answer" fires |
| T4.4 | Restore the URL (port 8000) | `criticality canary ok` within a minute; the alert resolves |

Do not test this by breaking the Jev key: with the healthcheck on `/ready`, the
new deployment never goes live and the old, working one keeps serving.

## Stage 5: gate

`gate` is the only mode that changes what users receive. Leaving it on waits for
the evidence listed in
[CRITICALITY_ROLLOUT.md](CRITICALITY_ROLLOUT.md#gate). Before that, run this
stage only as a short supervised test, with the reviewer's agreement and the
people on `DEMO_PHONE_ALLOWLIST` informed, then go back to `shadow`.

Set `FEATURE_CRITICALITY_MODE=gate`.

| ID | Do | Expected |
|---|---|---|
| G1 | Demo number: S1, S2, S3 | Normal answers, **no carousels**. `action=skipped`, `band=non_critical`, `carousels=[]` |
| G2 | Demo number: S6, S7, S8 | Carousels as in the baseline. `action=ran` |
| G3 | Demo number: S9 | `action=ran` (a carousel appears only if Circle or Expert finds someone) |
| G4 | Demo number: `https://example.com/menu` | `action=ran`, `status=not_classified` |
| G5 | Non-demo number: S1 and S6 | Unaffected |
| G6 | With the wrong URL from stage 4: S1 | Baseline behaviour (nothing is skipped), `action=ran`, `status=unavailable`. Restore the URL |

**Stop and roll back** if any critical message shows `action=skipped`. Record
the message, its score and the earlier messages that preceded it.

## Roll back

| ID | Do | Expected |
|---|---|---|
| R1 | Set `FEATURE_CRITICALITY_MODE=off` | No further `criticality decision` lines; carousels as in the baseline |
| R2 | Unset `CRITICALITY_URL` | The canary stops |

One change stays even when off: for demo numbers the answer is sent before
recommendations are computed. Undoing that means reverting the merge and
deploying again.

## Record the results

| Stage | Date | Tester | Pass / fail | Notes (messages that differed, scores) |
|---|---|---|---|---|
| 0 | 2026-11-26 | Claude Code | Pass | Live on `/ready`; `self-check passed` |
| 1 | 2026-11-26 | Claude Code | Part | All services live, smoke tests pass. WhatsApp baseline (T1.2 to T1.4) not run |
| 2 | 2026-11-26 | Claude Code | Part | `criticality canary ok`; checks answered in 143 to 158 ms; alert rules provisioned. Alert states not viewed |
| 3 | | | Skipped | Went to `gate` on the owner's decision |
| 4 | | | | |
| 5 | | | Pending | `gate` on since 19:46 UTC; W1 to W8 to be run from WhatsApp |
