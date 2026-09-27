"""Combines the three independent source files into one final
staged_raw_items.json - always a fresh overwrite, never an append, so
this whole pipeline stays safely rerunnable from scratch:
  expertise_raw_items.json  (500 emails + 100 events, testimonial-style)
  financial_emails.json     (18 bank-alert emails, date-bucketed)
  noise_stress_emails.json  (3 heavy-boilerplate bank-alert emails)
"""
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SOURCE_DATA_DIR = BASE_DIR / "source_data"
OUTPUT_DIR = BASE_DIR / "output"

with open(SOURCE_DATA_DIR / "expertise_raw_items.json") as f:
    expertise = json.load(f)
with open(SOURCE_DATA_DIR / "financial_emails.json") as f:
    financial = json.load(f)
with open(SOURCE_DATA_DIR / "noise_stress_emails.json") as f:
    noise_stress = json.load(f)

staged = {
    "emails": expertise["emails"] + financial + noise_stress,
    "events": expertise["events"],
}

with open(OUTPUT_DIR / "staged_raw_items.json", "w") as f:
    json.dump(staged, f)

print(f"Assembled {OUTPUT_DIR / 'staged_raw_items.json'}: {len(staged['emails'])} emails "
      f"({len(expertise['emails'])} expertise + {len(financial)} financial + {len(noise_stress)} noise-stress), "
      f"{len(staged['events'])} events")
