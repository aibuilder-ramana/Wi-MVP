"""Lets the user set their own time zone ("I'm in London now"). What they
set wins over their Google Calendar's zone and their phone's country
(user/timezone.py)."""
from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_common.utils.timezones import valid_timezone
from wi_super_root.agent.tools.user.timezone import save_timezone


@tool
async def set_timezone(zone: str, config: RunnableConfig) -> str:
    """Save the user's time zone when they tell you where they are or ask
    to change it ("I'm in London now", "I moved to Dubai", "change my time
    zone to New York", or their answer to "which city are you in?").
    zone must be the IANA name for that place, which you work out yourself
    from the city or country (e.g. "Europe/London", "Asia/Dubai",
    "America/New_York", "Asia/Kolkata"). If the place spans several zones
    and the user didn't say which city, ask them first.
    """
    zone = zone.strip()
    if not valid_timezone(zone):
        return f"\"{zone}\" isn't a time zone name - retry with the IANA name, e.g. Europe/London."
    await save_timezone(config["configurable"]["user_id"], zone, "user")
    local = datetime.now(ZoneInfo(zone))
    return f"Saved. Time zone is now {zone}; it's {local:%I:%M %p, %A} there. Tell the user."
