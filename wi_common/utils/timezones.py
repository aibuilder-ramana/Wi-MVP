"""The user's time zone: one value, users.timezone, with where it came
from in users.timezone_source (user | calendar | phone).

Set from the phone's country code when the account is created, from the
Google Calendar's own zone when Google is connected, and by the user
(website settings, WhatsApp, or a reminder's "what time zone are you
in?"). A stronger source replaces a weaker one, never the other way round:
user > calendar > phone. Everything - the agent, reminders, the website -
reads this one value.
"""
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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


def may_replace(current_zone: Optional[str], current_source: Optional[str], zone: Optional[str], source: str) -> bool:
    """Whether `zone` from `source` should replace what is stored: never an
    invalid zone, never a weaker source over a stronger one, and not when
    nothing would change."""
    if not zone or not valid_timezone(zone):
        return False
    stored_rank = _RANK.get(current_source or "", 0) if current_zone and valid_timezone(current_zone) else 0
    if _RANK.get(source, 0) < stored_rank:
        return False
    return not (current_zone == zone and current_source == source)
