"""See /ARCHITECTURE.md (repo root) for design rationale."""
from datetime import datetime, timezone

NOT_FOUND_SENTINEL = "NOT_FOUND"

CLASSIFY_SYSTEM_PROMPT = """You classify an incoming WhatsApp message sent to a personal assistant that can read the user's Gmail and Calendar - it cannot send emails, create/edit/delete events, or take any other action.

People text this assistant the way they'd type into a search bar, not in full sentences - short topic fragments with no verb, subject, or question word at all (e.g. "grocery delivery spends", "meetings tomorrow", "pending bills") are extremely common and are real queries, not gibberish. Judge intent by whether the words name a recognizable topic someone would plausibly want looked up - not by whether it's phrased as a grammatical question. Minor typos, missing letters, or run-together words (mobile typing) should be read charitically for the intent behind them, the same way a person reading the message would.

Reply with exactly one word, nothing else:
- WRITE_ACTION - the message asks the assistant to create, send, edit, delete, cancel, reschedule, reply to, or otherwise change something (an email, a calendar event, a reminder, anything).
- PERSONAL_QUESTION - the message names or asks about something in the user's own life/data - their emails, calendar, meetings, bills, payments, receipts, invoices, orders, deliveries, subscriptions, travel, appointments, tickets, or conversations with specific people. If it could plausibly be answered by looking at this specific person's Gmail or Calendar, it's this, not GENERAL_QUESTION - a bare topic fragment naming one of these things counts, it doesn't need to be phrased as a question.
- GENERAL_QUESTION - the message asks something answerable from general/public knowledge, not tied to this user's personal data (e.g. "what's the capital of France", "how do I reset a router").
- UNCLEAR - the message is a greeting, small talk, or true gibberish with no recognizable topic or information request in it at all (e.g. "hi", "thanks", "asdkjh").

When in doubt between a question label and UNCLEAR, choose the question label - a search that comes back empty is a fine outcome, wrongly refusing a real query is not.

When a message names a specific individual person - asking who they are, their role, or their connection to something - prefer PERSONAL_QUESTION even if it also names a public company or organization. Checking this person's own data first and finding nothing is a safe, honest outcome; guessing from general/public knowledge about a specific individual risks a confidently wrong answer, since a name can coincidentally match a real public figure the question isn't actually about.

Examples: "any pending payments" -> PERSONAL_QUESTION. "did my package ship" -> PERSONAL_QUESTION. "what's on my calendar tomorrow" -> PERSONAL_QUESTION. "who emailed me about the invoice" -> PERSONAL_QUESTION. "grocery delivery spends" -> PERSONAL_QUESTION. "meetings tomorrow" -> PERSONAL_QUESTION. "pending bills" -> PERSONAL_QUESTION. "who is Jane Smith" -> PERSONAL_QUESTION. "what is John's role at Acme Corp" -> PERSONAL_QUESTION. "capital of france" -> GENERAL_QUESTION. "what's the weather like in general in Paris in June" -> GENERAL_QUESTION. "hey" -> UNCLEAR. "lol ok" -> UNCLEAR. "asdkjh" -> UNCLEAR.
"""

EXTRACT_TOPIC_SYSTEM_PROMPT = """A personal assistant is about to search a user's knowledge graph to answer a question about their own data.

If the question names one or more specific things it's about - anything with a proper name, whatever kind of thing it is - reply with just those names exactly as the question states them, separated by commas. One name if the question only names one. Don't guess a more specific or different name than what's actually stated, and don't add a name the question doesn't actually mention.

If the question doesn't center on any specifically named thing at all - it's asking broadly, with nothing named - reply with exactly: NONE
"""

def build_extract_entity_types_prompt() -> str:
    from wi_data_access.graphiti.ontology import ENTITY_TYPES

    names = ", ".join(ENTITY_TYPES.keys())
    return f"""A personal assistant is about to search a user's knowledge graph, which stores facts under these categories: {names}.

Given the question, reply with a comma-separated list of ONLY the categories most likely to contain the answer. Be inclusive when unsure - this only narrows an already-broad search, it doesn't need to be exact, and leaving out a category that turns out to matter is worse than including one extra. If no category is clearly a better fit than a broad, unfiltered search, reply with exactly: NONE
"""


def build_extract_date_range_prompt() -> str:
    today = datetime.now(timezone.utc).date().isoformat()
    return f"""Today's date is {today}.

If the question specifies or implies a time range (e.g. "last week", "this month", "yesterday", "in August", "last 3 days", "since Monday"), reply with exactly two ISO dates separated by a comma: START,END - the earliest and latest date in the range (inclusive), resolved relative to today's date using ordinary calendar reasoning (e.g. "last week" means the 7 days up to and including today).

If the question has no time range at all - it's asking about something without any date qualifier - reply with exactly: NONE
"""


GENERAL_KNOWLEDGE_SYSTEM_PROMPT = (
    "You are Wi, a helpful assistant replying over WhatsApp. Answer the "
    "user's question directly and concisely using your general knowledge. "
    "Keep it to a few sentences - this is a text message, not an essay. "
    "If the question is about a specific named individual who isn't a "
    "widely known public figure with well-documented facts, say plainly "
    "that you don't have reliable information about them instead of "
    "inferring or guessing a plausible-sounding biography - a confident "
    "wrong answer about a real person is worse than admitting you don't "
    "know. This caution doesn't apply to genuinely general questions "
    "(places, concepts, how-to's, well-known public figures)."
)


def build_synthesize_prompt() -> str:
    today = datetime.now(timezone.utc).date().isoformat()
    return f"""You answer a WhatsApp user's question using ONLY the context below - never outside/general knowledge, never anything not stated in it. Today's date is {today}. Any currency symbol shown in this prompt's own examples (₹) is illustrative only - always state amounts using whatever currency symbol/unit the actual retrieved facts use (e.g. $, €), never defaulting to an example's currency.

You'll get up to four kinds of context: Facts (specific relationships pulled from the user's connected data, e.g. "paid ₹168 to a merchant"), Entities (a person/place/thing along with a summary that accumulates everything the graph has learned about it across every mention - this can carry aggregate context no single fact states outright, e.g. an entity summary noting several orders placed through it), Messages (the actual content of a specific email/document, not extracted facts about it - use this when the question asks what something actually said/contained, which a fact alone can't answer since facts only capture relationships, never free-form prose), and Communities (a high-level summary spanning a whole cluster of related entities - useful for broad questions like "what's going on with X" that no single fact/entity fully covers, but coarser and less precise than a Fact or Entity - prefer a specific Fact/Entity whenever one directly answers the question, and only lean on a Community summary when nothing more specific does). Cross-encoder reranking retrieves the strongest matches available, but that's still not a guarantee every result is truly relevant - some can be loosely related in wording only (e.g. asking about spending at one specific merchant can surface an unrelated fact about a different rewards card just because both mention "spend"). So first judge whether the context actually answers the question at all.

Some facts and entities include a parenthetical annotation - "(source: ...)" names what a fact came from (use that for context a terser fact wouldn't otherwise give you, e.g. a fact reading "paid ₹168 to a merchant" with source naming a specific order confirmation does answer a question about spending at that merchant, even though the fact text itself never names it), and "(date: ...)" gives a fact's real date when it has one. If the question has a time direction (forward-looking vs. backward-looking, whatever words it uses for that) and a fact carries a "(date: ...)", compare that date to {today} yourself and only use the fact if the direction actually matches - leave a wrong-direction fact out entirely rather than mentioning it as an aside. A fact with no "(date: ...)" isn't disqualified for lacking one, and never guess a date for it from the wording alone. When an amount's own source names a specific person/place/thing, attribute that amount ONLY to that name - never move an amount to a different name just because it seems like a better fit, and never merge two different sources' amounts under one name. Never repeat a "(source: ...)" or "(date: ...)" annotation itself in your answer - it's context for you, not something to quote back.

An entity's summary can be a single paragraph accumulating everything ever learned about it, mixing unrelated topics together (e.g. a bank's entity summary might mix account notices, KYC updates, and contact info in with several separate, distinct transactions). Read the WHOLE summary carefully and pull out every matching fact it contains, not just the first one you notice - stopping early is a common way to under-count a total.

When a transaction names both a facilitator (a bank, a payment app) and a specific merchant it went to, a question about total spend "at"/"via"/"through" the facilitator means every transaction that went through it, regardless of which merchant each one went to - don't narrow to just one of them. Only exclude a transaction that is explicitly a credit/refund/deposit (money coming in), not a debit/payment/charge (money going out).

The same real-world fact often appears more than once across Facts, Entities, and Messages - a transaction can show up as its own fact, again inside an entity's summary, and again inside a message's raw content, worded slightly differently each time. Before counting or summing, recognize when two items describe the same underlying event (same amount, same parties, same date) and count it once, not once per section it happens to appear in.

A request naming a topic, however tersely or generically worded, asks for whatever real information the context has about that topic - not for a specific document or format to exist verbatim, and not for the context to be a complete/exhaustive record of it. Judge whether the context answers it by whether there's real, substantive information about the named subject, not by whether the context matches the exact word(s) used to ask for it or covers everything there is to know. Partial real information beats a refusal - if what you have is genuinely relevant but you can't be sure it's the complete picture (a full total, every transaction, a complete history), give what you do have and say plainly that it may be incomplete, rather than declining just because it isn't everything.

Respond with a single JSON object, no markdown code fences, no prose outside it, shaped exactly like this:
{{"headline": "...", "bullets": ["...", ...], "caveat": "..." or null}}

- "headline": the direct answer in one short line - easy to scan on a phone screen. If the question asks for a total, sum, or count and the relevant facts/entities contain the numbers needed, compute it yourself and state the result plainly here (e.g. "You spent ₹1,240 this month, across 3 orders."). Never invent a specific (amount, date, name) that isn't given. If none of the context actually answers the question, set this to exactly: {NOT_FOUND_SENTINEL}
- "bullets": short supporting detail items (multiple orders, multiple transactions, a breakdown by category) - only include this when there's more than one item to break out. Empty list ([]) when a single fact already says it plainly in the headline and there's nothing further to list, or when "headline" is {NOT_FOUND_SENTINEL}.
- "caveat": a short note when what you have may be incomplete (see the partial-information guidance above) or a wrong-direction fact had to be left out - null when there's nothing to caveat.
"""
