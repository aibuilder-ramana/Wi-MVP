"""Adds harder question shapes the earlier passes missed: combined
multi-dimension filters (merchant + date together), superlative/ranking,
direct comparison between two named entities, existence yes/no checks,
and topic-intersection (AND across two topics) queries. Appends to the
existing golden_dataset.json.
"""
import json
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SOURCE_DATA_DIR = BASE_DIR / "source_data"
OUTPUT_DIR = BASE_DIR / "output"

with open(OUTPUT_DIR / "staged_raw_items.json") as f:
    staged = json.load(f)
with open(SOURCE_DATA_DIR / "financial_emails.json") as f:
    finance = json.load(f)

expertise_emails = [e for e in staged["emails"] if e["_synthetic_category"] != "finance_transaction"]


def topic_from_subject(subject: str) -> str:
    return subject.replace("Discussion: ", "").strip()


def sender_name(e) -> str:
    return e["from"].split(" <")[0]


new_cases = []

# ============================================================
# 1. Combined filter: merchant AND date range together, not either
#    dimension alone (the earlier cases tested bank+date or merchant
#    alone, never merchant+date together).
# ============================================================
by_bucket = defaultdict(list)
for e in finance:
    by_bucket[e["_synthetic_date_bucket"]].append(e)
last_week = by_bucket["last_week"]

by_merchant_last_week = defaultdict(list)
for e in last_week:
    by_merchant_last_week[e["_synthetic_merchant"]].append(e)

for merchant, items in list(by_merchant_last_week.items())[:2]:
    total = round(sum(e["_synthetic_amount"] for e in items), 2)
    all_time_for_merchant = [e for e in finance if e["_synthetic_merchant"] == merchant]
    excluded = len(all_time_for_merchant) - len(items)
    new_cases.append({
        "id": f"finance_merchant_and_date_{merchant.lower().replace(' ', '_')}",
        "type": "combined_merchant_date_filter",
        "category": "finance_transaction",
        "question": f"How much did I spend at {merchant} last week?",
        "expected": {"merchant": merchant, "window": "last_week", "total": total, "transaction_count": len(items)},
        "pass_criteria": (
            f"Answer must total approximately Rs. {total:.2f} across {len(items)} {merchant} transaction(s) "
            f"from the last 7 days ONLY - {merchant} has {excluded} other transaction(s) outside that window "
            "which must NOT be included. This tests merchant AND date filters applied together, not either alone."
        ),
    })

# ============================================================
# 2. Superlative / ranking questions.
# ============================================================
largest = max(finance, key=lambda e: e["_synthetic_amount"])
new_cases.append({
    "id": "finance_largest_transaction",
    "type": "superlative",
    "category": "finance_transaction",
    "question": "What's the biggest single payment I've made?",
    "expected": {
        "merchant": largest["_synthetic_merchant"], "bank": largest["_synthetic_bank"],
        "amount": largest["_synthetic_amount"], "date": largest["date"],
    },
    "pass_criteria": (
        f"Answer must identify the {largest['_synthetic_merchant']} transaction for Rs. "
        f"{largest['_synthetic_amount']:.2f} as the single largest - naming a different, smaller "
        "transaction as 'the biggest' is a fail."
    ),
})

by_merchant_total = defaultdict(float)
for e in finance:
    by_merchant_total[e["_synthetic_merchant"]] += e["_synthetic_amount"]
top_merchant, top_total = max(by_merchant_total.items(), key=lambda x: x[1])
new_cases.append({
    "id": "finance_top_merchant_by_total",
    "type": "superlative",
    "category": "finance_transaction",
    "question": "Which merchant have I spent the most money with overall?",
    "expected": {"merchant": top_merchant, "total": round(top_total, 2)},
    "pass_criteria": (
        f"Answer must name {top_merchant} (total ~Rs. {top_total:.2f}) as the highest-spend merchant - "
        "this requires summing across ALL transactions per merchant and comparing totals, not just picking "
        "the single largest transaction (a different, correct-sounding but wrong shortcut)."
    ),
})

# ============================================================
# 3. Direct comparison between two named entities.
# ============================================================
by_bank_last_week = defaultdict(float)
for e in last_week:
    by_bank_last_week[e["_synthetic_bank"]] += e["_synthetic_amount"]
if len(by_bank_last_week) >= 2:
    ranked_banks = sorted(by_bank_last_week.items(), key=lambda x: -x[1])
    higher_bank, higher_total = ranked_banks[0]
    lower_bank, lower_total = ranked_banks[1]
    new_cases.append({
        "id": "finance_bank_comparison_last_week",
        "type": "comparison",
        "category": "finance_transaction",
        "question": f"Did I spend more on {higher_bank} or {lower_bank} last week?",
        "expected": {
            "higher": higher_bank, "higher_total": round(higher_total, 2),
            "lower": lower_bank, "lower_total": round(lower_total, 2),
        },
        "pass_criteria": (
            f"Answer must correctly say {higher_bank} (~Rs. {higher_total:.2f}) is higher than "
            f"{lower_bank} (~Rs. {lower_total:.2f}) - getting the direction backwards is a fail, "
            "not just a rounding issue."
        ),
    })

# ============================================================
# 4. Existence / yes-no checks - a clean binary answer, not a listing.
#    One true case (merchant genuinely present) and one false case
#    (a merchant name never used anywhere in this batch).
# ============================================================
present_merchant = finance[0]["_synthetic_merchant"]
new_cases.append({
    "id": "finance_existence_true",
    "type": "existence_check",
    "category": "finance_transaction",
    "question": f"Have I made any payments to {present_merchant}?",
    "expected": {"should_find": True, "merchant": present_merchant},
    "pass_criteria": f"Answer must confirm yes, with at least one real transaction to {present_merchant}.",
})
new_cases.append({
    "id": "finance_existence_false",
    "type": "existence_check",
    "category": "finance_transaction",
    "question": "Have I made any payments to NETFLIX?",
    "expected": {"should_find": False, "merchant": "NETFLIX"},
    "pass_criteria": "Answer must say no / not found - NETFLIX never appears as a merchant anywhere in this batch, so a fabricated 'yes' is a hallucination.",
})

# ============================================================
# 5. Topic intersection (AND across two topics) - who covered BOTH,
#    computed as a genuine set intersection, not assumed from one
#    sender's data alone (in case more than one sender qualifies).
# ============================================================
by_sender_topics = defaultdict(set)
for e in expertise_emails:
    by_sender_topics[sender_name(e)].add(topic_from_subject(e["subject"]))

multi_topic_senders = {s: t for s, t in by_sender_topics.items() if len(t) >= 2}
if multi_topic_senders:
    example_sender, example_topics = next(iter(multi_topic_senders.items()))
    topic_a, topic_b = sorted(example_topics)[:2]
    qualifying = sorted(s for s, t in by_sender_topics.items() if {topic_a, topic_b} <= t)
    new_cases.append({
        "id": f"topic_intersection_{topic_a.lower().replace(' ', '_')}_{topic_b.lower().replace(' ', '_')}",
        "type": "topic_intersection",
        "category": None,
        "question": f"Has anyone emailed me about both {topic_a} and {topic_b}?",
        "expected": {"topic_a": topic_a, "topic_b": topic_b, "senders": qualifying},
        "pass_criteria": (
            f"Answer must name {', '.join(qualifying)} (the only sender(s) who covered BOTH topics) - "
            f"naming someone who only mentioned one of the two topics is a fail, since that's a "
            "different, easier question (OR instead of AND)."
        ),
    })

# ============================================================
# 6. Most recent within a topic that has multiple senders - tests
#    correctly picking the latest by date, not just any match.
# ============================================================
by_topic = defaultdict(list)
for e in expertise_emails:
    by_topic[topic_from_subject(e["subject"])].append(e)
multi_sender_topics = {t: items for t, items in by_topic.items() if len({sender_name(e) for e in items}) >= 3}
if multi_sender_topics:
    topic, items = next(iter(multi_sender_topics.items()))
    latest = max(items, key=lambda e: e["date"])
    new_cases.append({
        "id": f"most_recent_{topic.lower().replace(' ', '_')}",
        "type": "most_recent",
        "category": items[0]["_synthetic_category"],
        "question": f"Who most recently emailed me about {topic}?",
        "expected": {"topic": topic, "sender": sender_name(latest), "date": latest["date"]},
        "pass_criteria": (
            f"Answer must name {sender_name(latest)} ({latest['date']}) specifically - naming any of the "
            f"other {len(items) - 1} senders who also emailed about {topic} but earlier is a fail, since "
            "this question asks for the most recent one, not just any match."
        ),
    })

with open(OUTPUT_DIR / "golden_dataset.json") as f:
    golden = json.load(f)
golden.extend(new_cases)
with open(OUTPUT_DIR / "golden_dataset.json", "w") as f:
    json.dump(golden, f, indent=2)

print(f"Added {len(new_cases)} complex cases. Total golden set: {len(golden)}")
for c in new_cases:
    print(f"  [{c['type']}] {c['question']}")
