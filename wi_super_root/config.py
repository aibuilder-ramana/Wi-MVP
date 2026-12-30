"""wi_super_root's own local settings - now scoped to just the agent and
its webhook transport, since the RAG pipeline moved out to its own
top-level package (wi_rag.answer) and wi_super_root contains only the
LangGraph agent. Postgres/Neo4j config still comes from wi_common.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from wi_meta import MetaWhatsAppConfig


# Each nested *Config class below is its own independent BaseSettings, so
# Settings' own env_file=".env" (below) never applies to them - pydantic-
# settings does not propagate a parent's env_file to nested BaseSettings
# fields. ABSOLUTE path (not ".env") so it resolves the same regardless
# of the process's cwd.
def _find_env_file() -> Path:
    """The nearest .env walking up from this file (the repo root locally).
    Searching instead of counting folders: when this file moved up out of
    agent/ (2026-11-29), parents[2] pointed one folder above the repo and
    local runs silently lost every setting. In a container there is usually
    no .env; the missing path is then ignored and real environment
    variables are used."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ".env").exists():
            return parent / ".env"
    return here.parents[1] / ".env"


_ENV_FILE = _find_env_file()


class AgentConfig(BaseSettings):
    """The LangGraph-based agent's own config - a fully separate LLM
    config namespace from wi_rag.answer's and agent/recommendations' own LLMConfig on
    purpose. Those packages' internal narrow LLM calls
    (classify, extract, synthesize) run their own backend; this is the
    central tool-calling orchestrator sitting on top of them, and is
    allowed to run a different provider/model without either affecting
    the other. Gated behind wi_common.config.FeatureFlags.
    langgraph_agent_enabled.
    """

    model_config = SettingsConfigDict(env_prefix="AGENT_", env_file=_ENV_FILE, extra="ignore")

    provider: str = Field(default="anthropic", alias="AGENT_LLM_PROVIDER")
    model: str = Field(default="claude-sonnet-5", alias="AGENT_LLM_MODEL")
    # A second, cheaper/faster model for narrow single-purpose calls that
    # don't need the main tool-calling model's full capability - see
    # reply/router.py. Same convention as
    # wi_rag.answer.config.LLMConfig.fast_model. Empty (default) means
    # "use `model`" - falls back automatically rather than requiring a
    # second model to be configured before this works at all.
    fast_model: str = Field(default="", alias="AGENT_LLM_FAST_MODEL")
    # The first step on every message must be a tool call (graph.py): the
    # model chooses which tool, but can't answer from its own knowledge.
    require_tool_first: bool = Field(default=True, alias="AGENT_REQUIRE_TOOL_FIRST")
    # Open items (agent/waiting/open_items.py): every question Wi asks on
    # one list, buttons that carry their item's id, and parking.
    open_items_enabled: bool = Field(default=True, alias="OPEN_ITEMS_ENABLED")
    max_tool_iterations: int = Field(default=6, ge=1)
    # How long a drafted write action (send_email/create_event) stays
    # confirmable before it's treated as expired - see tools/email_tool.py
    # and tools/calendar_tool.py.
    # How long a draft, a reminder question or a tool's question for details
    # waits for the user's answer. Short, so a "yes" meant for something
    # else much later can't land on an old draft.
    pending_action_ttl_minutes: int = Field(default=15, ge=1)
    # Undo for email (agent/waiting/undo_send.py): a yes sends after this many
    # seconds, with [Undo] until then. 0 sends at once.
    undo_send_seconds: int = Field(default=20, ge=0, le=120)
    # An event with no one invited (a hold on the user's own calendar) is
    # added at once with [Undo] instead of a draft and a yes (calendar_tool).
    # Events with attendees always need the yes: invites go to other people.
    calendar_holds_at_once: bool = True
    # A second reading for high-stakes questions (agent/clarify/question.py):
    # one more fast call lists the ways the request could be read and the
    # facts they disagree on; those join the missing list. Off: one reading.
    clarify_second_reading: bool = True
    # How long Gmail and Calendar content stays in a conversation (retention.py):
    # after it, those tool results and the replies built from them are cleared.
    # The conversation itself is kept until the account is deleted (owner, 2026-12-30).
    chat_retention_days: int = Field(default=30, ge=1)
    # Automatic memory (agent/memory/extraction.py): what the user says about
    # themselves is saved once a chat goes quiet, without "remember".
    memory_extraction_enabled: bool = True
    chat_retention_sweep_seconds: float = Field(default=6 * 3600, gt=0)
    # WhatsApp turns (pipeline._answer_via_agent): a person's messages are
    # answered one at a time, in order. If an answer isn't ready after
    # still_working_seconds the person is told it's coming; after
    # turn_timeout_seconds the turn is stopped and they get an apology,
    # never silence.
    still_working_seconds: float = Field(default=15.0, gt=0)
    turn_timeout_seconds: float = Field(default=180.0, gt=0)
    # Messages sent close together are answered as one (whatsapp/inbox.py):
    # a turn starts once the person has paused this long (0: off), waiting
    # at most message_merge_max_seconds.
    message_merge_seconds: float = Field(default=1.5, ge=0)
    message_merge_max_seconds: float = Field(default=6.0, ge=0)
    # At most this many rounds of "model -> tools" in one turn (tools the
    # model calls together count as one round). Past it the run ends and the
    # person gets OUT_OF_STEPS_MESSAGE (graph.py). A normal turn needs 1-3.
    max_tool_rounds: int = Field(default=10, ge=1, le=50)

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY", repr=False)
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY", repr=False)

    # Critical web questions (answers/write/research.py): Exa finds real
    # people's write-ups, the agent's model answers from them. Empty key =
    # research falls back to the plain web-search answer.
    exa_api_key: str = Field(default="", alias="EXA_API_KEY", repr=False)
    # Clarification inside get_answer (agent/clarify/question.py): "off", "demo" (demo numbers) or "all". It needs a
    # criticality score, and only scored (demo) numbers have one, so "all"
    # reaches the demo numbers today.
    clarify_in_answer: str = Field(default="all", alias="CLARIFY_IN_ANSWER")
    # get_answer (agent/tools/answers/get_answer_tool.py): a criticality
    # score at or above this gets Exa research and the expert cards; below
    # it, the quick web answer. 0.85 is the service's own "critical" line.
    research_threshold: float = Field(default=0.85, ge=0, le=1, alias="RESEARCH_THRESHOLD")
    # The Wi Expert card goes with research, on the same line (owner,
    # 2026-12-29: "expert card + deep research should go hand in hand"; it had
    # its own lower line, 0.45, since 2026-12-19).
    research_queries: int = Field(default=2, ge=1, le=4)
    research_results_per_query: int = Field(default=6, ge=1, le=10)
    research_sources: int = Field(default=8, ge=1, le=15)
    research_timeout_seconds: float = Field(default=25.0, gt=0)

    @property
    def api_key(self) -> str:
        return self.anthropic_api_key if self.provider == "anthropic" else self.openai_api_key


class CriticalityConfig(BaseSettings):
    """The old wi-criticality service's address and the agent's limits
    (agent/answers/criticality/client.py). With JEV_API_KEY set on
    wi-super-root the check runs in this process (wi_super_root/criticality)
    and url is not used. Whether user messages are checked at all is
    FeatureFlags.criticality_mode in wi_common."""

    model_config = SettingsConfigDict(env_prefix="CRITICALITY_", env_file=_ENV_FILE, extra="ignore")

    # e.g. http://wi-criticality.railway.internal:8000. Empty: not called.
    # Set (or JEV_API_KEY set): the canary below runs, whatever the mode.
    url: str = Field(default="")
    # The whole call. Longer than the service's own Jev timeout, so its
    # "timeout" answer arrives rather than being cut off.
    timeout_ms: int = Field(default=800, ge=50, le=10_000)
    # How often criticality/canary.py checks the path with a made-up question,
    # whenever url is set.
    canary_interval_seconds: float = Field(default=300, ge=30)


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", env_file=_ENV_FILE, extra="ignore")

    env: str = Field(default="development", alias="APP_ENV")
    host: str = Field(default="0.0.0.0", alias="HOST")  # noqa: S104  # nosec B104 - must listen on all interfaces inside its container
    port: int = Field(default=8002, alias="PORT")
    # Needed to build a publicly-fetchable image URL for the avatars
    # route, if/when the agent regains carousel support. Empty means that
    # feature stays skipped rather than ever construct a URL pointing at
    # the wrong environment.
    public_base_url: str = Field(default="", alias="PUBLIC_BASE_URL")
    web_service_url: str = Field(default="", alias="WEB_SERVICE_URL")
    # wi-expert on the private network: the expert who follows a researched
    # answer on WhatsApp (agent/answers/expert_offer.py). Empty: none.
    expert_server_url: str = Field(default="http://wi-expert.railway.internal:8000", alias="EXPERT_SERVER_URL")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    meta_whatsapp: MetaWhatsAppConfig = MetaWhatsAppConfig()
    agent: AgentConfig = AgentConfig()
    app: AppConfig = AppConfig()
    criticality: CriticalityConfig = CriticalityConfig()


@lru_cache
def get_settings() -> Settings:
    return Settings()
