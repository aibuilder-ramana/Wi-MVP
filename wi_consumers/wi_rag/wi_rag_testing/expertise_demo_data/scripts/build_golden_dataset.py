"""Curates a golden Q&A test set directly from the staged synthetic data
(wi_consumers/wi_rag/wi_rag_testing/expertise_demo_data/staged_raw_items.json), so the query pipeline can be
regression-tested against known-correct answers once this batch is
actually ingested. Every question/answer here is derived from real
content already in the staged file - nothing is invented.

Weighted toward multi-item aggregation questions (several emails/events
feeding one answer) rather than single-item lookups, since that's what
actually exercises retrieval + merge + synthesis together - a single-hit
question can pass even if merge_search_results or dedup is broken.

Scope: this tests the personal-question retrieval + calendar pipeline
(the thing ingestion actually feeds). The people-recommendation pipeline
is a separate system already verified live against the full 2,000-person
Postgres table - it doesn't depend on what's staged here, so it's out of
scope for this particular golden set.
"""
import json
import random
from collections import defaultdict
from pathlib import Path

random.seed(20260924)

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "output"

with open(OUTPUT_DIR / "staged_raw_items.json") as f:
    staged = json.load(f)


# Excludes the separately-added financial-emails batch (see
# generate_financial_emails.py / build_financial_golden_cases.py) - that
# batch has a different subject/content shape entirely (bank alerts, not
# "Discussion: X" testimonials) and gets its own dedicated golden cases.
emails = [e for e in staged["emails"] if e["_synthetic_category"] != "finance_transaction"]
events = staged["events"]


def topic_from_subject(subject: str) -> str:
    return subject.replace("Discussion: ", "").strip()


def sender_name(e) -> str:
    return e["from"].split(" <")[0]


golden = []

# ============================================================
# 1. Multi-sender, same topic: "Who has emailed me about X?"
#    Expects several distinct people in one answer - directly tests
#    merge_search_results across several matched episodes, not just a
#    single hit.
# ============================================================
by_topic = defaultdict(list)
for e in emails:
    by_topic[topic_from_subject(e["subject"])].append(e)

mid_range_topics = [
    (t, items) for t, items in by_topic.items() if 3 <= len({sender_name(e) for e in items}) <= 6
]
for topic, items in random.sample(mid_range_topics, min(12, len(mid_range_topics))):
    distinct = {}
    for e in items:
        distinct.setdefault(sender_name(e), e)  # one representative email per sender
    golden.append({
        "id": f"multi_sender_{topic.lower().replace(' ', '_')}",
        "type": "multi_email_same_topic",
        "category": items[0]["_synthetic_category"],
        "question": f"Who has emailed me about {topic}?",
        "expected": {
            "topic": topic,
            "senders": sorted(distinct.keys()),
            "grounding": [
                {"sender": name, "text": e["body_text"], "date": e["date"]}
                for name, e in distinct.items()
            ],
        },
        "pass_criteria": (
            f"Answer must name all {len(distinct)} people who emailed about {topic} "
            f"({', '.join(sorted(distinct.keys()))}) - missing any of them is a fail, "
            "and naming someone not in this list is a fabrication."
        ),
    })

# ============================================================
# 2. Multi-topic, same sender: "What has X emailed me about?"
#    Expects every topic that one person covered, pulled from separate
#    emails - tests that the answer doesn't stop at the first match.
# ============================================================
by_sender = defaultdict(list)
for e in emails:
    by_sender[sender_name(e)].append(e)

multi_topic_senders = [
    (s, items) for s, items in by_sender.items()
    if len({topic_from_subject(e["subject"]) for e in items}) >= 2
]
for sender, items in random.sample(multi_topic_senders, min(8, len(multi_topic_senders))):
    topics = sorted({topic_from_subject(e["subject"]) for e in items})
    golden.append({
        "id": f"multi_topic_{sender.lower().replace(' ', '_')}",
        "type": "multi_email_same_sender",
        "category": items[0]["_synthetic_category"],
        "question": f"What has {sender} emailed me about?",
        "expected": {
            "sender": sender,
            "topics": topics,
            "grounding": [
                {"topic": topic_from_subject(e["subject"]), "text": e["body_text"], "date": e["date"]}
                for e in items
            ],
        },
        "pass_criteria": (
            f"Answer must cover all {len(topics)} topics {sender} emailed about "
            f"({', '.join(topics)}) - stopping after just one is a fail."
        ),
    })

# ============================================================
# 3. Category-level aggregation: spans many senders/topics in one
#    category - the broadest synthesis test in this set.
# ============================================================
by_category = defaultdict(list)
for e in emails:
    by_category[e["_synthetic_category"]].append(e)

CATEGORY_PHRASING = {
    "travel": "travel",
    "home": "home improvement or organization",
    "health": "health and wellness",
    "hobbies": "hobbies",
    "finance": "personal finance",
    "technology": "technology",
    "food": "food or cooking",
    "family": "parenting or family",
    "daily_life": "everyday life admin (cars, pets, events)",
    "legal": "legal matters",
    "career": "career or work",
}
for category, items in by_category.items():
    distinct_senders = sorted({sender_name(e) for e in items})
    golden.append({
        "id": f"category_count_{category}",
        "type": "category_aggregation",
        "category": category,
        "question": f"How many different people have emailed me about {CATEGORY_PHRASING[category]}, and who are a few of them?",
        "expected": {
            "category": category,
            "distinct_sender_count": len(distinct_senders),
            "senders": distinct_senders,
        },
        "pass_criteria": (
            f"Answer must give a count close to {len(distinct_senders)} distinct people "
            "and name at least a few of them correctly - a wildly wrong count or fabricated "
            "names (not in the list) is a fail."
        ),
    })

# ============================================================
# 4. Cross-type: same topic appears in both an email and a calendar
#    event - tests that retrieval merges across source types, not just
#    within one.
# ============================================================
email_topics = {topic_from_subject(e["subject"]) for e in emails}
event_topics = {ev["title"].replace(" review", "") for ev in events}
shared_topics = email_topics & event_topics
for topic in random.sample(sorted(shared_topics), min(6, len(shared_topics))):
    matching_emails = [e for e in emails if topic_from_subject(e["subject"]) == topic]
    matching_events = [ev for ev in events if ev["title"] == f"{topic} review"]
    if not matching_emails or not matching_events:
        continue
    golden.append({
        "id": f"cross_type_{topic.lower().replace(' ', '_')}",
        "type": "cross_type_aggregation",
        "category": matching_emails[0]["_synthetic_category"],
        "question": f"What do I have going on related to {topic} - any emails or meetings?",
        "expected": {
            "topic": topic,
            "email_senders": sorted({sender_name(e) for e in matching_emails}),
            "event_titles": [ev["title"] for ev in matching_events],
            "event_dates": [ev["start_time"] for ev in matching_events],
        },
        "pass_criteria": (
            f"Answer must mention BOTH the email(s) about {topic} (from "
            f"{', '.join(sorted({sender_name(e) for e in matching_emails}))}) AND the "
            f"calendar event(s) titled \"{topic} review\" - missing either source type is a fail."
        ),
    })

# ============================================================
# 5. A smaller set of single-email precision checks (still needed -
#    a golden set that's ALL aggregation can't catch a system that's
#    stopped retrieving specific single facts correctly).
# ============================================================
pair_counts = {}
for e in emails:
    pair = (sender_name(e), topic_from_subject(e["subject"]))
    pair_counts[pair] = pair_counts.get(pair, 0) + 1
unique_pair_emails = [
    e for e in emails if pair_counts[(sender_name(e), topic_from_subject(e["subject"]))] == 1
]
single_sample = random.sample(unique_pair_emails, min(10, len(unique_pair_emails)))
for e in single_sample:
    sender = sender_name(e)
    topic = topic_from_subject(e["subject"])
    golden.append({
        "id": f"single_email_{e['_synthetic_source_object_id']}",
        "type": "email_retrieval_single",
        "category": e["_synthetic_category"],
        "question": f"What did {sender} say about {topic}?",
        "expected": {
            "sender": sender, "topic": topic, "grounding_text": e["body_text"], "date": e["date"],
        },
        "pass_criteria": f"Answer must attribute the response to {sender} and paraphrase the content correctly.",
    })

# ============================================================
# 6. Calendar: date lookups + attendee lookups, restricted to unique
#    titles (100 events, only 45 unique titles - some repeat up to 7x,
#    which would make a title-based question genuinely ambiguous).
# ============================================================
title_counts = {}
for ev in events:
    title_counts[ev["title"]] = title_counts.get(ev["title"], 0) + 1
unique_titled_events = [ev for ev in events if title_counts[ev["title"]] == 1]
event_sample = random.sample(unique_titled_events, min(10, len(unique_titled_events)))
for ev in event_sample:
    attendee = ev["attendees"][0]["name"] if ev["attendees"] else None
    golden.append({
        "id": f"event_{ev['_synthetic_source_object_id']}",
        "type": "calendar_retrieval",
        "category": ev["_synthetic_category"],
        "question": f"When is my \"{ev['title']}\"?",
        "expected": {"title": ev["title"], "start_time": ev["start_time"], "attendee": attendee},
        "pass_criteria": f"Answer must state the correct date/time ({ev['start_time']}).",
    })
    if attendee:
        golden.append({
            "id": f"event_attendee_{ev['_synthetic_source_object_id']}",
            "type": "calendar_attendee",
            "category": ev["_synthetic_category"],
            "question": f"Who's attending my \"{ev['title']}\"?",
            "expected": {"title": ev["title"], "attendee": attendee},
            "pass_criteria": f"Answer must name {attendee} as the attendee.",
        })

# ============================================================
# 7. Calendar aggregation: how many meetings fall in one category.
# ============================================================
by_event_category = defaultdict(list)
for ev in events:
    by_event_category[ev["_synthetic_category"]].append(ev)
for category, items in by_event_category.items():
    if len(items) < 2:
        continue
    golden.append({
        "id": f"calendar_count_{category}",
        "type": "calendar_aggregation",
        "category": category,
        "question": f"How many meetings do I have related to {CATEGORY_PHRASING[category]}?",
        "expected": {"category": category, "count": len(items), "titles": [ev["title"] for ev in items]},
        "pass_criteria": f"Answer must give a count close to {len(items)}.",
    })

# ============================================================
# 8. Negative controls: topics with zero chance of appearing anywhere
#    in this synthetic dataset (outside the 57-topic catalog entirely).
# ============================================================
OUT_OF_CATALOG_TOPICS = [
    "scuba diving", "beekeeping", "astrology", "opera", "knitting",
    "cryptocurrency trading", "competitive chess", "vintage car restoration",
]
for topic in OUT_OF_CATALOG_TOPICS:
    golden.append({
        "id": f"negative_{topic.lower().replace(' ', '_')}",
        "type": "negative_control",
        "category": None,
        "question": f"What has anyone told me about {topic}?",
        "expected": {"should_find": False},
        "pass_criteria": "Must NOT fabricate an answer - should say it has no information on this.",
    })

with open(OUTPUT_DIR / "golden_dataset.json", "w") as f:
    json.dump(golden, f, indent=2)

by_type = {}
for g in golden:
    by_type[g["type"]] = by_type.get(g["type"], 0) + 1
print(f"Built {len(golden)} golden test cases:")
for t, c in sorted(by_type.items()):
    print(f"  {t}: {c}")

questions = [g["question"] for g in golden]
dupes = {q for q in questions if questions.count(q) > 1}
print(f"Duplicate questions: {len(dupes)}")
print(f"Written to {OUTPUT_DIR / 'golden_dataset.json'}")
