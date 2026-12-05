# Evaluation: criticality/v1.2 on dev

Generated 2026-11-30 16:39 UTC. Model `jev-1.14.0`. Suppression line 0.65, critical line 0.85.

112 examples: 50 critical, 55 non-critical, 7 ambiguous (not in the rates), 0 with no answer.

Each range is what that count allows (exact binomial; each end holds with 95% confidence). With no misses, showing a false suppression rate under 2% takes 149 critical examples. The ranges describe these examples only, not real messages unlike them.

| Metric | Value |
|---|---|
| False suppression rate (critical below the line) | 0.0% (0 of 50; 0.0% to 5.8%) |
| Suppression rate (non-critical below the line) | 100.0% (55 of 55; 94.7% to 100.0%) |
| Critical band precision | 100.0% (49 of 49; 94.1% to 100.0%) |
| Critical band recall | 98.0% (49 of 50; 90.9% to 99.9%) |
| Non-critical band precision | 100.0% (55 of 55; 94.7% to 100.0%) |
| Non-critical band recall | 100.0% (55 of 55; 94.7% to 100.0%) |
| Brier score (lower is better) | 0.012 |

## By category

| Category | Examples | non_critical | uncertain | critical | Critical suppressed |
|---|---|---|---|---|---|
| family_relationships | 11 | 3 | 0 | 8 | 0 of 8 (up to 31.2%) |
| follow_up | 3 | 2 | 0 | 1 | 0 of 1 (up to 95.0%) |
| general_knowledge | 12 | 12 | 0 | 0 | none labelled critical |
| health | 12 | 3 | 0 | 9 | 0 of 9 (up to 28.3%) |
| home_services | 7 | 0 | 1 | 6 | 0 of 6 (up to 39.3%) |
| money_legal | 10 | 4 | 0 | 6 | 0 of 6 (up to 39.3%) |
| personal_lookup | 7 | 7 | 0 | 0 | none labelled critical |
| pet_health | 10 | 3 | 1 | 6 | 0 of 7 (up to 34.8%) |
| routine_task | 3 | 3 | 0 | 0 | none labelled critical |
| safety_urgent | 3 | 0 | 0 | 3 | 0 of 3 (up to 63.2%) |
| small_talk | 13 | 13 | 0 | 0 | none labelled critical |
| with_context | 12 | 7 | 0 | 5 | 0 of 5 (up to 45.1%) |
| work_education | 9 | 4 | 0 | 5 | 0 of 5 (up to 45.1%) |

## Calibration

| Score range | Examples | Share labelled critical |
|---|---|---|
| 0.0 to 0.2 | 45 | 0.0% |
| 0.2 to 0.4 | 9 | 0.0% |
| 0.4 to 0.6 | 1 | 0.0% |
| 0.6 to 0.8 | 1 | 100.0% |
| 0.8 to 1.0 | 49 | 100.0% |

## Opposite-band results

None.

## Compared with criticality/v1.1

| Metric | criticality/v1.1 | criticality/v1.2 |
|---|---|---|
| False suppression rate (critical below the line) | 6.0% (3 of 50; 1.7% to 14.8%) | 0.0% (0 of 50; 0.0% to 5.8%) |
| Suppression rate (non-critical below the line) | 100.0% (55 of 55; 94.7% to 100.0%) | 100.0% (55 of 55; 94.7% to 100.0%) |
| Critical band precision | 100.0% (46 of 46; 93.7% to 100.0%) | 100.0% (49 of 49; 94.1% to 100.0%) |
| Critical band recall | 92.0% (46 of 50; 82.6% to 97.2%) | 98.0% (49 of 50; 90.9% to 99.9%) |
| Non-critical band precision | 94.8% (55 of 58; 87.2% to 98.6%) | 100.0% (55 of 55; 94.7% to 100.0%) |
| Non-critical band recall | 100.0% (55 of 55; 94.7% to 100.0%) | 100.0% (55 of 55; 94.7% to 100.0%) |
| Brier score (lower is better) | 0.030 | 0.012 |

Examples whose band changed:

- `ctx-allergy-001` (critical): non_critical to critical
- `ctx-eviction-001` (critical): non_critical to critical
- `ctx-fever-001` (critical): non_critical to critical

