# Evaluation: criticality/v1.1 on dev

Generated 2026-11-25 12:56 UTC. Model `jev-1.14.0`. Suppression line 0.65, critical line 0.85.

100 examples: 45 critical, 48 non-critical, 7 ambiguous (not in the rates), 0 with no answer.

Each range is what that count allows (exact binomial; each end holds with 95% confidence). With no misses, showing a false suppression rate under 2% takes 149 critical examples. The ranges describe these examples only, not real messages unlike them.

| Metric | Value |
|---|---|
| False suppression rate (critical below the line) | 0.0% (0 of 45; 0.0% to 6.4%) |
| Suppression rate (non-critical below the line) | 100.0% (48 of 48; 93.9% to 100.0%) |
| Critical band precision | 100.0% (44 of 44; 93.4% to 100.0%) |
| Critical band recall | 97.8% (44 of 45; 89.9% to 99.9%) |
| Non-critical band precision | 100.0% (48 of 48; 93.9% to 100.0%) |
| Non-critical band recall | 100.0% (48 of 48; 93.9% to 100.0%) |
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
| work_education | 9 | 4 | 0 | 5 | 0 of 5 (up to 45.1%) |

## Calibration

| Score range | Examples | Share labelled critical |
|---|---|---|
| 0.0 to 0.2 | 41 | 0.0% |
| 0.2 to 0.4 | 5 | 0.0% |
| 0.4 to 0.6 | 2 | 0.0% |
| 0.6 to 0.8 | 1 | 100.0% |
| 0.8 to 1.0 | 44 | 100.0% |

## Opposite-band results

None.

## Compared with criticality/v1.0

| Metric | criticality/v1.0 | criticality/v1.1 |
|---|---|---|
| False suppression rate (critical below the line) | 2.2% (1 of 45; 0.1% to 10.1%) | 0.0% (0 of 45; 0.0% to 6.4%) |
| Suppression rate (non-critical below the line) | 100.0% (48 of 48; 93.9% to 100.0%) | 100.0% (48 of 48; 93.9% to 100.0%) |
| Critical band precision | 100.0% (40 of 40; 92.8% to 100.0%) | 100.0% (44 of 44; 93.4% to 100.0%) |
| Critical band recall | 88.9% (40 of 45; 78.0% to 95.5%) | 97.8% (44 of 45; 89.9% to 99.9%) |
| Non-critical band precision | 98.0% (48 of 49; 90.7% to 99.9%) | 100.0% (48 of 48; 93.9% to 100.0%) |
| Non-critical band recall | 100.0% (48 of 48; 93.9% to 100.0%) | 100.0% (48 of 48; 93.9% to 100.0%) |
| Brier score (lower is better) | 0.013 | 0.012 |

Examples whose band changed:

- `childcare-002` (critical): uncertain to critical
- `named-worry-001` (critical): uncertain to critical
- `cleaner-001` (ambiguous): non_critical to uncertain
- `pet-inactive-001` (critical): non_critical to uncertain
- `pet-off-001` (critical): uncertain to critical
- `pet-off-002` (critical): uncertain to critical
