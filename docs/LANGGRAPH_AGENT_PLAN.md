# LangGraph Agent for `wi_super_root`

## Context

`wi_super_root/main.py` and `docs/ARCHITECTURE.md` already state, verbatim, that the current fetch-and-reply flow is deliberately not the agent: *"Deliberately not the LangGraph agent yet... designed for when the actual agent gets built here later."* This plan is that later. The user wants a central LLM orchestrating discrete tools instead of the current hand-coded `asyncio.gather` branching in `answer_pipeline.py`:

1. Personal RAG (the existing `query/` pipeline)
2. Email/Calendar — live fetch, plus **new** send-email/create-event actions
3. Internet search
4. People recommendation (Circle + Social)
5. Meta/Twilio webhook transport (not a tool — stays as the entry layer)

Two decisions already made with the user:
- **Write actions require explicit confirmation** before the real Gmail/Calendar API call happens.
- **Build alongside the existing flow, behind a flag** — never replace live WhatsApp traffic during this work.

The existing `query/` (8-step), `people/circle/` (9-step), and `people/social/` pipelines are heavily tuned already (many "confirmed live, fixed this exact bug" comments) — each gets wrapped as **one** tool call, never decomposed into finer-grained agent-visible steps.

## New dependencies

Add to `wi_super_root/pyproject.toml`:
```
"langgraph>=0.2.60",
"langchain-core>=0.3.21",
"langchain-openai>=0.2.14",
"langchain-anthropic>=0.3.3",
```
Nothing else new — email/calendar write uses `google-api-python-client`/`google-auth`, already transitive deps of `wi_data_access`. No dependency on `wi_ingestion` is added; the new email/calendar module talks to Google directly via `wi_data_access.auth.GoogleOAuthManager`, which `wi_super_root` can already import (`wi-data-access` is already a dependency).

**Why a separate LLM stack for the orchestrator:** `llm_gateway.clients.LLMClient.complete()` is single-turn, text-only, no `tools`/`tool_choice` param, returns a bare `str` — teaching it tool-calling means reimplementing what `langchain-openai`/`langchain-anthropic` already do and what LangGraph's `create_react_agent` consumes via `.bind_tools()`. This is scoped narrowly: every tool's *internal* LLM calls (RAG's classify/extract/synthesize, Circle's steps, Social's classify) keep using `build_client()`/`LLMClient` exactly as today, untouched. Two LLM stacks coexist on purpose.

## Folder structure

```
wi_super_root/
├── agent/
│   ├── __init__.py
│   ├── state.py                 # AgentState (TypedDict)
│   ├── llm.py                   # build_chat_model() -> LangChain BaseChatModel
│   ├── graph.py                 # build_agent_graph(), ainvoke_agent()
│   └── tools/
│       ├── __init__.py          # ALL_TOOLS list
│       ├── rag_tool.py          # wraps query.answer_query
│       ├── search_tool.py       # wraps the existing gpt-5-search-api model-swap
│       ├── people_tool.py       # wraps circle + social, merged into ONE tool
│       ├── _google_connection.py  # shared OAuth/service-building helper (internal, not a tool)
│       ├── email_tool.py        # @tool get_recent_emails, draft_send_email,
│       │                          confirm_send_email, cancel_send_email
│       └── calendar_tool.py     # @tool get_upcoming_events, draft_create_event,
│                                   confirm_create_event, cancel_create_event
├── agent_pipeline.py             # _answer_via_agent() - parallel to answer_pipeline.py
```

`agent/` nests inside `wi_super_root` (not a new top-level package) because every tool needs to call back into `.query`/`.people.circle`/`.people.social` as relative siblings — a separate top-level package would need a circular dependency or duplicated webhook plumbing.

New shared-layer additions (outside `wi_super_root`, following existing cross-cutting-table conventions):
```
wi_data_access/models/agent_action.py        # PendingAgentAction, PendingActionStatus
wi_ingestion/migrations/versions/<ts>_add_pending_agent_actions.py
```

## Config and feature flag

Add to `wi_super_root/config/__init__.py` (same nested-`BaseSettings` convention as `TwilioConfig`/`QueryConfig`):
```python
class AgentConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AGENT_", env_file=_ENV_FILE, extra="ignore")
    provider: str = Field(default="anthropic", alias="AGENT_LLM_PROVIDER")
    model: str = Field(default="claude-sonnet-5", alias="AGENT_LLM_MODEL")
    max_tool_iterations: int = Field(default=6, ge=1)
    pending_action_ttl_minutes: int = Field(default=60, ge=1)
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")

    @property
    def api_key(self) -> str:
        return self.anthropic_api_key if self.provider == "anthropic" else self.openai_api_key
```
Wire as `agent: AgentConfig = AgentConfig()` on `Settings`. Separate config namespace from `LLMConfig` on purpose — the orchestrator can use a different provider/model than the pipelines it calls.

The rollout flag goes in the **shared** `wi_data_access/config/__init__.py`'s `FeatureFlags` (read by both `wi_super_root` and `wi_web_service`, same place as `circle_recommendations_enabled`/`web_search_enabled`):
```python
langgraph_agent_enabled: bool = Field(default=False)
langgraph_agent_phone_allowlist: str = Field(default="")  # FEATURE_LANGGRAPH_AGENT_PHONE_ALLOWLIST, comma-separated

def agent_enabled_for(self, phone_number: str) -> bool:
    if not self.langgraph_agent_enabled:
        return False
    allowlist = [p.strip() for p in self.langgraph_agent_phone_allowlist.split(",") if p.strip()]
    return not allowlist or phone_number in allowlist
```
Default OFF globally; can be scoped to a handful of real test numbers before a wider flip, with zero new infra.

## State and the central LLM

`agent/state.py`:
```python
class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    user_id: uuid.UUID
    from_number: str
    pending_action_id: Optional[str]
```
`user_id`/`from_number` are injected at invocation time (never LLM-supplied) — same trust boundary `answer_query(user_id, question)` already enforces today, since the phone number is authenticated upstream before the agent is ever invoked.

`agent/llm.py`:
```python
def build_chat_model():
    cfg = get_settings().agent
    if cfg.provider == "anthropic":
        return ChatAnthropic(model=cfg.model, api_key=cfg.anthropic_api_key)
    return ChatOpenAI(model=cfg.model, api_key=cfg.openai_api_key)
```

`agent/graph.py` uses LangGraph's prebuilt `create_react_agent(build_chat_model(), ALL_TOOLS, state_schema=AgentState, prompt=SYSTEM_PROMPT)` — this already implements the standard loop (call model → run any tool calls → loop → stop when none remain), so no hand-built `StateGraph` is needed for tools 1-4. The confirmation flow (tool 2's write half) is handled by tool semantics + Postgres, not by graph topology.

Single entry point, callable directly for testing with no FastAPI/webhook dependency:
```python
async def ainvoke_agent(user_id: uuid.UUID, from_number: str, question: str) -> str:
    graph = get_agent_graph()
    result = await graph.ainvoke(
        {"messages": [("user", question)], "user_id": user_id, "from_number": from_number},
        config={"configurable": {"user_id": user_id, "from_number": from_number}},
    )
    return result["messages"][-1].content
```

## Tools

**RAG** (`rag_tool.py`) — thinnest possible wrapper, one call in, one string out:
```python
@tool
async def ask_personal_knowledge_base(question: str, *, config) -> str:
    """Answer using the user's personal knowledge graph (email/calendar history already ingested)."""
    return await answer_query(config["configurable"]["user_id"], question)
```

**Search** (`search_tool.py`) — reuses the existing `gpt-5-search-api` model-swap through `LLMClient`, exactly as `query/helpers.py`'s `answer_from_general_knowledge` does today. Zero new dependency/API key. A dedicated search API (Tavily etc.) is a later drop-in swap of this one function's body if needed — not built now.

**People recommendation** (`people_tool.py`) — **one combined tool**, not two. `answer_pipeline.py`'s `_should_recommend_people` already treats Circle+Social as a single yes/no decision with both run together and merged. Splitting into two agent-visible tools would make the orchestrator re-derive "call A, B, or both" itself — strictly worse than the one hardcoded gate already tuned for this. The tool calls both `get_recommendation_addendum` and `_safe_social_addendum` internally, merges the result, unmodified otherwise. Safe to let the central LLM itself decide *whether* to call this tool at all (unlike the write tools below) since it's additive/non-destructive — worst case is an unhelpful suggestion appended.

**Email and Calendar are two fully separate tools, not one combined module** — each owns its own read/draft/confirm/cancel lifecycle independently, in its own file (`email_tool.py`, `calendar_tool.py`), so the agent sees distinct, independently selectable tools rather than one blended "calendar_email" surface. Both share one small internal (non-tool) helper, `_google_connection.py`, for the OAuth/service-building boilerplate only:
```python
# _google_connection.py - internal helper, not itself a tool
async def authed_service(user_id, service_name, version):
    connection = await _load_active_connection(user_id)   # SELECT GoogleConnection WHERE user_id, status=ACTIVE
    token_data = await GoogleOAuthManager().refresh_access_token(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes)
    return GoogleOAuthManager().build_service(connection, token_data["access_token"], service_name, version), connection
```
This is a **new, lightweight helper**, not an extension of `GmailConnector`/`CalendarConnector` — those connectors are built around `ConnectorConfig`/`SyncWindow` and a scheduled `SyncJob` lifecycle (`wi_ingestion/sync/connections.py`), the wrong shape for a one-off live call, and reusing them would add a `wi_super_root -> wi_ingestion` dependency that doesn't exist today.

**`email_tool.py`**: `@tool get_recent_emails(max_results=10)` (live read, `service.users().messages().list/get(...)`), `@tool draft_send_email(to, subject, body)`, `@tool confirm_send_email()`, `@tool cancel_send_email()`.

**`calendar_tool.py`**: `@tool get_upcoming_events(max_results=10)` (live read, `service.events().list(...)`), `@tool draft_create_event(summary, start_iso, end_iso, attendees=None, location="")`, `@tool confirm_create_event()`, `@tool cancel_create_event()`.

Each draft/confirm/cancel tool reuses the real `.send()`/`.events().insert()` calls (the raw-message construction for send is the same `email.mime.text.MIMEText` + base64 pattern already proven in `wi_ingestion/main.py`'s seed-data endpoint, calling the real `.send()` there instead of its deliberate `.insert()`), and checks `"https://www.googleapis.com/auth/gmail.modify" in connection.granted_scopes` before attempting a send.

**Confirmation mechanics (two-tool-call pattern per tool, Postgres-backed, not an in-memory handoff or LangGraph `interrupt`):** a LangGraph `interrupt` pauses the *same* in-process run waiting on the *same* thread to resume — wrong fit, since the confirming "yes" arrives as an independent webhook call, possibly after a process restart.
1. `draft_send_email(...)`/`draft_create_event(...)` never call the real API. Each writes its own `PendingAgentAction` row (`kind="send_email"`/`"create_event"`, `status=PENDING`, `payload={...}`, `expires_at`), and returns a preview string for the LLM to relay ("Reply yes to send, or tell me what to change").
2. On the next inbound message, a fresh `ainvoke_agent` call runs a fresh graph with a system-prompt instruction to call the matching tool's own `confirm_*` when the message reads as an affirmative reply to something just drafted. Each `confirm_*` tool looks up the latest unexpired `PENDING` row of its own `kind` for `state["user_id"]` (not by conversation memory — looked up by the already-authenticated `user_id`, same trust boundary as everything else), executes the real call, marks it `EXECUTED`. The matching `cancel_*` tool marks it `CANCELLED` on a "no"/"cancel" reply. Keeping confirm/cancel per-tool (rather than one generic `confirm_pending_action(action_id)`) means the agent never has to disambiguate which kind of action it's confirming — the tool name itself already says that.

**Why Postgres, not `meta/webhook.py`'s in-memory `_PENDING_GROUPS` pattern:** that pattern's own docstring justifies itself as a short-lived handoff that doesn't need to survive a restart. A drafted send-email/create-event is a user-facing promise ("I've drafted this, reply yes") that may be acted on much later — losing it silently on a routine deploy means a "yes" reply does nothing or errors. One small table, reusing patterns already used everywhere (`QueryEvent`, `ConnectorSyncState`).

`wi_data_access/models/agent_action.py`:
```python
class PendingActionStatus(str, enum.Enum):
    PENDING = "PENDING"; EXECUTED = "EXECUTED"; CANCELLED = "CANCELLED"; EXPIRED = "EXPIRED"

class PendingAgentAction(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "pending_agent_actions"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)        # "send_email" | "create_event"
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[PendingActionStatus] = mapped_column(default=PendingActionStatus.PENDING, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    executed_result: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    __table_args__ = (Index("ix_pending_agent_actions_user_id_status", "user_id", "status"),)
```
Register in `wi_data_access/models/__init__.py`. Add an Alembic migration under `wi_ingestion/migrations/versions/` (same generator/convention as the existing `add_topic_aliases` migration).

## Meta handler — not a tool

`meta/webhook.py`/`main.py` stay structurally unchanged. They're the transport layer that invokes the agent, same role they play today for `_answer_and_reply`.

## Changes to existing files (additive only — nothing in `answer_pipeline.py`, `query/`, `people/circle/`, `people/social/` is modified)

- **`wi_super_root/main.py`**: in `whatsapp_webhook`/`sms_webhook`, swap the single `background_tasks.add_task(_answer_and_reply, ...)` call for a flag-gated dispatch:
  ```python
  handler = _answer_via_agent if get_data_access_settings().feature_flags.agent_enabled_for(from_number) else _answer_and_reply
  background_tasks.add_task(handler, from_number, body, send_whatsapp_message)
  ```
  The agent path is wired to **Twilio only** for this plan's scope — `meta/webhook.py` keeps going to `_answer_and_reply` exclusively; routing Meta traffic through the agent (with its carousel/delivery-confirmation callbacks) is explicit later follow-up, once Phase 5 is proven on Twilio.
- **`wi_super_root/config/__init__.py`**: add `AgentConfig` + `agent` field.
- **`wi_data_access/config/__init__.py`**: add the two `FeatureFlags` fields + `agent_enabled_for()`.
- **`wi_data_access/models/__init__.py`**: register `PendingAgentAction`/`PendingActionStatus`.
- **`wi_super_root/pyproject.toml`**: add the 4 new dependencies + new packages (`wi_super_root.agent`, `.agent.tools`) to `[tool.setuptools].packages`.
- **New**: `wi_super_root/agent_pipeline.py` — `_answer_via_agent`, same auth/`has_connected_google` gating and `_record_query_event`/`_send_chunked` reuse as `_answer_and_reply`, just calling `ainvoke_agent` instead of `asyncio.gather(answer_query, ...)`.

## Build order (each phase its own PR; flag stays off until verified)

1. **Scaffolding + RAG tool only.** Proves the LangGraph/LangChain plumbing (tool-calling, state passing, loop termination) against the single most battle-tested, side-effect-free pipeline. Any bug found here is a graph bug, not a tool bug.
2. **Search tool.** Zero new dependency, side-effect-free, simplest test of multi-tool routing (RAG vs. search) before anything stateful.
3. **People recommendation tool.** Still side-effect-free, but exercises merging two pipelines in one tool — closer to real routing complexity.
4. **Email and Calendar read tools** (`get_recent_emails`, `get_upcoming_events`). First tools touching a live external API and real credentials, but read-only — a wrong call surfaces as stale info, never a real side effect. Validates the shared `_google_connection.py` credential/token-refresh path, for both tools, before extending either to writes.
5. **Email and Calendar write tools + confirmation flow** (`draft_send_email`/`confirm_send_email`/`cancel_send_email`, `draft_create_event`/`confirm_create_event`/`cancel_create_event`). The only phase with an irreversible real-world side effect and the only one needing state spanning two separate process invocations — highest blast radius, done last, once graph/routing/credentials are all already proven.

## Verification

New script, same convention as tonight's `wi_answer_query/wi_rag_testing/real_user_data/test_queries.py`:
```python
# wi_answer_query/wi_rag_testing/real_user_data/test_agent.py
QUESTIONS = [
    "What job applications have I gotten recently?",     # Phase 1: RAG
    "What's the weather in SF right now?",                 # Phase 2: search
    "I need a divorce lawyer, know anyone?",                # Phase 3: people
    "What's on my calendar today?",                          # Phase 4: read
    "Send an email to john@x.com saying I'll be late",       # Phase 5: draft
    "yes, send it",                                           # Phase 5: confirm
]
# calls ainvoke_agent(USER_ID, FROM_NUMBER, q) directly - no FastAPI/Twilio/Meta needed
```
This exercises the exact function `agent_pipeline._answer_via_agent` calls, bypassing the webhook layer entirely. For Phase 5, each loop iteration is an independent `ainvoke_agent` call — genuinely proving the Postgres-backed handoff, not an in-memory shortcut, the same way two separate inbound webhooks would behave.
