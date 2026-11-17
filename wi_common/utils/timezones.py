"""The user's time zone: one stored value, users.preferences["timezone"],
with where it came from in preferences["timezone_source"].

Set from the phone's country code when the account is created, from the
Google Calendar's own zone when Google is connected, and by the user
(website settings or WhatsApp). A stronger source replaces a weaker one,
never the other way round: user > calendar > phone.
"""
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PREF_KEY = "timezone"
SOURCE_KEY = "timezone_source"
_RANK = {"phone": 1, "calendar": 2, "user": 3}


def valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False


# Calling code -> zone, only for countries that use a single zone. Countries
# spanning several (+1, +7, +55, +61, +52, +62...) are deliberately absent:
# a wrong guess there would schedule reminders hours off, so they are asked.
_PHONE_ZONES = {
    "91": "Asia/Kolkata", "44": "Europe/London", "353": "Europe/Dublin", "33": "Europe/Paris",
    "49": "Europe/Berlin", "34": "Europe/Madrid", "39": "Europe/Rome", "31": "Europe/Amsterdam",
    "32": "Europe/Brussels", "41": "Europe/Zurich", "43": "Europe/Vienna", "46": "Europe/Stockholm",
    "47": "Europe/Oslo", "45": "Europe/Copenhagen", "358": "Europe/Helsinki", "48": "Europe/Warsaw",
    "65": "Asia/Singapore", "60": "Asia/Kuala_Lumpur", "66": "Asia/Bangkok", "84": "Asia/Ho_Chi_Minh",
    "63": "Asia/Manila", "81": "Asia/Tokyo", "82": "Asia/Seoul", "852": "Asia/Hong_Kong", "86": "Asia/Shanghai",
    "971": "Asia/Dubai", "966": "Asia/Riyadh", "974": "Asia/Qatar", "92": "Asia/Karachi", "880": "Asia/Dhaka",
    "94": "Asia/Colombo", "977": "Asia/Kathmandu", "972": "Asia/Jerusalem", "27": "Africa/Johannesburg",
    "234": "Africa/Lagos", "254": "Africa/Nairobi", "64": "Pacific/Auckland",
}
_PHONE_CODES = tuple(sorted(_PHONE_ZONES, key=len, reverse=True))


def phone_timezone(phone: Optional[str]) -> Optional[str]:
    """The zone of an E.164 number's country, when that country has one zone."""
    raw = (phone or "").strip()
    if not raw.startswith("+"):
        return None
    digits = "".join(c for c in raw if c.isdigit())
    for code in _PHONE_CODES:
        if digits.startswith(code):
            return _PHONE_ZONES[code]
    return None


def e164(phone: Optional[str]) -> Optional[str]:
    """"+918307952536" from either form (WhatsApp sends digits only)."""
    digits = "".join(c for c in (phone or "") if c.isdigit())
    return f"+{digits}" if digits else None


def with_timezone(preferences: Optional[Dict[str, Any]], zone: Optional[str], source: str) -> Optional[Dict[str, Any]]:
    """New preferences with this zone, or None when nothing should change:
    an invalid zone, or a weaker source than the one already stored (the
    phone never overrides the calendar; neither overrides the user)."""
    prefs = dict(preferences or {})
    if not zone or not valid_timezone(zone):
        return None
    current = prefs.get(SOURCE_KEY) if valid_timezone(prefs.get(PREF_KEY) or "") else None
    if current and _RANK.get(source, 0) < _RANK.get(current, 0):
        return None
    if prefs.get(PREF_KEY) == zone and current == source:
        return None
    prefs[PREF_KEY], prefs[SOURCE_KEY] = zone, source
    return prefs
