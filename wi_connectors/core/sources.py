"""The list of data sources Wi can sync (today: "gmail" and "calendar").

Each source registers itself once, when its module is imported (see the
bottom of wi_google/connector.py and wi_google/calendar_connector.py), with
the three things the shared sync code needs:

    connector   fetches raw items from the provider (e.g. GmailConnector)
    processor   turns one raw item into {content, title, metadata}, for one user
    identify    (connection_id, raw item) -> (stable document id, item time)

Adding a source = write those three and call register(). Nothing in core/
needs to change.
"""
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from wi_connectors.core.connector import BaseConnector


class Processor(Protocol):
    """user_id is the user the item belongs to: any LLM call the processor
    makes is attributed to them (llm_gateway.usage)."""

    async def process(self, raw_item: dict[str, Any], *, user_id: uuid.UUID) -> dict[str, Any]: ...


@dataclass(frozen=True)
class Source:
    name: str
    connector: type[BaseConnector]
    processor: Processor
    identify: Callable[[uuid.UUID, dict[str, Any]], tuple[uuid.UUID, datetime]]


_SOURCES: dict[str, Source] = {}


def register(source: Source) -> None:
    _SOURCES[source.name] = source


def get(name: str) -> Source:
    if name not in _SOURCES:
        raise ValueError(f"No source registered as {name!r}")
    return _SOURCES[name]


def all_names() -> list[str]:
    return list(_SOURCES)


def names_for_scopes(granted_scopes: list[str]) -> list[str]:
    """The sources a Google grant covers (one grant often covers several)."""
    granted = set(granted_scopes)
    return [name for name, source in _SOURCES.items() if granted & set(source.connector.REQUIRED_SCOPES)]
