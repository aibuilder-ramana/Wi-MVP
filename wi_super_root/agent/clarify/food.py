"""Clarify for a food order (search_food): Wi can't search without what to
order - a dish, a cuisine or a restaurant. The restaurant, the dishes and
the total are shown before any order: the order itself is a draft the user
says yes to.

No finish() here: once they say what they want, the search's results go to
the agent, which picks from the menu with them - so the answer goes to the
agent with a note (agent/clarify/__init__.py).
"""
from wi_super_root.agent.clarify.missing_details import Detail

TOOL = "search_food"
ACTION = "your food order"
REQUIRED = (Detail("query", "What would you like to order - a dish, a cuisine or a restaurant?"),)
