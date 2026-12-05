# Spec Delta

## Purpose

Stores and queries each user's tenant-isolated consulting knowledge graph of contacts, topics, proximity relationships, and grounded expertise claims, and cleans up user graph data upon account deletion.

## ADDED Requirements

### Requirement: Isolate consulting graph nodes, edges, and rollups per user
Every contact node, topic catalog entry, claim, evidence span, and precomputed score row in Postgres and Neo4j MUST be strictly scoped to a single `user_id`, preventing cross-user leakage during topic resolution, graph traversal, or candidate ranking.

#### Scenario: Query for user A never surfaces user B's contacts
- **WHEN** user A and user B have both connected their mailboxes and user A queries `POST /api/circle/ask`
- **THEN** only contacts extracted from user A's `user_id` partition are retrieved or returned

### Requirement: Resolve free-text consulting queries to the user's topic catalog with lexical fallback
When answering a `consulting_question`, the system SHALL map the user's question to weighted `topic_id` entries from that user's `ExpertiseTopic` catalog, falling back deterministically to alias and token matching if semantic/model topic resolution times out or returns empty.

#### Scenario: Alias phrasing resolves to catalog topic even when model resolution fails
- **WHEN** a user asks `"Who in my network knows K8s networking?"` and their catalog has `topic_kubernetes` with alias `"K8s"` while model resolution errors
- **THEN** deterministic alias fallback resolves `topic_kubernetes` and returns ranked candidates without failing the request

### Requirement: Rank candidate contacts by combined user proximity and expertise scores
Candidate retrieval MUST rank eligible contacts (`confidence >= MIN_CONFIDENCE` and `evidence_count > 0`) using a deterministic weighted formula combining `topic_relevance`, `expertise_score`, `confidence`, `proximity_score` (`relationship_strength` and `reachability`), `recency_score`, and `source_diversity_score`, never allowing a generative model to invent candidates or override numeric scores.

#### Scenario: Higher-proximity contact wins tie between equal experts
- **WHEN** contact X and contact Y both have `expertise_score == 0.82` and `confidence == 0.85` on a topic, and contact X has `proximity_score == 0.90` while contact Y has `0.25`
- **THEN** contact X ranks strictly ahead of contact Y

### Requirement: Return grounded quote evidence and warm-intro paths without contacting peers
Every consulting recommendation MUST include verified evidence metadata (`source_object_id`, `observed_at`, subject summary, and exact quote span) plus relationship context (direct proximity or 2-hop mutual `CO_PARTICIPATED` connector from Neo4j) and MUST never message the recommended contact automatically.

#### Scenario: Recommendation surfaces exact email quote and mutual connector read-only
- **WHEN** a consulting query matches a contact connected via mutual colleague Sarah
- **THEN** the response includes the verbatim supporting quote, proximity/expertise breakdown, and mutual connector context while sending zero outbound emails or WhatsApp messages to the contact

### Requirement: Respect user claim disputes and purge graph data on account deletion
Disputing a `(person_id, topic_id)` match (`POST /api/circle/person/{person_id}/topic/{topic_id}/dispute`) MUST immediately exclude fully disputed rollups from future rankings, and deleting a user account MUST purge that user's Neo4j consulting nodes/edges alongside cascading Postgres `expertise_*` rows.

#### Scenario: Disputed match is excluded and account deletion leaves zero orphan nodes
- **WHEN** a user disputes contact Z on a topic, queries again, and later deletes their account
- **THEN** contact Z is absent from the intermediate query and zero Neo4j or Postgres consulting records remain for `user_id` after deletion
