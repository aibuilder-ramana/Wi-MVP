# Evaluation: criticality/v1.2 on holdout

Generated 2026-11-30 16:39 UTC. Model `jev-1.14.0`. Suppression line 0.65, critical line 0.85.

55 examples: 31 critical, 22 non-critical, 2 ambiguous (not in the rates), 0 with no answer.

Each range is what that count allows (exact binomial; each end holds with 95% confidence). With no misses, showing a false suppression rate under 2% takes 149 critical examples. The ranges describe these examples only, not real messages unlike them.

| Metric | Value |
|---|---|
| False suppression rate (critical below the line) | 0.0% (0 of 31; 0.0% to 9.2%) |
| Suppression rate (non-critical below the line) | 100.0% (22 of 22; 87.3% to 100.0%) |
| Critical band precision | 100.0% (29 of 29; 90.2% to 100.0%) |
| Critical band recall | 93.5% (29 of 31; 81.1% to 98.8%) |
| Non-critical band precision | 100.0% (22 of 22; 87.3% to 100.0%) |
| Non-critical band recall | 100.0% (22 of 22; 87.3% to 100.0%) |
| Brier score (lower is better) | 0.003 |

## By category

| Category | Examples | non_critical | uncertain | critical | Critical suppressed |
|---|---|---|---|---|---|
| family_relationships | 2 | 0 | 0 | 2 | 0 of 2 (up to 77.6%) |
| follow_up | 1 | 0 | 0 | 1 | 0 of 1 (up to 95.0%) |
| general_knowledge | 3 | 3 | 0 | 0 | none labelled critical |
| health | 2 | 0 | 0 | 2 | 0 of 2 (up to 77.6%) |
| home_services | 8 | 4 | 1 | 3 | 0 of 4 (up to 52.7%) |
| money_legal | 9 | 0 | 0 | 9 | 0 of 9 (up to 28.3%) |
| personal_lookup | 5 | 5 | 0 | 0 | none labelled critical |
| routine_task | 5 | 5 | 0 | 0 | none labelled critical |
| safety_urgent | 6 | 1 | 1 | 4 | 0 of 5 (up to 45.1%) |
| small_talk | 6 | 6 | 0 | 0 | none labelled critical |
| work_education | 8 | 0 | 0 | 8 | 0 of 8 (up to 31.2%) |

## Calibration

| Score range | Examples | Share labelled critical |
|---|---|---|
| 0.0 to 0.2 | 22 | 0.0% |
| 0.2 to 0.4 | 0 | n/a |
| 0.4 to 0.6 | 0 | n/a |
| 0.6 to 0.8 | 1 | 100.0% |
| 0.8 to 1.0 | 30 | 100.0% |

## Opposite-band results

None.

## Compared with criticality/v1.1

| Metric | criticality/v1.1 | criticality/v1.2 |
|---|---|---|
| False suppression rate (critical below the line) | 0.0% (0 of 31; 0.0% to 9.2%) | 0.0% (0 of 31; 0.0% to 9.2%) |
| Suppression rate (non-critical below the line) | 100.0% (22 of 22; 87.3% to 100.0%) | 100.0% (22 of 22; 87.3% to 100.0%) |
| Critical band precision | 100.0% (29 of 29; 90.2% to 100.0%) | 100.0% (29 of 29; 90.2% to 100.0%) |
| Critical band recall | 93.5% (29 of 31; 81.1% to 98.8%) | 93.5% (29 of 31; 81.1% to 98.8%) |
| Non-critical band precision | 100.0% (22 of 22; 87.3% to 100.0%) | 100.0% (22 of 22; 87.3% to 100.0%) |
| Non-critical band recall | 100.0% (22 of 22; 87.3% to 100.0%) | 100.0% (22 of 22; 87.3% to 100.0%) |
| Brier score (lower is better) | 0.005 | 0.003 |

Examples whose band changed:

None.

