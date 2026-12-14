"""The dummy expert and her scripted chat (all fictional)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

EXPERT_ID = "demo-meera"

EXPERT = {
    "id": EXPERT_ID,
    "name": "Dr. Meera Iyer",
    "initials": "MI",
    "headline": "Physiotherapist",
    "about": "Back and neck pain from desk work, and sports injuries. Chat any time; book a call when you need one.",
    "years": 12,
    "city": "Bengaluru",
    "rating": 4.9,
    "reviews": 128,
    "price": 800,
    "currency": "INR",
    "call_minutes": 30,
    "languages": ["English", "Hindi", "Tamil"],
    "expertise": ["Back pain", "Neck pain", "Sports injuries", "Posture"],
    "link": "getwi.app/@meera",
    "demo": True,
}

GREETING = "Hi, I’m Meera. Tell me what’s going on: where it hurts, since when, and what makes it better or worse."

# One reply per user message, in order; the last one repeats.
SCRIPT = [
    "Thanks. Two quick questions: does it ease when you walk, and does it ever go down your leg?",
    "That sounds like stiffness from sitting, not something serious. Try 10 cat-cow stretches each morning "
    "and a hip-flexor stretch after work for 5 days. Stand up and walk for 2 minutes every half hour.",
    "If it isn’t better in 5 days, I should see you. A 30-minute video call is enough to check your posture "
    "and give you a plan. Here are my next free times:",
    "Happy to help. If you’d like me to look properly, book a call and I’ll read this chat before we talk.",
]

SLOT_HOURS = (9, 12, 18, 19)
IST = ZoneInfo("Asia/Kolkata")


def slots(now: datetime, days: int = 5) -> list[dict[str, str]]:
    """The next free times (fake): a few fixed hours on the next weekdays, in IST."""
    out: list[dict[str, str]] = []
    day = now.astimezone(IST).date()
    while len({s["day"] for s in out}) < days:
        day += timedelta(days=1)
        if day.weekday() == 6:  # no Sundays
            continue
        for hour in SLOT_HOURS:
            start = datetime(day.year, day.month, day.day, hour, tzinfo=IST)
            out.append({
                "id": start.strftime("%Y%m%d%H%M"),
                "starts_at": start.isoformat(),
                "day": start.strftime("%a %-d %b"),
                "time": start.strftime("%-I:%M %p").lower(),
            })
    return out
