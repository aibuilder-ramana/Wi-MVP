"""An in-memory stand-in for the few Redis commands the chat events use
(wi_web_service/expert_chats/events.py): PUBLISH / SUBSCRIBE / PUBSUB NUMSUB,
SET NX EX / GET / DEL, and a sorted set with ZADD / ZREM / ZCARD /
ZREMRANGEBYSCORE / EXPIRE in a pipeline. CI has no Redis; the shapes follow
redis.asyncio with decode_responses=True. One event loop at a time.
"""
import asyncio
import time
from typing import Any


class FakePubSub:
    def __init__(self, redis: "FakeRedis") -> None:
        self.redis = redis
        self.channels: set[str] = set()
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.closed = False

    async def subscribe(self, *channels: str) -> None:
        for name in channels:
            self.channels.add(name)
            self.redis.subscribers.setdefault(name, set()).add(self)
            self.queue.put_nowait({"type": "subscribe", "channel": name, "data": len(self.channels)})

    async def unsubscribe(self, *channels: str) -> None:
        for name in channels or tuple(self.channels):
            self.channels.discard(name)
            self.redis.subscribers.get(name, set()).discard(self)

    async def get_message(self, ignore_subscribe_messages: bool = False, timeout: float | None = 0.0) -> Any:
        if self.closed:
            raise RuntimeError("pubsub closed")
        try:
            message = await asyncio.wait_for(self.queue.get(), timeout)
        except TimeoutError:
            return None
        if ignore_subscribe_messages and message["type"] != "message":
            return None
        return message

    async def aclose(self) -> None:
        await self.unsubscribe()
        self.closed = True


class FakePipeline:
    def __init__(self, redis: "FakeRedis") -> None:
        self.redis = redis
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def __aenter__(self) -> "FakePipeline":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        def queue(*args: Any) -> "FakePipeline":
            self.calls.append((name, args))
            return self
        return queue

    async def execute(self) -> list[Any]:
        return [await getattr(self.redis, name)(*args) for name, args in self.calls]


class FakeRedis:
    def __init__(self) -> None:
        self.subscribers: dict[str, set[FakePubSub]] = {}
        self.values: dict[str, tuple[str, float | None]] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.published: list[tuple[str, str]] = []
        self.fail = False   # every command raises (a Redis that is down)

    def _check(self) -> None:
        if self.fail:
            raise ConnectionError("fake redis is down")

    # pub/sub
    def pubsub(self) -> FakePubSub:
        self._check()
        return FakePubSub(self)

    async def publish(self, name: str, data: str) -> int:
        self._check()
        self.published.append((name, data))
        receivers = list(self.subscribers.get(name, ()))
        for sub in receivers:
            sub.queue.put_nowait({"type": "message", "channel": name, "data": data})
        return len(receivers)

    async def pubsub_numsub(self, *names: str) -> list[tuple[str, int]]:
        self._check()
        return [(name, len(self.subscribers.get(name, ()))) for name in names]

    # keys
    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None) -> bool | None:
        self._check()
        current = self.values.get(key)
        if current is not None and current[1] is not None and current[1] <= time.time():
            current = None
        if nx and current is not None:
            return None
        self.values[key] = (value, time.time() + ex if ex else None)
        return True

    async def get(self, key: str) -> str | None:
        self._check()
        current = self.values.get(key)
        if current is None or (current[1] is not None and current[1] <= time.time()):
            return None
        return current[0]

    async def delete(self, *keys: str) -> int:
        self._check()
        return sum(self.values.pop(key, None) is not None for key in keys)

    def expire_now(self, key: str) -> None:
        """Test helper: the key's TTL ran out."""
        self.values.pop(key, None)

    # sorted sets
    def pipeline(self, transaction: bool = True) -> FakePipeline:
        self._check()
        return FakePipeline(self)

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        zset = self.zsets.setdefault(key, {})
        added = sum(member not in zset for member in mapping)
        zset.update(mapping)
        return added

    async def zrem(self, key: str, *members: str) -> int:
        self._check()
        zset = self.zsets.get(key, {})
        return sum(zset.pop(member, None) is not None for member in members)

    async def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, {}))

    async def zremrangebyscore(self, key: str, low: str | float, high: float) -> int:
        zset = self.zsets.get(key, {})
        gone = [member for member, score in zset.items() if score <= high]
        for member in gone:
            del zset[member]
        return len(gone)

    async def expire(self, key: str, seconds: int) -> bool:
        return key in self.zsets
