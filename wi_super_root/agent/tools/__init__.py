from wi_super_root.agent.connections.google_tool import connect_account
from wi_super_root.agent.connections.linkedin_tool import career_context, connect_linkedin
from wi_super_root.agent.tools.answers.get_answer_tool import get_answer
from wi_super_root.agent.tools.food.swiggy_tool import (
    add_to_food_cart,
    draft_place_food_order,
    get_food_menu,
    search_food,
    track_my_food_order,
)
from wi_super_root.agent.tools.google.calendar_tool import (
    draft_create_event,
    draft_delete_event,
    draft_respond_to_invite,
    draft_update_event,
    find_events,
    find_free_slots,
    get_upcoming_events,
)
from wi_super_root.agent.tools.google.email_tool import (
    draft_reply_email,
    draft_send_email,
    get_recent_emails,
    search_emails,
)
from wi_super_root.agent.tools.reminders.reminders_tool import manage_reminders
from wi_super_root.agent.tools.user.about_me_tool import about_me
from wi_super_root.agent.tools.user.memory_tool import forget, remember
from wi_super_root.agent.tools.user.profile_tool import update_profile
from wi_super_root.agent.tools.user.sign_up_tool import sign_up_first

# Tools grouped by folder: user/ (what Wi knows about the user, connecting
# accounts), answers/ (get_answer: web search or Exa research,
# chosen by the criticality score - plain functions, not tools), google/ (Gmail, Calendar),
# reminders/, food/ (Swiggy). The agent sees one flat list.
#
# find_people (wi_personfinder: who in your Gmail/Calendar can help) was
# removed from the agent 2026-11-29; the package and its consumer remain.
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
# number that isn't allowed to use reminders is served by exactly this.
BASE_TOOLS = [
    get_answer,
    connect_account,
    career_context,
    connect_linkedin,
    get_recent_emails,
    search_emails,
    draft_send_email,
    get_upcoming_events,
    find_events,
    draft_create_event,
    draft_update_event,
    draft_delete_event,
    draft_reply_email,
    find_free_slots,
    draft_respond_to_invite,
    update_profile,
    about_me,
    remember,
    forget,
    search_food,
    get_food_menu,
    add_to_food_cart,
    draft_place_food_order,
    track_my_food_order,
]

# Added only for numbers allowed to use reminders (graph.get_agent_graph).
REMINDER_TOOLS = [manage_reminders]

ALL_TOOLS = BASE_TOOLS + REMINDER_TOOLS

# A visitor (a website guest, before signing up): answers only. Anything that
# acts, reads their accounts or keeps something is sign_up_first instead
# (owner, 2026-12-16).
VISITOR_TOOLS = [get_answer, sign_up_first]
