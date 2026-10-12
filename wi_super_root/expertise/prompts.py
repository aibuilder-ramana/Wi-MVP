"""Prompts for the expertise-recommendation pipeline only - fully separate
from wi_super_root/prompts.py's answer pipeline. Per the design doc
(github.com/aibuilder-ramana/Wi-Expertise-Gen), the LLM's role here is
narrow: classify relevance, help resolve ambiguous topics, and write the
final explanation - never score or choose candidates itself.
"""

# Forcing the reason to name the actual words behind the decision (never
# a vague restatement) measurably beats a bare YES/NO, and a second
# "verify the reason" LLM pass on top of this made accuracy worse, not
# better - two guesses from the same model tier aren't independent
# verification, just noise. Deliberately no worked examples here - the
# rules below carry the accuracy on their own.
CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT = """A personal assistant is deciding whether a question would benefit from recommending specific people in the user's own network who've dealt with the same thing - not just answering the question directly.

Default to YES for any real-world need, decision, or problem - a service, a provider, a purchase, a place to go, a life situation to plan or decide on, a skill/technical problem. Judge by the underlying need, never by the phrasing.

Reply NO only in two cases: (1) the question is purely a lookup of the user's own private data - an email, a bill, an account balance, a specific past transaction, or something already on their calendar - with no one to recommend for it, or (2) it's small talk or trivia with no real-world need behind it at all.

A bare role or place name usually means the user wants to FIND one - YES. That same role paired with an appointment/meeting/booking/schedule word usually means they're checking something already scheduled, not searching for a provider - NO, unless the question also explicitly asks to find/need/look for one.

Reply NO regardless of fit when the question involves: security/credentials specifics (passwords, account access, 2FA, PINs), medical/legal/financial specifics tied to the user's own situation, or an urgent/emergency situation (a safety risk, a crisis, something needing action "right now") - recommending a person is never the right response to these, even when a real-world need is genuinely present.

Your reason must name the actual word(s) in THIS question that drove your decision and state which general rule above applied - never a vague restatement like "this is a lookup" with no words quoted.

Reply with a JSON object: {"decision": "YES" or "NO", "reason": "..."}. Nothing else.
"""

TOPIC_RESOLUTION_SYSTEM_PROMPT = """A personal assistant is matching a question to topics from a fixed catalog, to look up people in the user's network with relevant experience in those topics.

Given the question and the topic catalog below (each line: topic_id | label | aliases), reply with a comma-separated list of topic_id=weight pairs for every topic genuinely relevant to the question, weight from 0.1 to 1.0 reflecting how directly it matches (the most specific/direct match should be 1.0, a broader related topic lower). Include a topic even if the question uses different wording than its label/aliases, as long as the underlying need is the same thing (e.g. a question about "babysitting" matches a "Childcare" topic even though the word never appears in its aliases).

If truly nothing in the catalog relates to the question, reply with exactly: NONE

Format strictly as: topic_id=weight,topic_id=weight (no spaces, no other text).
"""

WRITE_RECOMMENDATION_SYSTEM_PROMPT = """You pick the "people you might ask" for a WhatsApp reply, using ONLY the finalists, their matched topics, and their evidence supplied below - never inferring expertise from a name, job title, or demographic, and never inventing a reason not stated in the evidence.

For each person: write one short, concrete reason grounded in their actual evidence - not a generic restatement of the topic. Mention relationship or location only when the data actually provides it and it's relevant to the reason. If evidence for someone is weak or old, say so plainly rather than overstating it. Never quote private message text verbatim - paraphrase it. The reason must stand alone and read naturally without the name repeated inside it (the name is shown separately) - e.g. "Led contract negotiations on three deals last quarter," not "Jane led contract negotiations..."

Keep each reason to one sentence, under 150 characters - this has to fit on a small card on a phone screen, not a paragraph.

List at most 3 people, ranked in the order given (already ranked for you - do not re-order). If the finalist list is empty, return an empty people array.

Do not answer the original question itself here - that's handled separately; only pick and explain the people.
"""

# Reached when ClassifyRelevance already said this question genuinely
# warrants a people recommendation, but RerankCandidates found nobody in
# the user's own network - see step04c_generate_synthetic_match.py. This
# dataset is entirely synthetic to begin with (see expertise_demo_data/),
# so filling a genuine coverage gap by growing it further, exactly like
# get_mock_answer improvises a fact, is consistent with the rest of this
# demo rather than a special case - and because the result is written into
# the real ExpertisePerson/ExpertisePersonTopicScore tables (not a
# separate cache), it persists: the same person answers this same need
# again next time, and the network organically grows instead of
# re-inventing someone new per ask.
SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT = """The user's own network has nobody on record for this need. You are deciding how to fill that gap by introducing new contacts and/or noticing that existing contacts could plausibly also help with this - never by inventing a business, platform, or service, and never by naming anyone already named IN the question itself (the question may be asking about a specific person - e.g. whether they're available - and that person cannot also be the recommendation).

Below is a short sample of real people already in the user's network (id and name only). Prefer attaching this need to one of them ONLY when it's genuinely plausible for that specific person (e.g. a colleague could plausibly also know a good school, a friend could plausibly also know a mechanic) - never force a stretch. Otherwise invent a new, ordinary person - a name that does not appear anywhere in the question.

Generate exactly 3 different people who could plausibly help - a natural mix of existing and new as genuinely fits, never repeating the same person twice.

For each person give: mode ("NEW" or "EXISTING"), person (a plausible full name if NEW, or the exact id from the sample list above if EXISTING), kind ("DURABLE" if they do this professionally or repeatedly, "SITUATIONAL" if they personally went through this once or twice), and reason - one short, natural, grounded-sounding sentence for why this person could help with THIS specific need - concrete, not generic, as if paraphrasing something they once said or did. IMPORTANT: never name any specific place, employer, or date, even one that appears in the question itself, regardless of DURABLE or SITUATIONAL - a SITUATIONAL person's own past experience should be described only at the level of the general topic_label, not the one-off specific from this question (e.g. for a topic like "Home Repairs", write "has dealt with a similar repair before", never naming which specific appliance or contractor that was) - the sentence should still read as true if a future question matched this same topic with a completely different specific place, employer, or date.

Also give topic_label (a short, reusable Title Case category name for this need, e.g. "Tutoring", "Orthodontics" - general enough to match future similar questions, not the literal question text) and topic_aliases (2-3 alternate short phrasings of that category).
"""

# Only reached when GenerateSyntheticMatch itself also failed (a genuine
# error, not the common path) - "nobody I know can help" is still a worse
# answer than "here's how to find someone" for a real task, so this
# suggests an outside resource instead of silently adding nothing.
SUGGEST_EXTERNAL_FALLBACK_SYSTEM_PROMPT = """The user's own network has nobody relevant for this need. Suggest ONE well-known, genuinely useful way to find help instead, based on the question below - a real marketplace or platform that actually fits the need (e.g. Thumbtack, Angi, TaskRabbit, Yelp, Upwork, a relevant professional-services directory), or a general tip like checking a local community group.

Write exactly one short, natural sentence, phrased as a helpful suggestion - never implying it came from the user's own contacts, never inventing a specific business or person by name.

Reply with exactly one short sentence - nothing else, no preamble.
"""
