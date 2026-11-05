"""Closes the gaps flagged in review: terse/telegraphic phrasing (the
exact shape of the original keyword-extraction bug), synonym-mismatch
questions (wording that never appears in the actual content), ingestion-
side noise-classification checks (did the heavy-boilerplate emails get
wrongly skipped), and marking a diverse subset of existing cases for
repeat-3x consistency testing (since correctness on one run doesn't
prove reliability - LLM calls in this pipeline have real observed
variance run-to-run).

Must run AFTER build_golden_dataset.py + build_financial_golden_cases.py
+ build_complex_golden_cases.py (appends to their output).
"""
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SOURCE_DATA_DIR = BASE_DIR / "source_data"
OUTPUT_DIR = BASE_DIR / "output"

with open(SOURCE_DATA_DIR / "financial_emails.json") as f:
    finance = json.load(f)
with open(SOURCE_DATA_DIR / "noise_stress_emails.json") as f:
    noise_stress = json.load(f)

new_cases = []

# ============================================================
# 1. Terse/telegraphic phrasing - the exact shape of the real bug
#    ("HDFC spends" returning zero keywords). Uses real banks/merchants
#    from the actual data, phrased the way someone actually types on
#    WhatsApp, not as a full sentence.
# ============================================================
from collections import defaultdict
by_bank_total = defaultdict(float)
for e in finance:
    by_bank_total[e["_synthetic_bank"]] += e["_synthetic_amount"]
by_merchant_total = defaultdict(float)
for e in finance:
    by_merchant_total[e["_synthetic_merchant"]] += e["_synthetic_amount"]

top_bank = max(by_bank_total.items(), key=lambda x: x[1])
top_merchant = max(by_merchant_total.items(), key=lambda x: x[1])

new_cases.append({
    "id": "terse_bank_spends",
    "type": "terse_phrasing",
    "category": "finance_transaction",
    "question": f"{top_bank[0].split()[0].upper()} spends",
    "expected": {"bank": top_bank[0], "total": round(top_bank[1], 2)},
    "pass_criteria": (
        f"This is a 2-word fragment with no verb - the exact shape that once made keyword "
        f"extraction return zero keywords entirely (see the 'HDFC spends' bug this session found "
        f"and fixed). Must still correctly retrieve {top_bank[0]} transactions (~Rs. {top_bank[1]:.2f} "
        "total), not return NOT_FOUND or a generic 'please clarify' response."
    ),
})
new_cases.append({
    "id": "terse_merchant_orders",
    "type": "terse_phrasing",
    "category": "finance_transaction",
    "question": f"{top_merchant[0]} orders",
    "expected": {"merchant": top_merchant[0], "total": round(top_merchant[1], 2)},
    "pass_criteria": (
        f"Another terse 2-word fragment (merchant name + generic noun, no verb). Must still find "
        f"{top_merchant[0]} transactions (~Rs. {top_merchant[1]:.2f} total)."
    ),
})

# ============================================================
# 2. Synonym-mismatch: the actual content only ever says "debited"/
#    "payment"/"UPI transaction" - never "statement" or "bill". This
#    tests whether EXTRACT_TOPIC_SYSTEM_PROMPT's synonym generation
#    (statement -> summary, bill) actually bridges real wording gaps,
#    not just the worked example in the prompt itself.
# ============================================================
new_cases.append({
    "id": "synonym_mismatch_statement",
    "type": "synonym_matching",
    "category": "finance_transaction",
    "question": f"What does my {top_bank[0]} statement show?",
    "expected": {"bank": top_bank[0], "total": round(top_bank[1], 2)},
    "pass_criteria": (
        f"No email in this dataset ever uses the word 'statement' - they all say 'debited' or "
        f"'payment'. This only works if keyword extraction's synonym generation bridges "
        f"'statement' to matching wording. Must still surface {top_bank[0]} transaction data, "
        "not come back empty because the literal word 'statement' doesn't appear anywhere."
    ),
})
new_cases.append({
    "id": "synonym_mismatch_bill",
    "type": "synonym_matching",
    "category": "finance_transaction",
    "question": f"Any bills from {top_merchant[0]}?",
    "expected": {"merchant": top_merchant[0], "total": round(top_merchant[1], 2)},
    "pass_criteria": (
        f"The word 'bill' never appears in any {top_merchant[0]} email (they say 'debited'/"
        "'payment'/'UPI transaction'). Must still find the transactions via synonym matching."
    ),
})

# ============================================================
# 3. Ingestion-side noise-classification checks - graded differently
#    from the rest (checked against ingestion_item_events in Postgres,
#    not against a query answer - see run_golden_tests.py).
# ============================================================
for e in noise_stress:
    new_cases.append({
        "id": f"ingestion_noise_check_{e['id']}",
        "type": "ingestion_noise_check",
        "category": "finance_transaction",
        "question": None,
        "expected": {
            "raw_item_id": e["id"], "should_be_skipped": False,
            "merchant": e["_synthetic_merchant"], "amount": e["_synthetic_amount"],
        },
        "pass_criteria": (
            f"This email has heavy real-bank boilerplate (dispute procedures, 'do not reply', "
            f"helpline numbers) shaped exactly like the false positive this session found and fixed "
            f"(a genuine {e['_synthetic_merchant']} Rs.{e['_synthetic_amount']} transaction alert "
            "wrongly flagged as noise). Checked via ingestion_item_events.status for this raw_item_id "
            "after real ingestion runs - must be SUCCESS, not SKIPPED."
        ),
    })

with open(OUTPUT_DIR / "golden_dataset.json") as f:
    golden = json.load(f)
golden.extend(new_cases)

# ============================================================
# 4. Mark a diverse subset for repeat-3x consistency testing - one
#    correctness pass doesn't prove reliability, and we have hard
#    evidence this session that both keyword extraction and synthesis
#    vary call-to-call on identical input.
# ============================================================
REPEAT_TYPES_WANTED = {
    "multi_email_same_topic": 2, "multi_email_same_sender": 1, "category_aggregation": 1,
    "date_filtered_spend": 2, "combined_merchant_date_filter": 1, "superlative": 1,
    "comparison": 1, "existence_check": 2, "topic_intersection": 1, "most_recent": 1,
    "terse_phrasing": 2, "synonym_matching": 2, "negative_control": 1,
}
marked = 0
remaining = dict(REPEAT_TYPES_WANTED)
for case in golden:
    t = case["type"]
    if remaining.get(t, 0) > 0:
        case["repeat_count"] = 3
        remaining[t] -= 1
        marked += 1

with open(OUTPUT_DIR / "golden_dataset.json", "w") as f:
    json.dump(golden, f, indent=2)

print(f"Added {len(new_cases)} gap-closing cases. Marked {marked} cases for repeat_count=3.")
print(f"Total golden set: {len(golden)}")
