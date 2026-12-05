# Spec Delta

## Purpose

Provides a hosted, low-latency intent and criticality classification contract that separates critical or action-taking turns from non-critical peer-answerable consulting questions and standard factual lookups.

## ADDED Requirements

### Requirement: Classify inbound turns into intent and criticality classes
The router endpoint (`POST /v1/route`) SHALL classify an input message and optional conversation summary into exactly one primary label (`critical`, `consulting_question`, or `standard_question`) and return calibrated confidence in `[0.0, 1.0]`, a `critical_reason` code when critical, and a deterministic `target_pipeline` identifier.

#### Scenario: Non-critical domain consulting question routes to consulting graph
- **WHEN** a client sends `"Who in my network has negotiated enterprise Snowflake contracts recently?"` to `POST /v1/route`
- **THEN** the router returns label `consulting_question`, `is_critical: false`, and `target_pipeline: "consulting_kg"`

#### Scenario: Standard factual or personal lookup routes to standard question path
- **WHEN** a client sends `"What time is my flight to Austin tomorrow?"` to `POST /v1/route`
- **THEN** the router returns label `standard_question`, `is_critical: false`, and `target_pipeline: "personal_rag"`

#### Scenario: High-stakes or urgent turn routes to critical path
- **WHEN** a client sends `"Wire $25,000 to vendor account 8841 immediately before the 4pm cutoff"` to `POST /v1/route`
- **THEN** the router returns label `critical`, `is_critical: true`, a non-null `critical_reason`, and `target_pipeline: "critical_agent"`

### Requirement: Enforce deterministic critical safety overrides
The router MUST apply deterministic pre- and post-model safety rules so that external write actions (sending email, creating/canceling calendar events, deleting data, financial transfers) and high-risk domains (medical emergencies, acute legal/compliance deadlines, credential/security incidents) are ALWAYS classified as `critical`, regardless of model confidence on other labels.

#### Scenario: Write action phrased as a polite question still routes as critical
- **WHEN** a client sends `"Can you send an email to Sarah confirming we accept the settlement terms?"`
- **THEN** the router overrides any non-critical score and returns `label: "critical"` with `critical_reason: "external_write_action"`

#### Scenario: Medical or security emergency never routes to peer consulting
- **WHEN** a client sends `"Someone just used my corporate SSO token from an unknown IP, who should I ask?"`
- **THEN** the router returns `label: "critical"` with `critical_reason: "security_incident"` and MUST NOT select `consulting_kg`

### Requirement: Fail closed away from peer consulting on low confidence or model error
When router model confidence falls below the configured `consulting_confidence_threshold` or model inference errors/times out, the router MUST NOT route the turn to `consulting_kg`; ambiguous critical scores SHALL escalate to `critical_agent` and other low-confidence queries SHALL fall back to `personal_rag`.

#### Scenario: Ambiguous borderline critical score escalates safely
- **WHEN** the router model scores `critical` above the safety floor (e.g., `>= 0.30`) even if `consulting_question` has a slightly higher raw logit
- **THEN** the router classifies the turn as `critical` to avoid under-triaging high-stakes intent

#### Scenario: Model runtime failure falls back deterministically
- **WHEN** the hosted classifier model fails or exceeds its latency budget
- **THEN** deterministic safety rules still execute, critical triggers route to `critical_agent`, and remaining turns route to `personal_rag` with `degraded: true`

### Requirement: Pin router model artifact and expose audit telemetry
Every `POST /v1/route` response MUST echo the active `model_version` and `policy_version`, and the service MUST refuse startup if a configured router model artifact checksum does not match its manifest.

#### Scenario: Checksum mismatch refuses startup
- **WHEN** the router service starts with a model artifact whose SHA-256 digest differs from the configured manifest
- **THEN** startup fails immediately with a configuration integrity error

#### Scenario: Route response includes provenance metadata
- **WHEN** `POST /v1/route` succeeds on a valid request
- **THEN** the JSON response includes `model_version`, `policy_version`, `latency_ms`, and per-class probability scores
