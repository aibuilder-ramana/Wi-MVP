# OpenSpec review guide

Use this when reviewing planning PRs that add or change files under `openspec/changes/<change-id>/`.

## Preview markdown

| Where | How |
|--------|-----|
| **GitHub** | PR → **Files changed** → open a `.md` file → use rendered view (not diff-only) |
| **Cursor / VS Code** | Open the file → `Ctrl+Shift+V` (preview) or `Ctrl+K` then `V` (side-by-side) |

## Validate structure

```bash
openspec validate <change-id> --strict
```

Example for the intent-routed consulting KG change:

```bash
openspec validate intent-routed-consulting-kg --strict
```

## Default read order

1. `proposal.md` — problem and scope  
2. `design.md` — architecture, APIs, math, safety, privacy  
3. `specs/*/spec.md` — one file per capability (requirements + scenarios)  
4. `tasks.md` — implementation order (**after** spec approval only)

## How to comment

Include:

- **File + section** (or scenario title)
- **Issue:** what is wrong or missing
- **Suggestion:** preferred WHEN/THEN wording

## Sign-off topics (intent-routed-consulting-kg)

Post on the PR: `SIGN-OFF: <topic>` after reading the listed docs.

| Topic | Question | Docs |
|--------|----------|------|
| Safety / routing | Critical turns never hit consulting KG | `specs/intent-criticality-router/spec.md`, `design.md` |
| Privacy / retention | No durable full raw bodies | `specs/connected-email-ingestion/spec.md`, `design.md` |
| Proximity math | 1:1 vs CC, reciprocity, recency | `design.md`, `specs/proximity-expertise-scoring/spec.md` |
| Expertise evidence | Advisor/seeker, exact quotes | `specs/proximity-expertise-scoring/spec.md`, `specs/consulting-knowledge-graph/spec.md` |
| Ingestion contract | Metadata fields on Kafka events | `specs/connected-email-ingestion/spec.md` |
| Enron / POC | Offline only, not production mail | `proposal.md`, `design.md` |
| Read path reuse | Builder is new; Circle read reuses SQL | `proposal.md`, `specs/consulting-knowledge-graph/spec.md` |

## Cursor commands

After specs are approved, implementation can follow `.cursor/commands/opsx-apply.md` with the Wi-MVP repo open.
