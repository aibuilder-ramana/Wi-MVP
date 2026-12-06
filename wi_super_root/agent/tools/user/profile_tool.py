"""update_profile: the one tool for who the user is - their name, where they
live (area, city, country) and their time zone - all on the users table
(agent/memory/user_attributes.py). Replaces set_timezone and set_location
(2026-12-06). How they want to be treated ("call me Raj", "reply in
Hindi") is a preference (remember); facts about their life are memories."""
from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_common.utils.timezones import valid_timezone
from wi_super_root.agent.memory import user_attributes

NOTHING = "Nothing to save - pass the name, the place (city, and area if they said one) or the time zone they gave."


@tool
async def update_profile(  # noqa: PLR0913 - LangChain @tool: the parameters are the tool schema the model fills
    config: RunnableConfig, name: str = "", city: str = "", area: str = "", country: str = "", timezone: str = "",
) -> str:
    """Save who the user is, when they tell you or answer your question
    about it - only the fields they gave, the rest left empty:
    - name: their name ("my name is Rajesh Kumar"). What to call them
      ("call me Raj") is remember, not this.
    - city / area / country: where they live or are based ("I live in HSR
      Layout, Bangalore", "we moved to Pune"). area is the locality, never a
      house, flat, plot or street number; country you work out from the
      city. Not for a place they're only visiting or asking about.
    - timezone: when they tell you where they are now or ask to change it
      ("I'm in London now", "change my time zone to New York") - the IANA
      name you work out from the place ("Europe/London", "Asia/Kolkata").
      When they move city, set it too. If the place spans several zones and
      they didn't say which city, ask first.
    """
    user_id = config["configurable"]["user_id"]
    saved: list[str] = []
    zone = timezone.strip()
    if zone and not valid_timezone(zone):
        return f"\"{zone}\" isn't a time zone name - retry with the IANA name, e.g. Europe/London."
    if name.strip() and (given := await user_attributes.save_name(user_id, name)):
        saved.append(f"name {given}")
    if city.strip() or area.strip():
        location = user_attributes.build(area, city, country)
        if location is None:
            return "No city given - ask the user which city they're in."
        await user_attributes.save_location(user_id, location)
        saved.append(f"lives in {location.label}")
    if zone:
        await user_attributes.save_timezone(user_id, zone, "user")
        saved.append(f"time zone {zone} (it's {datetime.now(ZoneInfo(zone)):%I:%M %p, %A} there)")
    if not saved:
        return NOTHING
    return f"Saved: {'; '.join(saved)}. Tell the user, briefly."
