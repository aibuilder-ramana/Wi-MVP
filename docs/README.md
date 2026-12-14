# Wi docs

Start with [architecture/ARCHITECTURE.md](architecture/ARCHITECTURE.md). Each folder below holds one topic; service READMEs (for example `wi_super_root/README.md`, `wi_expert/README.md`) stay next to their code.

| Folder | What's in it |
|---|---|
| [architecture/](architecture/) | How Wi fits together: [ARCHITECTURE](architecture/ARCHITECTURE.md), [Postgres tables](architecture/DATABASE_TABLES.md), [one message, row by row](architecture/MESSAGE_LIFECYCLE.md), [temporal knowledge graph](architecture/TEMPORAL_KNOWLEDGE_GRAPH.md), [AI/ML stack](architecture/ai-ml-stack.md), and `diagrams/` |
| [agent/](agent/) | The Wi agent (wi_super_root): [flow design](agent/AGENT_FLOW_DESIGN.md), [memory design](agent/MEMORY_DESIGN.md), [LangGraph plan](agent/LANGGRAPH_AGENT_PLAN.md), [long-running goals](agent/LONG_RUNNING_GOAL_AGENT_DESIGN.md), [weaknesses and improvements](agent/WI_AGENT_WEAKNESSES_AND_IMPROVEMENTS.md), and the **[issues log](agent/AGENT_ISSUES.md)** (update its row in every agent fix) |
| [nudges/](nudges/) | Nudges: [phase 1 design](nudges/NUDGES_PHASE1_DESIGN.md), [phase 2.b design](nudges/NUDGES_PHASE2.b_DESIGN.md), rollout notes ([2.a](nudges/NUDGES_PHASE2A_ROLLOUT.md), [2.b](nudges/NUDGES_PHASE2B_ROLLOUT.md), [production](nudges/NUDGES_PRODUCTION_ROLLOUT.md)), the [runbook](nudges/NUDGES_RUNBOOK.md), and hand-run SQL in `migrations/` |
| [criticality/](criticality/) | The criticality check (wi_criticality): [rollout](criticality/CRITICALITY_ROLLOUT.md), [production test cases](criticality/CRITICALITY_PRODUCTION_TEST_CASES.md), [intelligence gateway plan](criticality/WI_INTELLIGENCE_GATEWAY_PROPOSED_PLAN.md); `benchmarks/` holds the prompt sets and reports (`scripts/benchmark_wi_criticality.py` reads and writes there) |
| [integrations/](integrations/) | Wi inside other apps: [Claude connector](integrations/CLAUDE_CONNECTOR.md) |
| [security/](security/) | Policies, secrets, data handling, CASA submission and evidence, and the production [access log](security/ACCESS_LOG.md) |
| [testing/](testing/) | [End-to-end test plan](testing/E2E_TEST_PLAN.md) |
| [product/](product/) | Product specs as shared (PDF) |
| [research/](research/) | Background research, not specs: `reports/` (finished reports) and `research_notes/` (their sources), `agent_weaknesses_research/`, `goal_agent_research/` |

## Where a new doc goes

- A design or plan for one service or feature: that topic's folder (make a new folder for a new topic).
- How to run or roll something out: next to its design, named `*_ROLLOUT.md` or `*_RUNBOOK.md`.
- Research and comparisons: `research/`.
- Anything about secrets, access or compliance: `security/` (and log production access in `ACCESS_LOG.md`).
