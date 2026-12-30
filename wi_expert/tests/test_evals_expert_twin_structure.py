"""The twin's hand-run cases (wi_expert/evals_expert_twin.py) are well formed
and its judge works; no model is called."""
from wi_expert import evals_expert_twin as evals
from wi_expert.expert_chats.twin import Question, Reply


def test_cases_are_well_formed():
    names = [c.name for c in evals.CASES]
    assert len(names) == len(set(names)) >= 4
    for case in evals.CASES:
        assert case.conversation[-1][0] == "user"
        assert evals.context_for(case).history[-1].new
    assert any(c.asks_questions is True for c in evals.CASES)
    assert any(c.asks_questions is False for c in evals.CASES)
    assert any(c.never_ask_about for c in evals.CASES)


def test_the_judge():
    [ask] = [c for c in evals.CASES if c.name == "vague_first_question_gets_questions_with_options"]
    assert evals.judge(ask, Reply("ok", False, questions=(Question("How long?", ("1y", "5y")),)))
    assert not evals.judge(ask, Reply("ok", False))
    assert not evals.judge(ask, Reply("ok", False, questions=(Question("How long?", ("1y",)),)))
    [again] = [c for c in evals.CASES if c.name == "answered_questions_are_not_asked_again"]
    assert not evals.judge(again, Reply("ok", False, questions=(Question("How much risk can you take?", ("Low", "High")),)))
    assert evals.judge(again, Reply("ok", False))
