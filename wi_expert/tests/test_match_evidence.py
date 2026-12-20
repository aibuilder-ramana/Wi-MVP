"""The matcher's evidence check (wi_expert/expert_chats/match_evidence.py):
every need quoted from the expert's own text, or the expert is dropped."""
from wi_expert.expert_chats import match_evidence as evidence

TEXT = "Ramana - Technology strategy\nAbout: Applied AI and enterprise platforms across capital markets."


def _item(pick, *quotes):
    return {"pick": pick, "fit": 0.9, "reason": "r",
            "evidence": [{"need": i, "quote": q} for i, q in enumerate(quotes, start=1)]}


def test_quotes_are_compared_without_case_spacing_or_curly_quotes():
    assert evidence.normalize("  Capital\u00a0Markets \u2019s \u2014 ") == "capital markets 's -"
    assert evidence.supported(_item(1, "applied  AI", "CAPITAL markets"), 2, TEXT)


def test_a_missing_short_or_invented_quote_fails_the_expert():
    assert not evidence.supported(_item(1, "applied AI"), 2, TEXT)                   # need 2 has no quote
    assert not evidence.supported(_item(1, "applied AI", "AI"), 2, TEXT)             # too short to be evidence
    assert not evidence.supported(_item(1, "applied AI", "insurance"), 2, TEXT)      # not in their text
    assert not evidence.supported({"pick": 1, "evidence": "junk"}, 1, TEXT)
    assert evidence.supported(_item(1, "capital markets"), 1, TEXT)


def test_check_keeps_only_supported_experts_and_counts_the_rest():
    data = {"needs": ["AI", "capital markets"],
            "ranked": [_item(2, "applied AI", "capital markets"), _item(1, "applied AI", "banking")]}
    checked = evidence.check(data, ["Expert one: applied AI for banks.", TEXT])
    assert [i["pick"] for i in checked.ranked] == [2]
    assert (checked.needs, checked.dropped) == (2, 1)


def test_no_needs_or_an_unreadable_answer_keeps_nobody():
    assert evidence.check({"needs": [], "ranked": [_item(1, "applied AI")]}, [TEXT]).ranked == []
    assert evidence.check("junk", [TEXT]).ranked == []
    assert evidence.check({"needs": ["x"]}, [TEXT]).ranked == []
    # More needs than allowed: only the first MAX_NEEDS count, so a fifth can't be required.
    many = {"needs": ["a", "b", "c", "d", "e"], "ranked": [_item(1, *["applied AI"] * 4)]}
    assert len(evidence.check(many, [TEXT]).ranked) == 1
