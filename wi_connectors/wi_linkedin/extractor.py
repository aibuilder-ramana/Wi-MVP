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
from typing import List, Optional

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from llm_gateway.budget import BudgetCallback
from pydantic import BaseModel, Field
from wi_common.config import get_settings as get_data_access_settings

logger = logging.getLogger("wi_connectors.wi_linkedin.extractor")

_SYSTEM_PROMPT = (
    "You're given research text about a person, gathered from a web search of their "
    "LinkedIn profile. Read only what the text actually says - never guess or infer a "
    "value that isn't clearly present."
)


class _WorkExperience(BaseModel):
    company: Optional[str] = None
    title: Optional[str] = None
    dates: Optional[str] = None


class _Education(BaseModel):
    school: Optional[str] = None
    degree: Optional[str] = None
    dates: Optional[str] = None


class _Extraction(BaseModel):
    """The structured shape the model is constrained to answer in -
    with_structured_output enforces this directly against the
    provider's own structured-output API."""
    name: Optional[str] = Field(default=None, description="Full name, if clearly stated.")
    headline: Optional[str] = Field(
        default=None, description='A short description of their current role, e.g. "Software Engineer at Acme Corp".'
    )
    location: Optional[str] = Field(default=None, description="Their stated location, if present.")
    work_experience: List[_WorkExperience] = Field(
        default_factory=list,
        description="Each job clearly mentioned - leave title/dates null if not stated for that entry, but still include the company.",
    )
    education: List[_Education] = Field(default_factory=list, description="Each school clearly mentioned.")
    skills: List[str] = Field(default_factory=list, description="Skill/technology names clearly mentioned.")
    summary: Optional[str] = Field(
        default=None,
        description="A short (1-3 sentence) summary of their background, in your own words, based only on what's in the text.",
    )


_EMPTY_RESULT = {
    "name": None, "headline": None, "location": None,
    "work_experience": [], "education": [], "skills": [], "summary": None,
}


def _build_model():
    cfg = get_data_access_settings().llm
    if cfg.provider == "anthropic":
        return ChatAnthropic(model=cfg.model, api_key=cfg.anthropic_api_key, temperature=0.0, callbacks=[BudgetCallback()])
    # ZDR: never stored at OpenAI (see llm_gateway's OPENAI_ZDR_KWARGS).
    return ChatOpenAI(
        model=cfg.model, api_key=cfg.openai_api_key, temperature=0.0, store=False, use_responses_api=False,
        callbacks=[BudgetCallback()],
    )


async def extract_fields(broad_text: str) -> dict:
    """Returns the fields above, or _EMPTY_RESULT on any failure - same
    "safe default, never a false value" principle as this codebase's
    other narrow classifiers.
    """
    if not broad_text.strip():
        return dict(_EMPTY_RESULT)
    try:
        model = _build_model().with_structured_output(_Extraction)
        result: _Extraction = await model.ainvoke(
            [SystemMessage(content=_SYSTEM_PROMPT), HumanMessage(content=broad_text)]
        )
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
        return dict(_EMPTY_RESULT)
