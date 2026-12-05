"""V2's extraction step: a narrow, structured call that reads whatever
search.py's broad research text actually says - via LangChain's
with_structured_output, per explicit direction (the rest of this
codebase's narrow extraction calls go through llm_gateway.clients
instead - see that package's own callers - but the two are functionally
equivalent: both constrain the provider's own structured-output API to
a fixed schema, just through a different library). Never a regex
against free-form LLM prose, which varies in shape every call (same "no
regex extraction" rule this codebase already follows elsewhere for
field extraction).
"""
import logging
import uuid
from typing import Any, TypedDict

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, SecretStr

from llm_gateway.budget import BudgetCallback
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings

logger = logging.getLogger("wi_connectors.wi_linkedin.extractor")

_SYSTEM_PROMPT = (
    "You're given research text about a person, gathered from a web search of their "
    "LinkedIn profile. Read only what the text actually says - never guess or infer a "
    "value that isn't clearly present."
)


class _WorkExperience(BaseModel):
    company: str | None = None
    title: str | None = None
    dates: str | None = None


class _Education(BaseModel):
    school: str | None = None
    degree: str | None = None
    dates: str | None = None


class _Extraction(BaseModel):
    """The structured shape the model is constrained to answer in -
    with_structured_output enforces this directly against the
    provider's own structured-output API."""
    name: str | None = Field(default=None, description="Full name, if clearly stated.")
    headline: str | None = Field(
        default=None, description='A short description of their current role, e.g. "Software Engineer at Acme Corp".'
    )
    location: str | None = Field(default=None, description="Their stated location, if present.")
    work_experience: list[_WorkExperience] = Field(
        default_factory=list,
        description="Each job clearly mentioned - leave title/dates null if not stated for that entry, but still include the company.",
    )
    education: list[_Education] = Field(default_factory=list, description="Each school clearly mentioned.")
    skills: list[str] = Field(default_factory=list, description="Skill/technology names clearly mentioned.")
    summary: str | None = Field(
        default=None,
        description="A short (1-3 sentence) summary of their background, in your own words, based only on what's in the text.",
    )


class ExtractedFields(TypedDict):
    """What extract_fields returns - _Extraction flattened to plain data
    (service.py builds the public LinkedInProfile from it)."""

    name: str | None
    headline: str | None
    location: str | None
    work_experience: list[dict[str, Any]]  # _WorkExperience.model_dump()
    education: list[dict[str, Any]]  # _Education.model_dump()
    skills: list[str]
    summary: str | None


_EMPTY_RESULT: ExtractedFields = {
    "name": None, "headline": None, "location": None,
    "work_experience": [], "education": [], "skills": [], "summary": None,
}


def _build_model(user_id: uuid.UUID) -> BaseChatModel:
    cfg = get_data_access_settings().llm
    budget = BudgetCallback(LLMUsage(Feature.LINKEDIN_EXTRACT, user_id))
    if cfg.provider == "anthropic":
        # Passed as a dict: ChatAnthropic's pydantic-generated __init__
        # signature names its fields by alias (model_name, ...) and marks
        # several defaulted ones (timeout, stop) required, so the documented
        # `model=` call cannot be checked statically.
        anthropic_kwargs: dict[str, Any] = {
            "model": cfg.model, "api_key": cfg.anthropic_api_key, "temperature": 0.0,
            "callbacks": [budget],
        }
        return ChatAnthropic(**anthropic_kwargs)
    # ZDR: never stored at OpenAI (see llm_gateway's OPENAI_ZDR_KWARGS).
    return ChatOpenAI(
        model=cfg.model, api_key=SecretStr(cfg.openai_api_key), temperature=0.0, store=False, use_responses_api=False,
        callbacks=[budget],
    )


async def extract_fields(broad_text: str, *, user_id: uuid.UUID) -> ExtractedFields:
    """Returns the fields above, or _EMPTY_RESULT on any failure - same
    "safe default, never a false value" principle as this codebase's
    other narrow classifiers.
    """
    if not broad_text.strip():
        return _EMPTY_RESULT.copy()
    try:
        model = _build_model(user_id).with_structured_output(_Extraction)
        result = await model.ainvoke(
            [SystemMessage(content=_SYSTEM_PROMPT), HumanMessage(content=broad_text)]
        )
        if not isinstance(result, _Extraction):
            # with_structured_output(<pydantic class>) returns instances of
            # that class; anything else is a provider/library failure, and
            # takes the same safe-empty path as any other below.
            raise TypeError(f"structured output was {type(result).__name__}, not _Extraction")
        return {
            "name": result.name,
            "headline": result.headline,
            "location": result.location,
            "work_experience": [entry.model_dump() for entry in result.work_experience],
            "education": [entry.model_dump() for entry in result.education],
            "skills": result.skills,
            "summary": result.summary,
        }
    except Exception:
        logger.error("LinkedIn field extraction failed", exc_info=True)
        return _EMPTY_RESULT.copy()
