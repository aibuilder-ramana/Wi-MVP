"""The ops metrics CLI (`python -m wi_nudges.metrics --hours N`) prints the
collected counts as JSON and closes its DB connections."""
import json

import pytest

from wi_nudges import metrics

from .helpers import at, make_nudge

pytestmark = pytest.mark.asyncio


async def test_the_cli_prints_json_for_the_requested_window_and_closes_the_db(db, make_user, monkeypatch, capsys):
    user_id, _ = await make_user()
    await make_nudge(db, user_id, due=at(hours=24))
    closed = []

    async def close():
        closed.append(True)

    monkeypatch.setattr(metrics.db_manager, "close", close)
    await metrics._main(6)
    report = json.loads(capsys.readouterr().out)
    assert report["occurrences_by_state"] == {"SCHEDULED": 1}
    assert set(report["fire_lag_seconds"]) == {"p50", "p95"} and "since" in report
    assert closed == [True]
