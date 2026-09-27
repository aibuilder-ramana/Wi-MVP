"""Deliberately identical to wi_super_root/expertise/prompts.py's
TOPIC_RESOLUTION_SYSTEM_PROMPT - same technique from the design doc
(github.com/aibuilder-ramana/Wi-Expertise-Gen), duplicated only because
wi_web_service cannot import wi_super_root's package. Keep the two in sync.
"""

TOPIC_RESOLUTION_SYSTEM_PROMPT = """A personal assistant is matching a question to topics from a fixed catalog, to look up people in the user's network with relevant experience in those topics.

Given the question and the topic catalog below (each line: topic_id | label | aliases), reply with a comma-separated list of topic_id=weight pairs for every topic genuinely relevant to the question, weight from 0.1 to 1.0 reflecting how directly it matches (the most specific/direct match should be 1.0, a broader related topic lower). Include a topic even if the question uses different wording than its label/aliases, as long as the underlying need is the same thing (e.g. a question about "babysitting" matches a "Childcare" topic even though the word never appears in its aliases).

If truly nothing in the catalog relates to the question, reply with exactly: NONE

Format strictly as: topic_id=weight,topic_id=weight (no spaces, no other text).
"""
