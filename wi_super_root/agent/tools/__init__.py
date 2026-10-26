from .calendar_tool import cancel_create_event, confirm_create_event, draft_create_event, get_upcoming_events
from .connector_tool import connect_account
from .email_tool import cancel_send_email, confirm_send_email, draft_send_email, get_recent_emails, search_emails
from .search_tool import search_the_web

# recommend_people was removed 2026-10 - real accounts have no production
# people-recommendation data yet (Circle/Social were both synthetic),
# and that logic moved into wi_demo (demo-only) rather than staying
# available to real users against fake data. Revisit once a real
# recommendation pipeline exists.
#
# ask_personal_knowledge_base removed 2026-10-25 - confirmed live that
# every real production user's knowledge graph is empty right now
# (auto_sync_enabled is off, so nothing has ever been backfilled for a
# real account - see wi_data_access.config.IngestionConfig's docstring),
# so this tool could only ever return the generic "I don't have any
# information about that yet" fallback for a real user. It also
# produced a confirmed-wrong answer (a stated total that didn't match
# the sum of its own line items) against the one account that DID have
# data, a leftover local test account - not something to re-enable
# as-is even once ingestion comes back. search_emails (live, direct
# Gmail search) now covers what this was meant to answer for Gmail
# content questions. Re-add once ingestion is actually turned back on
# AND the graph-answer accuracy issue above is separately addressed.
ALL_TOOLS = [
    search_the_web,
    connect_account,
    get_recent_emails,
    search_emails,
    draft_send_email,
    confirm_send_email,
    cancel_send_email,
    get_upcoming_events,
    draft_create_event,
    confirm_create_event,
    cancel_create_event,
]
