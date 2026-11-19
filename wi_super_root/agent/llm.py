"""The central orchestrator's chat model - deliberately separate from
llm_gateway.clients.build_client (different return type: a LangChain
BaseChatModel with real tool-calling via .bind_tools(), not LLMClient's
single-turn text-only complete()). See AgentConfig's docstring for why
this runs its own config namespace from LLMConfig.
"""
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from llm_gateway.budget import BudgetCallback

from .config import get_settings


def build_chat_model() -> BaseChatModel:
    cfg = get_settings().agent
    # SecretStr(...) is what the models' typed constructors take; pydantic
    # did the same conversion from the plain str before.
    if cfg.provider == "anthropic":
        # call-arg: ChatAnthropic's synthesized __init__ only knows the
        # field aliases (model_name=, not model=) and marks timeout/stop as
        # required; at runtime model= populates by name and both default
        # to None.
        return ChatAnthropic(  # type: ignore[call-arg]
            model=cfg.model, api_key=SecretStr(cfg.anthropic_api_key), callbacks=[BudgetCallback()],
        )
    # ZDR: never stored at OpenAI, plain chat completions (not the Responses
    # API, which keeps conversation state server-side). BudgetCallback
    # applies the daily LLM spend cap (llm_gateway/budget.py).
    return ChatOpenAI(
        model=cfg.model, api_key=SecretStr(cfg.openai_api_key), store=False, use_responses_api=False,
        callbacks=[BudgetCallback()],
    )
