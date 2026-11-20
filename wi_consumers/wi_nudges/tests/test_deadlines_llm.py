"""The model wrapper fails closed: bad configuration or a bad answer is an
error somebody sees, never a quiet "no deadline"."""
import asyncio
import logging
import uuid
from datetime import UTC

import pytest

from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings
from wi_nudges import ingestion_consumer, worker
from wi_nudges.config import NudgesConfig
from wi_nudges.deadlines import detect, intake, llm

from .deadline_helpers import add_email, rows
from .helpers import NOW

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")

CFG = NudgesConfig()


@pytest.fixture
def llm_settings(monkeypatch):
    cfg = get_settings().llm

    def configure(provider="openai", model="gpt-4o-mini", openai="sk-test", anthropic=""):
        monkeypatch.setattr(cfg, "provider", provider)
        monkeypatch.setattr(cfg, "model", model)
        monkeypatch.setattr(cfg, "openai_api_key", openai)
        monkeypatch.setattr(cfg, "anthropic_api_key", anthropic)
    return configure


# ------------------------------------------------------------------ configuration

@pytest.mark.parametrize("settings,problem", [
    (dict(provider="offline"), "LLM_PROVIDER is 'offline'"),
    (dict(provider=""), "LLM_PROVIDER is ''"),
    (dict(provider="mystery"), "LLM_PROVIDER is 'mystery'"),
    (dict(model=""), "LLM_MODEL is not set"),
    (dict(openai=""), "the API key for provider 'openai' is not set"),
    (dict(provider="anthropic", anthropic=""), "the API key for provider 'anthropic' is not set"),
])
def test_a_missing_or_unsupported_configuration_is_reported(llm_settings, settings, problem):
    llm_settings(**settings)
    assert problem in llm.config_problem()


@pytest.mark.parametrize("settings", [dict(), dict(provider="anthropic", model="claude-x", anthropic="k", openai="")])
def test_a_complete_configuration_has_no_problem(llm_settings, settings):
    llm_settings(**settings)
    assert llm.config_problem() is None


async def test_the_offline_template_provider_raises_instead_of_answering_with_prose(llm_settings):
    llm_settings(provider="offline", model="", openai="")
    with pytest.raises(detect.ExtractionError) as failure:
        await llm.complete("system", "user", LLMUsage(Feature.NUDGES_DEADLINES, TEST_USER))
    assert failure.value.kind == "config"


async def test_a_real_payment_email_under_the_default_local_settings_is_an_error_not_no_deadline(db, make_user, monkeypatch, llm_settings):
    """The default local config is provider=offline; the extractor used to read the prose it
    returned as "no deadline" and the event was committed as handled."""
    llm_settings(provider="offline", model="", openai="")
    flags = get_settings().feature_flags
    user_id, phone = await make_user()
    monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
    monkeypatch.setattr(flags, "nudges_allowlist", phone)
    event = await add_email(db, user_id)
    with pytest.raises(detect.ExtractionError) as failure:
        await intake.handle(event, event.content, llm.complete, "", NOW)
    assert failure.value.kind == "config" and await rows(db) == []


async def test_the_call_asks_for_json_at_temperature_zero_and_returns_the_text(llm_settings, monkeypatch):
    llm_settings()
    seen = {}

    class Client:
        def complete(self, system, user, max_tokens, response_format, temperature):
            seen.update(system=system, user=user, max_tokens=max_tokens, response_format=response_format, temperature=temperature)
            return '{"deadline": null}'

    import llm_gateway.clients as clients
    monkeypatch.setattr(clients, "build_client", lambda provider, model, key, base_url, *, usage: seen.update(
        provider=provider, model=model, key=key, usage=usage) or Client())
    usage = LLMUsage(Feature.NUDGES_DEADLINES, TEST_USER)
    assert await llm.complete("sys", "usr", usage) == '{"deadline": null}'
    assert (seen["provider"], seen["model"], seen["key"]) == ("openai", "gpt-4o-mini", "sk-test")
    assert seen["usage"] == usage  # attributed to the user and feature it was given
    assert (seen["response_format"], seen["temperature"], seen["max_tokens"]) == ({"type": "json_object"}, 0.0, llm.MAX_TOKENS)


def test_the_model_name_comes_from_the_shared_settings(llm_settings):
    llm_settings(model="gpt-4o-mini")
    assert llm.model_name() == "gpt-4o-mini"


# ------------------------------------------------------ errors keep their kind

async def test_extract_maps_every_failure_to_a_kind(monkeypatch):
    from datetime import date, datetime, timezone
    received = datetime(2026, 10, 29, tzinfo=UTC)

    async def run(llm_complete, cfg=CFG):
        return await detect.extract("Subject: x\n\ny", received, date(2026, 10, 29), "UTC", llm_complete, cfg, user_id=uuid.uuid4())

    async def slow(system, user, usage):
        await asyncio.sleep(5)

    async def broken(system, user, usage):
        raise ConnectionError("reset")

    async def config(system, user, usage):
        raise detect.ExtractionError("config", "LLM_MODEL is not set")

    fast = NudgesConfig(deadline_extractor_timeout_seconds=0.05)
    with pytest.raises(detect.ExtractionError) as timeout:
        await run(slow, fast)
    with pytest.raises(detect.ExtractionError) as provider:
        await run(broken)
    with pytest.raises(detect.ExtractionError) as configuration:
        await run(config)
    assert (timeout.value.kind, provider.value.kind, configuration.value.kind) == ("timeout", "provider", "config")
    assert isinstance(provider.value.__cause__, ConnectionError)


@pytest.mark.parametrize("reply", [
    '{"deadline": null}', ' {"deadline": null} ', 'Sure!\n```json\n{"deadline": null}\n```',
])
def test_a_null_deadline_is_read_from_a_bare_or_wrapped_reply(reply):
    assert detect.parse_answer(reply) is None


@pytest.mark.parametrize("reply", [
    "", "no deadline found", "[]", "{}", '{"deadline": {}}', '{"deadline": {"due_date": "2026-11-14"}}',
    '{"deadline": {"kind": "payment", "due_date": "2026-11-14", "evidence": "x", "confidence": "high", "already_handled": "false"}}',
    '{"deadline": {"kind": "payment", "due_date": 20261114, "evidence": "x", "confidence": "high", "already_handled": false}}',
])
def test_anything_that_is_not_the_requested_shape_is_malformed(reply):
    with pytest.raises(detect.ExtractionError) as failure:
        detect.parse_answer(reply)
    assert failure.value.kind == "malformed"


# ------------------------------------------------- startup and the standing alarm

async def test_a_misconfigured_deadline_consumer_does_not_start_but_says_so_loudly(monkeypatch, llm_settings, caplog):
    llm_settings(provider="offline", model="", openai="")
    flags = get_settings().feature_flags
    monkeypatch.setattr(flags, "nudges_ingestion_consumer_enabled", True)
    monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
    started = []

    async def loop(*args, **kwargs):
        started.append(args)

    monkeypatch.setattr(ingestion_consumer, "run_kafka_consumer_loop", loop)
    with caplog.at_level(logging.CRITICAL, logger="wi_nudges.ingestion_consumer"):
        await ingestion_consumer.run()
    assert started == [] and any("deadline consumer NOT started" in r.message and "LLM_PROVIDER" in r.message for r in caplog.records)


async def test_a_good_configuration_starts_the_consumer(monkeypatch, llm_settings):
    llm_settings()
    flags = get_settings().feature_flags
    monkeypatch.setattr(flags, "nudges_ingestion_consumer_enabled", True)
    monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
    started = []

    async def loop(*args, **kwargs):
        started.append(args)

    monkeypatch.setattr(ingestion_consumer, "run_kafka_consumer_loop", loop)
    await ingestion_consumer.run()
    assert len(started) == 1


async def test_the_consumer_is_untouched_by_llm_settings_while_deadlines_are_off(monkeypatch, llm_settings):
    llm_settings(provider="offline", model="", openai="")
    flags = get_settings().feature_flags
    monkeypatch.setattr(flags, "nudges_ingestion_consumer_enabled", True)
    monkeypatch.setattr(flags, "nudges_deadlines_enabled", False)
    started = []

    async def loop(*args, **kwargs):
        started.append(args)

    monkeypatch.setattr(ingestion_consumer, "run_kafka_consumer_loop", loop)
    await ingestion_consumer.run()
    assert len(started) == 1


async def test_the_worker_keeps_sounding_the_alarm_while_the_configuration_is_broken(db, monkeypatch, llm_settings, caplog):
    llm_settings(provider="offline", model="", openai="")
    flags = get_settings().feature_flags
    monkeypatch.setattr(flags, "nudges_ingestion_consumer_enabled", True)
    monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)

    async def quiet(sender, worker_id, now=None):
        from wi_nudges.deadlines import sender as dl
        return dl.SendStats()

    monkeypatch.setattr(worker.deadline_sender, "run_once", quiet)
    monkeypatch.setattr(worker.get_config(), "poll_interval_seconds", 0.01)
    stop = asyncio.Event()
    with caplog.at_level(logging.CRITICAL, logger="wi_nudges.worker"):
        task = asyncio.create_task(worker.run_deadlines_forever(object(), stop, "w"))
        await asyncio.sleep(0.1)
        stop.set()
        await asyncio.wait_for(task, 2)
    alarms = [r for r in caplog.records if "deadline extraction cannot run" in r.message]
    assert len(alarms) == 1                                   # then rate-limited, not once per pass


async def test_no_alarm_when_the_configuration_is_fine_or_deadlines_are_off(db, monkeypatch, llm_settings, caplog):
    flags = get_settings().feature_flags

    async def quiet(sender, worker_id, now=None):
        from wi_nudges.deadlines import sender as dl
        return dl.SendStats()

    monkeypatch.setattr(worker.deadline_sender, "run_once", quiet)
    monkeypatch.setattr(worker.get_config(), "poll_interval_seconds", 0.01)
    for deadlines_on, settings in ((True, {}), (False, dict(provider="offline", model="", openai=""))):
        llm_settings(**settings)
        monkeypatch.setattr(flags, "nudges_ingestion_consumer_enabled", True)
        monkeypatch.setattr(flags, "nudges_deadlines_enabled", deadlines_on)
        stop = asyncio.Event()
        with caplog.at_level(logging.CRITICAL, logger="wi_nudges.worker"):
            task = asyncio.create_task(worker.run_deadlines_forever(object(), stop, "w"))
            await asyncio.sleep(0.05)
            stop.set()
            await asyncio.wait_for(task, 2)
    assert not [r for r in caplog.records if "cannot run" in r.message]
