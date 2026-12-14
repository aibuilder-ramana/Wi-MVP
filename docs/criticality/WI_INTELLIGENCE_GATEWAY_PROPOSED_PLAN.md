# Wi Intelligence Gateway: proposed plan

Status: steps 0 to 3 implemented, not deployed, check off by default (see [CRITICALITY_ROLLOUT.md](CRITICALITY_ROLLOUT.md) and the notes below). Reconciles `WI_INTELLIGENCE_GATEWAY_PLAN.md` (the "earlier plan", not checked in) with the Codex revision ("Codex plan"). Code and vendor facts checked on 2026-11-24.

## Implementation notes (2026-11-25)

Where the code differs from, or adds to, the text below:

- **Default bundle is `criticality/v1.1`.** v1.0 (the single question as first drafted) scored "Bruno is inactive, worried" 0.45, below the suppression line. v1.1 scores it 0.76 to 0.77.
- **Benchmark so far:** 155 synthetic examples, drafted by the same author as the wording and not yet reviewed by a person. This is not the 200-prompt benchmark of the original gateway plan, which is not in the repository. On them v1.1 suppressed no critical example in either split. Treat that as optimistic.
- **Latency:** 60 calls from a development machine through the service: median 73 ms, 95th percentile 161 ms. Not yet measured from Railway.
- A third agent module, `criticality_gate.py`, holds the mode logic, keeping `pipeline.py` smaller.
- Links and long numbers are masked as well as emails and phone numbers.

Added after a second review (2026-11-25):

- The thread is read **alongside** the agent, not before it; messages added after the turn started are left out of the context. The answer does not wait for the read.
- `GET /ready` (separate from `/health`) passes only after a real classification. The agent runs a canary whenever `CRITICALITY_URL` is set, **including in `off` mode**; it carries a made-up question only. Two alerts watch it and the failure rate.
- The `production` tag moves only after Railway reports every service live and the smoke tests pass.
- Evaluation reports show confidence bounds and can judge agreed pass marks on them; a blind labelling tool was added. Current results remain a smoke test, not validation.

## 1. Summary

- A new, stateless service, `wi-criticality`, answers one question: **how personally critical is this request?** It uses Jev, a decision model from TypeSafe AI.
- The WhatsApp agent calls it for demo-allowlisted numbers only, and uses the result to decide whether to compute the Circle and Wi Expert carousels (the "people you might ask" and expert cards sent after an answer).
- The answer text, the agent's tool choice and the existing recommendation logic do not change. Non-demo users are unaffected.
- Any failure means today's behavior.
- Improving the classifier is a repeatable loop: add labelled examples, evaluate, release a new versioned configuration. Jev itself cannot be trained on our data (section 7).

**In Phase 1, Jev can only remove carousels, never add one.** It saves LLM calls and unwanted cards. It does not fix missed recommendations (section 11, decision 2).

## 2. How the two plans were reconciled

| Topic | Earlier plan | Codex plan | Proposed |
|---|---|---|---|
| Where it lives | `agent/decision/` | `agent/decision_engine/` | **Separate service** `wi_super_root/criticality/`, with a small client in the agent |
| Latency | Says Jev adds none because carousels follow the answer | Notes that recommendations are computed **before** the answer is sent; reorder | **Codex is right.** Reorder first, as its own change |
| Critical result (0.85 or more) | Skip Circle's relevance classifier | Keep it; Jev is only an outer gate | **Codex.** That step also holds the safety exclusions and switches to the demo template user ([step01:68](../../wi_super_root/demo/circle/steps/step01_classify_relevance.py#L68)) |
| Conversation context | Last 4 turns | 2 earlier user messages, strictly filtered | **Codex**, plus filtering of system-written text (section 6) |
| `off` mode | Today's behavior | Today's behavior, but also reorders sending | `off` equals the behavior **after** the reorder change |
| Thresholds | Environment config | Environment config | Stored **with the versioned classifier configuration** in the service, so wording and thresholds are released together |
| Cost tracking | Add to the LLM usage ledger | Only if usage data is compatible | Service metrics only (Jev reports input tokens; the service has no database) |
| Prompt correlation in logs | Hash | Keyed hash | Request ID, plus a keyed hash in the service |
| Benchmark data | Built from shadow traffic, yet only hashes are logged | 200-prompt benchmark after shadow | **Offline benchmark before shadow**, on written or synthetic examples. Real prompts are never harvested from logs |
| Vendor contract | Unknown | Confirm before building | Mostly answered by the vendor's docs (section 8) |
| Improving the classifier | Tune thresholds | Not covered | Dataset, evaluation and release loop (section 7) |

## 3. Architecture

```text
WhatsApp message (demo number, mode != off)
        |
 wi-super-root (agent)
        |-- read up to 2 earlier user messages, filter them
        |-- start classify() ------------> wi-criticality ------> api.typesafe.ai
        |-- run the LangGraph agent             |  limits, masking, breaker
        |-- SEND THE ANSWER                     |  versioned classifier config
        |-- await classify() result <-----------+  score + band
        |-- apply the mode's rule
        `-- compute and send eligible carousels
```

Ownership:

| `wi-criticality` owns | The agent owns |
|---|---|
| Jev credentials and client | Who is eligible (demo allowlist) |
| Question wording, criteria, thresholds, version | The `off` / `shadow` / `gate` mode |
| Timeout and circuit breaker | Building and filtering context |
| Example dataset, evaluation and tuning tools | What a band means for carousels |

The service has no database, no Kafka and no user identifiers. Its only Wi dependency is `llm_gateway` (logging, telemetry, PII masking, service-token check). It does not import `wi_common` or agent code, so other callers can use it later.

**Trade-off.** A separate service adds a Railway service, a Dockerfile, a lockfile and deploy wiring, plus one network hop. The hop does not delay the answer because the call runs alongside the agent. The cheaper option, an in-process package, would not give the independence asked for.

### 3.1 API contract

`POST /v1/classify`, header `X-Service-Token`, private network only.

```json
{
  "request_id": "uuid",
  "classifier": "criticality",
  "prompt": "Bruno has been inactive for two days, I'm worried",
  "context": [{"role": "user", "text": "My dog is nine years old"}]
}
```

```json
{
  "request_id": "uuid",
  "status": "ok",
  "band": "critical",
  "score": 0.91,
  "signals": {"critical": 0.91},
  "config_version": "criticality/v1.0",
  "model": "jev-1.14.0",
  "latency_ms": 180
}
```

(Values are illustrative.)

- `status`: `ok`, `timeout`, `provider_error`, `invalid_output` or `breaker_open`. Anything but `ok` returns band `unknown` with a null score.
- A classification failure is still HTTP 200. Only authentication and request-schema errors are 4xx.
- Limits enforced by the service: prompt up to 2,000 characters, up to 2 context messages of 500 characters each.
- `GET /health` reports status and the deployed commit.
- `classifier` is a field so later classifiers can be added without a new endpoint.

### 3.2 Service layout

```text
wi_super_root/criticality/
  main.py            FastAPI app: /health, /v1/classify
  contract.py        request and response models
  engine.py          classify(); never raises
  policy.py          score -> band
  breaker.py         failure count and cooldown, per process
  config.py          environment settings
  providers/         base.py, jev.py, fake.py
  bundles/criticality/v1.0/bundle.json
  data/examples/     *.jsonl, plus README (labelling guide)
  tools/             add_example.py, evaluate.py, tune.py
  tests/
  Dockerfile, pyproject.toml, requirements.lock
```

A **bundle** is one released version of the classifier: Jev model ID, questions, instructions, criteria, optional score weights and thresholds. Released bundles are never edited; a change is a new folder.

## 4. Routing policy

| Mode | Behavior |
|---|---|
| `off` (default) | No classification calls |
| `shadow` | Classify and record; carousels unchanged |
| `gate` | Apply the table below |

| Score | Band | `gate` behavior |
|---|---|---|
| below 0.65 | `non_critical` | Skip both Circle and Expert |
| 0.65 to below 0.85 | `uncertain` | Run both existing pipelines |
| 0.85 or more | `critical` | Run both existing pipelines, tagged critical |
| none | `unknown` | Run both existing pipelines |

- Only the 0.65 line changes behavior in Phase 1. The 0.85 line is recorded for the Phase 2 decision.
- All existing checks still apply: Circle's relevance and sensitive-situation exclusions, the Expert picker's fit check, and Circle's two-finalist minimum.
- 0.65 and 0.85 are starting values carried over from both plans. The vendor suggests starting at 0.3 and 0.7 and warns against fitting thresholds to a few cases ([Noul docs](https://docs.typesafe.ai/primitives/noul.md)). Set the final values from the benchmark and shadow data. Wrongly suppressing a useful carousel is the main user-visible risk, so the suppression line should lean low.
- The Jev result is not passed into the agent's prompt in Phase 1.

## 5. Changes to existing code

### 5.1 First change: send the answer before computing recommendations

Today `_answer_signed_in` ([pipeline.py:318](../../wi_super_root/whatsapp/turns.py#L318)) calls `_queue_demo_carousels`, which computes recommendations, before `_answer_via_agent` sends the reply. Demo users therefore wait for Circle and Expert work before seeing their answer. This change stands on its own and ships without Jev.

- Split `_recommendation_query` from recommendation computation. The LinkedIn replay **must stay before sending**, because it replaces the answer.
- Move computation and carousel sending after `send_agent_reply`, with their own error handling, so a failure there never produces the apology message or a failed status.
- Pass the effective question to the carousel senders. Today they receive `turn.body`, so after a LinkedIn replay the Circle card's prefilled message quotes the LinkedIn message instead of the career question.
- Note on metrics: reply duration for demo numbers will drop, because it no longer includes recommendation time.

### 5.2 Second change: call the service

- Demo number and mode not `off`: build context, then start the classify task before invoking the agent.
- Skip the call when the message is only a URL (for example a LinkedIn profile link). If a replay changes the effective question, cancel the first task and classify the replayed question.
- After sending the answer: in `gate`, await the result and apply section 4. In `shadow`, compute carousels as usual and record the result without waiting on it first.
- Cancel the task if the agent run fails.
- Shadow comparison needs no recommendation changes: record the Jev band next to whether each source produced a carousel. "Non-critical, but a carousel was produced" is the number to review.

### 5.3 Files touched

| File | Change |
|---|---|
| `wi_super_root/whatsapp/turns.py` | Sections 5.1 and 5.2 |
| `wi_super_root/agent/answers/criticality/client.py` (new) | HTTP client; returns `unknown` on any error; never raises |
| `wi_super_root/agent/answers/criticality/context.py` (new) | Context building and filtering |
| `wi_super_root/config.py` | Service URL and client timeout |
| `wi_common/config/__init__.py` | One flag, `criticality_mode` |
| `wi_super_root/telemetry.py` | New instruments |
| `wi_super_root/tests/` | Updated flag stub, new tests |
| `.github/workflows/tests.yml`, `deps-audit.yml` | Install, lint, type check, test, audit and deploy the new service |
| `scripts/deploy.sh`, `scripts/lock_deps.sh` | Add the service |
| `docker-compose.yml`, `mypy.ini`, `.coveragerc` | Add the service |
| `docs/security/POLICIES.md` | Add TypeSafe AI as a data processor |

**Unchanged:** agent graph, tools and prompts; `agent/recommendations/`; the WhatsApp webhook; `llm_gateway`; the database (no migration).

### 5.4 Configuration

| Service | Variable | Default |
|---|---|---|
| agent | `FEATURE_CRITICALITY_MODE` | `off` |
| agent | `CRITICALITY_URL` | empty (treated as `unknown`) |
| agent | `CRITICALITY_TIMEOUT_MS` | 800 |
| both | `INTERNAL_SERVICE_TOKEN` | existing secret |
| wi-criticality | `JEV_API_KEY` | none |
| wi-criticality | `JEV_BASE_URL` | `https://api.typesafe.ai` (only approved hosts accepted) |
| wi-criticality | `JEV_TIMEOUT_MS` | 500 |
| wi-criticality | `CRITICALITY_BUNDLE` | `criticality/v1.0` |
| wi-criticality | breaker failures and cooldown | 5 failures, 60 s |
| wi-criticality | `CRITICALITY_LOG_HMAC_KEY` | none |

## 6. Context and privacy

Sent to Jev: the effective current question and at most two earlier user-written messages.

Filtering, in the agent:

- Human messages only. No tool messages or artifacts, assistant replies, email or calendar content, connector results, contact or Circle candidate lists, user IDs or phone numbers.
- Remove the `[Pending-action classifier: ...]` prefix the agent adds to some messages.
- Drop scheduled-task messages (they start with `SCHEDULED_TASK_NOTE`).
- Read the checkpoint alongside the agent run and keep only messages added before the turn started; send the current question explicitly. Bound the read (1 s); on timeout send no context.

The service then masks email addresses and phone numbers and enforces the length limits.

**Residual risk:** the user's own words can still contain names, health or money details. Masking does not remove these. This is why decision 1 in section 11 comes before any real prompt is sent.

Logs never contain raw prompts or context.

## 7. Adding examples and improving the classifier

### 7.1 What "learning" means with Jev

The vendor states: "Jev is not fine-tuned or LoRA-adapted with customer data" ([models](https://docs.typesafe.ai/models.md)). No feedback, training-upload or per-customer model feature was found in the pages checked. Improvement happens on our side, in this order of effort:

1. **Wording:** sharpen the question's instructions and its `true` / `false` criteria, including boundary cases.
2. **Reference material:** add a short rubric to the request's `state`.
3. **Decomposition:** replace one broad question with several narrow yes/no questions in one request (for example personal stakes, value of another person's experience, urgency) and combine them in code. The vendor recommends narrow questions.
4. **Thresholds:** fit them to the development set.
5. **Learned weights:** once there are enough labelled examples, fit a small model (such as logistic regression) over the narrow question scores. This is the step that learns directly from our examples, and it runs inside our service.

Putting worked examples inside the instructions is not documented by the vendor. Treat it as an experiment that must win on the evaluation.

v1.0 uses the single criticality question from the earlier plan. Decomposed versions compete against it offline.

### 7.2 Example format

One JSON object per line in `data/examples/`:

```json
{"id": "pet-001", "group": "pet-health", "prompt": "Bruno is inactive, worried", "context": [], "label": "critical", "category": "pet_health", "split": "dev", "source": "handwritten", "note": "Changed behavior in the user's own pet"}
```

- `label`: `critical`, `non_critical` or `ambiguous`. Ambiguous cases are reported but not used to fit thresholds.
- `split`: `dev` or `holdout`, assigned once per `group` so near-duplicates stay together.
- Sources are handwritten or synthetic. A real demo conversation is added only as a person's anonymized rewrite, never copied from logs.

### 7.3 Release loop

1. **Add:** `python -m wi_super_root.criticality.tools.add_example` validates the entry, rejects duplicates and detected personal data, and appends it.
2. **Change:** create a new bundle folder with new wording, questions or weights.
3. **Tune:** `tools.tune` fits thresholds and weights on `dev` only.
4. **Evaluate:** `tools.evaluate` calls Jev, caches answers by bundle and example, and reports precision and recall per band, **false suppression rate** (critical examples scored below the suppression line), per-category results, calibration and the difference from the active bundle.
5. **Review:** open a pull request with the new bundle and its report. CI runs offline checks only (schema, duplicates, holdout text leaking into criteria, detected personal data, tests with the fake provider). The live evaluation needs the API key and is run by hand.
6. **Release:** promote only if the holdout targets are met. Switch with `CRITICALITY_BUNDLE`; roll back the same way.

Holdout examples are never used to write criteria or fit values. When holdout failures start shaping the wording, move those examples to `dev` and add fresh holdout ones.

A bundle release needs no agent code change. Pushes to `main` currently deploy every service; `scripts/deploy.sh wi-criticality` deploys this one alone.

## 8. Jev: what is known

From the vendor's pages, to be confirmed with a first test call:

| Item | Finding |
|---|---|
| Endpoint | `POST https://api.typesafe.ai/v1/systemone`, bearer API key ([API reference](https://docs.typesafe.ai/api/system-one.md)) |
| Request | `model`, `state`, `questions`; a Noul (yes/no) question takes `instructions` and optional `criteria` |
| Response | `answers.<name>.noul`: probability of "yes", 0 to 1; plus `model` and token `usage` |
| Version | Pin `jev-1.14.0`; do not use `jev-latest`, which moves between releases |
| Price | $0.042 per million input tokens; output free. A 1,000-token request costs about $0.00004 |
| Errors | 429 and 529 mean back off. We do not retry; we fall back |
| Latency | No SLA found. Measure from Railway before relying on 500 ms |
| Data use | Vendor says it does not train on requests. Hosted in the United States. No fixed retention period found ([privacy policy](https://typesafe.ai/legal/privacy-policy)); zero data retention is mentioned for enterprise customers ([models](https://docs.typesafe.ai/models.md)) |

Not yet read: the Data Processing Agreement, terms of service and account rate limits. Some third-party tutorials show a different API host; use only the vendor's.

## 9. Failure handling and telemetry

- Jev timeout 500 ms, no synchronous retry. The breaker skips Jev after repeated failures.
- The agent's client has its own timeout and treats every error, including an unreachable service, as `unknown`.
- The service starting, failing or being absent must never affect agent startup or the answer.

Metrics, with bounded labels and never one series per user:

- Service: calls by status and band, Jev latency, input tokens, breaker state, bundle and model version.
- Agent: mode, band, status, Circle and Expert invoked or skipped, cards produced, answer latency and recommendation latency, shadow disagreements.

## 10. Delivery, tests and acceptance

### 10.1 Delivery order

Each step is a separate pull request.

| Step | Deliverable | Needs |
|---|---|---|
| 0 | Send the answer before computing recommendations (5.1) | Nothing |
| 1 | Service with fake provider, contract, policy, breaker, tests; CI and deploy wiring | Railway service created **before** merge, or the deploy step fails |
| 2 | Dataset, tools, Jev provider, bundle v1.0; run the 200-prompt benchmark (40/40/40/40/20/20 mix from the original gateway plan) on synthetic or written examples | API key |
| 3 | Agent client, context filtering, `shadow` for demo numbers | Decision 1 |
| 4 | Review shadow data and set the suppression line; enable `gate` | Targets met (decision 4) |
| 5 | Reassess: may critical results bypass Circle's generic relevance check? Only after the medical, legal, financial, credential and emergency exclusions are a separate safety rule | Phase 1 data |

On Railway, confirm the private address is reachable; some environments need the service to listen on IPv6. The earlier plan records that GitHub Actions had run out of free minutes; check this before relying on automatic deploys.

### 10.2 Required tests

- Service: threshold boundaries (0.65 and 0.85 exactly), malformed Jev output, timeout, 429/529, breaker open and recovery, authentication, length limits, masking, bundle loading.
- Agent: non-demo numbers and `off` mode make no call; `shadow` never changes carousels; each band in `gate`; service down; LinkedIn replay and URL-only messages; context filtering; a carousel failure leaves the answer and status intact; the answer is sent while classification is still pending.
- Existing tests in `test_pipeline.py` keep passing.

### 10.3 Acceptance criteria for Phase 1

- Only demo-allowlisted numbers' messages reach Jev, and only when the mode is not `off`.
- `off` behaves as after step 0; `shadow` changes nothing the user sees.
- Any failure gives today's recommendation behavior.
- In `gate`, non-critical requests skip both recommendation pipelines.
- Answer latency does not depend on Jev, the context read or carousel computation.
- Existing safety and fit checks are intact.
- No connector-derived data is sent; no raw prompts are logged.
- The active bundle meets the agreed holdout targets.
- A new example can be added, evaluated and released without changing agent code.

## 11. Decisions needed

| # | Decision | Recommendation |
|---|---|---|
| 1 | Are TypeSafe's data terms acceptable for demo users' messages? | Read the DPA, ask about zero data retention and retention periods, and tell demo users. Steps 0 to 2 can proceed meanwhile |
| 2 | Is it acceptable that Phase 1 only removes carousels? A worried pet-health message is likely still blocked by Circle's medical exclusion, and the Expert pool has no pet expert | Accept for Phase 1. Handle in step 5 with the separate safety rule and a pet-care expert |
| 3 | Where should the suppression line start? | Benchmark both 0.3 and 0.65; take the one that meets the false suppression target |
| 4 | What are the benchmark targets? | Use the original plan's targets and add a maximum false suppression rate, agreed before step 2 results are seen |
| 5 | Who labels examples and approves bundles? | One owner, with a short labelling guide in `data/README.md` |

## 12. Later (not in Phase 1)

More classifiers through the same endpoint; passing the result to the agent as a hint; retrieving Circle and Expert evidence before the answer (adds latency); heavy or asynchronous requests; rollout beyond demo numbers; an opt-in store of real examples, which would need consent, retention rules and a database.
