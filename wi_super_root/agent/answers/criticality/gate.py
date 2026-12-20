"""How the agent uses the criticality verdict, for demo-allowlisted numbers
(FeatureFlags.criticality_mode_for):

- "gate": nothing is sent at the start of the turn. The service is called
  only when the agent calls get_answer (agent/tools/answers/get_answer_tool.py),
  once, on the complete question and the user's recent messages
  (agent/memory/chat/window.py). A score at or above
  RESEARCH_THRESHOLD gets Exa research and, after the reply, the Circle and
  Wi Expert cards; anything else (lower, failed, never asked) gets the quick
  web answer and no cards. Greetings, reminders, email, calendar and food
  never call the service.
- "shadow": the message is classified at the start of the turn and only
  recorded; carousels are computed as without it.

The verdict is awaited by the cards only after the answer has been sent.
"""
import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Iterator, Sequence
from contextvars import ContextVar
from dataclasses import dataclass

from langchain_core.messages import BaseMessage

from wi_super_root import telemetry
from wi_super_root.agent.answers.criticality import client as criticality_client
from wi_super_root.agent.answers.criticality import context as criticality_context
from wi_super_root.agent.answers.criticality.client import Verdict
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.criticality")

_SOURCES = ("circle", "expert")


@dataclass
class Classification:
    """One turn's classification: the read of the thread as it was before this
    turn, and the call in flight, if any."""
    mode: str                                          # "shadow" or "gate"
    history: "asyncio.Future[Sequence[BaseMessage]]"
    task: "asyncio.Task[Verdict] | None" = None
    launched: bool = False
    # get_answer's decision for this turn (step03_score): research or the
    # quick answer. The cards follow it - one decision per turn, never a
    # second score. None: get_answer didn't decide (not called this turn).
    deep: bool | None = None

    def _launch(self, question: str, *, replayed: bool = False, about_user: str = "") -> None:
        self.launched = True
        prompt = criticality_context.prompt_for(question)
        if prompt is not None:
            self.task = asyncio.create_task(self._classify(question, prompt, replayed, about_user))

    async def classify_now(self, question: str, about_user: str = "") -> Verdict | None:
        """The verdict on `question`, the complete question get_answer was
        given, with the user's recent messages (agent/memory/chat/window.py:
        the last 2 from the last 30 minutes). Sent once per turn: a later
        call returns the same verdict."""
        if not self.launched:
            self._launch(question, about_user=about_user)
        return await self.verdict()

    async def _classify(self, question: str, prompt: str, replayed: bool, about_user: str = "") -> Verdict:
        # Shielded: dropping this call (retarget) must not cancel the read.
        history = await asyncio.shield(self.history)
        if replayed:
            history = criticality_context.history_before(history, question)
        summary, conversation = criticality_context.conversation(history)
        return await criticality_client.classify(
            prompt, criticality_context.earlier_messages(history), conversation=conversation, summary=summary,
            about_user=about_user[:criticality_context.MAX_ABOUT_USER_CHARS],
        )

    def _drop_call(self) -> None:
        if self.task is not None:
            self.task.cancel()
            self.task = None

    def cancel(self) -> None:
        self._drop_call()
        self.history.cancel()

    def retarget(self, question: str) -> None:
        """An earlier question is being answered instead of this message
        (the LinkedIn replay): drop this message's verdict and classify that
        question, with the messages that came before it. Never after
        get_answer scored this turn (see needs_retarget)."""
        self._drop_call()
        self.deep = None                    # decided for the message, not the replayed question
        self._launch(question, replayed=True)

    async def verdict(self) -> Verdict | None:
        """None when nothing was classified (get_answer was not called, or
        the message is only a link). Never raises: the client turns failures
        into unknown verdicts."""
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
    """deferred=True (gate mode): nothing is sent unless get_answer asks
    (classify_turn)."""
    classification = Classification(mode, asyncio.ensure_future(history))
    if not deferred:
        classification._launch(question)
    return classification


def needs_retarget(classification: "Classification", question: str, body: str, *, replayed: bool) -> bool:
    """Whether `question` needs a score of its own: in gate mode only when
    this turn replayed an earlier question (the LinkedIn replay). Otherwise
    get_answer's verdict stands - re-scoring its rewritten question without
    the conversation gave the same turn two different scores (live
    2026-12-05: 0.84 for research, 0.53 for the cards)."""
    if question == body:
        return False
    return replayed or classification.mode == "shadow"


def cards_follow(classification: "Classification", verdict: Verdict | None) -> bool:
    """Gate mode: the cards follow get_answer's decision for this turn
    (score at or above RESEARCH_THRESHOLD, or a plan, or a possible
    emergency); without one (the LinkedIn replay), the score alone."""
    return classification.deep if classification.deep is not None else goes_deep(verdict)


def decided(deep: bool, question: str = "", expert: bool | None = None) -> None:
    """get_answer's decision for this turn (step03_score), for the cards -
    and, with the complete question it answered, whether the expert may
    follow (recording_decision; `expert` defaults to `deep`)."""
    classification = _turn.get()
    if classification is not None:
        classification.deep = deep
    holder = _decision.get()
    if holder is not None:
        holder.append((deep if expert is None else expert or deep, question))


@contextlib.contextmanager
def recording_decision() -> Iterator[list[tuple[bool, str]]]:
    """Collects get_answer's research decisions made while the turn runs:
    the expert card follows the last one. Empty: get_answer never got to a
    complete question this turn (a greeting, a task, or a clarifying question
    still open) - so no expert."""
    holder: list[tuple[bool, str]] = []
    token = _decision.set(holder)
    try:
        yield holder
    finally:
        _decision.reset(token)


def goes_deep(verdict: Verdict | None) -> bool:
    """Research and expert cards: a successful score at or above
    RESEARCH_THRESHOLD."""
    return (
        verdict is not None and verdict.status == "ok" and verdict.score is not None
        and verdict.score >= get_settings().agent.research_threshold
    )


def expert_follows(verdict: Verdict | None) -> bool:
    """The Wi Expert card: a successful score at or above EXPERT_CARD_THRESHOLD
    (capped at RESEARCH_THRESHOLD), lower than research's own line."""
    agent = get_settings().agent
    line = min(agent.expert_card_threshold, agent.research_threshold)
    return verdict is not None and verdict.status == "ok" and verdict.score is not None and verdict.score >= line


def score_note(mode: str, verdict: Verdict | None, recommending: bool, deep: bool | None = None) -> str:
    """The test line shown under a reply (FEATURE_CRITICALITY_SHOW_SCORE):
    the score, and what it means for this turn's Circle and Expert cards
    (`deep`: get_answer's decision, when it made one)."""
    if verdict is None:
        scored = "not scored"
    elif verdict.status != "ok" or verdict.score is None:
        scored = f"not available ({verdict.status})"
    else:
        scored = f"{verdict.score:.2f} ({verdict.band.replace('_', '-')})"
    if not recommending:
        cards = "no cards this turn"
    elif mode == "shadow":
        cards = "shadow mode, cards not affected"
    elif not (deep if deep is not None else goes_deep(verdict)):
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


# The turn's classification, for get_answer. Set only in "gate" mode.
_turn: ContextVar["Classification | None"] = ContextVar("wi_criticality_turn", default=None)
_decision: ContextVar[list[tuple[bool, str]] | None] = ContextVar("wi_research_decision", default=None)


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


async def classify_turn(question: str, about_user: str = "") -> Verdict | None:
    """Score this turn's complete question (get_answer), in "gate" mode;
    None otherwise. `about_user`: what Wi knows about the user
    (agent/memory/context.about_user_text). Never raises."""
    classification = _turn.get()
    return None if classification is None else await classification.classify_now(question, about_user)
