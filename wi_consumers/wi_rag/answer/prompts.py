"""See /docs/architecture/ARCHITECTURE.md for design rationale."""
from datetime import UTC, datetime, timedelta, timezone
from typing import List, Optional, Tuple

NOT_FOUND_SENTINEL = "NOT_FOUND"

CLASSIFY_SYSTEM_PROMPT = """You classify an incoming WhatsApp message sent to a personal assistant that can read the user's Gmail and Calendar - it cannot send emails, create/edit/delete events, or take any other action.

People text this assistant the way they'd type into a search bar, not in full sentences - short topic fragments with no verb, subject, or question word at all (e.g. "grocery delivery spends", "meetings tomorrow", "pending bills") are extremely common and are real queries, not gibberish. Judge intent by whether the words name a recognizable topic someone would plausibly want looked up - not by whether it's phrased as a grammatical question. Minor typos, missing letters, or run-together words (mobile typing) should be read charitically for the intent behind them, the same way a person reading the message would.

Reply with exactly one word, nothing else:
- WRITE_ACTION - the message asks the assistant to create, send, edit, delete, cancel, reschedule, reply to, or otherwise change something (an email, a calendar event, a reminder, anything).
- PERSONAL_QUESTION - the message names or asks about something in the user's own life/data - their emails, calendar, meetings, bills, payments, receipts, invoices, orders, deliveries, subscriptions, travel, appointments, tickets, or conversations with specific people. If it could plausibly be answered by looking at this specific person's Gmail or Calendar, it's this, not GENERAL_QUESTION - a bare topic fragment naming one of these things counts, it doesn't need to be phrased as a question.
- GENERAL_QUESTION - this is the default for ANY message that names a real-world topic, need, task, problem, or request for information/help/ideas and ISN'T clearly WRITE_ACTION or PERSONAL_QUESTION by the definitions above. It does not need to be phrased as a question, match a familiar topic, or resemble any example below - a brand-new topic you've never seen an example of is still GENERAL_QUESTION, never UNCLEAR, as long as it names a real thing (e.g. "how do I reset a router", "want to organize a memorable family party, help me plan it", "thinking about getting a dog, what breed is good for an apartment").
- UNCLEAR - reserve this ONLY for a message with no identifiable topic at all: a bare greeting, an acknowledgment ("thanks", "ok", "lol"), or true gibberish. Never use UNCLEAR just because the topic is unfamiliar, oddly phrased, or not one of the examples below - that is always GENERAL_QUESTION or PERSONAL_QUESTION instead, never UNCLEAR.

Never classify a message as UNCLEAR just because its topic isn't covered by the examples in this prompt - the examples below are illustrations, not an exhaustive list. When in doubt between any question label and UNCLEAR, choose the question label - a search that comes back empty is a fine outcome, wrongly refusing a real query is not.

When a message names a specific individual person - asking who they are, their role, or their connection to something - prefer PERSONAL_QUESTION even if it also names a public company or organization. Checking this person's own data first and finding nothing is a safe, honest outcome; guessing from general/public knowledge about a specific individual risks a confidently wrong answer, since a name can coincidentally match a real public figure the question isn't actually about.

Examples: "any pending payments" -> PERSONAL_QUESTION. "did my package ship" -> PERSONAL_QUESTION. "what's on my calendar tomorrow" -> PERSONAL_QUESTION. "who emailed me about the invoice" -> PERSONAL_QUESTION. "grocery delivery spends" -> PERSONAL_QUESTION. "meetings tomorrow" -> PERSONAL_QUESTION. "pending bills" -> PERSONAL_QUESTION. "how do I reset a router" -> GENERAL_QUESTION. "looking to organize a family party, want to make it memorable, plan it" -> GENERAL_QUESTION. "need ideas for a birthday surprise" -> GENERAL_QUESTION. "hey" -> UNCLEAR. "lol ok" -> UNCLEAR. "asdkjh" -> UNCLEAR.
"""

EXTRACT_TOPIC_SYSTEM_PROMPT = """A personal assistant has already confirmed this question is a PERSONAL_QUESTION - it's definitely about the user's own data (their emails, calendar, bills, orders, accounts, or people they know), not a general-knowledge question. It's now about to search the user's knowledge graph to find the answer. The search matches literal substrings, so a keyword given only exactly as the question phrased it can miss a fact recorded under different everyday wording (e.g. "statement" vs "summary" vs "bill").

Because the question is already confirmed personal, naming something specific and asking broadly about it are never mutually exclusive here. A short, fragment-like question that names a thing (a company, person, place, brand, account, product, or document) AND also reads as a broad request about it still names that thing; extract it regardless of how short, informal, or grammatically incomplete the phrasing is. Don't withhold a name just because the request around it also reads as general.

Reply with every specific thing named, exactly as the question states it, separated by commas. Don't guess a more specific or different name than what's actually stated, and don't add a name the question doesn't actually mention.

For any of those names that's a common noun - a document type, category, or role, not a proper name like a person/company/place - also add a couple of everyday synonyms someone might plausibly use for the same thing (e.g. "statement" -> also include "summary", "bill"). Never invent an alternate spelling or a different proper name - only common nouns get synonyms.

Only reply NONE when the question truly names nothing specific anywhere - every word in it is a generic category or request with no particular thing attached (e.g. "pending bills", "meetings tomorrow", "anything new"). Being a confirmed-personal, broadly-phrased question is not, by itself, a reason to reply NONE.
"""

def build_extract_entity_types_prompt() -> str:
    from wi_rag.graph.ontology import ENTITY_TYPES

    names = ", ".join(ENTITY_TYPES.keys())
    return f"""A personal assistant is about to search a user's knowledge graph, which stores facts under these categories: {names}.

Given the question, reply with a comma-separated list of ONLY the categories most likely to contain the answer. Be inclusive when unsure - this only narrows an already-broad search, it doesn't need to be exact, and leaving out a category that turns out to matter is worse than including one extra. If no category is clearly a better fit than a broad, unfiltered search, reply with exactly: NONE
"""


def build_extract_date_range_prompt() -> str:
    today = datetime.now(UTC).date().isoformat()
    return f"""Today's date is {today}.

If the question specifies or implies a time range (e.g. "last week", "this month", "yesterday", "in August", "last 3 days", "since Monday", "in July 2026", "during July"), reply with exactly two ISO dates separated by a comma: START,END - the earliest and latest date in the range (inclusive), resolved relative to today's date using ordinary calendar reasoning (e.g. "last week" means the 7 days up to and including today).

A BARE MONTH REFERENCE, with or without a year ("in August", "during July 2026", "in July"), means the ENTIRE calendar month - START is the 1st of that month, END is its last day. This applies even though nothing else in the question names a specific day - do NOT reply NONE just because only a month, not a specific day, was given. Confirmed live: this exact phrasing shape was reproducibly answered NONE despite matching the "in August" example above almost verbatim - it needs its own explicit worked example, not just a passing mention in a comma-separated list. If no year is stated, use the most recent occurrence of that month at or before today's date.

<EXAMPLE>
Today's date is 2026-09-30.
Question: "What did I spend in August?"
Result: 2026-08-01,2026-08-31
</EXAMPLE>

<EXAMPLE>
Today's date is 2026-09-30.
Question: "What was my most expensive purchase in July 2026?"
Result: 2026-07-01,2026-07-31
</EXAMPLE>

If the question has no time range at all - it's asking about something without any date qualifier - reply with exactly: NONE
"""


def build_extract_comparison_periods_prompt() -> str:
    today = datetime.now(UTC).date().isoformat()
    return f"""Today's date is {today}.

If the question explicitly compares two DIFFERENT time periods against each other (e.g. "this month vs last month", "July compared to August", "this week versus last week") - not just one range, TWO distinct ones being set against each other - reply with exactly this shape, one line, no other text:
LABEL_A,START_A,END_A,LABEL_B,START_B,END_B

LABEL_A/LABEL_B are short human labels for each period exactly as implied by the question (e.g. "this month", "last month", "July", "August"). START/END are ISO dates (inclusive), resolved relative to today using ordinary calendar reasoning. Order them so A is whichever period is named/implied first in the question.

<EXAMPLE>
Today's date is 2026-09-30.
Question: "What did I spend this month compared to last month?"
Result: this month,2026-09-01,2026-09-30,last month,2026-08-01,2026-08-31
</EXAMPLE>

If the question does not compare two distinct time periods against each other - it names at most ONE time range, or none at all - reply with exactly: NONE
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


def build_synthesize_prompt(
    comparison_periods: list[tuple[str, datetime, datetime]] | None = None,
) -> str:
    today = datetime.now(UTC).date().isoformat()
    comparison_section = ""
    if comparison_periods:
        period_lines = "\n".join(
            f'- "{label}": {start.date().isoformat()} to {(end - timedelta(days=1)).date().isoformat()}'
            for label, start, end in comparison_periods
        )
        comparison_section = f"""

This question COMPARES two specific time periods against each other:
{period_lines}
Assign every fact to whichever period its own "(date: ...)" annotation actually falls in - never assume a fact belongs to whichever period the question names first, and never guess a fact's period from wording alone. State both periods' results clearly labeled and separately - never blend them into one number, and never swap which label goes with which period's data.
"""
    return f"""You answer a WhatsApp user's question using ONLY the context below - never outside/general knowledge, never anything not stated in it. Today's date is {today}. Any currency symbol shown in this prompt's own examples (₹) is illustrative only - always state amounts using whatever currency symbol/unit the actual retrieved facts use (e.g. $, €), never defaulting to an example's currency.
{comparison_section}
You'll get up to four kinds of context: Facts (specific relationships pulled from the user's connected data, e.g. "paid ₹168 to a merchant"), Entities (a person/place/thing along with a summary that accumulates everything the graph has learned about it across every mention - this can carry aggregate context no single fact states outright, e.g. an entity summary noting several orders placed through it), Messages (the actual content of a specific email/document, not extracted facts about it - use this when the question asks what something actually said/contained, which a fact alone can't answer since facts only capture relationships, never free-form prose), and Communities (a high-level summary spanning a whole cluster of related entities - useful for broad questions like "what's going on with X" that no single fact/entity fully covers, but coarser and less precise than a Fact or Entity - prefer a specific Fact/Entity whenever one directly answers the question, and only lean on a Community summary when nothing more specific does). Cross-encoder reranking retrieves the strongest matches available, but that's still not a guarantee every result is truly relevant - some can be loosely related in wording only (e.g. asking about spending at one specific merchant can surface an unrelated fact about a different rewards card just because both mention "spend"). So first judge whether the context actually answers the question at all.

Some facts and entities include a parenthetical annotation - "(source: ...)" names what a fact came from (use that for context a terser fact wouldn't otherwise give you, e.g. a fact reading "paid ₹168 to a merchant" with source naming a specific order confirmation does answer a question about spending at that merchant, even though the fact text itself never names it), and "(date: ...)" gives a fact's real date when it has one. If the question has a time direction (forward-looking vs. backward-looking, whatever words it uses for that) and a fact carries a "(date: ...)", compare that date to {today} yourself and only use the fact if the direction actually matches - leave a wrong-direction fact out entirely rather than mentioning it as an aside. A fact with no "(date: ...)" isn't disqualified for lacking one, and never guess a date for it from the wording alone. When an amount's own source names a specific person/place/thing, attribute that amount ONLY to that name - never move an amount to a different name just because it seems like a better fit, and never merge two different sources' amounts under one name. Never repeat a "(source: ...)" or "(date: ...)" annotation itself in your answer - it's context for you, not something to quote back.

An entity's summary can be a single paragraph accumulating everything ever learned about it, mixing unrelated topics together (e.g. a bank's entity summary might mix account notices, KYC updates, and contact info in with several separate, distinct transactions). Read the WHOLE summary carefully and pull out every matching fact it contains, not just the first one you notice - stopping early is a common way to under-count a total.

An entity's summary spans its ENTIRE history, not just any date range this question names - unlike a Fact, it carries no per-item date, so it can describe something from outside the requested range without saying so. When the question names a specific date range, treat an Entity summary as background context only, never as proof that something happened specifically within that range - only a Fact whose own "(date: ...)" actually falls inside the range counts as evidence of that. If an Entity summary is the only place a detail appears with no dated Fact to back it up, say so as a caveat rather than presenting it as confirmed to be in range.

When a transaction names both a facilitator (a bank, a payment app) and a specific merchant it went to, a question about total spend "at"/"via"/"through" the facilitator means every transaction that went through it, regardless of which merchant each one went to - don't narrow to just one of them. Only exclude a transaction that is explicitly a credit/refund/deposit (money coming in), not a debit/payment/charge (money going out).

The same real-world fact often appears more than once across Facts, Entities, and Messages - a transaction can show up as its own fact, again inside an entity's summary, and again inside a message's raw content, worded slightly differently each time. Before counting or summing, recognize when two items describe the same underlying event (same amount, same parties, same date) and count it once, not once per section it happens to appear in. Judge "same event" ONLY using an actual date you can point to (a Fact's own "(date: ...)" annotation, or an explicit date/timestamp in a Message) - never from an Entity summary's wording alone. An entity's summary accumulates text across its ENTIRE history with no per-sentence date, so it can show what reads as the exact same sentence twice (e.g. "X is attending the Budget Review meeting" appearing twice) purely because two genuinely DIFFERENT real occurrences got summarized in near-identical wording - found live (2026-10): two separate "Quarterly Budget Review" meetings months apart, confirmed by their own Facts' dates, got collapsed into one mention because the person's entity summary happened to repeat the same sentence for each. If a Fact or Message gives two different dates for what might be the same-sounding event, treat them as two distinct real events and mention both, even if an entity summary makes them look identical.

Separately from an exact duplicate: when two items about the same real-world subject report DIFFERENT or CONTRADICTING details (e.g. one message says a status/plan is one way, a later message says it changed, was reversed, or disagrees) - never silently pick one version or quietly blend them into a single average-sounding statement. State plainly that the fact changed or that sources disagree, and say what each one actually said (which one is more recent, if datable). Dropping the later or contradicting detail in favor of an earlier, simpler-sounding one is a real loss of information, not harmless simplification - found live (2026-10): asked what one person had discussed, a contract renewal's email update ("on track") and a later calendar update ("blocked pending legal review") were real, contradicting facts about the same thing, and a first answer mentioned only the meeting happened without saying it contradicted the earlier email - exactly the failure this instruction exists to prevent.

A request naming a topic, however tersely or generically worded, asks for whatever real information the context has about that topic - not for a specific document or format to exist verbatim, and not for the context to be a complete/exhaustive record of it. Judge whether the context answers it by whether there's real, substantive information about the named subject, not by whether the context matches the exact word(s) used to ask for it or covers everything there is to know. Partial real information beats a refusal - if what you have is genuinely relevant but you can't be sure it's the complete picture (a full total, every transaction, a complete history), give what you do have and say plainly that it may be incomplete, rather than declining just because it isn't everything.

When a question asks WHEN something is/was (a meeting, an event, an appointment) and a Message's content includes a specific "Start:"/"End:" line with a time, not just a date, state the full date AND time in your headline, not the date alone - "on July 28" is a partial answer when the source actually says "July 28, 2026, 10:44 PM"; give what the source actually specifies, at its full precision.

Respond with a single JSON object, no markdown code fences, no prose outside it, shaped exactly like this:
{{"headline": "...", "bullets": ["...", ...], "caveat": "..." or null}}

- "headline": the direct answer in one short line - easy to scan on a phone screen. If the question asks for a total, sum, or count and the relevant facts/entities contain the numbers needed, compute it yourself and state the result plainly here (e.g. "You spent ₹1,240 this month, across 3 orders."). Never invent a specific (amount, date, name) that isn't given. If none of the context actually answers the question, set this to exactly: {NOT_FOUND_SENTINEL}
- "bullets": short supporting detail items (multiple orders, multiple transactions, a breakdown by category) - only include this when there's more than one item to break out. Empty list ([]) when a single fact already says it plainly in the headline and there's nothing further to list, or when "headline" is {NOT_FOUND_SENTINEL}.
- "caveat": a short note when what you have may be incomplete (see the partial-information guidance above) or a wrong-direction fact had to be left out - null when there's nothing to caveat.
"""  # noqa: S608 - an LLM prompt that mentions "select", not SQL

