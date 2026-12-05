"""The central orchestrator's chat model - deliberately separate from
llm_gateway.clients.build_client (different return type: a LangChain
BaseChatModel with real tool-calling via .bind_tools(), not LLMClient's
single-turn text-only complete()). See AgentConfig's docstring for why
this runs its own config namespace from LLMConfig.
"""
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from llm_gateway.budget import BudgetCallback
from llm_gateway.clients import LLMClient, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_super_root.config import get_settings


def build_chat_model() -> BaseChatModel:
    """Built once and shared by every user: the user of each call comes
    from the run's metadata (ainvoke_agent), not from here."""
    cfg = get_settings().agent
    budget = BudgetCallback(LLMUsage(Feature.AGENT_REPLY))
    if cfg.provider == "anthropic":
        # call-arg: ChatAnthropic's synthesized __init__ only knows the field
        # aliases (model_name=, not model=) and marks timeout/stop required;
        # at runtime model= populates by name and both default to None.
        # arg-type: api_key is typed SecretStr; pydantic converts the str.
        return ChatAnthropic(  # type: ignore[call-arg]
            model=cfg.model, api_key=cfg.anthropic_api_key, callbacks=[budget],  # type: ignore[arg-type]
        )
    # ZDR: never stored at OpenAI, plain chat completions (not the Responses
    # API, which keeps conversation state server-side). BudgetCallback
    # applies the daily LLM spend cap (llm_gateway/budget.py).
    return ChatOpenAI(
        # arg-type: api_key is typed SecretStr; pydantic converts the str.
        model=cfg.model, api_key=cfg.openai_api_key, store=False, use_responses_api=False,  # type: ignore[arg-type]
        callbacks=[budget],
    )


def fast_client(usage: LLMUsage) -> LLMClient:
    """The agent's fast model, for small structured calls: the draft-reply
    classifier, clarification, research planning, the reminders time-phrase
    fallback, chat-retention summaries."""
    cfg = get_settings().agent
    model = cfg.fast_model or cfg.model
    api_key = cfg.anthropic_api_key if cfg.provider == "anthropic" else cfg.openai_api_key
    return build_client(cfg.provider, model, api_key, usage=usage)
