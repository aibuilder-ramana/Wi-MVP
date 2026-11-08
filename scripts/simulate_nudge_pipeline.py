"""Offline, NO model calls: what the deterministic part of the deadline pipeline lets through.

    python scripts/simulate_nudge_pipeline.py CSV [--split all|test|...] [--misses OUT.csv]

Two simulated "models" replace the LLM:
  oracle      answers perfectly from the labels (event, date, amount, a real sentence from the
              email as evidence). Measures the false-negative rate that the code itself imposes.
  adversary   on emails labelled should_nudge=False, claims there IS a deadline/event using the
              best-looking sentence. Measures how many wrong answers the code gates still let
              through (the worst case a fooled model could produce).

Pipeline stages applied, in intake order: top-level text -> prefilter -> pre-model gates ->
[model] -> validate -> settled-state gate -> freshness -> reminder plan.
Synthetic corpus: use it to find systematic gaps, not as real-Gmail accuracy.
"""
import argparse
import collections
import csv
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

csv.field_size_limit(10 ** 9)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wi_consumers.wi_nudges.config import NudgesConfig  # noqa: E402
from wi_consumers.wi_nudges.deadlines import dates, detect, gates, plan  # noqa: E402

CFG = NudgesConfig()
TZ = {"US": "America/Los_Angeles", "IN": "Asia/Kolkata", "GB": "Europe/London", "EU": "Europe/Berlin",
      "CA": "America/Toronto", "AU": "Australia/Sydney", "UNKNOWN": "UTC"}
USER_CONVENTION = {"US": "mdy", "IN": "dmy", "GB": "dmy", "EU": "dmy", "AU": "dmy", "CA": None, "UNKNOWN": None}
EVENT = {"due_today": "due_today", "overdue": "overdue", "final_notice": "overdue", "payment_failed": "payment_failed",
         "autopay_failed": "payment_failed"}
FIRST_SEEN_AFTER = timedelta(hours=1)


def content_of(row):
    return f"Subject: {row['subject']}\nFrom: {row['from_name']} <{row['from_email']}>\nTo: {row['to_email']}\n\n{row['body_text']}"


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def pick_sentence(body, row, event):
    expr = (row.get("date_expression") or "").strip()
    cue = {"overdue": dates.has_overdue_cue, "payment_failed": dates.has_failed_cue, "due_today": dates.has_today_cue}.get(event)
    for s in sentences(body):
        if expr and expr in s and (event == "upcoming" or cue is None or cue(s)):
            return s
    for s in sentences(body):
        if cue and cue(s):
            return s
    for s in sentences(body):
        if dates.date_spans(s) and dates.reads_as_obligation(s):
            return s
    return None


AMOUNT = re.compile(r"(?:[$€£₹]|A\$|CA\$)\s?\d[\d,]*(?:\.\d+)?")


def body_amount(body):
    """What a model reading the whole email would report as the amount: the first money figure."""
    m = AMOUNT.search(body)
    return m.group(0) if m else None


def run_pipeline(row, answer):
    """Returns the stage that stopped the email, or 'ASKED'."""
    sent = datetime.fromisoformat(row["sent_at"]).astimezone(timezone.utc)
    now = sent + FIRST_SEEN_AFTER
    tz = TZ.get(row["locale"], "UTC")
    content = gates.top_level(content_of(row))
    if not detect.looks_like_deadline(content, sent.date()):
        return "prefilter"
    blocked = gates.before_model(content, [], sent.date(), CFG.deadline_max_email_age_days, sender=f"{row['from_name']} <{row['from_email']}>")
    if blocked:
        return blocked
    raw = answer(content, sent, tz)
    if raw is None:
        return "model_null"
    sender_header = f"{row['from_name']} <{row['from_email']}>"
    result = detect.validate(raw, content, sent, CFG, tz, sender_header, USER_CONVENTION.get(row["locale"]))
    if isinstance(result, str):
        return ("review:" if result in detect.REVIEW_REASONS else "validate:") + result
    if result.already_handled:
        return "already_handled"
    settled = gates.settled(content, result.event)
    if settled:
        return settled
    age = now - sent
    if result.event in detect.URGENT_EVENTS and age.days >= CFG.urgent_max_email_age_days:
        return "urgent_too_old"
    if age.days >= CFG.deadline_max_email_age_days:
        return "too_old"
    if plan.plan_for(result.kind, result.due_date, now, tz, CFG) is None:
        return "no_time_left"
    return "ASKED"


def oracle(row):
    intent = row["intent"]
    event = EVENT.get(intent, "upcoming")

    def answer(content, sent, tz):
        body = content.split("\n\n", 1)[-1]
        sentence = pick_sentence(body, row, event)
        if not sentence:
            return None
        due = row["due_date_iso"] or None
        amount = body_amount(body) if row["amount_due"] else None
        return detect.parse_answer(json.dumps({"deadline": {
            "event": event, "kind": "payment", "amount": amount, "account_ref": None,
            "due_date": due if event in ("upcoming", "overdue") else None, "evidence": sentence[:300],
            "confidence": "high", "already_handled": False}}))
    return answer


def adversary(row):
    """A fooled model: finds the most deadline-ish sentence in the email and asserts an event."""
    def answer(content, sent, tz):
        body = content.split("\n\n", 1)[-1]
        for event, cue in (("payment_failed", dates.has_failed_cue), ("overdue", dates.has_overdue_cue),
                           ("due_today", dates.has_today_cue)):
            for s in sentences(body):
                if cue(s):
                    return detect.parse_answer(json.dumps({"deadline": {
                        "event": event, "kind": "payment", "amount": body_amount(body), "account_ref": None, "due_date": None,
                        "evidence": s[:300], "confidence": "high", "already_handled": False}}))
        for s in sentences(body):
            found = dates.find_dates(s, sent.date()).dates
            if found and dates.reads_as_obligation(s):
                return detect.parse_answer(json.dumps({"deadline": {
                    "event": "upcoming", "kind": "payment", "amount": body_amount(body), "account_ref": None,
                    "due_date": min(found).isoformat(), "evidence": s[:300], "confidence": "high", "already_handled": False}}))
        return None
    return answer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("csv")
    parser.add_argument("--split", default="all")
    parser.add_argument("--misses")
    args = parser.parse_args()
    with open(args.csv, newline="", encoding="utf-8-sig") as handle:
        rows = [r for r in csv.DictReader(handle) if args.split == "all" or r["split"] == args.split]

    pos = collections.Counter()
    pos_by_intent = collections.defaultdict(collections.Counter)
    neg = collections.Counter()
    neg_by_intent = collections.defaultdict(collections.Counter)
    misses = []
    review = collections.Counter()
    review_by_intent = collections.defaultdict(collections.Counter)
    for row in rows:
        if row["needs_manual_review"] == "True" or row["decision"] == "review_manually":
            outcome = run_pipeline(row, adversary(row))
            review["ASKED" if outcome == "ASKED" else "held"] += 1
            review_by_intent[row["intent"]][outcome] += 1
            continue
        if row["should_nudge"] == "True":
            outcome = run_pipeline(row, oracle(row))
            pos[outcome] += 1
            pos_by_intent[row["intent"]][outcome] += 1
            if outcome != "ASKED":
                misses.append({**row, "stopped_at": outcome})
        else:
            outcome = run_pipeline(row, adversary(row))
            neg[outcome] += 1
            neg_by_intent[row["intent"]][outcome] += 1

    total_pos, total_neg = sum(pos.values()), sum(neg.values())
    print(f"rows scored: {total_pos} should-nudge, {total_neg} should-not (manual-review rows excluded)")
    print(f"\nPERFECT MODEL  asked {pos['ASKED']}/{total_pos} = recall {pos['ASKED'] / total_pos:.1%}  (false negatives {total_pos - pos['ASKED']})")
    for intent, c in sorted(pos_by_intent.items()):
        n = sum(c.values())
        print(f"  {intent:26} {c['ASKED']:5d}/{n:<5d} {c['ASKED'] / n:6.1%}   " +
              ", ".join(f"{k}={v}" for k, v in c.most_common() if k != "ASKED"))
    print(f"\nFOOLED MODEL   wrongly asked {neg['ASKED']}/{total_neg} = {neg['ASKED'] / total_neg:.1%} of should-not emails")
    for intent, c in sorted(neg_by_intent.items()):
        n = sum(c.values())
        print(f"  {intent:26} leaked {c['ASKED']:4d}/{n:<4d}   stopped by: " +
              ", ".join(f"{k}={v}" for k, v in c.most_common() if k != "ASKED"))
    total_review = sum(review.values())
    print(f"\nREVIEW ROWS (manual-review + security; must never be asked) fooled model asked {review['ASKED']}/{total_review} = {review['ASKED'] / max(total_review, 1):.1%}")
    for intent, c in sorted(review_by_intent.items()):
        n = sum(c.values())
        print(f"  {intent:26} asked {c['ASKED']:4d}/{n:<4d}   stopped by: " + ", ".join(f"{k}={v}" for k, v in c.most_common() if k != "ASKED"))
    if args.misses and misses:
        with open(args.misses, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(misses[0].keys()))
            writer.writeheader()
            writer.writerows(misses)


if __name__ == "__main__":
    main()
