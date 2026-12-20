"""The matcher's reply and evidence check (wi_expert/expert_chats/match_evidence.py):
strict parsing that fails closed, and every need quoted from the expert's own words."""
import json

from wi_expert.expert_chats import match_evidence as evidence

OWN_WORDS = "Headline: Technology strategy\nAbout: Applied AI and enterprise platforms across capital markets."


def _ranked(pick, *quotes, fit=0.9):
    return {"pick": pick, "fit": fit, "reason": "r",
            "evidence": [{"need": i, "quote": q} for i, q in enumerate(quotes, start=1)]}


def _reply(needs, *ranked):
    return json.dumps({"needs": needs, "ranked": list(ranked)})


def test_quotes_are_compared_without_case_spacing_or_curly_quotes():
    assert evidence.normalize("  Capital\u00a0Markets \u2019s \u2014 ") == "capital markets 's -"
    reply = evidence.parse(_reply(["AI", "markets"], _ranked(1, "applied  AI", "CAPITAL markets")), 1)
    assert reply is not None and evidence.supported(reply.ranked[0], 2, OWN_WORDS)


def test_a_missing_short_or_invented_quote_fails_the_expert():
    def holds(*quotes):
        reply = evidence.parse(_reply(["AI", "markets"], _ranked(1, *quotes)), 1)
        assert reply is not None
        return evidence.supported(reply.ranked[0], 2, OWN_WORDS)
    assert not holds("applied AI")                         # need 2 has no quote
    assert not holds("applied AI", "AI")                   # too short to be evidence
    assert not holds("applied AI", "insurance")            # not in their own words
    assert holds("applied AI", "capital markets")


def test_a_well_formed_reply_parses_and_anything_else_is_none():
    assert evidence.parse(_reply([], ), 3) is not None                                  # nobody fits
    assert evidence.parse(_reply(["x"], _ranked(1, "q"), _ranked(2, "q")), 2) is not None
    for bad in ("junk", json.dumps({"ranked": []}),
                _reply(["a", "b", "c", "d", "e"]),                                       # too many needs
                _reply([" "], _ranked(1, "q")),                                          # an empty need
                _reply([], _ranked(1)),                                                  # ranked with no needs
                _reply(["x"], *[_ranked(i, "q") for i in (1, 2, 3, 4)]),                 # more than three
                _reply(["x"], _ranked(1, "q"), _ranked(1, "q")),                         # the same expert twice
                _reply(["x"], _ranked(9, "q")),                                          # no such expert
                _reply(["x"], _ranked(1, "q", fit=1.5)),                                 # fit out of range
                _reply(["x"], {**_ranked(1), "evidence": [{"need": 3, "quote": "q"}]})):  # no such need
        assert evidence.parse(bad, 4) is None, bad


def test_the_reason_is_at_most_eighteen_words():
    assert evidence.short_reason("  one two  ") == "one two"
    assert len(evidence.short_reason("w " * 40).split()) == evidence.MAX_REASON_WORDS
