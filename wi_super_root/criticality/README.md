# The criticality check (wi_super_root/criticality)

One question: **how personally critical is a user's request?** It asks Jev,
TypeSafe AI's decision model, a yes/no ("noul") question and returns the
probability with a band.

The WhatsApp agent uses it, for demo numbers only, to decide whether the
Circle and Wi Expert carousels are worth computing. Design:
[docs/criticality/WI_INTELLIGENCE_GATEWAY_PROPOSED_PLAN.md](../../docs/criticality/WI_INTELLIGENCE_GATEWAY_PROPOSED_PLAN.md).
Turning it on: [docs/criticality/CRITICALITY_ROLLOUT.md](../../docs/criticality/CRITICALITY_ROLLOUT.md).

Until 2026-12-14 this was its own service, wi-criticality, reached over HTTP.
It now runs **inside wi-super-root**: `local.py` builds the engine once (a bad
bundle or Jev URL fails the agent's startup, as it failed the service's) and
the agent's client (`agent/answers/criticality/client.py`) calls it directly.

## Switching over from the old service

The client runs the check in-process whenever `JEV_API_KEY` is set on
wi-super-root, and otherwise still calls `CRITICALITY_URL` (the old service),
so production switches with variables alone:

1. Deploy (the old wi-criticality keeps running its last build; deploys no longer include it).
2. On wi-super-root set `JEV_API_KEY`, `CRITICALITY_BUNDLE` and, if used,
   `JEV_TIMEOUT_MS`, `CRITICALITY_LOG_HMAC_KEY` and `CRITICALITY_BREAKER_*`,
   copied from wi-criticality; then remove `CRITICALITY_URL`. The canary
   (`wi.agent.criticality.canary.age`) shows the new path working.
3. Delete the wi-criticality service on Railway.

## Request and answer

`local.classify(payload)` takes and returns the old `POST /v1/classify` bodies
(`contract.py`), so the client reads them exactly as before:

```json
{"request_id": "8f0e0c2a-5f3e-4f59-9a52-0d9d8f1d2c11", "classifier": "criticality",
 "prompt": "Bruno is inactive, worried", "context": [{"role": "user", "text": "..."}]}
```

```json
{"request_id": "8f0e0c2a-5f3e-4f59-9a52-0d9d8f1d2c11", "status": "ok", "band": "uncertain",
 "score": 0.77, "signals": {"critical": 0.77}, "config_version": "criticality/v1.1",
 "model": "jev-1.14.0", "latency_ms": 90}
```

- `status`: `ok`, `timeout`, `provider_error`, `invalid_output` or
  `breaker_open`. Anything but `ok` has band `unknown` and no score.
- Optional, for bundles with `"inputs": "conversation"` (v1.2): `conversation`
  (the agent's last 10 turns as `{"role": "user" | "wi", "text"}`, at most 20
  messages of 600 characters, never tool results), `summary` (older chats,
  1,500) and `about_user` (identity, preferences and matched memories,
  2,000). v1.0 and v1.1 ignore them.
- Limits: prompt 2,000 characters; at most 2 earlier messages of 500 each.
  A request outside them never reaches Jev (the agent sees "unavailable").

## What is sent to Jev

The prompt and the earlier messages (v1.0, v1.1), or the prompt, the
conversation, the summary and `about_user` (v1.2), with email addresses,
links and runs of seven or more digits masked (`redact.py`). `about_user`
holds what the user told Wi about themselves - preferences such as an
allergy, memories such as a family member's health - so v1.2 sends more
personal context than v1.1 (agreed by the owner 2026-11-30). Names, and health or money details
written in words, are **not** removed. No user id or phone number. Logs hold
scores and ids, never text. Only `https://api.typesafe.ai` is accepted.

## The Noul question

A **bundle** (`bundles/criticality/<version>/bundle.json`) is one released
version of the classifier: the pinned model, the questions, how their scores
combine, and the thresholds. The request it produces:

```json
{"model": "jev-1.14.0",
 "state": {"prompt": "...", "earlier_messages": ["..."]},
 // v1.2: "state": {"prompt": "...", "conversation": [{"from": "user", "text": "..."}],
 //                 "summary": "...", "about_user": "..."}
 "questions": {"critical": {"type": "noul", "instructions": "...",
                            "criteria": {"true": "...", "false": "..."}}}}
```

and the answer read back is `answers.critical.noul`, a probability from 0 to 1
([API](https://docs.typesafe.ai/api/system-one.md),
[noul guide](https://docs.typesafe.ai/primitives/noul.md)). Writing rules that
matter here: one condition per question; phrase it so a high value means yes;
Jev reads literally, so put boundary cases in the criteria; name the part of
`state` you mean in backticks.

| Bundle | Notes |
|---|---|
| `criticality/v1.0` | First draft. Suppressed "Bruno is inactive, worried" (0.45). |
| `criticality/v1.1` (default) | One condition; counts a short worry about a named someone. [dev](bundles/criticality/v1.1/report-dev.md) and [holdout](bundles/criticality/v1.1/report-holdout.md) reports. |
| `criticality/v1.3` | Extends v1.1 to count substantive planning for a real personal milestone, such as a close friend's bachelor party. Generic ideas, fictional events, routine gatherings and event lookups stay outside the milestone criterion. |

Select the milestone bundle with `CRITICALITY_BUNDLE=criticality/v1.3`. It uses
the same model, earlier-message context and thresholds as v1.1. The local
benchmark can include the milestone cases with
`python -m scripts.benchmark_wi_criticality --milestones --output docs/criticality/benchmarks/wi-criticality-v1.3-benchmark.html`.

## How much to trust the scores

Not much yet. The checked-in examples are synthetic, unreviewed, and written by
the author of the wording: treat their results as a smoke test, not as
validation. Reports show the bounds each count allows: no misses in 31 critical
examples still allows a true miss rate near 9%. Showing under 2% takes 149 with
none missed. See [the gate steps](../../docs/criticality/CRITICALITY_ROLLOUT.md#gate).

**Pass marks** go in a file committed before the results are seen, and apply to
the upper bound of the false suppression rate:

```json
{"max_false_suppression_upper": 0.02, "categories": {"health": 0.05, "safety_urgent": 0.05}}
```

Pass it with `evaluate --targets <file>`; too few examples fail it.

**Blind labelling** by someone else:

    python -m wi_super_root.criticality.tools.review export --split holdout --out sheet-asha.csv
    python -m wi_super_root.criticality.tools.review compare sheet-asha.csv sheet-ravi.csv

The sheet carries messages only. `compare` reports agreement and Cohen's kappa
and lists what to adjudicate (holdout items by id). Keep filled sheets out of
the repository until adjudication is done. A blind test set can live in any
folder: `evaluate --data-dir <folder>`.

## Teaching it: add examples, evaluate, release

Jev is not fine-tuned on customer data, so improvement happens here: better
wording, narrower questions, fitted thresholds, and (with enough examples)
fitted weights over several questions. Run from the repo root; `evaluate` and
`tune` need `JEV_API_KEY` and cache answers in `data/.cache/`.

1. **Add** labelled examples ([data/README.md](data/README.md)):

       python -m wi_super_root.criticality.tools.add_example --prompt "My heater died and we have a newborn" \
           --label critical --category home_services --group heater

2. **Change:** copy the newest bundle to a new version folder and edit the
   wording. Never edit a released bundle.
3. **Tune** thresholds on the dev examples (add `--fit-weights` for a
   multi-question bundle with at least 50 examples of each label):

       python -m wi_super_root.criticality.tools.tune --bundle criticality/v1.1 \
           --max-false-suppression 0.02 --write criticality/v1.2

4. **Evaluate** against the current bundle, on dev while iterating and on the
   holdout once at the end:

       python -m wi_super_root.criticality.tools.evaluate --bundle criticality/v1.2 --compare criticality/v1.1 \
           --split holdout --max-false-suppression 0.02 \
           --report wi_super_root/criticality/bundles/criticality/v1.2/report-holdout.md

5. **Review** in a pull request with the reports. CI checks the dataset
   (duplicates, split, detected personal data, holdout text quoted in a
   bundle) without calling Jev.
6. **Release** by setting `CRITICALITY_BUNDLE` (or the default in
   `config.py`); roll back the same way. No agent change.

## Settings

| Variable | Default | |
|---|---|---|
| `JEV_API_KEY` | none | secret; without it every answer is `unknown` |
| `JEV_BASE_URL` | `https://api.typesafe.ai` | |
| `JEV_TIMEOUT_MS` | 500 | no retry |
| `CRITICALITY_BUNDLE` | `criticality/v1.1` | |
| `CRITICALITY_BREAKER_FAILURES` | 5 | consecutive failures that open the breaker |
| `CRITICALITY_BREAKER_COOLDOWN_SECONDS` | 60 | then one call tests it |
| `CRITICALITY_LOG_HMAC_KEY` | none | set to log a keyed prompt hash |
| `INTERNAL_SERVICE_TOKEN` | none | required |

On `wi-super-root`: `FEATURE_CRITICALITY_MODE`, `FEATURE_CRITICALITY_SHOW_SCORE`
(testing only: the score under each checked reply), `JEV_API_KEY` and the
settings above (or, until the switch-over, `CRITICALITY_URL`),
`CRITICALITY_TIMEOUT_MS` (800) and
`CRITICALITY_CANARY_INTERVAL_SECONDS` (300). Once configured, the agent sends
a made-up question on that interval and reports
`wi.agent.criticality.canary.age`, in any mode.

Tests:
`pytest wi_super_root/criticality/tests tests_e2e/test_criticality_contract.py`.
