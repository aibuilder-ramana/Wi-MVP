"""The always-on worker loop: a failing pass never kills it, a full batch
goes straight back for more, the heartbeat repairs series once a minute,
SIGTERM finishes the pass and exits, and the DB is closed however main()
ends. No database, no Meta: delivery and the sender are faked."""
import asyncio
import logging
import os
import signal

import pytest

from wi_nudges import delivery, worker
from wi_nudges.deadlines import sender as dl


class FakeDelivery:
    """Stands in for delivery.run_once / apply_pending_status_events /
    repair_series. `script` is a list of RunStats or exceptions, one per
    pass; after it runs out, `stop` is set so the loop exits."""

    def __init__(self, monkeypatch, stop, script):
        self.stop, self.script = stop, list(script)
        self.passes = self.status_applied = self.repairs = 0
        monkeypatch.setattr(worker.delivery, "run_once", self.run_once)
        monkeypatch.setattr(worker.delivery, "apply_pending_status_events", self.apply)
        monkeypatch.setattr(worker.delivery, "repair_series", self.repair)

    async def run_once(self, sender, worker_id):
        self.passes += 1
        step = self.script.pop(0) if self.script else delivery.RunStats()
        if not self.script:
            self.stop.set()
        if isinstance(step, BaseException):
            raise step
        return step

    async def apply(self):
        self.status_applied += 1

    async def repair(self):
        self.repairs += 1
        return 3


async def test_a_failing_pass_is_logged_and_the_loop_keeps_going(monkeypatch, caplog):
    monkeypatch.setattr(worker.get_config(), "poll_interval_seconds", 0.01)
    stop = asyncio.Event()
    fake = FakeDelivery(monkeypatch, stop, [RuntimeError("db blip"), delivery.RunStats(claimed=1, sent=1)])
    with caplog.at_level(logging.ERROR, logger="wi_nudges.worker"):
        await asyncio.wait_for(worker.run_forever(object(), stop, "w"), 2)
    assert fake.passes == 2
    assert fake.status_applied == 1                    # only the pass that succeeded applies status events
    assert "nudges worker pass failed" in caplog.text


async def test_a_full_batch_goes_straight_back_without_sleeping(monkeypatch):
    cfg = worker.get_config()
    monkeypatch.setattr(cfg, "poll_interval_seconds", 30)          # a sleep would blow the 2s timeout
    stop = asyncio.Event()
    full = delivery.RunStats(claimed=cfg.claim_batch_size, sent=cfg.claim_batch_size)
    fake = FakeDelivery(monkeypatch, stop, [full, full, delivery.RunStats()])
    await asyncio.wait_for(worker.run_forever(object(), stop, "w"), 2)
    assert fake.passes == 3


async def test_a_paused_full_batch_waits_for_the_poll_interval_and_stop_ends_the_wait(monkeypatch):
    cfg = worker.get_config()
    monkeypatch.setattr(cfg, "poll_interval_seconds", 30)
    stop = asyncio.Event()
    fake = FakeDelivery(monkeypatch, stop, [delivery.RunStats(paused=True, claimed=cfg.claim_batch_size)] * 2)
    task = asyncio.create_task(worker.run_forever(object(), stop, "w"))
    await asyncio.sleep(0.1)
    assert fake.passes == 1 and not task.done()      # paused: no tight loop even though "claimed" looks full
    stop.set()                                       # SIGTERM: the wait ends at once
    await asyncio.wait_for(task, 2)
    assert fake.passes == 1


async def test_the_heartbeat_repairs_series_once_a_minute_and_reports_totals(monkeypatch, caplog):
    monkeypatch.setattr(worker.get_config(), "poll_interval_seconds", 0.01)
    stop = asyncio.Event()
    fake = FakeDelivery(monkeypatch, stop, [
        delivery.RunStats(claimed=2, sent=1, retried=1, max_lag_seconds=7),
        delivery.RunStats(claimed=1, sent=1, max_lag_seconds=3),
    ])
    with caplog.at_level(logging.INFO, logger="wi_nudges.worker"):
        await asyncio.wait_for(worker.run_forever(object(), stop, "w"), 2)
    assert fake.passes == 2 and fake.repairs == 1     # second pass is inside the same minute
    beats = [r.getMessage() for r in caplog.records if "heartbeat" in r.getMessage()]
    assert len(beats) == 1
    assert "claimed=2 sent=1 retried=1" in beats[0] and "repaired=3" in beats[0] and "max_lag_seconds=7" in beats[0]


async def test_the_deadline_loop_logs_a_pass_that_did_something(monkeypatch, caplog):
    stop = asyncio.Event()

    async def busy(sender, worker_id, now=None):
        stop.set()
        return dl.SendStats(sent=2, failed=1)

    async def purge():
        return 0

    monkeypatch.setattr(worker.deadline_sender, "run_once", busy)
    monkeypatch.setattr(worker.deadline_sender, "purge", purge)
    with caplog.at_level(logging.INFO, logger="wi_nudges.worker"):
        await asyncio.wait_for(worker.run_deadlines_forever(object(), stop, "w"), 2)
    assert "deadline suggestions sent=2 retried=0 failed=1" in caplog.text
    assert "purged" not in caplog.text                # nothing purged, nothing logged


# ------------------------------------------------------------------ main()

class _Recorder:
    def __init__(self):
        self.events: list = []


def _fake_main_deps(monkeypatch, rec, run_forever):
    import wi_common.utils.logging as wi_logging

    monkeypatch.setattr(wi_logging, "configure_logging", lambda name, level=None: rec.events.append(("logging", name)))
    monkeypatch.setattr(worker, "init_error_tracking", lambda name: rec.events.append(("sentry", name)))

    async def schema_guard(name):
        rec.events.append(("schema", name))

    monkeypatch.setattr(worker, "ensure_code_matches_database", schema_guard)
    monkeypatch.setattr(worker, "MetaWhatsAppConfig", lambda: "cfg")
    monkeypatch.setattr(worker, "MetaWhatsAppClient", lambda cfg: ("client", cfg))

    async def deadlines(sender, stop, worker_id):
        await stop.wait()
        rec.events.append(("deadlines-stopped", sender))

    async def ingestion(stop):
        await stop.wait()
        rec.events.append(("ingestion-stopped",))

    async def close():
        rec.events.append(("db-closed",))

    monkeypatch.setattr(worker, "run_forever", run_forever)
    monkeypatch.setattr(worker, "run_deadlines_forever", deadlines)
    monkeypatch.setattr(worker.ingestion_consumer, "run", ingestion)
    monkeypatch.setattr(worker.db_manager, "close", close)


async def test_main_runs_all_three_loops_and_sigterm_stops_them_cleanly(monkeypatch):
    rec = _Recorder()

    async def reminders(sender, stop, worker_id):
        rec.events.append(("reminders-started", sender, worker_id.endswith(str(os.getpid()))))
        os.kill(os.getpid(), signal.SIGTERM)          # a Railway redeploy
        await stop.wait()
        rec.events.append(("reminders-stopped",))

    _fake_main_deps(monkeypatch, rec, reminders)
    await asyncio.wait_for(worker.main(), 5)
    names = [e[0] for e in rec.events]
    assert names[:3] == ["logging", "sentry", "schema"]          # the schema check runs before any sending
    assert ("reminders-started", ("client", "cfg"), True) in rec.events
    assert {"reminders-stopped", "deadlines-stopped", "ingestion-stopped"} <= set(names)
    assert names[-1] == "db-closed"


async def test_main_closes_the_database_even_when_a_loop_crashes(monkeypatch):
    rec = _Recorder()

    async def crashing(sender, stop, worker_id):
        raise RuntimeError("boom")

    _fake_main_deps(monkeypatch, rec, crashing)

    async def quick(*args):            # the other loops would otherwise wait forever on stop
        return None

    monkeypatch.setattr(worker, "run_deadlines_forever", quick)
    monkeypatch.setattr(worker.ingestion_consumer, "run", quick)
    with pytest.raises(RuntimeError, match="boom"):
        await asyncio.wait_for(worker.main(), 5)
    assert rec.events[-1] == ("db-closed",)


async def test_the_first_pass_repairs_series_even_on_a_freshly_booted_host(monkeypatch):
    """time.monotonic() counts from boot on Linux: a worker started within a minute of the
    host booting must still repair series (and log a heartbeat) on its first pass."""
    monkeypatch.setattr(worker.get_config(), "poll_interval_seconds", 0.01)
    monkeypatch.setattr(worker.time, "monotonic", lambda: 5.0)
    stop = asyncio.Event()
    fake = FakeDelivery(monkeypatch, stop, [delivery.RunStats()])
    await asyncio.wait_for(worker.run_forever(object(), stop, "w"), 2)
    assert fake.repairs == 1


# ------------------------------------------------------------------ Cloud Tasks mode

async def test_the_upkeep_loop_reconciles_every_minute_and_survives_a_failure(monkeypatch, caplog):
    monkeypatch.setattr(worker, "_UPKEEP_SECONDS", 0.01)
    stop = asyncio.Event()
    runs = []

    async def reconcile():
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("google blip")
        if len(runs) == 3:
            stop.set()
        return {"reaped": 0, "missing": 0, "overdue": 0}

    monkeypatch.setattr(worker.scheduling, "reconcile", reconcile)
    with caplog.at_level(logging.ERROR, logger="wi_nudges.worker"):
        await asyncio.wait_for(worker.run_upkeep_forever(stop), 2)
    assert len(runs) == 3
    assert "reminder upkeep failed" in caplog.text


async def test_with_cloud_tasks_main_runs_the_upkeep_and_never_the_polling_sender(monkeypatch):
    rec = _Recorder()

    async def polling_sender(sender, stop, worker_id):
        rec.events.append(("polling-started",))

    async def upkeep(stop):
        rec.events.append(("upkeep-started",))
        os.kill(os.getpid(), signal.SIGTERM)
        await stop.wait()

    _fake_main_deps(monkeypatch, rec, polling_sender)
    monkeypatch.setattr(worker, "run_upkeep_forever", upkeep)
    monkeypatch.setattr(type(worker.get_config()), "cloud_tasks_enabled", property(lambda self: True))
    monkeypatch.setattr(worker.scheduling, "install", lambda: True)
    await asyncio.wait_for(worker.main(), 5)
    names = [e[0] for e in rec.events]
    assert "upkeep-started" in names and "polling-started" not in names
