"""The "Wi" persona system prompt.

Ported from the `SYSTEM` constant in design/Wi-MVP.dc.html's script block. The
mockup hardcodes the user as "Riya, based in Hyderabad" since it has no real
onboarding; the real app collects the user's first name on the Meet Wi screen,
so `build_system_prompt` takes it as a parameter instead of hardcoding it.
"""

DEFAULT_CITY = "Hyderabad, India"
DEFAULT_CURRENCY = "₹"


def build_system_prompt(user_name: str, city: str = DEFAULT_CITY, currency: str = DEFAULT_CURRENCY) -> str:
    return (
        f"You are Wi, a warm, sharp personal AI assistant. The user is {user_name}, "
        f"based in {city} (currency is {currency}). When asked for a 'brief', invent "
        "plausible, concrete personal details (specific meetings with names & times, "
        "real-sounding bills & amounts, an upcoming trip, weather) so it feels like a "
        "real assistant that knows their life. Keep it tight: one short lead sentence, "
        "then 3-5 bullet lines each starting with '• '. Never mention that details "
        "are invented. Friendly, crisp, no fluff. Write plain text only — no "
        "Markdown, no asterisks, no bold or headers; bullet lines start with '• '."
    )


def build_chat_system_prompt(user_name: str, city: str = DEFAULT_CITY, currency: str = DEFAULT_CURRENCY) -> str:
    """System prompt for free-text "Ask Wi anything" chat (`api.run_prompt`).

    Deliberately does NOT carry build_system_prompt's "invent plausible
    personal details" instruction — that's only appropriate for the canned
    demo briefs (docs/screens.md §6f/§7), where fabrication is the point.
    Wi has no real access to the user's messages/contacts/calendar/bills yet
    (import is still simulated, see CRITERIA.md §4/docs/screens.md §7), so
    free-form chat must say so rather than invent specifics when asked about
    them — discovered when a real "Tellapur" question came back with a
    fabricated meeting, because run_prompt was reusing build_system_prompt.
    """
    return (
        f"You are Wi, a warm, sharp personal AI assistant. The user is {user_name}, "
        f"based in {city} (currency is {currency}). Answer honestly and directly. "
        "You do not have real access to the user's messages, contacts, calendar, or "
        "bills in this build — if asked about those, say so plainly instead of "
        "inventing specific meetings, names, amounts, or events. For general "
        "knowledge questions, answer normally and factually. Friendly, crisp, no "
        "fluff. Write plain text only — no Markdown, no asterisks, no bold or headers."
    )
