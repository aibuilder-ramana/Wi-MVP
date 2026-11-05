"""Generic step-pipeline scaffolding, shared by wi_super_root's query
pipeline and wi_connectors's ingestion pipeline - one interface every step
in either implements, so a step written for one reads the same way as a
step in the other.

To change either pipeline:
- edit one step -> edit that class's `run`, nothing else needs to know.
- add a step -> write a new Step subclass and insert it into that
  pipeline's step list at the right position.
- remove or reorder a step -> edit that list, nothing else changes.

A step marks its pipeline finished by setting whatever field on its own
context object `is_done` checks (e.g. QueryContext.answer,
IngestionContext.result) - not by raising or returning a signal - so a
step is always just "read ctx, maybe do work, maybe write ctx".
"""
from abc import ABC, abstractmethod
from typing import Callable, Generic, List, TypeVar

Ctx = TypeVar("Ctx")


class Step(ABC, Generic[Ctx]):
    @property
    def name(self) -> str:
        return type(self).__name__

    @abstractmethod
    async def run(self, ctx: Ctx) -> None: ...


async def run_pipeline(steps: List[Step[Ctx]], ctx: Ctx, is_done: Callable[[Ctx], bool]) -> Ctx:
    for step in steps:
        if is_done(ctx):
            break
        await step.run(ctx)
    return ctx
