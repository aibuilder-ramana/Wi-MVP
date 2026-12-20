# Expert matcher: test-set results

Every change to the matcher (prompt, model, thresholds, rules, expert data) is
measured with `python -m wi_expert.evals_expert_match` (54 cases, see
`wi_expert/evals_expert_match.py`), run in production with
`--usage-as ramana-satyavarapu`. Record each run here: passed / wrong cards /
missed cards over all runs, and the cases whose pick changed between runs.
Wrong cards matter more than missed ones.

| Date | Change | Runs per case | Passed | Wrong | Missed | Unstable / notes |
|---|---|---|---|---|---|---|
| 2026-12-20 | Baseline: Phase 1 matcher (headline, topics, 300 chars of About) | 2 | 106/108 | 2 | 0 | "monolith split" -> the platform-engineering expert at 0.78 both runs; a reasonable pick, then accepted in the case |
| 2026-12-20 | #462 match documents (v1) | 2 | 107/108 | 1 | 0 | "tax notice not demo" -> the demo tax expert in 1 of 2 runs (scores of that run not recorded; three later runs: demo 0.91-0.94, real 0.82-0.84) |
| 2026-12-20 | #463 "real at 0.75 always wins" | 2 | 108/108 | 0 | 0 | Rule later dropped (Codex review): it lets a 0.75 real expert beat a 1.00 demo one, and the failure it targeted wasn't diagnosed |
| 2026-12-20 | #465: margin 0.20, no stale documents, documents v2 (expert-provided inputs only, temperature 0) | 3 | 160/162 | 2 | 0 | Wrong: "property dispute" and "divorce" -> the chartered accountant at 0.72 (1 run of 3 each; nobody else ranked) - his v2 document is generic ("tax, audits, compliance"). Fixed: "tax notice not demo" -> real CA 3/3 (0.88-0.96). Unstable: fintech llm agents (swapna/ramana), k8s vs serverless (martin/gourav), tax saving salaried (CA/demo), property dispute, divorce. Correct cards' lowest fits: 0.68-0.72 (k8s, monolith) |
| 2026-12-20 | #467: direct-evidence rule in the matcher, documents v3 (no bare umbrella words), +6 adjacent-field cases (60 cases) | 3 | 175/180 | 3 | 2 | Fixed: "property dispute" and "divorce" no card 3/3; all 6 adjacent-field cases 18/18; tax notice -> real CA 3/3 (0.82-0.88 vs demo 0.94, margin rule). Wrong: "fintech llm agents" -> srikanth-kasa 0.94, 3/3 (his v3 document: "making AI coding agents reliable in production... data security"; not in the case's accepted list - decision pending). Missed: "monolith split" 2/3 (nobody ranked; 1 run ramana 0.72) - the stricter rule's cost on a general engineering question. k8s vs serverless still carded 3/3 (0.72-0.78) |
