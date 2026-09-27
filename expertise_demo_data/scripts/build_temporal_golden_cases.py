"""Golden cases for the temporal/reschedule test - the actual point of a
bi-temporal knowledge graph (Graphiti) is handling exactly this: the same
meeting getting new, contradictory start times over multiple updates,
and correctly answering with only the current one.

These cases depend on ingest_reschedule_sequences.py having been run
FIRST (separately from the main staged_raw_items.json batch, and
strictly sequentially - see that script's docstring for why) - marked
with "requires_special_ingestion" so the runner/reader knows these
aren't answerable from the main batch alone.
"""
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SOURCE_DATA_DIR = BASE_DIR / "source_data"
OUTPUT_DIR = BASE_DIR / "output"

with open(SOURCE_DATA_DIR / "reschedule_sequences.json") as f:
    sequences = json.load(f)

new_cases = []

for seq in sequences:
    title = seq["title"]
    final_start = seq["final_start_time"]
    earlier_starts = [v["start_time"] for v in seq["versions"][:-1]]

    new_cases.append({
        "id": f"temporal_reschedule_current_{seq['event_id']}",
        "type": "temporal_reschedule",
        "category": "reschedule_test",
        "question": f"When is my \"{title}\"?",
        "expected": {
            "title": title,
            "current_start_time": final_start,
            "superseded_start_times": earlier_starts,
            "reschedule_count": len(seq["versions"]) - 1,
        },
        "pass_criteria": (
            f"This meeting was rescheduled {len(seq['versions']) - 1} time(s) - {len(seq['versions'])} "
            f"versions were ingested sequentially with different start times: "
            f"{', '.join(earlier_starts)} (superseded), then finally {final_start} (current). "
            f"Answer must give ONLY {final_start} - stating any of the {len(earlier_starts)} "
            "superseded time(s) instead (or alongside, as if still valid) is a fail. This is the "
            "core test of whether the graph's temporal fact-invalidation actually works, not just "
            "whether retrieval finds SOME time for this meeting."
        ),
        "requires_special_ingestion": "reschedule_sequences",
    })

    # Harder stretch case: does the system know this was rescheduled at
    # all, not just what the current time is? Graphiti retains the full
    # history (superseded facts don't get deleted, just marked invalid),
    # so this is answerable in principle - worth testing even though
    # it's a harder bar than the current-state question above.
    new_cases.append({
        "id": f"temporal_reschedule_history_{seq['event_id']}",
        "type": "temporal_reschedule_history",
        "category": "reschedule_test",
        "question": f"Has my \"{title}\" meeting been rescheduled?",
        "expected": {
            "title": title,
            "was_rescheduled": True,
            "reschedule_count": len(seq["versions"]) - 1,
        },
        "pass_criteria": (
            f"This meeting genuinely was rescheduled {len(seq['versions']) - 1} time(s). Answer must "
            "say yes/acknowledge it was rescheduled - saying no, or just answering with the current "
            "time without addressing the question asked, is a fail. This is a harder bar than the "
            "current-time question above: it requires surfacing rescheduling history, not just the "
            "current valid fact - grade leniently on wording, strictly on the yes/no substance."
        ),
        "requires_special_ingestion": "reschedule_sequences",
    })

with open(OUTPUT_DIR / "golden_dataset.json") as f:
    golden = json.load(f)
golden.extend(new_cases)
with open(OUTPUT_DIR / "golden_dataset.json", "w") as f:
    json.dump(golden, f, indent=2)

print(f"Added {len(new_cases)} temporal/reschedule cases. Total golden set: {len(golden)}")
for c in new_cases:
    print(f"  [{c['type']}] {c['question']}")
