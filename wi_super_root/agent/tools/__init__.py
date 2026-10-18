from .calendar_tool import cancel_create_event, confirm_create_event, draft_create_event, get_upcoming_events
from .email_tool import cancel_send_email, confirm_send_email, draft_send_email, get_recent_emails
from .people_tool import recommend_people
from .rag_tool import ask_personal_knowledge_base
from .search_tool import search_the_web

ALL_TOOLS = [
    ask_personal_knowledge_base,
    search_the_web,
    recommend_people,
    get_recent_emails,
    draft_send_email,
    confirm_send_email,
    cancel_send_email,
    get_upcoming_events,
    draft_create_event,
    confirm_create_event,
    cancel_create_event,
]
