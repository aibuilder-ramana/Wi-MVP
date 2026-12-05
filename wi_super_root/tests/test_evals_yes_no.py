"""evals_yes_no.py: the live-model cases for the one yes/no step must be
well-formed - an expected item that is waiting, an answer it takes - or a
pass would mean nothing."""
from wi_super_root import evals_yes_no as ev
from wi_super_root.agent.tools.approvals.confirm import DECISIONS, Decision


def test_every_case_expects_something_that_can_actually_be_answered():
    assert len(ev.CASES) >= 25 and len({c.name for c in ev.CASES}) == len(ev.CASES)
    for case in ev.CASES:
        expected = case.expected
        assert expected.decision in DECISIONS, case.name
        if expected.decision in ("answer", "modify"):
            item = next((i for i in case.items if i.ref == expected.item), None)
            assert item is not None, case.name
            if expected.decision == "answer":
                assert expected.answer in {code for code, _ in item.answers}, case.name


def test_the_report_counts_the_passes(capsys):
    first, second = ev.CASES[0], ev.CASES[1]
    passed = ev.print_report([(first, first.expected), (second, Decision("unrelated"))])
    out = capsys.readouterr().out
    assert passed == 1 and "1/2 yes/no cases passed" in out and "[FAIL] " + second.name in out


async def test_run_asks_the_step_once_per_case(monkeypatch):
    calls = []

    async def decide(message, recent, items, *, user_id):
        calls.append(message)
        return Decision("unrelated")

    monkeypatch.setattr(ev, "decide", decide)
    results = await ev.run()
    assert len(results) == len(ev.CASES) and calls == [c.message for c in ev.CASES]
