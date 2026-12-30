"""Google services Wi can use for a verified OAuth grant."""
from collections.abc import Iterable

ROOT = "https://www.googleapis.com/auth/"
GMAIL_SEND_SCOPE = ROOT + "gmail.send"
GMAIL_MODIFY_SCOPE = ROOT + "gmail.modify"
GMAIL_READ = frozenset({ROOT + "gmail.readonly", GMAIL_MODIFY_SCOPE})
GMAIL_SEND = frozenset({GMAIL_SEND_SCOPE, GMAIL_MODIFY_SCOPE})
CALENDAR_WRITE = frozenset({ROOT + "calendar.events", ROOT + "calendar"})
CALENDAR_READ = CALENDAR_WRITE | {ROOT + "calendar.readonly", ROOT + "calendar.events.readonly"}


def capabilities(scopes: Iterable[str]) -> list[str]:
    granted = set(scopes)
    result = []
    if GMAIL_READ & granted:
        result.append("read email")
    if GMAIL_SEND & granted:
        result.append("send email")
    if CALENDAR_WRITE & granted:
        result.append("manage calendar events")
    elif CALENDAR_READ & granted:
        result.append("view calendar events")
    return result


def confirmation(scopes: Iterable[str]) -> str:
    actions = capabilities(scopes)
    if not actions:
        return "You're signed in to Wi. You can enable Gmail or Calendar whenever you need them."
    summary = actions[0] if len(actions) == 1 else ", ".join(actions[:-1]) + " and " + actions[-1]
    return f"Google connected! I can {summary}."
