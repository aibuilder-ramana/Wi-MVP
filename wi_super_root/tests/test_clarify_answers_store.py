"""Answers to Wi's questions (agent/clarify/answers_store.py): what a reply
settled, one row per fact; "Not sure" kept as asked_unknown."""
import json
import uuid
from datetime import UTC, datetime

from wi_super_root.agent.clarify import answers_store
from wi_super_root.agent.clarify import question as clarify_question


def _raw(known, missing):
    return json.dumps({"canonical_question": "", "relation": "new", "intent": "other", "kind": "tax planning",
                       "complexity": "multi_step", "urgent": False, "high_stakes": False,
                       "answers_wis_questions": False, "known": known, "missing": missing})


def test_a_reply_keeps_the_given_facts_and_the_unsure_ones():
    missing = [{"fact": "foreign_tax_credit", "changes_answer": "flips", "cost_if_wrong": "high",
                "ask": "Did you pay tax abroad?", "options": ["Yes", "No"], "assume": "no tax paid abroad"}]
    known = [{"fact": "marital_status", "quote": "Married", "source": "user"}]
    asked = clarify_question.parse(_raw(known, missing), "Married, not sure about the rest", "")
    after = clarify_question.answered(asked)
    rows = answers_store.rows_for(uuid.uuid4(), after, "tax question", datetime.now(UTC))
    assert [(r.fact, r.status, r.answer) for r in rows] == [
        ("marital_status", "answered", "Married"), ("foreign_tax_credit", "asked_unknown", None)]
    assert rows[1].question == "Did you pay tax abroad?"
