"""Removes redundant expertise emails: same sender emailing about the
same topic more than once adds no new information to the demo (it's
the same underlying fact - "this person knows about this topic" -
restated), just extra ingestion cost. Keeps the most recent of each
duplicate (sender, topic) pair, discards the rest. Overwrites
expertise_raw_items.json in place.
"""
import json
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SOURCE_DATA_DIR = BASE_DIR / "source_data"


def topic_from_subject(subject: str) -> str:
    return subject.replace("Discussion: ", "").strip()


def sender_name(e) -> str:
    return e["from"].split(" <")[0]


with open(SOURCE_DATA_DIR / "expertise_raw_items.json") as f:
    expertise = json.load(f)

by_pair = defaultdict(list)
for e in expertise["emails"]:
    by_pair[(sender_name(e), topic_from_subject(e["subject"]))].append(e)

kept = []
removed_count = 0
for pair, items in by_pair.items():
    if len(items) == 1:
        kept.append(items[0])
        continue
    items.sort(key=lambda e: e["date"], reverse=True)
    kept.append(items[0])
    removed_count += len(items) - 1

expertise["emails"] = kept

with open(SOURCE_DATA_DIR / "expertise_raw_items.json", "w") as f:
    json.dump(expertise, f)

print(f"Removed {removed_count} redundant emails (duplicate sender+topic pairs). "
      f"{len(expertise['emails'])} expertise emails remain (was 500).")
