"""Lets the user tell Wi where they live or are based ("I live in HSR
Layout, Bangalore", "I moved to Pune"). Stored as area + city + country
only (user/location.py); used for anything local - doctors, schools,
restaurants, travel from home."""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_super_root.agent.tools.user.location import build, save_location


@tool
async def set_location(city: str, config: RunnableConfig, area: str = "", country: str = "") -> str:
    """Save where the user lives or is based, when they tell you ("I live in
    HSR Layout, Bangalore", "we moved to Pune", "I'm based in Dubai now") or
    answer your question about where they are. Not for a place they're only
    visiting or asking about.
    city: the city. area: the locality or neighbourhood, if they said one
    (e.g. "HSR Layout") - never a house, flat, plot or street number.
    country: the country, which you work out from the city if not said.
    """
    location = build(area, city, country)
    if location is None:
        return "No city given - ask the user which city they're in."
    await save_location(config["configurable"]["user_id"], location)
    return f"Saved: {location.label}. Tell the user, briefly."
