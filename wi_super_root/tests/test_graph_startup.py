"""wi-super-root starts even when Neo4j is unreachable: the graph connects in
the background with retries, and the graph-writing consumer waits for it."""
import asyncio
from types import SimpleNamespace

from wi_super_root.agent import server


async def test_the_graph_connects_after_neo4j_comes_back(monkeypatch):
    attempts = []

    async def initialize():
        attempts.append(1)
        if len(attempts) < 3:
            raise ConnectionError("Unable to retrieve routing information")

    monkeypatch.setattr(server, "get_graph_service", lambda: SimpleNamespace(initialize=initialize))
    monkeypatch.setattr(server, "_GRAPH_RETRY_FIRST_SECONDS", 0.01)
    ready, stop = asyncio.Event(), asyncio.Event()
    await asyncio.wait_for(server._connect_graph(ready, stop), timeout=2)
    assert ready.is_set() and len(attempts) == 3


async def test_stopping_ends_the_retries_without_connecting(monkeypatch):
    async def initialize():
        raise ConnectionError("down")

    monkeypatch.setattr(server, "get_graph_service", lambda: SimpleNamespace(initialize=initialize))
    monkeypatch.setattr(server, "_GRAPH_RETRY_FIRST_SECONDS", 10)
    ready, stop = asyncio.Event(), asyncio.Event()
    task = asyncio.create_task(server._connect_graph(ready, stop))
    await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(task, timeout=2)
    assert not ready.is_set()


async def test_the_graph_consumer_starts_only_once_connected():
    started = []

    async def consumer(stop):
        started.append(1)

    ready, stop = asyncio.Event(), asyncio.Event()
    task = asyncio.create_task(server._when_graph_ready(ready, stop, consumer))
    await asyncio.sleep(0.05)
    assert started == []
    ready.set()
    await asyncio.wait_for(task, timeout=2)
    assert started == [1]


async def test_the_graph_consumer_never_starts_if_shutting_down_first():
    started = []

    async def consumer(stop):
        started.append(1)

    ready, stop = asyncio.Event(), asyncio.Event()
    task = asyncio.create_task(server._when_graph_ready(ready, stop, consumer))
    stop.set()
    await asyncio.wait_for(task, timeout=2)
    assert started == []
