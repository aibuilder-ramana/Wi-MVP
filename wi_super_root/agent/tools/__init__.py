from .calendar_tool import (
    cancel_create_event,
    cancel_delete_event,
    cancel_update_event,
    confirm_create_event,
    confirm_delete_event,
    confirm_update_event,
    draft_create_event,
    draft_delete_event,
    draft_update_event,
    get_upcoming_events,
)
from .connector_tool import connect_account
from .email_tool import cancel_send_email, confirm_send_email, draft_send_email, get_recent_emails, search_emails
from .linkedin_tool import career_context, connect_linkedin
from .nudges_tool import manage_nudges
from .personfinder_tool import find_people
from .search_tool import search_the_web
from .triage_tool import emails_needing_attention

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
]

# Added only for numbers allowed to use reminders (graph.get_agent_graph).
NUDGE_TOOLS = [manage_nudges]

# Inbox triage (agent/triage) - also only for allowed numbers while it is
# rolled out; the default agent above stays exactly as it was.
TRIAGE_TOOLS = [emails_needing_attention]

ALL_TOOLS = BASE_TOOLS + NUDGE_TOOLS + TRIAGE_TOOLS
