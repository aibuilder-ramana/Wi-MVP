"""Wi Experts chats: a user talks to an expert's AI twin, and to the expert in
person, inside the Wi app. Everything here is behind EXPERT_CHATS_ENABLED (off:
every route is a 404). Never log message text, phones or link tokens.

Modules, by layer:

    rules.py          pure rules: when the twin may answer or stops, ticks, unread
    service.py        open a chat by hand; create and resolve the short chat links
    internal.py       POST /internal/expert-chats/open and /{id}/link (service token)
    links.py          GET /c/{token}: the short link that signs a user in
    router.py         /api/chats: list, thread, send, read, pin, twin switches, arrive
    views.py          read side: list rows, detail, messages (no N+1)
    actions.py        write side: send, delivered/read marks, pins, twin switches
    access.py         who may see a chat (anybody else gets a 404)
    schemas.py        request / response types (the front mirrors them)
    events.py         the Server-Sent Events stream, over Redis pub/sub
    hooks.py          what runs after a message is saved (events, twin)
    twin.py           the expert's AI twin: one reply at a time, mock or live
    consultation.py   the simulated one-to-one consultation (nothing is booked)
    expert_profile.py the expert's public profile for the user of a chat
    wi_agent.py       the chat with the Wi agent (wi-super-root's thread; EXPERT_CHAT_WI_AGENT_ENABLED)
    deps.py           require_chats_enabled

Tables: wi_common/db/models/expert_chat.py. Configuration: EXPERT_CHATS_ENABLED,
EXPERT_TWIN_MODE, EXPERT_TWIN_MODEL, EXPERT_CHAT_LINK_TTL_HOURS, PUBLIC_BASE_URL,
EXPERT_CHAT_WI_AGENT_ENABLED
(see .env.example); the stream and the twin's lock need REDIS_URL.
"""
