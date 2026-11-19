"""Evaluate the Nudges deadline detector against the labelled payment-email corpus.

    python scripts/eval_nudge_corpus.py CSV [--split test|validation|train|all]
                                            [--limit N] [--misses OUT.csv]
                                            [--sample-out FIXTURE.csv --per-group 4]
                                            [--llm]

Default stage is the FREE prefilter only (no model call): does `looks_like_deadline`
let an email that should produce a nudge through to the model? `--llm` also runs the
real model + code validation (calls the LLM provider once per prefilter-passing row;
needs LLM_PROVIDER / LLM_MODEL / API key in the environment).

The corpus is synthetic and template-based: use it to find systematic misses, not as
a measure of real-Gmail accuracy. Email text is read as data only and never printed
in full (misses are written to a file the caller names).
"""
import argparse
import asyncio
import collections
import csv
import random
import sys
from datetime import UTC, date, datetime, timezone
from pathlib import Path

csv.field_size_limit(10 ** 9)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wi_consumers.wi_nudges.deadlines import detect  # noqa: E402


def load(path, split):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    return rows if split == "all" else [r for r in rows if r["split"] == split]


def content_of(row):
    return f"Subject: {row['subject']}\nFrom: {row['from_name']} <{row['from_email']}>\nTo: {row['to_email']}\n\n{row['body_text']}"


def received_of(row):
    return datetime.fromisoformat(row["sent_at"]).astimezone(UTC)


def expected_positive(row):
    """Should the user be asked about a dated obligation? Rows to review manually are
    excluded from scoring (abstaining or asking are both fine)."""
    if row["needs_manual_review"] == "True" or row["decision"] == "review_manually":
        return None
    return row["should_nudge"] == "True"


def prefilter_stage(rows):
    stats = collections.defaultdict(lambda: collections.Counter())
    misses, false_alarms = [], []
    for row in rows:
        want = expected_positive(row)
        if want is None:
            continue
        got = detect.looks_like_deadline(content_of(row), received_of(row).date())
        key = row["intent"]
        stats[key]["want_yes" if want else "want_no"] += 1
        if want and got:
            stats[key]["tp"] += 1
        elif want and not got:
            stats[key]["fn"] += 1
            misses.append(row)
        elif not want and got:
            stats[key]["fp"] += 1
            false_alarms.append(row)
    return stats, misses, false_alarms


def print_stats(stats):
    print(f"{'intent':28} {'should':>7} {'passed':>7} {'recall':>7} | {'should-not':>10} {'leaked':>7}")
    total = collections.Counter()
    for intent, c in sorted(stats.items()):
        total.update(c)
        recall = c["tp"] / c["want_yes"] if c["want_yes"] else float("nan")
        print(f"{intent:28} {c['want_yes']:7d} {c['tp']:7d} {recall:7.1%} | {c['want_no']:10d} {c['fp']:7d}")
    recall = total["tp"] / total["want_yes"] if total["want_yes"] else float("nan")
    print(f"{'TOTAL':28} {total['want_yes']:7d} {total['tp']:7d} {recall:7.1%} | {total['want_no']:10d} {total['fp']:7d}")


async def llm_stage(rows, limit):
    from wi_consumers.wi_nudges.config import NudgesConfig
    from wi_consumers.wi_nudges.deadlines import llm

    cfg = NudgesConfig()
    outcome = collections.Counter()
    for row in rows[:limit]:
        want = expected_positive(row)
        if want is None:
            continue
        content, received = content_of(row), received_of(row)
        if not detect.looks_like_deadline(content, received.date()):
            outcome["want_yes:prefilter_drop" if want else "want_no:prefilter_drop"] += 1
            continue
        try:
            raw = await detect.extract(content, received, received.date(), "UTC", llm.complete, cfg)
        except detect.ExtractionError as error:
            outcome[f"extraction_error:{error.kind}"] += 1
            continue
        result = detect.validate(raw, content, received, cfg) if raw else None
        got = result is not None and not isinstance(result, str) and not result.already_handled
        outcome[f"want_{'yes' if want else 'no'}:{'asked' if got else 'not_asked'}"] += 1
    return outcome


def write_rows(path, rows):
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def stratified_sample(rows, per_group, seed=7):
    groups = collections.defaultdict(list)
    for row in rows:
        groups[(row["intent"], row["locale"])].append(row)
    rng = random.Random(seed)  # noqa: S311 - reproducible eval sampling, not security
    sample = []
    for _, members in sorted(groups.items()):
        sample.extend(rng.sample(members, min(per_group, len(members))))
    return sample


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("csv")
    parser.add_argument("--split", default="test")
    parser.add_argument("--limit", type=int, default=10 ** 9)
    parser.add_argument("--misses")
    parser.add_argument("--sample-out")
    parser.add_argument("--per-group", type=int, default=4)
    parser.add_argument("--llm", action="store_true")
    args = parser.parse_args()

    rows = load(args.csv, args.split)
    print(f"{len(rows)} rows in split '{args.split}'")
    if args.sample_out:
        sample = stratified_sample(rows, args.per_group)
        write_rows(args.sample_out, sample)
        print(f"wrote {len(sample)} stratified rows to {args.sample_out}")
    stats, misses, false_alarms = prefilter_stage(rows)
    print_stats(stats)
    if args.misses:
        write_rows(args.misses, misses)
        print(f"wrote {len(misses)} prefilter misses to {args.misses}")
    if args.llm:
        print(asyncio.run(llm_stage(rows, args.limit)))


if __name__ == "__main__":
    main()
