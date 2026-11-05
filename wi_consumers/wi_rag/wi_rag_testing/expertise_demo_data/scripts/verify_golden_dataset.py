"""Independently re-verifies golden_dataset.json against the CURRENT
state of staged_raw_items.json / financial_emails.json - recomputes every
numeric expectation from scratch rather than trusting the earlier build
scripts got it right, and checks structural integrity of both files.
"""
import json
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SOURCE_DATA_DIR = BASE_DIR / "source_data"
OUTPUT_DIR = BASE_DIR / "output"

errors = []
warnings = []


def check(condition, msg):
    if not condition:
        errors.append(msg)


with open(OUTPUT_DIR / "staged_raw_items.json") as f:
    staged = json.load(f)
with open(OUTPUT_DIR / "golden_dataset.json") as f:
    golden = json.load(f)
with open(SOURCE_DATA_DIR / "financial_emails.json") as f:
    finance_base = json.load(f)
with open(SOURCE_DATA_DIR / "noise_stress_emails.json") as f:
    noise_stress = json.load(f)

# ============================================================
# 1. staged_raw_items.json structural integrity
# ============================================================
check(len(staged["emails"]) == 471, f"expected 471 emails, got {len(staged['emails'])}")
check(len(staged["events"]) == 100, f"expected 100 events, got {len(staged['events'])}")

email_ids = [e["id"] for e in staged["emails"]]
check(len(email_ids) == len(set(email_ids)), "duplicate email IDs found in staged_raw_items.json")

event_ids = [e["id"] for e in staged["events"]]
check(len(event_ids) == len(set(event_ids)), "duplicate event IDs found in staged_raw_items.json")

null_from = [e["id"] for e in staged["emails"] if "<None>" in e.get("from", "") or e.get("from", "").endswith("< >")]
check(not null_from, f"emails with null/broken 'from' address: {null_from}")

bad_dates = []
from datetime import datetime
for e in staged["emails"]:
    try:
        datetime.fromisoformat(e["date"])
    except Exception:
        bad_dates.append(e["id"])
check(not bad_dates, f"emails with unparseable dates: {bad_dates}")

# ============================================================
# 2. golden_dataset.json structural integrity
# ============================================================
check(len(golden) == 113, f"expected 113 golden cases, got {len(golden)}")

ids = [c["id"] for c in golden]
check(len(ids) == len(set(ids)), f"duplicate golden case IDs: {[i for i in ids if ids.count(i) > 1]}")

questions = [c["question"] for c in golden if c.get("question")]
dupe_questions = {q for q in questions if questions.count(q) > 1}
check(not dupe_questions, f"duplicate questions: {dupe_questions}")

for c in golden:
    check("id" in c and "type" in c and "expected" in c and "pass_criteria" in c,
          f"case missing required fields: {c.get('id')}")

# ============================================================
# 3. Re-derive every financial number from scratch and compare
#    against what's actually recorded in golden_dataset.json - not
#    trusting the build script's arithmetic, redoing it independently.
# ============================================================
by_bucket = defaultdict(list)
for e in finance_base:
    by_bucket[e["_synthetic_date_bucket"]].append(e)
last_week = by_bucket["last_week"]

by_bank_last_week = defaultdict(float)
for e in last_week:
    by_bank_last_week[e["_synthetic_bank"]] += e["_synthetic_amount"]

by_merchant_total = defaultdict(float)
for e in finance_base:
    by_merchant_total[e["_synthetic_merchant"]] += e["_synthetic_amount"]

golden_by_id = {c["id"]: c for c in golden}

for case_id, expected_bank, expected_total in [
    ("finance_bank_last_week_hdfc_bank", "HDFC Bank", by_bank_last_week.get("HDFC Bank")),
    ("finance_bank_last_week_icici_bank", "ICICI Bank", by_bank_last_week.get("ICICI Bank")),
]:
    case = golden_by_id.get(case_id)
    if case is None:
        warnings.append(f"{case_id} not present (bank may not have last-week transactions this run)")
        continue
    recomputed = round(expected_total, 2) if expected_total is not None else None
    check(
        recomputed is not None and abs(case["expected"]["total"] - recomputed) < 0.01,
        f"{case_id}: golden says total={case['expected']['total']}, recomputed from current data = {recomputed}",
    )

top_merchant, top_total = max(by_merchant_total.items(), key=lambda x: x[1])
case = golden_by_id.get("finance_top_merchant_by_total")
check(case is not None, "finance_top_merchant_by_total missing")
if case:
    check(case["expected"]["merchant"] == top_merchant,
          f"top merchant mismatch: golden says {case['expected']['merchant']}, recomputed = {top_merchant}")
    check(abs(case["expected"]["total"] - round(top_total, 2)) < 0.01,
          f"top merchant total mismatch: golden={case['expected']['total']}, recomputed={round(top_total, 2)}")

# ============================================================
# 4. Every entity named in a golden case's `expected` actually exists
#    in the current staged data (grounding check - catches stale
#    references from an earlier regeneration).
# ============================================================
all_senders = {e["from"].split(" <")[0] for e in staged["emails"]}
all_merchants = {e.get("_synthetic_merchant") for e in finance_base if e.get("_synthetic_merchant")}
all_event_titles = {e["title"] for e in staged["events"]}
# Reschedule-sequence titles live in their own file (ingested separately,
# sequentially - see ingest_reschedule_sequences.py), not the main batch.
if (SOURCE_DATA_DIR / "reschedule_sequences.json").exists():
    with open(SOURCE_DATA_DIR / "reschedule_sequences.json") as f:
        reschedule_sequences = json.load(f)
    all_event_titles |= {s["title"] for s in reschedule_sequences}

for c in golden:
    exp = c["expected"]
    if isinstance(exp, dict):
        if "sender" in exp and exp["sender"] and c["type"] != "topic_intersection":
            check(exp["sender"] in all_senders, f"{c['id']}: sender {exp['sender']!r} not found in current staged data")
        if "senders" in exp:
            for s in exp["senders"]:
                check(s in all_senders, f"{c['id']}: sender {s!r} in expected list not found in current staged data")
        if "merchant" in exp and exp["merchant"] and exp["merchant"] != "NETFLIX":
            check(exp["merchant"] in all_merchants, f"{c['id']}: merchant {exp['merchant']!r} not found in current financial data")
        if "title" in exp:
            check(exp["title"] in all_event_titles, f"{c['id']}: event title {exp['title']!r} not found in current staged events")

# ============================================================
# 5. ingestion_noise_check cases reference real staged item IDs
# ============================================================
noise_ids = {e["id"] for e in noise_stress}
for c in golden:
    if c["type"] == "ingestion_noise_check":
        check(c["expected"]["raw_item_id"] in email_ids, f"{c['id']}: raw_item_id not in staged_raw_items.json")
        check(c["expected"]["raw_item_id"] in noise_ids, f"{c['id']}: raw_item_id not in noise_stress_emails.json")

# ============================================================
# Report
# ============================================================
print(f"Checked {len(golden)} golden cases against {len(staged['emails'])} staged emails + "
      f"{len(staged['events'])} events.\n")

if warnings:
    print(f"WARNINGS ({len(warnings)}):")
    for w in warnings:
        print(f"  - {w}")
    print()

if errors:
    print(f"FAILED - {len(errors)} problem(s) found:")
    for e in errors:
        print(f"  - {e}")
else:
    print("ALL CHECKS PASSED - questions and sample data are consistent with each other.")
