"""criticality/canary.py: a made-up question that shows whether the path
to wi-criticality works."""
import asyncio
import logging
from types import SimpleNamespace

import pytest

from llm_gateway.telemetry import testing
from wi_super_root.agent.tools.answers.criticality import canary as criticality_canary
from wi_super_root.agent.tools.answers.criticality import client as criticality_client
from wi_super_root.agent.tools.answers.criticality.client import Verdict

AGE = "wi.agent.criticality.canary.age"


@pytest.fixture
def path(monkeypatch):
    state = SimpleNamespace(
        config=SimpleNamespace(url="http://wi-criticality:8000", canary_interval_seconds=0.01),
        statuses=[], calls=[], now=1000.0, canary=criticality_canary.Canary(),
    )

    async def classify(prompt, context, **_kw):
        state.calls.append((prompt, context))
        status = state.statuses.pop(0) if state.statuses else "ok"
        if isinstance(status, Exception):
            raise status
        return Verdict("r", status)

    monkeypatch.setattr(criticality_client, "classify", classify)
    monkeypatch.setattr(criticality_canary, "get_settings", lambda: SimpleNamespace(criticality=state.config))
    monkeypatch.setattr(criticality_canary, "canary", state.canary)
    monkeypatch.setattr(criticality_canary, "time", SimpleNamespace(monotonic=lambda: state.now))
    return state


async def test_the_age_counts_from_start_up_then_from_the_last_good_answer(path):
    assert path.canary.age_seconds() is None
    path.canary.started()
    path.now += 100
    path.statuses = ["unavailable"]
    assert not await path.canary.check() and path.canary.age_seconds() == 100
    assert await path.canary.check() and path.canary.age_seconds() == 0
    path.now += 30
    assert path.canary.age_seconds() == 30
    assert path.calls[0] == (criticality_canary.PROMPT, [])


async def test_one_error_per_outage(path, caplog):
    path.statuses = ["unavailable"] * 5 + ["ok"] + ["timeout"] * 3
    with caplog.at_level(logging.INFO, logger="wi_super_root.agent.tools.answers.criticality.canary"):
        for _ in range(9):
            await path.canary.check()
    levels = [record.levelno for record in caplog.records]
    assert [index for index, level in enumerate(levels) if level == logging.ERROR] == [2, 8]


async def test_the_metric_is_reported_only_while_running(path):
    testing.start_metrics()
    assert testing.metric_points(AGE) == []
    path.canary.started()
    path.now += 42
    assert [value for _, value in testing.metric_points(AGE)] == [42]
    path.canary.stopped()


async def test_without_a_url_nothing_runs(path):
    path.config.url = " "
    await asyncio.wait_for(criticality_canary.run(asyncio.Event(), 0), 1)
    assert path.calls == [] and path.canary.age_seconds() is None


async def test_the_loop_survives_a_crash_and_stops_when_told(path):
    path.statuses = [RuntimeError("bug")]
    stop = asyncio.Event()
    task = asyncio.create_task(criticality_canary.run(stop, 0))
    for _ in range(200):
        if len(path.calls) >= 3:
            break
        await asyncio.sleep(0.01)
    assert len(path.calls) >= 3 and path.canary.age_seconds() is not None
    stop.set()
    await asyncio.wait_for(task, 1)
    assert path.canary.age_seconds() is None


async def test_stopping_during_the_first_delay_sends_nothing(path):
    stop = asyncio.Event()
    task = asyncio.create_task(criticality_canary.run(stop, 30))
    await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, 1)
    assert path.calls == []
