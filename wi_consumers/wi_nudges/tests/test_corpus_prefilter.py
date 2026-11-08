"""The free prefilter against a small stratified sample of the labelled (synthetic)
payment-email corpus. Scripts/eval_nudge_corpus.py runs the full corpus."""
import csv
import sys
from datetime import datetime
from pathlib import Path

import pytest

from ..deadlines import detect

csv.field_size_limit(10 ** 9)
FIXTURE = Path(__file__).parent / "fixtures" / "payment_emails_sample.csv"
# Failed charges and "due today" carry no future calendar date; out of scope for explicit-date detection.
NO_EXPLICIT_DATE = {"payment_failed", "autopay_failed", "due_today"}


def _rows():
    with open(FIXTURE, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _content(row):
    return f"Subject: {row['subject']}\nFrom: {row['from_name']} <{row['from_email']}>\n\n{row['body_text']}"


def test_dated_bills_reach_the_model():
    rows = [r for r in _rows() if r["should_nudge"] == "True" and r["needs_manual_review"] != "True"
            and r["decision"] != "review_manually" and r["intent"] not in NO_EXPLICIT_DATE]
    assert rows
    missed = [r["id"] for r in rows
              if not detect.looks_like_deadline(_content(r), datetime.fromisoformat(r["sent_at"]).date())]
    assert not missed, f"prefilter dropped dated bills: {missed}"
