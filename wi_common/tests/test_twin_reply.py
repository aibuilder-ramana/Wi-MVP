"""wi_common.experts.reply: the twin's structured reply - what is kept,
what is dropped, and the plain-text form."""
from wi_common.experts import reply

BASE = {"summary": "Most deductions only count under the old regime.", "points_title": "Ways to save",
        "points": [{"title": "Compare regimes", "detail": "Work out both."}],
        "next_step": {"heading": "Specific to you", "text": "We can compare.", "question": "Which regime?",
                      "options": ["Old", "New", " ", "Not sure", "Fifth"]},
        "sources": [{"label": "Income Tax Dept", "url": " https://www.incometax.gov.in/ "},
                    {"label": "plain http", "url": "http://example.com"}, {"label": "js", "url": "javascript:x"},
                    {"label": "spaces", "url": "https://a b.com"}],
        "suggestions": ["Compare old vs new regime", "", "Calculate my savings"], "booking": "Discuss your taxes with Ravi"}


def test_only_https_links_and_tidy_choices_are_kept():
    r = reply.parse(BASE)
    assert [s.url for s in r.sources] == ["https://www.incometax.gov.in/"]
    assert r.next_step.options == ["Old", "New", "Not sure", "Fifth"]   # blanks dropped, at most 4
    assert r.suggestions == ["Compare old vs new regime", "Calculate my savings"]


def test_the_plain_text_form_reads_in_order():
    text = reply.to_text(reply.parse(BASE))
    assert text.splitlines()[0] == "Most deductions only count under the old regime."
    assert "Ways to save\n- Compare regimes: Work out both." in text
    assert "We can compare. Which regime?" in text and "Sources: Income Tax Dept (https://www.incometax.gov.in/)" in text


def test_a_reply_without_a_summary_is_not_a_reply():
    assert reply.parse({**BASE, "summary": ""}) is None
    assert reply.parse("not a dict") is None
    minimal = reply.parse({"summary": "Yes."})
    assert reply.to_text(minimal) == "Yes." and minimal.points == [] and minimal.booking == ""


def test_the_schema_is_strict():
    schema = reply.json_schema()
    assert schema["additionalProperties"] is False and set(schema["required"]) == set(schema["properties"])
    assert "Accuracy first" in reply.RULES
