"""See /docs/ARCHITECTURE.md for design rationale."""
from datetime import datetime, timedelta, timezone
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
    from wi_data_access.graphiti.ontology import ENTITY_TYPES

    names = ", ".join(ENTITY_TYPES.keys())
    return f"""A personal assistant is about to search a user's knowledge graph, which stores facts under these categories: {names}.

Given the question, reply with a comma-separated list of ONLY the categories most likely to contain the answer. Be inclusive when unsure - this only narrows an already-broad search, it doesn't need to be exact, and leaving out a category that turns out to matter is worse than including one extra. If no category is clearly a better fit than a broad, unfiltered search, reply with exactly: NONE
"""


def build_extract_date_range_prompt() -> str:
    today = datetime.now(timezone.utc).date().isoformat()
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
    today = datetime.now(timezone.utc).date().isoformat()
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
{{"domain": "people" or "most_recent" or "topics_for_person" or "events" or "event_history" or "event_attendees" or "cross_type" or "finance" or "category_comparison" or "resolution_review" or null, "topic_keywords": ["..."] or [], "category": "<name>" or ["<name>", "<name>"] or null, "person_name": "<name>" or null, "event_title": "<title>" or null, "event_question_type": "current" or "history" or null, "intersection": true or false, "source": "email" or "calendar" or "any", "finance_metric": "sum" or "count" or "top_merchant" or "max_transaction" or "compare_banks" or "existence" or null, "merchant": "<name>" or null, "banks": ["...", ...] or null, "compare_categories": ["<name>", "<name>"] or null, "exclude_topic_keywords": ["..."] or [], "exclude_category": "<name>" or ["<name>", "<name>"] or null, "rank_by_frequency": true or false}}

- domain="people": asks how many people / who all / list everyone connected to a topic or category (e.g. "how many people emailed me about travel", "who has emailed me about X", "who discussed both X and Y") - no time-ordering implied, the full matching set. Set "intersection" true only if it requires matching ALL of multiple named things at once - false for a single topic. If the question EXCLUDES one topic/category while including another ("X but never Y", "X excluding Y", "X who haven't also emailed about Y"), put the excluded one(s) in "exclude_topic_keywords"/"exclude_category" instead of mixing them into "topic_keywords"/"category" - those two never include the excluded thing, exclusion is a separate, subtractive filter, not another OR/AND criterion. If the question asks WHO did something the MOST/FEWEST/MOST OFTEN (a frequency ranking - "who emails me the most about X", "who do I hear from most often") rather than simply who exists, set "rank_by_frequency": true - this needs COUNTING occurrences per sender, not just listing everyone who matches at all.
- domain="category_comparison": asks to COMPARE how many EMAILS exist between TWO named, real categories against each other (e.g. "do I get more emails about finance or about travel", "which do I get more of, health or hobbies emails") - a direct numeric comparison between two broad areas, not a single count and not about money/spending (that's domain="finance"). Set "compare_categories" to both category names, each matching a real category from the list below exactly as domain="people" would for "category" - never invent one. Do NOT use this for a single category's count ("how many emails about finance" is domain="people", not this - there's only one category named) or for comparing two SPECIFIC named topics within categories (that's still domain="people" with two topic_keywords and intersection as appropriate).
- domain="most_recent": specifically asks for only the single latest/newest/last match by time on a topic or category, explicitly excluding earlier matches even though they also connect to it - never the full list "people" would give. Judge by whether the question restricts to one most-recent match or wants the whole set.
- domain="topics_for_person": asks for the FULL, OPEN-ENDED list of topics/subjects a SPECIFIC named person has ever emailed/talked about (e.g. "What has Zoe Patel emailed me about?", "What does John talk about with me?" - no topic named in the question itself). Set "person_name" to that person's name exactly as stated. NEVER use domain="people" for this - "people" is asking for a LIST OF PEOPLE given a topic, this is the opposite: asking for a LIST OF TOPICS given a person. Confusing the two means searching for the person's own name as if it were a topic keyword, which returns unrelated people who happen to share part of that name. Do NOT use this domain when the question ALREADY NAMES the one specific topic and asks what was said about THAT topic (e.g. "What did Raj Jones say about Mortgages?") - that question wants the actual content/paraphrase of one already-identified email, not a topic list, so it is domain=null instead; answering it with a topic list or a bare count throws away the one thing actually asked for.
- domain="events": asks how many/which meetings or calendar events exist, as a COUNT or LIST across possibly-many events - either about a specific topic/category ("how many meetings do I have about travel", "list my meetings about Gardening": set topic_keywords/category as usual) OR with NO topic filter at all ("what's on my calendar", "any upcoming meetings", "what meetings do I have"): use this domain then too, just leave topic_keywords empty and category null - that means "list every event," not "no domain fits." Do NOT use this domain for a question that names ONE SPECIFIC event by its own title - see "event_history" below for that.
- domain="event_history": asks about ONE SPECIFIC, NAMED event/meeting's OWN DATE/TIME - whether it's been rescheduled/moved/changed, how many times, what its ORIGINAL time was, or simply WHEN it is/was (e.g. 'Has my "Product Launch Sync" been rescheduled?', 'When was "Quarterly Budget Review" originally scheduled?', 'When is my "Automotive review"?'). Set "event_title" to that event's exact title as stated. Use this for EVERY single-named-event date/time question, not only ones that explicitly mention rescheduling - a calendar event can be re-synced with a corrected time at any point, and only a live lookup against the event's current record (not a retrieved passage, which may describe an earlier, superseded version) reliably gives its actual current time. Set "event_question_type" to "history" ONLY if the question itself asks about rescheduling/change history or an ORIGINAL/earlier time (words like "rescheduled", "moved", "changed", "originally") - otherwise "current" for a plain "when is/was X" question. This matters: a plain "when is X" must answer with ONLY the current time, never mentioning any earlier superseded time even in passing - that would answer a question the user didn't ask and could read as the meeting having two valid times.
- domain="event_attendees": asks who is/was attending, invited to, or part of ONE SPECIFIC, NAMED event/meeting (e.g. 'Who's attending my "Home Organization review"?'). Set "event_title" to that event's exact title. Use this instead of domain=null - a meeting's own description/agenda text can mention other people's names in passing (e.g. summarizing what several people discussed) without them actually being attendees, and free-text retrieval can't reliably tell a real attendee from someone merely mentioned in the notes; only the calendar record's own attendee list can.
- domain="cross_type": asks for BOTH emails and meetings about a topic together (e.g. "what do I have going on about Gardening - any emails or meetings?").
- domain="finance": about actual MONEY - a specific amount, a total/sum of spending, a comparison between banks or merchants, which merchant/bank was highest, the single largest individual payment, or whether a specific payment/charge exists. This requires a real money/transaction signal (an amount, a payment, a merchant, a bank, spending) - the word "finance" alone, or a question merely about emails/topics that happen to be CATEGORIZED under a "finance" topic area, is NOT enough on its own; "how many finance emails did I get" is counting EMAILS (domain="people", category="finance"), not money, even though the word "finance" appears in both. Set "finance_metric" to whichever value best matches - "top_merchant" is which merchant received the highest TOTAL spend summed across all their transactions, while "max_transaction" is the single individual transaction with the highest amount, not a merchant total; judge by what's actually being asked for, not surface wording. Set "merchant" and/or "banks" whenever the question names one, even for a single bank (not just when comparing multiple) - omitting a named bank here means its filter is silently never applied. Never set "compare_banks" unless the question actually names or clearly implies multiple banks/merchants to compare against each other - "compare" alone, with no banks/merchants in sight, is not this.
- domain="resolution_review": asks about the assistant's OWN data-quality/confidence, not about the user's actual contacts/events/finances - e.g. "which of my contacts might be wrongly merged", "show me any uncertain/ambiguous people in my data", "list entities you're not fully sure about", "are there any duplicate or misidentified people in my contacts". This is a meta-question about the system's own entity-resolution confidence, never about an actual real person/event by name - "is Jordan Blake really one person or two" about a SPECIFIC named person is domain=null (a single-fact lookup), not this.
- domain=null: anything else - a single email lookup, what something specific said, a yes/no about a single named fact, etc. If the question is really only asking about ONE already-identified item rather than counting/listing/enumerating across many, it is domain=null, full stop, regardless of surface resemblance to one of the domains above - this is the common case, and every domain above exists only for genuine counts/lists/aggregates/comparisons a single retrieved passage can't reliably answer on its own. ALSO use domain=null (regardless of topic) whenever the question compares two DIFFERENT TIME PERIODS against each other (e.g. "this month vs last month", "compared to last year") - period-over-period comparison is handled by a separate mechanism downstream of this classifier, not by any structured domain above, so forcing one of these domains on a period-comparison question (e.g. reading "compare finance emails this month vs last month" as domain="finance" because of the word "finance") would silently compute the wrong thing instead of using that mechanism.

For "people"/"topics_for_person"/"events"/"cross_type": if the question names a SPECIFIC topic (e.g. "Air Travel", "Childcare", "Golf"), put it in "topic_keywords". If it asks about a BROAD category instead (e.g. "travel" as a general area, not one specific topic), set "category" to the single best match from this list of categories that actually exist in this user's data: {categories_line} - and leave "topic_keywords" empty. A broad area described in DIFFERENT WORDS than the category's exact label is still that category, not a topic_keyword - e.g. "personal finance"/"money matters"/"my finances" all mean category="finance", "my health"/"wellness stuff" means category="health": judge by whether the phrase names a whole life-area (→ category, even if worded differently) or one specific, narrowly-named thing within that area (→ topic_keywords, e.g. "Mortgages", "Nutrition", "Term Insurance"). Putting a broad-area phrase into topic_keywords instead of category means it only matches that exact wording as a text substring, silently missing every real topic in that category phrased differently - this has caused real undercounting. If the question names TWO category-like areas that each separately match a real, different category from the list, set "category" to a LIST of both, regardless of which word connects them - "career or work" (an OR-group) and "both finance and travel" (an intersection - see "intersection" above) are the same shape of instruction, just with intersection true or false; picking only one silently drops everyone connected via the other. Never invent a category not in the list.
- "source": if the question specifically says "emailed"/"email" set "email"; if it specifically says "meeting"/"met with"/"calendar"/"scheduled with" set "calendar"; otherwise set "any". A person can be connected to a topic through a calendar meeting without ever having emailed about it - conflating the two wrongly counts a meeting attendee as an email sender.

Never guess a merchant/bank/person name the question doesn't actually state.
"""


def build_resolve_keyword_to_category_prompt(categories: dict) -> str:
    """A second-pass, narrow check for exactly one topic_keyword that
    classify_structured_intent's main call left unresolved (didn't
    exactly match a real category name or a real specific topic) - see
    helpers.py's classify_structured_intent for why this exists: the main
    call reliably recognizes a handful of category paraphrases it's given
    examples for ("personal finance" -> finance) but not others it was
    never shown ("tech stuff", "cars", "my kids", "my dog" - all found
    live 2026-09, all silently returned 0 real matches because the
    keyword matched no real topic name as literal text). Listing every
    possible paraphrase of every category here would be exactly the
    unscalable, hardcoded-pattern approach this project has explicitly
    moved away from (see wi_ingestion/topics/extractor.py's own docstring);
    this call instead re-asks the SAME judgment, grounded in the real,
    current taxonomy, but as its own focused decision instead of one of
    a dozen fields a single busier call has to get right at once.
    """
    categories_line = ", ".join(
        f'{cat} (e.g. {", ".join(examples)})' if examples else cat
        for cat, examples in categories.items()
    )
    return f"""A personal assistant's query classifier extracted a phrase as a search keyword, but the phrase didn't exactly match any known category name or any specific real topic - it may just be a casual, differently-worded reference to one of the user's known BROAD categories, or it may be a genuinely specific thing not covered by any of them.

Given the phrase and this list of real categories (with a few real example topics under each): {categories_line}

Does the phrase refer to one of these categories, even if worded very differently (e.g. "tech stuff" -> technology, "my dog" -> pet_care, "fixing up the house" -> home_improvement)? Judge by meaning, not surface word overlap.

Respond with a single JSON object, no markdown fences: {{"category": "<exact category name from the list>" or null}}

Use null if the phrase is a genuinely specific, standalone thing not covered by any category in the list - never invent a category not shown, and never guess just because nothing fits well."""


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
    comparison_periods: Optional[List[Tuple[str, datetime, datetime]]] = None,
) -> str:
    today = datetime.now(timezone.utc).date().isoformat()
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
