"""Temporal knowledge graph test: a meeting that gets rescheduled
multiple times, so we can verify Graphiti's own bi-temporal fact
invalidation actually works - asking "when is the meeting" afterward
must return the LATEST time, not an earlier one still lingering as an
unretired fact.

Deliberately NOT folded into staged_raw_items.json's normal event batch:
that batch gets ingested with several items in flight concurrently
(item_concurrency), but a real Google Calendar sync would only ever see
ONE current version of an event per sync pass - never several
simultaneous versions of the same event racing each other. Each
sequence here must be fed through process_and_ingest() one at a time,
in order, waiting for each to finish before starting the next - see
ingest_reschedule_sequences.py.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

SOURCE_DATA_DIR = Path(__file__).resolve().parent.parent / "source_data"
NOW = datetime.now(timezone.utc)
ORGANIZER = "jj8951887@gmail.com"

# Each sequence: one meeting, rescheduled N times. update_days_ago must
# be strictly decreasing (each version is a more recent update than the
# last) - that's what makes this a genuine reschedule history, not just
# unordered noise.
SEQUENCES = [
    {
        "event_id": "synth_reschedule_meeting_01",
        "title": "Product Launch Sync",
        "attendee": {"email": "sofia.kumar.01723@example.com", "name": "Sofia Kumar"},
        "versions": [
            {"update_days_ago": 20, "meeting_in_days": 10},   # originally: 10 days from now
            {"update_days_ago": 10, "meeting_in_days": 15},   # rescheduled once: pushed to 15 days from now
            {"update_days_ago": 2, "meeting_in_days": 25},    # rescheduled again: pushed to 25 days from now
        ],
    },
    {
        "event_id": "synth_reschedule_meeting_02",
        "title": "Quarterly Budget Review",
        "attendee": {"email": "michael.kumar.01194@example.com", "name": "Michael Kumar"},
        "versions": [
            {"update_days_ago": 30, "meeting_in_days": -5},   # originally: 5 days ago (already passed when first scheduled)
            {"update_days_ago": 18, "meeting_in_days": 8},    # rescheduled once: moved forward to 8 days from now
            {"update_days_ago": 6, "meeting_in_days": 3},     # rescheduled again: pulled in to 3 days from now
            {"update_days_ago": 1, "meeting_in_days": 12},    # rescheduled a third time: pushed out to 12 days from now
        ],
    },
]


def build_event_version(seq: dict, version: dict, version_index: int) -> dict:
    meeting_start = NOW + timedelta(days=version["meeting_in_days"])
    meeting_end = meeting_start + timedelta(hours=1)
    updated_at = NOW - timedelta(days=version["update_days_ago"])
    return {
        "id": seq["event_id"],
        "calendar_id": "primary",
        "google_event_id": seq["event_id"],
        "google_etag": f"etag-v{version_index}",
        "status": "CONFIRMED",
        "title": seq["title"],
        "description": (
            f"{'Rescheduled - ' if version_index > 0 else ''}Meeting: {seq['title']}."
            f" Version {version_index + 1} of this event's history."
        ),
        "location": "",
        "start_time": meeting_start.isoformat(),
        "end_time": meeting_end.isoformat(),
        "timezone": "UTC",
        "is_all_day": False,
        "organizer_email": ORGANIZER,
        "html_link": "",
        "recurrence": [],
        "attendees": [{**seq["attendee"], "status": "accepted", "optional": False}],
        "raw_data": {},
        "google_updated_at": updated_at.isoformat(),
        "_synthetic_category": "reschedule_test",
        "_synthetic_sequence_id": seq["event_id"],
        "_synthetic_version_index": version_index,
        "_synthetic_is_final_version": version_index == len(seq["versions"]) - 1,
    }


sequences_output = []
for seq in SEQUENCES:
    versions = [build_event_version(seq, v, i) for i, v in enumerate(seq["versions"])]
    sequences_output.append({
        "event_id": seq["event_id"],
        "title": seq["title"],
        "attendee_name": seq["attendee"]["name"],
        "versions": versions,
        "final_start_time": versions[-1]["start_time"],
    })

with open(SOURCE_DATA_DIR / "reschedule_sequences.json", "w") as f:
    json.dump(sequences_output, f, indent=2)

print(f"Generated {len(sequences_output)} reschedule sequences (reference 'now' = {NOW.isoformat()}):")
for s in sequences_output:
    print(f"  {s['title']} ({s['event_id']}): {len(s['versions'])} versions, final start_time = {s['final_start_time']}")
print(f"Written to {SOURCE_DATA_DIR / 'reschedule_sequences.json'}")
