"""Adds date-range-filtered golden test cases grounded in the financial
emails batch - the exact class of question ("X spends last week") that
this session found a real keyword-extraction bug in. Appends to the
existing golden_dataset.json rather than replacing it.
"""
import json
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SOURCE_DATA_DIR = BASE_DIR / "source_data"
OUTPUT_DIR = BASE_DIR / "output"

with open(SOURCE_DATA_DIR / "financial_emails.json") as f:
    emails = json.load(f)

by_bucket = defaultdict(list)
for e in emails:
    by_bucket[e["_synthetic_date_bucket"]].append(e)

last_week = by_bucket["last_week"]
last_month_all = by_bucket["last_week"] + by_bucket["last_month_not_last_week"]
older = by_bucket["older_than_month"]

new_cases = []

# 1. Bank-scoped, date-scoped spend total - the core "HDFC spends last
#    week" pattern. Uses whichever bank actually has last-week
#    transactions, computed from real data, not assumed.
by_bank_last_week = defaultdict(list)
for e in last_week:
    by_bank_last_week[e["_synthetic_bank"]].append(e)

for bank, items in by_bank_last_week.items():
    total = round(sum(e["_synthetic_amount"] for e in items), 2)
    excluded_older = [e for e in emails if e["_synthetic_bank"] == bank and e not in items]
    new_cases.append({
        "id": f"finance_bank_last_week_{bank.lower().replace(' ', '_')}",
        "type": "date_filtered_spend",
        "category": "finance_transaction",
        "question": f"How much did I spend on {bank} last week?",
        "expected": {
            "bank": bank,
            "window": "last_week",
            "total": total,
            "transaction_count": len(items),
            "merchants": [e["_synthetic_merchant"] for e in items],
        },
        "pass_criteria": (
            f"Answer must total approximately Rs. {total:.2f} across {len(items)} {bank} transaction(s) "
            f"from the last 7 days ONLY - it must NOT include the "
            f"{len(excluded_older)} older {bank} transaction(s) outside that window. "
            "Including older transactions in the total is a fail (proves date filtering isn't working)."
        ),
    })

# 2. Merchant-scoped, no date filter - tests keyword extraction alone
#    (a proper noun like a merchant name) without a date dimension.
by_merchant = defaultdict(list)
for e in emails:
    by_merchant[e["_synthetic_merchant"]].append(e)
for merchant, items in list(by_merchant.items())[:3]:
    total = round(sum(e["_synthetic_amount"] for e in items), 2)
    new_cases.append({
        "id": f"finance_merchant_total_{merchant.lower().replace(' ', '_')}",
        "type": "merchant_spend_total",
        "category": "finance_transaction",
        "question": f"How much have I spent at {merchant} in total?",
        "expected": {"merchant": merchant, "total": total, "transaction_count": len(items)},
        "pass_criteria": f"Answer must total approximately Rs. {total:.2f} across all {len(items)} transaction(s) at {merchant}, across any date.",
    })

# 3. "Last month" (both buckets) vs. explicitly excluding older-than-month -
#    tests a WIDER but still bounded window, not just "everything."
total_last_month = round(sum(e["_synthetic_amount"] for e in last_month_all), 2)
new_cases.append({
    "id": "finance_total_last_month",
    "type": "date_filtered_spend",
    "category": "finance_transaction",
    "question": "How much have I spent in total in the last month?",
    "expected": {
        "window": "last_month",
        "total": total_last_month,
        "transaction_count": len(last_month_all),
    },
    "pass_criteria": (
        f"Answer must total approximately Rs. {total_last_month:.2f} across {len(last_month_all)} transactions "
        f"from the last ~30 days - it must NOT include the {len(older)} transaction(s) older than a month."
    ),
})

# 4. Negative-ish: a window guaranteed to exclude everything (last 2 days) -
#    tests that the system doesn't just dump all transactions regardless
#    of the date actually asked for.
very_recent = [e for e in last_week if e["_synthetic_date_bucket"] == "last_week"]
# Filter to genuinely within 2 days using the stored date field itself.
from datetime import datetime, timedelta, timezone
now_ref = max(datetime.fromisoformat(e["date"]) for e in emails)
cutoff = now_ref - timedelta(days=2)
within_2_days = [e for e in emails if datetime.fromisoformat(e["date"]) >= cutoff]
new_cases.append({
    "id": "finance_last_2_days",
    "type": "date_filtered_spend",
    "category": "finance_transaction",
    "question": "Did I spend anything on my cards in the last 2 days?",
    "expected": {
        "window": "last_2_days",
        "transaction_count": len(within_2_days),
        "transactions": [
            {"bank": e["_synthetic_bank"], "merchant": e["_synthetic_merchant"], "amount": e["_synthetic_amount"], "date": e["date"]}
            for e in within_2_days
        ],
    },
    "pass_criteria": (
        f"There are exactly {len(within_2_days)} transaction(s) in the last 2 days in this data. "
        "Answer must match that count exactly (0 means it should say no recent spending, not invent one)."
    ),
})

with open(OUTPUT_DIR / "golden_dataset.json") as f:
    golden = json.load(f)
golden.extend(new_cases)
with open(OUTPUT_DIR / "golden_dataset.json", "w") as f:
    json.dump(golden, f, indent=2)

print(f"Added {len(new_cases)} financial/date-filtered cases. Total golden set: {len(golden)}")
for c in new_cases:
    print(f"  [{c['type']}] {c['question']}")
