"""See /ARCHITECTURE.md (repo root) for design rationale."""
import asyncio
import json
import re
import typing
from enum import Enum

from graphiti_core.llm_client.client import LLMClient
from graphiti_core.llm_client.config import LLMConfig, ModelSize
from graphiti_core.prompts.models import Message
from llm_gateway.clients import (
    ControlPlaneWithFallbackLLMClient,
    OpenAIChatLLMClient,
    get_default_client,
    split_system_and_prompt,
)
from pydantic import BaseModel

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
    if origin in (list, typing.List):
        args = typing.get_args(annotation)
        return [_example_value(args[0])] if args else ["value"]
    if origin is typing.Union:
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        return _example_value(args[0]) if args else None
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


def _example_instance(model: type[BaseModel]) -> dict:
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
    ) -> dict:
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
        client = get_default_client()

        complete_kwargs = {}
        if response_model is not None and isinstance(
            client, (OpenAIChatLLMClient, ControlPlaneWithFallbackLLMClient)
        ):
            complete_kwargs["response_format"] = {"type": "json_object"}

        last_error: str | None = None
        for attempt in range(2):
            result = await asyncio.to_thread(
                client.complete, system, prompt, max_tokens, **complete_kwargs
            )
            if not result:
                raise ValueError("LLM returned an empty response")
            parsed = json.loads(_strip_code_fences(result))
            if response_model is not None and _looks_like_schema_echo(parsed):
                last_error = "model returned the JSON Schema definition instead of filled-in data"
                if attempt == 0:
                    prompt = (
                        f"{prompt}\n\nYour previous reply returned a JSON Schema "
                        "definition (it had \"$defs\"/\"properties\"/\"type\": "
                        "\"object\" at the top level) instead of real extracted data. "
                        "Reply again with only the actual values, in the example "
                        "shape shown above - no schema keys."
                    )
                    continue
                raise ValueError(f"LLM response invalid after retry: {last_error}")
            return parsed
