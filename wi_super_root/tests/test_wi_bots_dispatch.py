"""WiBotsDispatch's gating logic - the thing this whole feature's safety
depends on: a no-op with both flags off, shadow mode that classifies and
records but never sets ctx.answer, and live mode that only ever calls the
bot for an allowlisted account with Google connected.
"""
import uuid
from unittest.mock import AsyncMock, patch

import pytest

from wi_super_root.query.context import QueryContext
from wi_super_root.query.steps.step00_wi_bots_dispatch import WiBotsDispatch

USER_ID = uuid.uuid4()


def _ctx(question="summarize my emails from today"):
    return QueryContext(user_id=USER_ID, question=question)


def _flags(shadow=False, live=False, allowlist=frozenset()):
    flags = AsyncMock()
    flags.email_tools_shadow_enabled = shadow
    flags.email_tools_enabled = live
    flags.email_tools_allowed_phones = allowlist
    return flags


@pytest.mark.asyncio
async def test_both_flags_off_is_a_complete_noop():
    ctx = _ctx()
    settings = AsyncMock()
    settings.feature_flags = _flags(shadow=False, live=False)
    with patch(
        "wi_super_root.query.steps.step00_wi_bots_dispatch.get_data_access_settings",
        return_value=settings,
    ):
        step = WiBotsDispatch()
        with patch.object(step, "_classify") as mock_classify:
            await step.run(ctx)
    mock_classify.assert_not_called()
    assert ctx.answer is None
    assert ctx.shadow_tool_decision is None


@pytest.mark.asyncio
async def test_shadow_mode_records_decision_but_never_sets_answer():
    ctx = _ctx()
    settings = AsyncMock()
    settings.feature_flags = _flags(shadow=True, live=False)
    with patch(
        "wi_super_root.query.steps.step00_wi_bots_dispatch.get_data_access_settings",
        return_value=settings,
    ):
        step = WiBotsDispatch()
        with patch.object(step, "_classify", new=AsyncMock(return_value="EMAIL_SEARCH")):
            await step.run(ctx)

    assert ctx.shadow_tool_decision == "wi-email.email_search"
    assert ctx.answer is None


@pytest.mark.asyncio
async def test_shadow_mode_classified_none_records_nothing():
    ctx = _ctx()
    settings = AsyncMock()
    settings.feature_flags = _flags(shadow=True, live=False)
    with patch(
        "wi_super_root.query.steps.step00_wi_bots_dispatch.get_data_access_settings",
        return_value=settings,
    ):
        step = WiBotsDispatch()
        with patch.object(step, "_classify", new=AsyncMock(return_value="NONE")):
            await step.run(ctx)

    assert ctx.shadow_tool_decision is None
    assert ctx.answer is None


@pytest.mark.asyncio
async def test_live_mode_skips_account_not_on_allowlist():
    ctx = _ctx()
    settings = AsyncMock()
    settings.feature_flags = _flags(shadow=False, live=True, allowlist=frozenset({"+10000000000"}))
    with patch(
        "wi_super_root.query.steps.step00_wi_bots_dispatch.get_data_access_settings",
        return_value=settings,
    ):
        step = WiBotsDispatch()
        fake_user = AsyncMock(phone_number="+19999999999")
        with patch.object(step, "_classify", new=AsyncMock(return_value="EMAIL_SEARCH")), \
             patch.object(step, "_load_user", new=AsyncMock(return_value=fake_user)), \
             patch.object(step, "_run_email_search") as mock_run:
            await step.run(ctx)

    mock_run.assert_not_called()
    assert ctx.answer is None
    # Still recorded for shadow visibility even though live didn't fire
    assert ctx.shadow_tool_decision == "wi-email.email_search"


@pytest.mark.asyncio
async def test_live_mode_calls_bot_for_allowlisted_connected_account():
    ctx = _ctx()
    settings = AsyncMock()
    settings.feature_flags = _flags(shadow=False, live=True, allowlist=frozenset({"+19999999999"}))
    with patch(
        "wi_super_root.query.steps.step00_wi_bots_dispatch.get_data_access_settings",
        return_value=settings,
    ):
        step = WiBotsDispatch()
        fake_user = AsyncMock(phone_number="+19999999999")
        fake_connection = AsyncMock(id=uuid.uuid4())
        with patch.object(step, "_classify", new=AsyncMock(return_value="EMAIL_SEARCH")), \
             patch.object(step, "_load_user", new=AsyncMock(return_value=fake_user)), \
             patch(
                 "wi_super_root.query.steps.step00_wi_bots_dispatch.has_connected_google",
                 new=AsyncMock(return_value=True),
             ), \
             patch.object(step, "_active_google_connection", new=AsyncMock(return_value=fake_connection)), \
             patch.object(step, "_run_email_search", new=AsyncMock(return_value="Here's your summary.")) as mock_run:
            await step.run(ctx)

    mock_run.assert_awaited_once_with(USER_ID, fake_connection.id, ctx.question)
    assert ctx.answer == "Here's your summary."


@pytest.mark.asyncio
async def test_live_mode_falls_back_silently_on_bot_call_error():
    from wi_super_root.bots.mcp_client import BotCallError

    ctx = _ctx()
    settings = AsyncMock()
    settings.feature_flags = _flags(shadow=False, live=True, allowlist=frozenset({"+19999999999"}))
    with patch(
        "wi_super_root.query.steps.step00_wi_bots_dispatch.get_data_access_settings",
        return_value=settings,
    ):
        step = WiBotsDispatch()
        fake_user = AsyncMock(phone_number="+19999999999")
        fake_connection = AsyncMock(id=uuid.uuid4())
        with patch.object(step, "_classify", new=AsyncMock(return_value="EMAIL_SEARCH")), \
             patch.object(step, "_load_user", new=AsyncMock(return_value=fake_user)), \
             patch(
                 "wi_super_root.query.steps.step00_wi_bots_dispatch.has_connected_google",
                 new=AsyncMock(return_value=True),
             ), \
             patch.object(step, "_active_google_connection", new=AsyncMock(return_value=fake_connection)), \
             patch.object(step, "_run_email_search", new=AsyncMock(side_effect=BotCallError("down"))):
            await step.run(ctx)

    # Falls through with no answer set - the rest of PIPELINE (ClassifyIntent
    # etc.) still runs normally, same as if this step had never fired.
    assert ctx.answer is None
