"""See /docs/architecture/ARCHITECTURE.md for design rationale."""
import asyncio
import json
import re
import types
import typing
from enum import Enum
from typing import Any

from graphiti_core.llm_client.client import LLMClient
from graphiti_core.llm_client.config import LLMConfig, ModelSize
from graphiti_core.prompts.models import Message
from pydantic import BaseModel

from llm_gateway.clients import build_client, split_system_and_prompt
from llm_gateway.usage import current_usage
from wi_common.config import get_settings

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)

# Keys that only ever appear in a JSON Schema *definition*, never in real
# extracted data - a response containing one of these at the top level means
# the model echoed the schema it was shown instead of filling it in (see
# _example_instance's docstring for why smaller/local models do this).
_SCHEMA_MARKER_KEYS = {"$defs", "$ref", "properties", "additionalProperties"}


def _strip_code_fences(text: str) -> str:
    return _CODE_FENCE_RE.sub("", text).strip()


def _looks_like_schema_echo(parsed: object) -> bool:
    if not isinstance(parsed, dict):
        return False
    if _SCHEMA_MARKER_KEYS & parsed.keys():
        return True
    return parsed.get("type") == "object" and "properties" in parsed


def _example_value(annotation: object) -> object:
    origin = typing.get_origin(annotation)
    if origin in (list, list):
        args = typing.get_args(annotation)
        return [_example_value(args[0])] if args else ["value"]
    # types.UnionType too: on Python 3.11 (production) `str | None` has that
    # origin, not typing.Union, so PEP 604 optionals fell through to "value".
    if origin in (typing.Union, types.UnionType):
        members = [a for a in typing.get_args(annotation) if a is not type(None)]
        return _example_value(members[0]) if members else None
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return _example_instance(annotation)
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return next(iter(annotation)).value
    if annotation is str:
        return "string"
    if annotation in (int,):
        return 0
    if annotation is float:
        return 0.0
    if annotation is bool:
        return False
    return "value"


def _backfill_missing_list_fields(
    parsed: dict[str, Any], response_model: type[BaseModel]
) -> dict[str, Any]:
    """A required list field documented "empty list if none" (a common
    pattern across Graphiti's own structured-extraction schemas, e.g.
    EdgeDuplicate.contradicted_facts - confirmed via a real validation
    failure: gpt-4o-mini omitted it entirely rather than writing []) is
    safe to default rather than crash an otherwise-successful extraction
    over one omitted empty list. Only list-typed fields get this treatment -
    anything else missing is a genuine problem, not this one.
    """
    for name, field in response_model.model_fields.items():
        if name in parsed or not field.is_required():
            continue
        if typing.get_origin(field.annotation) in (list, list):
            parsed[name] = []
    return parsed


def _unwrap_schema_fragment_values(parsed: dict[str, Any]) -> dict[str, Any]:
    """A field's value is sometimes a nested object instead of the actual
    scalar value - Neo4j rejects a nested object as a property value
    outright (primitives/arrays only), crashing the whole episode over one
    malformed field. Two confirmed real shapes:
    - an echoed JSON-Schema fragment: {"anyOf": [{"type": "string",
      "value": "Manager"}, {"type": "null"}], "default": null} instead of
      plain "Manager".
    - self-referential nesting: {"title": {"title": "Former VP Risk..."}}
      instead of {"title": "Former VP Risk..."} - the model wrapped the
      value in another object keyed by the same field name.
    Unwraps the real value out of either shape; falls back to None (the
    type's own null branch) if nothing recognizable is found.
    """
    for name, value in list(parsed.items()):
        if not isinstance(value, dict):
            continue
        if "anyOf" in value:
            unwrapped = None
            for option in value["anyOf"]:
                if isinstance(option, dict) and "value" in option:
                    unwrapped = option["value"]
                    break
            parsed[name] = unwrapped
        elif name in value:
            parsed[name] = value[name]
    return parsed


def _example_instance(model: type[BaseModel]) -> dict[str, object]:
    """A concrete filled-in example of `model`, not its JSON Schema.

    A raw JSON Schema dump ($defs, "type": "object", "properties") looks
    structurally like a deliverable to a smaller/local model with no native
    structured-output support - qwen3:32b, tested directly against this
    codebase's real extraction prompts, reproducibly returned the schema
    object itself as its "answer" instead of data shaped by it. An example
    instance doesn't invite that: there's nothing in it that looks like a
    schema to relay, only field names next to placeholder values.
    """
    return {name: _example_value(field.annotation) for name, field in model.model_fields.items()}


class GatewaySDKLLMClient(LLMClient):
    def __init__(self, model: str | None = None):
        super().__init__(LLMConfig(model=model))

    async def _generate_response(
        self,
        messages: list[Message],
        response_model: type[BaseModel] | None = None,
        max_tokens: int = 8192,
        model_size: ModelSize = ModelSize.medium,
    ) -> dict[str, Any]:
        if response_model is not None:
            example = json.dumps(_example_instance(response_model))
            schema = json.dumps(response_model.model_json_schema())
            messages[-1].content += (
                "\n\nRespond with a JSON object with exactly this shape - this is an "
                f"EXAMPLE showing which fields to fill in with real values, not the "
                f"answer itself:\n\n{example}\n\n"
                "Fill in real values for every field based on the text above. Never "
                "return a JSON Schema definition (no \"$defs\", \"properties\", or "
                "\"type\": \"object\" keys) - those describe the shape, they are not "
                f"the shape itself.\n\nFull field reference if needed:\n{schema}"
            )

        system, prompt = split_system_and_prompt(messages)
        cfg = get_settings().llm
        # Called by Graphiti; usage comes from GraphService's scope.
        client = build_client(
            cfg.provider, cfg.extraction_model or cfg.model, cfg.api_key, cfg.base_url, usage=current_usage(),
        )

        # Every LLMClient now accepts response_format uniformly (a client
        # with no native JSON mode folds it into a prompt instruction
        # instead - see llm_client._fold_response_format_into_system), so
        # this no longer needs an isinstance check per backend.
        # Every call through this adapter is a factual/repeatable extraction or
        # dedup judgment, never a creative one - the provider default
        # temperature was confirmed (see ARCHITECTURE.md's synthesize-path
        # postmortem) to make identical calls return materially different
        # answers, including a false negative. Same fix applied here.
        complete_kwargs: dict[str, Any] = {"temperature": 0.0}
        if response_model is not None:
            complete_kwargs["response_format"] = {"type": "json_object"}

        last_error: str | None = None
        # 2 attempts (1 corrective retry) still lost 1/200 real episodes to
        # a model that echoed the schema twice in a row - 3 attempts (2
        # corrective retries) gives it one more chance before giving up.
        for attempt in range(3):
            result = await asyncio.to_thread(
                client.complete, system, prompt, max_tokens, **complete_kwargs
            )
            if not result:
                raise ValueError("LLM returned an empty response")
            parsed: dict[str, Any] = json.loads(_strip_code_fences(result))
            if response_model is not None and _looks_like_schema_echo(parsed):
                last_error = "model returned the JSON Schema definition instead of filled-in data"
                if attempt < 2:
                    prompt = (
                        f"{prompt}\n\nYour previous reply returned a JSON Schema "
                        "definition (it had \"$defs\"/\"properties\"/\"type\": "
                        "\"object\" at the top level) instead of real extracted data. "
                        "Reply again with only the actual values, in the example "
                        "shape shown above - no schema keys."
                    )
                    continue
                raise ValueError(f"LLM response invalid after retry: {last_error}")
            if response_model is not None:
                parsed = _backfill_missing_list_fields(parsed, response_model)
                parsed = _unwrap_schema_fragment_values(parsed)
            return parsed
        raise AssertionError("unreachable: the last attempt returns or raises")
