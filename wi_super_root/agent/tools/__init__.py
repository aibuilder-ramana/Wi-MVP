from .about_me_tool import about_me
from .calendar_tool import (
    cancel_create_event,
    cancel_delete_event,
    cancel_respond_to_invite,
    cancel_update_event,
    confirm_create_event,
    confirm_delete_event,
    confirm_respond_to_invite,
    confirm_update_event,
    draft_create_event,
    draft_delete_event,
    draft_respond_to_invite,
    draft_update_event,
    find_free_slots,
    get_upcoming_events,
)
from .connector_tool import connect_account
from .email_tool import (
    cancel_send_email,
    confirm_send_email,
    draft_reply_email,
    draft_send_email,
    get_recent_emails,
    search_emails,
)
from .linkedin_tool import career_context, connect_linkedin
from .nudges_tool import manage_nudges
from .personfinder_tool import find_people
from .search_tool import search_the_web
from .swiggy_tool import (
    add_to_food_cart,
    cancel_place_food_order,
    confirm_place_food_order,
    draft_place_food_order,
    get_food_menu,
    search_food,
    track_my_food_order,
)
from .timezone_tool import set_timezone

# The old recommend_people tool remains removed: it wrapped synthetic
# Circle/Social data. find_people below is its production-safe successor,
# implemented independently over real Gmail/Calendar interaction rows.
#
# ask_personal_knowledge_base removed 2026-10-25 - confirmed live that
# every real production user's knowledge graph is empty right now
# (at the time, automatic sync was switched off, so nothing had been
# backfilled for a real account),
# so this tool could only ever return the generic "I don't have any
# information about that yet" fallback for a real user. It also
# produced a confirmed-wrong answer (a stated total that didn't match
# the sum of its own line items) against the one account that DID have
# data, a leftover local test account - not something to re-enable
# as-is even once ingestion comes back. search_emails (live, direct
# Gmail search) now covers what this was meant to answer for Gmail
# content questions. Re-add once ingestion is actually turned back on
# AND the graph-answer accuracy issue above is separately addressed.
# The agent as it was before reminders existed. Kept as its own list so a
# number that isn't allowed to use Nudges is served by exactly this.
BASE_TOOLS = [
    search_the_web,
    connect_account,
    career_context,
    connect_linkedin,
    get_recent_emails,
    search_emails,
    draft_send_email,
    confirm_send_email,
    cancel_send_email,
    get_upcoming_events,
    find_people,
    draft_create_event,
    confirm_create_event,
    cancel_create_event,
    draft_update_event,
    confirm_update_event,
    cancel_update_event,
    draft_delete_event,
    confirm_delete_event,
    cancel_delete_event,
    draft_reply_email,
    find_free_slots,
    draft_respond_to_invite,
    confirm_respond_to_invite,
    cancel_respond_to_invite,
    set_timezone,
    about_me,
    search_food,
    get_food_menu,
    add_to_food_cart,
    draft_place_food_order,
    confirm_place_food_order,
    cancel_place_food_order,
    track_my_food_order,
]

# Added only for numbers allowed to use reminders (graph.get_agent_graph).
NUDGE_TOOLS = [manage_nudges]

# Inbox triage (agent/triage, triage_tool.emails_needing_attention) is not
# registered as an agent tool right now - it produced a hallucinated answer
# live (a user asked how to turn it on; nothing tells the model that isn't
# user-controllable, so it invented unrelated Gmail/Outlook settings
# advice). The consumer, DB table and vendored classifier are untouched,
# just not reachable from the agent - re-add emails_needing_attention here
# once that's addressed.
TRIAGE_TOOLS: list = []

ALL_TOOLS = BASE_TOOLS + NUDGE_TOOLS + TRIAGE_TOOLS
