"""How the agent uses the criticality verdict, for demo-allowlisted numbers
(FeatureFlags.criticality_mode_for):

- "shadow": classify and record; carousels are computed as without it.
- "gate": a confident "not critical" skips Circle and Wi Expert. Every other
  verdict, including any failure, runs them as before.

Reading the thread and calling the service both run alongside the agent, so
neither delays the answer: the result is only awaited after it has been sent.

In "gate" mode the verdict also decides how deep a web question goes
(tools/search_tool.py): a critical one gets clarifying questions, then an
Exa-researched answer. The tool awaits it through turn_verdict(), set for
the turn by routing(); it is already in flight, and the call is limited to
CRITICALITY_TIMEOUT_MS.
"""
import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Iterator, Sequence
from contextvars import ContextVar
from dataclasses import dataclass

from langchain_core.messages import BaseMessage

from wi_super_root import telemetry
from wi_super_root.criticality import client as criticality_client
from wi_super_root.criticality import context as criticality_context
from wi_super_root.criticality.client import Verdict

logger = logging.getLogger("wi_super_root.agent.criticality")

_SOURCES = ("circle", "expert")


@dataclass
class Classification:
    """One turn's classification: the read of the thread as it was before this
    turn, and the call in flight, if any."""
    mode: str                                          # "shadow" or "gate"
    history: "asyncio.Future[Sequence[BaseMessage]]"
    task: "asyncio.Task[Verdict] | None" = None
    # Deferred (gate mode): the message, not yet sent to the service. The
    # router classifies the complete question after the clarifying step
    # (classify_now); anything else that needs the verdict sends this.
    deferred: str | None = None
    launched: bool = False

    def _launch(self, question: str, *, replayed: bool = False) -> None:
        self.launched, self.deferred = True, None
        prompt = criticality_context.prompt_for(question)
        if prompt is not None:
            self.task = asyncio.create_task(self._classify(question, prompt, replayed))

    async def classify_now(self, question: str) -> Verdict | None:
        """The verdict on `question` - the complete one, after any clarifying
        questions. Sent once per turn: a later call returns the same verdict."""
        if not self.launched:
            self._launch(question)
        return await self.verdict()

    async def _classify(self, question: str, prompt: str, replayed: bool) -> Verdict:
        # Shielded: dropping this call (retarget) must not cancel the read.
        history = await asyncio.shield(self.history)
        if replayed:
            history = criticality_context.history_before(history, question)
        return await criticality_client.classify(prompt, criticality_context.earlier_messages(history))

    def _drop_call(self) -> None:
        if self.task is not None:
            self.task.cancel()
            self.task = None

    def cancel(self) -> None:
        self._drop_call()
        self.history.cancel()

    def retarget(self, question: str) -> None:
        """An earlier question is being answered instead of this message:
        drop this message's verdict and classify that question, with the
        messages that came before it."""
        self._drop_call()
        self._launch(question, replayed=True)

    async def verdict(self) -> Verdict | None:
        """None when nothing was classified (e.g. a message that is only a
        link). Never raises: the client turns failures into unknown verdicts.
        A deferred message nobody classified yet is sent now."""
        if not self.launched and self.deferred is not None:
            self._launch(self.deferred)
        if self.task is None:
            return None
        try:
            return await self.task
        except Exception:
            logger.error("criticality classification failed", exc_info=True)
            return None


def start(
    mode: str, question: str, history: Awaitable[Sequence[BaseMessage]], *, deferred: bool = False,
) -> Classification:
    """deferred=True (gate mode): nothing is sent until the router asks with
    the complete question (classify_turn), or something needs the verdict."""
    classification = Classification(mode, asyncio.ensure_future(history))
    if deferred:
        classification.deferred = question
    else:
        classification._launch(question)
    return classification


def score_note(mode: str, verdict: Verdict | None, recommending: bool) -> str:
    """The test line shown under a reply (FEATURE_CRITICALITY_SHOW_SCORE):
    the score, and what it means for this turn's Circle and Expert cards."""
    if verdict is None:
        scored = "not scored (nothing to judge, such as a link on its own)"
    elif verdict.status != "ok" or verdict.score is None:
        scored = f"not available ({verdict.status})"
    else:
        scored = f"{verdict.score:.2f} ({verdict.band.replace('_', '-')})"
    if not recommending:
        cards = "no cards this turn"
    elif mode == "shadow":
        cards = "shadow mode, cards not affected"
    elif verdict is not None and verdict.suppresses:
        cards = "cards skipped"
    else:
        cards = "cards follow if there are any"
    return f"_[test] Jev criticality: {scored} · {cards}_"


def _band_status(verdict: Verdict | None) -> tuple[str, str]:
    return (verdict.band, verdict.status) if verdict else ("unknown", "not_classified")


def record(mode: str, verdict: Verdict | None, produced: set[str] | None) -> None:
    """One turn's outcome. `produced` is the sources that built a carousel, or
    None when the gate skipped them. Carries no message text."""
    band, status = _band_status(verdict)
    action = "skipped" if produced is None else "ran"
    telemetry.criticality_decisions.add(1, {"mode": mode, "band": band, "status": status, "action": action})
    for source in _SOURCES:
        outcome = "skipped" if produced is None else "produced" if source in produced else "none"
        telemetry.recommendation_outcomes.add(1, {"source": source, "outcome": outcome, "mode": mode, "band": band})
        # What shadow mode is for: carousels the gate would have taken away.
        if mode == "shadow" and verdict and verdict.suppresses and outcome == "produced":
            telemetry.shadow_disagreements.add(1, {"source": source})
    logger.info("criticality decision", extra={
        "request_id": verdict.request_id if verdict else None,
        "config_version": verdict.config_version if verdict else None,
        "score": verdict.score if verdict else None,
        "mode": mode, "band": band, "status": status, "action": action,
        "carousels": sorted(produced or []),
    })


# The turn's classification, for search_the_web. Set only in "gate" mode.
_turn: ContextVar["Classification | None"] = ContextVar("wi_criticality_turn", default=None)


@contextlib.contextmanager
def routing(classification: "Classification | None") -> Iterator[None]:
    """Makes this turn's verdict available to the agent's tools while it runs."""
    token = _turn.set(classification if classification is not None and classification.mode == "gate" else None)
    try:
        yield
    finally:
        _turn.reset(token)


def active() -> bool:
    """True while a "gate"-mode turn is running (routing() set it)."""
    return _turn.get() is not None


async def classify_turn(question: str) -> Verdict | None:
    """Score this turn's complete question (after the clarifying step), in
    "gate" mode; None otherwise. Never raises."""
    classification = _turn.get()
    return None if classification is None else await classification.classify_now(question)


async def turn_verdict() -> Verdict | None:
    """This turn's verdict, or None (no check this turn, not "gate" mode, or
    nothing classified). Never raises."""
    classification = _turn.get()
    return None if classification is None else await classification.verdict()
