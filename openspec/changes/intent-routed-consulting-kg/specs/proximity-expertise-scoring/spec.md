# Spec Delta

## Purpose

Builds each user's consulting knowledge graph from their connected email stream and computes per-contact proximity and per-topic expertise scores using deterministic thread analysis and a knowledge-distilled small language model.

## ADDED Requirements

### Requirement: Exclude the connected user's own aliases and automated senders
When processing events for `user_id`, the KG builder MUST resolve all connected email aliases belonging to `user_id` (`GoogleConnection.google_email` and `User.email`) as the ego node and MUST exclude self-addresses and `is_automated` / `noreply` senders from peer `ExpertisePerson` nodes.

#### Scenario: User with two connected Gmail addresses never recommends themselves
- **WHEN** a user has connected both `deepak@work.com` and `deepak@personal.com` and sends technical answers from `deepak@work.com`
- **THEN** neither address is created as a peer `ExpertisePerson` candidate for that user

#### Scenario: Automated transactional sender is skipped
- **WHEN** an event arrives from `noreply@github.com` or with `is_automated: true`
- **THEN** no `ExpertisePerson` row or proximity/expertise score is recorded for that sender

### Requirement: Compute normalized user proximity score from connected email interactions
For each human contact observed in `user_id`'s connected mailbox, the job SHALL compute `proximity_score`, `relationship_strength`, and `reachability` in `[0.0, 1.0]` deterministically from interaction volume, two-way reciprocity (user sent to contact AND contact sent to user), exponential recency decay, recipient intimacy (`1:1` weighted above mass-CC), and mutual co-participants.

#### Scenario: Recent reciprocal 1-on-1 contact outscores stale mass-CC contact
- **WHEN** contact A exchanged 6 two-way `1:1` emails with the connected user in the last 14 days and contact B appeared only on 25-recipient CC blasts 300 days ago
- **THEN** contact A receives a strictly higher `proximity_score` and `reachability` than contact B

#### Scenario: Co-participation updates mutual connection edges
- **WHEN** contacts A and C co-occur in non-broadcast human threads (`<= 10` participants) in the user's mailbox
- **THEN** the job records deduplicated mutual connection edges in Neo4j and `ExpertisePerson.known_person_ids`

### Requirement: Mine grounded topic claims with a knowledge-distilled SLM
For human-authored email bodies, the KG builder SHALL invoke a schema-constrained, knowledge-distilled small language model to extract `(topic_label, category, claim_role, confidence, evidence_quote)` claims (`advisor`, `practitioner`, `peer_endorsed`, or `seeker`) and MUST verify that every `evidence_quote` is an exact substring of the authored body before persisting.

#### Scenario: Hallucinated or paraphrased quote is rejected
- **WHEN** the distilled SLM emits a claim whose `evidence_quote` is not a verbatim substring of the authored email text
- **THEN** the validator drops that claim and persists zero ungrounded evidence rows

#### Scenario: Peer referral in an email credits the referred contact
- **WHEN** colleague A emails the user `"Ask Priya Raman, she led our SOC2 Type II audit last quarter"`
- **THEN** the job records a `peer_endorsed` claim on `"SOC2 Compliance"` for Priya Raman backed by that exact sentence

### Requirement: Roll up person-topic expertise scores separating advisors from seekers
The job SHALL roll up verified claims per `(user_id, person_id, topic_id)` into `expertise_score` and `confidence` in `[0.0, 1.0]` weighting `advisor`, `peer_endorsed`, and `practitioner` roles positively, assigning `0.0` positive expertise weight to `seeker` questions, deduplicating bursts within the same `thread_id`, and applying sample-size shrinkage (`n / (n + k)`).

#### Scenario: Contact who answers questions outscores contact who only asks
- **WHEN** contact P has 4 `advisor` claims answering `"Postgres Partitioning"` threads and contact Q has 4 `seeker` claims asking for help on `"Postgres Partitioning"`
- **THEN** contact P receives a positive `expertise_score` while contact Q is not recommended as an expert on `"Postgres Partitioning"`

#### Scenario: Periodic time-decay recompute refreshes scores without re-fetching Gmail
- **WHEN** the scheduled score-recompute job runs for `user_id` at a new timestamp `now`
- **THEN** `proximity_score` and `expertise_score` recency terms update deterministically from stored interaction stats and verified claims without calling the Gmail API or re-running the SLM

### Requirement: Execute idempotently across live redeliveries and catch-up replays
Processing a redelivered `IngestionEvent` or re-running score rollups for the same `(source_id, content_hash)` MUST NOT double-count interactions or duplicate claims, and MUST preserve user `circle_override` and `disputed` claim statuses.

#### Scenario: Duplicate Kafka delivery does not inflate proximity or expertise
- **WHEN** the same connected Gmail `IngestionEvent` is delivered twice due to at-least-once broker semantics
- **THEN** `interaction_count`, `evidence_count`, `proximity_score`, and `expertise_score` remain unchanged after the second delivery
