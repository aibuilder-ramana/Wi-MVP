"""What the Swiggy tools can't act without, and how they ask for it (their
own rules; the shared waiting part is approvals/awaiting.py).

    search (search_food)   what to order - a dish, a cuisine or a restaurant

The restaurant, the dishes and the total are shown before any order: the
order itself is a draft the user confirms.
"""
from wi_super_root.agent.tools.approvals.awaiting import Detail

ORDER = (Detail("query", "What would you like to order - a dish, a cuisine or a restaurant?"),)
