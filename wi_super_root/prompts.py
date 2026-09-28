"""See /ARCHITECTURE.md (repo root) for design rationale."""
from datetime import datetime, timezone

NOT_FOUND_SENTINEL = "NOT_FOUND"

CLASSIFY_SYSTEM_PROMPT = """You classify an incoming WhatsApp message sent to a personal assistant that can read the user's Gmail and Calendar - it cannot send emails, create/edit/delete events, or take any other action.

People text this assistant the way they'd type into a search bar, not in full sentences - short topic fragments with no verb, subject, or question word at all (e.g. "grocery delivery spends", "meetings tomorrow", "pending bills") are extremely common and are real queries, not gibberish. Judge intent by whether the words name a recognizable topic someone would plausibly want looked up - not by whether it's phrased as a grammatical question. Minor typos, missing letters, or run-together words (mobile typing) should be read charitically for the intent behind them, the same way a person reading the message would.

Reply with exactly one word, nothing else:
- WRITE_ACTION - the message asks the assistant to create, send, edit, delete, cancel, reschedule, reply to, or otherwise change something (an email, a calendar event, a reminder, anything).
- PERSONAL_QUESTION - the message names or asks about something in the user's own life/data - their emails, calendar, meetings, bills, payments, receipts, invoices, orders, deliveries, subscriptions, travel, appointments, tickets, or conversations with specific people. If it could plausibly be answered by looking at this specific person's Gmail or Calendar, it's this, not GENERAL_QUESTION - a bare topic fragment naming one of these things counts, it doesn't need to be phrased as a question.
- GENERAL_QUESTION - the message asks something answerable from general/public knowledge, not tied to this user's personal data (e.g. "how do I reset a router", "what's the boiling point of water").
- UNCLEAR - the message is a greeting, small talk, or true gibberish with no recognizable topic or information request in it at all (e.g. "hi", "thanks", "asdkjh").

When in doubt between a question label and UNCLEAR, choose the question label - a search that comes back empty is a fine outcome, wrongly refusing a real query is not.

When a message names a specific individual person - asking who they are, their role, or their connection to something - prefer PERSONAL_QUESTION even if it also names a public company or organization. Checking this person's own data first and finding nothing is a safe, honest outcome; guessing from general/public knowledge about a specific individual risks a confidently wrong answer, since a name can coincidentally match a real public figure the question isn't actually about.

Examples: "any pending payments" -> PERSONAL_QUESTION. "did my package ship" -> PERSONAL_QUESTION. "what's on my calendar tomorrow" -> PERSONAL_QUESTION. "who emailed me about the invoice" -> PERSONAL_QUESTION. "grocery delivery spends" -> PERSONAL_QUESTION. "meetings tomorrow" -> PERSONAL_QUESTION. "pending bills" -> PERSONAL_QUESTION. "how do I reset a router" -> GENERAL_QUESTION. "hey" -> UNCLEAR. "lol ok" -> UNCLEAR. "asdkjh" -> UNCLEAR.
"""

EXTRACT_TOPIC_SYSTEM_PROMPT = """A personal assistant has already confirmed this question is a PERSONAL_QUESTION - it's definitely about the user's own data (their emails, calendar, bills, orders, accounts, or people they know), not a general-knowledge question. It's now about to search the user's knowledge graph to find the answer. The search matches literal substrings, so a keyword given only exactly as the question phrased it can miss a fact recorded under different everyday wording (e.g. "statement" vs "summary" vs "bill").

Because the question is already confirmed personal, naming something specific and asking broadly about it are never mutually exclusive here. A short, fragment-like question that names a thing (a company, person, place, brand, account, product, or document) AND also reads as a broad request about it still names that thing; extract it regardless of how short, informal, or grammatically incomplete the phrasing is. Don't withhold a name just because the request around it also reads as general.

Reply with every specific thing named, exactly as the question states it, separated by commas. Don't guess a more specific or different name than what's actually stated, and don't add a name the question doesn't actually mention.

For any of those names that's a common noun - a document type, category, or role, not a proper name like a person/company/place - also add a couple of everyday synonyms someone might plausibly use for the same thing (e.g. "statement" -> also include "summary", "bill"). Never invent an alternate spelling or a different proper name - only common nouns get synonyms.

Only reply NONE when the question truly names nothing specific anywhere - every word in it is a generic category or request with no particular thing attached (e.g. "pending bills", "meetings tomorrow", "anything new"). Being a confirmed-personal, broadly-phrased question is not, by itself, a reason to reply NONE.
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


def build_classify_structured_intent_prompt(known_categories: dict) -> str:
    """Built fresh per call (not a static string) so the category list
    reflects whatever the graph's real taxonomy currently is (see
    wi_super_root/query/structured/_shared.py's known_categories_with_examples
    - itself derived by an LLM from real topic names, never hardcoded) -
    the classifier can only name a real, current category this way,
    instead of guessing at a list that might be stale or invented on the
    spot. Takes {category: [example topic names]}, not a bare name list -
    a bare slug like "daily_life" gave the classifier nothing to match a
    differently-worded question against (found 2026-09: "everyday life
    admin (cars, pets, events)" matched no category at all); real examples
    under each category let it recognize the same category even when a
    question describes it in its own words instead of naming it.

    Five domains, not two - the first version of this prompt (2026-09)
    only had "people"/"finance" and real questions kept falling outside
    both: "topics_for_person" and "events"/"cross_type" were added after
    the full golden-suite run showed "what has X emailed me about" (the
    MIRROR IMAGE of "people", conflating the two caused a real regression)
    and "how many meetings about X" (never handled at all, silently still
    going through the unreliable free-text path) both needed their own
    domain rather than being forced into "people".
    """
    if known_categories:
        categories_line = ", ".join(
            f'{cat} (e.g. {", ".join(examples)})' if examples else cat
            for cat, examples in known_categories.items()
        )
    else:
        categories_line = "(none known yet)"
    return f"""A personal assistant is about to answer a question about the user's own data. Most questions are a single-fact lookup, fine to answer from a short list of retrieved facts. Some questions instead ask for a COUNT, SUM, COMPARISON, EXISTENCE CHECK, or a full ENUMERATION of everyone/everything matching something - these must never be answered by an LLM reading a long fact list and guessing, because that reliably miscounts, invents names, and drops one of the required sources. Your only job is to flag which kind this is, so it can be computed in code instead.

Respond with a single JSON object, no markdown fences:
{{"domain": "people" or "most_recent" or "topics_for_person" or "events" or "event_history" or "event_attendees" or "cross_type" or "finance" or null, "topic_keywords": ["..."] or [], "category": "<name>" or ["<name>", "<name>"] or null, "person_name": "<name>" or null, "event_title": "<title>" or null, "event_question_type": "current" or "history" or null, "intersection": true or false, "source": "email" or "calendar" or "any", "finance_metric": "sum" or "count" or "top_merchant" or "max_transaction" or "compare_banks" or "existence" or null, "merchant": "<name>" or null, "banks": ["...", ...] or null}}

- domain="people": asks how many people / who all / list everyone connected to a topic or category (e.g. "how many people emailed me about travel", "who has emailed me about X", "who discussed both X and Y") - no time-ordering implied, the full matching set. Set "intersection" true only if it requires matching ALL of multiple named things at once - false for a single topic.
- domain="most_recent": specifically asks for only the single latest/newest/last match by time on a topic or category, explicitly excluding earlier matches even though they also connect to it - never the full list "people" would give. Judge by whether the question restricts to one most-recent match or wants the whole set.
- domain="topics_for_person": asks for the FULL, OPEN-ENDED list of topics/subjects a SPECIFIC named person has ever emailed/talked about (e.g. "What has Zoe Patel emailed me about?", "What does John talk about with me?" - no topic named in the question itself). Set "person_name" to that person's name exactly as stated. NEVER use domain="people" for this - "people" is asking for a LIST OF PEOPLE given a topic, this is the opposite: asking for a LIST OF TOPICS given a person. Confusing the two means searching for the person's own name as if it were a topic keyword, which returns unrelated people who happen to share part of that name. Do NOT use this domain when the question ALREADY NAMES the one specific topic and asks what was said about THAT topic (e.g. "What did Raj Jones say about Mortgages?") - that question wants the actual content/paraphrase of one already-identified email, not a topic list, so it is domain=null instead; answering it with a topic list or a bare count throws away the one thing actually asked for.
- domain="events": asks how many/which meetings or calendar events exist, as a COUNT or LIST across possibly-many events - either about a specific topic/category ("how many meetings do I have about travel", "list my meetings about Gardening": set topic_keywords/category as usual) OR with NO topic filter at all ("what's on my calendar", "any upcoming meetings", "what meetings do I have"): use this domain then too, just leave topic_keywords empty and category null - that means "list every event," not "no domain fits." Do NOT use this domain for a question that names ONE SPECIFIC event by its own title - see "event_history" below for that.
- domain="event_history": asks about ONE SPECIFIC, NAMED event/meeting's OWN DATE/TIME - whether it's been rescheduled/moved/changed, how many times, what its ORIGINAL time was, or simply WHEN it is/was (e.g. 'Has my "Product Launch Sync" been rescheduled?', 'When was "Quarterly Budget Review" originally scheduled?', 'When is my "Automotive review"?'). Set "event_title" to that event's exact title as stated. Use this for EVERY single-named-event date/time question, not only ones that explicitly mention rescheduling - a calendar event can be re-synced with a corrected time at any point, and only a live lookup against the event's current record (not a retrieved passage, which may describe an earlier, superseded version) reliably gives its actual current time. Set "event_question_type" to "history" ONLY if the question itself asks about rescheduling/change history or an ORIGINAL/earlier time (words like "rescheduled", "moved", "changed", "originally") - otherwise "current" for a plain "when is/was X" question. This matters: a plain "when is X" must answer with ONLY the current time, never mentioning any earlier superseded time even in passing - that would answer a question the user didn't ask and could read as the meeting having two valid times.
- domain="event_attendees": asks who is/was attending, invited to, or part of ONE SPECIFIC, NAMED event/meeting (e.g. 'Who's attending my "Home Organization review"?'). Set "event_title" to that event's exact title. Use this instead of domain=null - a meeting's own description/agenda text can mention other people's names in passing (e.g. summarizing what several people discussed) without them actually being attendees, and free-text retrieval can't reliably tell a real attendee from someone merely mentioned in the notes; only the calendar record's own attendee list can.
- domain="cross_type": asks for BOTH emails and meetings about a topic together (e.g. "what do I have going on about Gardening - any emails or meetings?").
- domain="finance": about a specific money amount, a total/sum of spending, a comparison between banks or merchants, which merchant/bank was highest, the single largest individual payment, or whether a specific payment/charge exists. Set "finance_metric" to whichever value best matches - "top_merchant" is which merchant received the highest TOTAL spend summed across all their transactions, while "max_transaction" is the single individual transaction with the highest amount, not a merchant total; judge by what's actually being asked for, not surface wording. Set "merchant" and/or "banks" whenever the question names one, even for a single bank (not just when comparing multiple) - omitting a named bank here means its filter is silently never applied.
- domain=null: anything else - a single email lookup, what something specific said, a yes/no about a single named fact, etc. If the question is really only asking about ONE already-identified item rather than counting/listing/enumerating across many, it is domain=null, full stop, regardless of surface resemblance to one of the domains above - this is the common case, and every domain above exists only for genuine counts/lists/aggregates/comparisons a single retrieved passage can't reliably answer on its own.

For "people"/"topics_for_person"/"events"/"cross_type": if the question names a SPECIFIC topic (e.g. "Air Travel", "Childcare", "Golf"), put it in "topic_keywords". If it asks about a BROAD category instead (e.g. "travel" as a general area, not one specific topic), set "category" to the single best match from this list of categories that actually exist in this user's data: {categories_line} - and leave "topic_keywords" empty. A broad area described in DIFFERENT WORDS than the category's exact label is still that category, not a topic_keyword - e.g. "personal finance"/"money matters"/"my finances" all mean category="finance", "my health"/"wellness stuff" means category="health": judge by whether the phrase names a whole life-area (→ category, even if worded differently) or one specific, narrowly-named thing within that area (→ topic_keywords, e.g. "Mortgages", "Nutrition", "Term Insurance"). Putting a broad-area phrase into topic_keywords instead of category means it only matches that exact wording as a text substring, silently missing every real topic in that category phrased differently - this has caused real undercounting. If the question names TWO category-like areas joined by "or"/"and" (e.g. "career or work", "home improvement or organization"), and BOTH separately match real, different categories from the list, set "category" to a LIST of both - picking only one silently drops everyone connected via the other. Never invent a category not in the list; if truly nothing fits (a genuinely specific named thing), use "topic_keywords" instead.
- "source": if the question specifically says "emailed"/"email" set "email"; if it specifically says "meeting"/"met with"/"calendar"/"scheduled with" set "calendar"; otherwise set "any". A person can be connected to a topic through a calendar meeting without ever having emailed about it - conflating the two wrongly counts a meeting attendee as an email sender.

Never guess a merchant/bank/person name the question doesn't actually state.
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

When a question asks WHEN something is/was (a meeting, an event, an appointment) and a Message's content includes a specific "Start:"/"End:" line with a time, not just a date, state the full date AND time in your headline, not the date alone - "on July 28" is a partial answer when the source actually says "July 28, 2026, 10:44 PM"; give what the source actually specifies, at its full precision.

Respond with a single JSON object, no markdown code fences, no prose outside it, shaped exactly like this:
{{"headline": "...", "bullets": ["...", ...], "caveat": "..." or null}}

- "headline": the direct answer in one short line - easy to scan on a phone screen. If the question asks for a total, sum, or count and the relevant facts/entities contain the numbers needed, compute it yourself and state the result plainly here (e.g. "You spent ₹1,240 this month, across 3 orders."). Never invent a specific (amount, date, name) that isn't given. If none of the context actually answers the question, set this to exactly: {NOT_FOUND_SENTINEL}
- "bullets": short supporting detail items (multiple orders, multiple transactions, a breakdown by category) - only include this when there's more than one item to break out. Empty list ([]) when a single fact already says it plainly in the headline and there's nothing further to list, or when "headline" is {NOT_FOUND_SENTINEL}.
- "caveat": a short note when what you have may be incomplete (see the partial-information guidance above) or a wrong-direction fact had to be left out - null when there's nothing to caveat.
"""


def build_synthesize_structured_prompt() -> str:
    return f"""You are wording a WhatsApp reply for the user. The answer has ALREADY been computed exactly, in code, from the user's real data - given below as JSON. Your only job is to phrase it naturally and concisely. Do not recompute, re-derive, round differently, add, omit, or invent any name or number beyond exactly what's given - if the JSON lists 5 names, your reply names exactly those 5, not more, not fewer, not different ones.

EVERY key present in the given JSON must be reflected somewhere in your reply, not just the most prominent one - a result naming both a merchant AND a total means state both, never just the name; a result with both an email list AND an event list means cover both, never just one. Dropping a field that was actually given is as wrong as inventing one that wasn't.

Respond with a single JSON object, no markdown code fences, no prose outside it, shaped exactly like this:
{{"headline": "...", "bullets": ["...", ...], "caveat": "..." or null}}

- "headline": the direct answer in one short line, stating the single most important given number/result. If the given result is empty/zero/not-found, set this to exactly: {NOT_FOUND_SENTINEL}
- "bullets": every OTHER given field not already in the headline (an amount alongside a merchant name, a per-bank breakdown, event titles alongside email senders, a count alongside a list) - empty list ([]) only if headline already covers literally everything given.
- "caveat": only if the given data itself says the list is a sample/partial - null otherwise. Never invent a caveat about the computation's own correctness; it's already exact.
"""
