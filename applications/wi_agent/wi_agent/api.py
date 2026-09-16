"""Chaquopy entry points — the only module Kotlin calls into directly.

From Kotlin (see mobile/android/app/.../ai/PythonBridge.kt):
    Python.getInstance().getModule("wi_agent.api").callAttr("run_brief", key, userName)

Keeping the call surface to plain strings (not Python-specific types) keeps
the Kotlin side simple and avoids coupling it to this package's internals.
"""

import os

from . import briefs, llm_client, system_prompt

_client = None


def configure(
    bridge_url: str | None = None,
    control_plane_url: str | None = None,
    control_plane_pair_id: str | None = None,
    control_plane_mobile_token: str | None = None,
) -> None:
    """Called once from Kotlin at startup (see ai/PythonBridge.kt), before any
    brief runs. Chaquopy's embedded interpreter doesn't inherit the host
    process's environment the way a normal `python3` invocation would, so
    Android build config — WI_BRIDGE_URL (opt-in, local-testing only) and the
    control-plane fields (hardwired defaults, see BuildConfig and
    CRITERIA.md §4a) — has to be threaded in explicitly rather than picked
    up from a real env var. This just puts each one where
    llm_client.get_default_client() already looks.
    """
    if bridge_url:
        os.environ["WI_BRIDGE_URL"] = bridge_url
    if control_plane_url:
        os.environ["WI_CONTROL_PLANE_URL"] = control_plane_url
    if control_plane_pair_id:
        os.environ["WI_CONTROL_PLANE_PAIR_ID"] = control_plane_pair_id
    if control_plane_mobile_token:
        os.environ["WI_CONTROL_PLANE_MOBILE_TOKEN"] = control_plane_mobile_token


def _get_client() -> llm_client.LLMClient:
    global _client
    if _client is None:
        _client = llm_client.get_default_client()
    return _client


def _get_gateway(cloud_llm: str = "", byok_key: str = "", byok_verified: bool = False) -> llm_client.LLMClient:
    return llm_client.LLMGatewayClient(
        fallback=_get_client(),
        cloud_provider=cloud_llm,
        api_key=byok_key,
        verified=bool(byok_verified),
    )


def verify_byok(cloud_llm: str, byok_key: str) -> bool:
    return llm_client.verify_byok(cloud_llm, byok_key)


def run_brief(brief_key: str, user_name: str, cloud_llm: str = "", byok_key: str = "", byok_verified: bool = False) -> str:
    """Run one of the fixed briefs (day/recap/travel/meeting/spending/payments)."""
    if brief_key not in briefs.BRIEFS:
        raise ValueError(f"unknown brief key: {brief_key}")
    system = system_prompt.build_system_prompt(user_name)
    reply = _get_gateway(cloud_llm, byok_key, byok_verified).complete(system, briefs.BRIEFS[brief_key])
    return briefs.clean_markdown(reply)


def run_custom_brief(name: str, instructions: str, sources_csv: str, cadence: str, user_name: str, cloud_llm: str = "", byok_key: str = "", byok_verified: bool = False) -> str:
    """Run a user-created brief (see the gallery's "Brew a brief" form)."""
    sources = [s.strip() for s in sources_csv.split(",") if s.strip()]
    prompt = briefs.build_custom_brief_prompt(instructions, sources, cadence, name)
    system = system_prompt.build_system_prompt(user_name)
    reply = _get_gateway(cloud_llm, byok_key, byok_verified).complete(system, prompt)
    return briefs.clean_markdown(reply)


def run_prompt(prompt: str, user_name: str, cloud_llm: str = "", byok_key: str = "", byok_verified: bool = False) -> str:
    """Free-text chat — the Home screen's "Ask Wi anything" input bar
    (docs/screens.md §6a). Same client as the fixed/custom briefs, but its
    own honest system prompt — build_system_prompt's "invent plausible
    personal details" instruction is brief-specific (see its docstring) and
    must not leak into open-ended chat.
    """
    system = system_prompt.build_chat_system_prompt(user_name)
    reply = _get_gateway(cloud_llm, byok_key, byok_verified).complete(system, prompt)
    return briefs.clean_markdown(reply)


def run_prompt_streaming(prompt: str, user_name: str, on_delta, cloud_llm: str = "", byok_key: str = "", byok_verified: bool = False) -> str:
    """Streaming counterpart to run_prompt — same honest chat system prompt,
    but the reply arrives incrementally instead of only once at the end.

    `on_delta` is a Kotlin-side callback object (see
    ai/PythonBridge.kt's runPromptStreaming) exposing a single method,
    `onDelta(delta: String)`, called once per chunk as it arrives — real
    per-token delivery when ControlPlaneLLMClient is active (see its
    complete_stream, backed by wi-control-plane's /ask/stream SSE endpoint),
    or once with the whole reply for any other client (LLMClient's default
    complete_stream). clean_markdown only runs on the final assembled text
    returned here, not on each delta — a stray '*' may flash briefly
    mid-stream before the final pass strips it, the same tradeoff most
    streaming chat UIs accept rather than solve perfectly.
    """
    system = system_prompt.build_chat_system_prompt(user_name)
    raw_reply = _get_gateway(cloud_llm, byok_key, byok_verified).complete_stream(
        system,
        prompt,
        lambda delta: on_delta.onDelta(delta),
    )
    return briefs.clean_markdown(raw_reply)
