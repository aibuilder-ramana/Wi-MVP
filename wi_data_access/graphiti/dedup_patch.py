"""Patches graphiti_core's node-deduplication prompt to actually use the
`email` attribute it already has access to.

Root cause (confirmed 2026-09 by reading graphiti_core's source, not
assumed): two different real people who happen to share an exact display
name (e.g. two different "Olivia Lewis"es) get merged into one graph
node. `resolve_extracted_nodes` in
graphiti_core/utils/maintenance/node_operations.py DOES already spread
each candidate's full `attributes` dict (including our Person.email)
into the context sent to the dedup LLM (`**candidate.attributes` at line
~520) - the email is right there. The prompt's own instructions
(graphiti_core/prompts/dedupe_nodes.py's `nodes()`) just never tell the
model to use it: the only stated criterion is whether names/summaries
describe "the same real-world object or concept," so two same-named
people merge by default.

This is not our code, so the fix has to be a monkey-patch rather than an
edit - graphiti_core is a regular (non-editable) dependency. Chosen over
a full graph-surgery "detect and split already-merged nodes" tool because
it only changes prompt TEXT (an instruction), never touches stored graph
data, and is trivially reversible (delete this file, remove the one
import in __init__.py) - much lower risk than mutating existing nodes/
edges. It prevents the bug going forward; it does not un-merge people
already merged before this patch was applied (see
known_issue_graphiti_name_merge.md in memory for that separate,
higher-risk problem, left alone per explicit user decision).

This is a byte-for-byte copy of graphiti_core.prompts.dedupe_nodes.nodes()
(the function actually invoked by resolve_extracted_nodes - not the
similarly-named singular `node()`, which is unused in that path) with
exactly one added rule under "NEVER mark entities as duplicates if:".
Re-diff against the installed package on any graphiti-core upgrade -
this will silently stop tracking upstream changes to that function
otherwise.
"""
import inspect
import logging
from typing import Any

from graphiti_core.prompts import prompt_library
from graphiti_core.prompts.models import Message
from graphiti_core.prompts.prompt_helpers import to_prompt_json

logger = logging.getLogger("wi_data_access")

# A snippet unique to the exact upstream text this patch is a copy of -
# used only to detect drift (see apply()), never executed as logic.
_UPSTREAM_SNIPPET = "Marco's vehicle"


def _nodes_with_email_check(context: dict[str, Any]) -> list[Message]:
    return [
        Message(
            role='system',
            content='You are an entity deduplication assistant. '
            'NEVER fabricate entity names or mark distinct entities as duplicates.',
        ),
        Message(
            role='user',
            content=f"""
<PREVIOUS MESSAGES>
{to_prompt_json(context['previous_episodes'])}
</PREVIOUS MESSAGES>

<CURRENT MESSAGE>
{context['episode_content']}
</CURRENT MESSAGE>

<ENTITIES>
{to_prompt_json(context['extracted_nodes'])}
</ENTITIES>

<EXISTING ENTITIES>
{to_prompt_json(context['existing_nodes'])}
</EXISTING ENTITIES>

Each of the above ENTITIES was extracted from the CURRENT MESSAGE.
For each entity, determine if it is a duplicate of any EXISTING ENTITY.
Entities should only be considered duplicates if they refer to the *same real-world object or concept*.

NEVER mark entities as duplicates if:
- They are related but distinct.
- They have similar names or purposes but refer to separate instances or concepts.
- Both entities have a non-empty "email" attribute and those emails are different - a real person has one email address, so two different emails means two different people, regardless of how similar or identical their names look. Only treat them as the same when the emails match, or when at most one side actually has an email on record.

Task:
ENTITIES contains {len(context['extracted_nodes'])} entities with IDs 0 through {len(context['extracted_nodes']) - 1}.
Your response MUST include EXACTLY {len(context['extracted_nodes'])} resolutions with IDs 0 through {len(context['extracted_nodes']) - 1}. Do not skip or add IDs.

For every entity, provide:
- `id`: integer id from ENTITIES
- `name`: the best full name for the entity (preserve the original name unless a duplicate has a more complete name)
- `duplicate_candidate_id`: the `candidate_id` of the EXISTING ENTITY that is the best duplicate match, or -1 if there is no duplicate

<EXAMPLE>
ENTITY: "Sam" (Person)
EXISTING ENTITIES: [{{"candidate_id": 0, "name": "Sam", "entity_types": ["Person"], "summary": "Sam enjoys hiking and photography"}}]
Result: duplicate_candidate_id = 0 (same person referenced in conversation)

ENTITY: "NYC"
EXISTING ENTITIES: [{{"candidate_id": 0, "name": "New York City", "entity_types": ["Location"]}}, {{"candidate_id": 1, "name": "New York Knicks", "entity_types": ["Organization"]}}]
Result: duplicate_candidate_id = 0 (same location, abbreviated name)

ENTITY: "Java" (programming language)
EXISTING ENTITIES: [{{"candidate_id": 0, "name": "Java", "entity_types": ["Location"], "summary": "An island in Indonesia"}}]
Result: duplicate_candidate_id = -1 (same name but distinct real-world things)

ENTITY: "Marco's car"
EXISTING ENTITIES: [{{"candidate_id": 0, "name": "Marco's vehicle", "entity_types": ["Entity"], "summary": "Marco drives a red sedan."}}]
Result: duplicate_candidate_id = 0 (synonym — "car" and "vehicle" refer to the same thing, same possessor)

ENTITY: "Olivia Lewis" (Person, email: "olivia.lewis.01986@example.com")
EXISTING ENTITIES: [{{"candidate_id": 0, "name": "Olivia Lewis", "entity_types": ["Person"], "email": "olivia.lewis.00950@example.com", "summary": "Olivia Lewis works in Marketing"}}]
Result: duplicate_candidate_id = -1 (same name, but different email on record - two different real people)
</EXAMPLE>
""",
        ),
    ]


def apply() -> None:
    # Drift check: this patch is only a faithful copy of upstream's
    # `nodes()` PLUS one added rule - if a graphiti-core upgrade changes
    # that function's own text, this patch would silently stop tracking
    # it (see module docstring). Comparing against a snippet unique to
    # the version this was copied from turns that into a loud warning
    # instead of silent divergence - it does not block applying the
    # patch, since a broken dedup check is still safer than none at all.
    try:
        original_source = inspect.getsource(prompt_library.dedupe_nodes.nodes)
        if _UPSTREAM_SNIPPET not in original_source:
            logger.warning(
                "dedup_patch: graphiti_core's dedupe_nodes.nodes() no longer "
                "matches the version this patch was copied from - re-diff "
                "wi_data_access/graphiti/dedup_patch.py against the installed "
                "package before trusting the email-disambiguation rule."
            )
    except (OSError, TypeError):
        # Can't introspect source (e.g. already patched by an earlier
        # call, or a frozen/compiled build) - not worth failing over.
        pass

    prompt_library.dedupe_nodes.nodes = _nodes_with_email_check
    logger.info("Patched graphiti_core dedupe_nodes.nodes to check email before merging same-named entities")
