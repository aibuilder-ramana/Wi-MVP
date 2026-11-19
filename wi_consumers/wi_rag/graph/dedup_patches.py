"""Monkeypatch: graphiti_core's node dedup has a deterministic fast path that
merges a new entity into an existing one whenever exactly one existing node
shares its exact normalized name - no LLM call, no chance to look at
anything else about either entity (see dedup_helpers._resolve_with_similarity).

Confirmed live (progressive graph-growth test, 2026-09): two different real
people both named "Priya Shah" (different email domains) were merged into
one Person node this way. A Person's identity isn't determined by name alone
the way most other entity types effectively are - "Uber" or "Netflix" really
are name-unique across contexts, a human name is not.

Same fix extended to Event (real-data calendar test, 2026-09): 7 genuinely
distinct real meetings - different dates spanning December 2025 to July
2026, different attendee sets each - all named "Estate Planning review",
collapsed into ONE Event node whose summary became a blended mess of all 7.
A recurring or genuinely generic meeting title ("Weekly Sync", "1:1") is at
least as common in real calendars as a repeated human name, and no more
reliable as an identity key - same failure mode, same fix.

This patches node_operations' bound reference to _resolve_with_similarity so
a Person- or Event-typed node always skips the deterministic fast path and
escalates to the LLM dedup prompt (dedupe_nodes.nodes) instead, which at
least sees the full episode content (e.g. a differing email address in a
"From:" header, or a differing date/attendee list) rather than nothing. Not
a complete fix for the underlying problem - the LLM dedup prompt still isn't
shown each candidate's typed attributes at this stage, since attribute
extraction runs after node resolution - just removes the one path that has
zero chance of ever catching a collision, for the entity types where name
collisions are both common and consequential.

Second patch, same file: even escalated to the LLM, a merge is still just a
name-based judgment call unless something stronger corroborates it - and
escalation alone did NOT fix the Event case above: re-tested after the first
patch, the same 7 "Estate Planning review" meetings still collapsed into one
node. The LLM dedup prompt, even shown the differing dates in each episode's
content, still judged them duplicates - the same "near-identical templated
content reads as one thing being updated" failure already found and fixed
for edges (see edge_invalidation_patches.py's HDFC transactions) is not
unique to edges.

graphiti_core's identity tiers, strongest to weakest: (1) email/phone for a
Person, a start date for an Event - a real, checkable fact, (2) a
source-native ID - unique within one source but proves nothing across
sources, (3) name alone - the weakest signal, and the only one the LLM dedup
prompt reliably acts on. This wraps _resolve_with_llm so that, after it
proposes a Person or Event merge, the merge is only kept if the candidate
has no stored corroborating value yet (fall back to the LLM's judgment -
tier 3) OR that value is literally found in the new episode's content (tier
1, confirmed) - never resolve to a known-emailed Person, or an Event with a
known start date, that this episode's own text doesn't actually corroborate.

Third patch, same file, added after real cross-source calendar testing
(2026-09): the two checks above only ever REJECT a merge the LLM wrongly
proposed - neither one can fix the opposite failure, the LLM leaving two
nodes SEPARATE despite a real, literal, unambiguous corroborating match
(the same real email, confirmed present in both episodes' own text).
Confirmed live: the same real "Jordan Blake", same real email address,
fragmented into two separate Person nodes across two calendar events -
the LLM's merge proposal is itself a probabilistic judgment call (see
wi_super_root/query/helpers.py's classify_structured_intent and its own
documented sampling variance for the same underlying phenomenon), not a
guarantee, even when the deciding fact is completely unambiguous. Inspired
directly by a classical (non-LLM) graph entity-resolution methodology
(NODES 2024, "A Graph Entity Resolution Playbook", Nathan Smith/Neo4j
Professional Services): identifier matches should be scored/applied
deterministically, never left to a holistic model judgment call once the
identifier itself is a literal match. This adds a FORCE-MERGE check,
symmetric to the existing reject check: for any node the LLM left
unresolved, if ANY candidate in the same pool the LLM was given has a
corroborating value that's also literally present in this episode's own
text, merge deterministically - the LLM's silence is overridden the same
way its false positive already was.

Fourth patch, same file (2026-10), two further gaps found reviewing this
file against published entity-resolution practice (see
wi_super_root/query/structured/resolution_review.py's own docstring for
the companion query-side half of this):

  - Every outcome above - reject, force-merge, or the LLM's own silent
    name-only merge when NEITHER check had any corroborating value to
    check against at all - was previously indistinguishable once written
    to the graph. A merge resting on nothing but the LLM's name-based
    judgment call looked identical to one a literal, checkable fact
    actually confirmed. Now writes `resolution_confidence`
    ("corroborated" or "name_only") as a plain top-level Neo4j node
    property (see _flag_resolution_confidence below for why NOT inside
    node.attributes) so a weak merge is visible and queryable
    (list_low_confidence_people) instead of trusted the same as a strong
    one.

  - The force-merge check (third patch above) took the FIRST candidate
    whose corroborating value matched anywhere in the episode's text,
    silently ignoring the case where TWO OR MORE distinct candidates'
    values both appear (e.g. a forwarded/quoted reply whose body happens
    to contain a third party's own email address) - exactly the
    "transitive/cascading merge" risk a single incorrect link can chain
    unrelated records together on, a real, named production failure mode
    in the entity-resolution literature, not just a theoretical one. Now
    requires EXACTLY one match to force-merge; two or more is logged and
    left unresolved rather than guessing which one is right.

Corroboration coverage (Phase 5, 2026-10) extended beyond Person/Event to
every other entity type in ontology.py with a comparably strong,
independently-checkable identifier: Organization.domain,
Transaction.reference_number, Shipment.tracking_number - each a real,
literal string that (like a Person's email or an Event's date) either is
or isn't present in an episode's own text, not a fuzzy judgment call.
These three are left on the fast exact-name path (_NAME_UNRELIABLE_TYPES
unchanged) since, unlike a human name, their names ARE usually
name-unique in practice (see this module's opening docstring) - only the
reject/force-merge corroboration checks were extended to them, as a
second line of defense for the cases where they aren't.

Import this module once, before any add_episode call, to apply the patch -
GraphService does this at import time (see service.py).
"""
import logging
from datetime import UTC, datetime, timezone
from typing import Any, Optional

import graphiti_core
from graphiti_core.nodes import EntityNode
from graphiti_core.utils.maintenance import dedup_helpers, node_operations

logger = logging.getLogger(__name__)

_original_add_episode = graphiti_core.Graphiti.add_episode

# Buffered, not written immediately - see _flag_resolution_confidence and
# _flushed_add_episode below for why (confirmed live, 2026-10: a flag set
# mid-resolution read back as None once its episode finished processing).
# Module-level, not per-call, on the same assumption graphiti_core's own
# add_episode docstring states as a hard requirement ("each episode is
# added sequentially and awaited before adding the next one") - this
# codebase's ingestion pipeline already honors that for unrelated reasons
# (episode ordering correctness), so a single shared buffer never crosses
# between two episodes in practice.
_pending_resolution_flags: list[tuple[str, str, str | None]] = []

_original_resolve_with_similarity = dedup_helpers._resolve_with_similarity
_original_resolve_with_llm = node_operations._resolve_with_llm

# Entity types whose name alone is not a reliable identity key - see this
# module's docstring for the confirmed collisions behind each one.
_NAME_UNRELIABLE_TYPES = {"Person", "Event"}


def _name_unreliable_safe_resolve_with_similarity(
    extracted_nodes: list[EntityNode], indexes: Any, state: Any, **kwargs: Any
) -> None:
    # **kwargs forwarded as-is - same open-lower-bound risk as
    # _corroboration_gated_resolve_with_llm above, see its comment.
    if len(extracted_nodes) == 1 and _NAME_UNRELIABLE_TYPES & set(extracted_nodes[0].labels):
        return
    _original_resolve_with_similarity(extracted_nodes, indexes, state, **kwargs)


def _person_corroboration_value(attributes: dict[str, Any]) -> Any:
    return (attributes or {}).get("email")


def _event_corroboration_value(attributes: dict[str, Any]) -> Any:
    # Only the date portion, not the full timestamp - robust to the LLM
    # normalizing seconds/timezone slightly differently between episodes,
    # while still a real, meaningful check (same calendar day).
    start_time = (attributes or {}).get("start_time")
    return start_time[:10] if isinstance(start_time, str) and len(start_time) >= 10 else None


def _organization_corroboration_value(attributes: dict[str, Any]) -> Any:
    return (attributes or {}).get("domain")


def _transaction_corroboration_value(attributes: dict[str, Any]) -> Any:
    return (attributes or {}).get("reference_number")


def _shipment_corroboration_value(attributes: dict[str, Any]) -> Any:
    return (attributes or {}).get("tracking_number")


_CORROBORATION_BY_LABEL = {
    "Person": _person_corroboration_value,
    "Event": _event_corroboration_value,
    "Organization": _organization_corroboration_value,
    "Transaction": _transaction_corroboration_value,
    "Shipment": _shipment_corroboration_value,
}


def _candidates_by_corroboration_value(indexes: Any) -> dict[str, dict[str, EntityNode]]:
    """label -> {lowercased corroboration value -> candidate node}, built
    from the SAME candidate pool the LLM resolution call was just given
    (indexes.existing_nodes) - used by the force-merge check below to ask
    "is there a real candidate whose own identifying fact is literally
    confirmed in this episode's text", independent of whatever the LLM
    itself concluded.
    """
    by_label: dict[str, dict[str, EntityNode]] = {}
    for label, get_value in _CORROBORATION_BY_LABEL.items():
        value_map: dict[str, EntityNode] = {}
        for candidate in getattr(indexes, "existing_nodes", []):
            if label not in candidate.labels:
                continue
            value = get_value(candidate.attributes)
            if value:
                value_map.setdefault(str(value).lower(), candidate)
        by_label[label] = value_map
    return by_label


async def _flag_resolution_confidence(
    node_uuid: str, confidence: str, episode_uuid: str | None
) -> None:
    """Buffers resolution_confidence to be written as a plain top-level
    Neo4j node property - deliberately NOT a key inside node.attributes,
    and deliberately NOT written immediately.

    Not inside attributes: graphiti_core's extract_attributes_from_nodes
    reloads a node's prior attributes as `prior_attributes` and
    overlay-merges the LLM's own typed-attribute response over them
    (merge_mode="overlay" in attribute_utils.py); since the LLM is
    instructed to fill in every field of the entity type and a custom key
    is never one of them, it comes back null in that response and would
    clobber this flag back to None inside attributes.

    Not written immediately: that alone isn't enough. Confirmed live
    (2026-10): a flag SET directly on the node mid-resolution (this
    function's first version) read back as None once its episode fully
    finished processing - because node persistence (_process_episode_data,
    via EntityNode.save's `SET n = $entity_data`) runs LATER in the SAME
    add_episode call, and is a full property REPLACEMENT, not a merge -
    it silently wipes any property set earlier in that same call that
    isn't part of the node's own declared data. So this only buffers the
    write; _flushed_add_episode below applies it after add_episode (and
    therefore after that save) has fully returned.
    """
    _pending_resolution_flags.append((node_uuid, confidence, episode_uuid))


async def _flushed_add_episode(self: Any, *args: Any, **kwargs: Any) -> Any:
    result = await _original_add_episode(self, *args, **kwargs)
    if _pending_resolution_flags:
        flags = list(_pending_resolution_flags)
        _pending_resolution_flags.clear()
        # A plain ISO string, not Cypher's datetime() - confirmed live
        # (2026-10): when this flagged node is later re-loaded as a dedup
        # candidate for a DIFFERENT node's resolution, graphiti_core folds
        # every property it doesn't recognize as one of its own core
        # fields into that node's `.attributes` dict, including this one -
        # and that dict gets JSON-serialized straight into the dedupe LLM
        # prompt (`to_prompt_json`), which crashes on a native
        # neo4j.time.DateTime value with "not JSON serializable". A string
        # serializes fine and is just as readable from Cypher.
        flagged_at = datetime.now(UTC).isoformat()
        for node_uuid, confidence, episode_uuid in flags:
            await self.driver.execute_query(
                "MATCH (n:Entity {uuid: $uuid}) "
                "SET n.resolution_confidence = $confidence, "
                "n.resolution_flagged_episode = $episode_uuid, "
                "n.resolution_flagged_at = $flagged_at",
                uuid=node_uuid, confidence=confidence, episode_uuid=episode_uuid,
                flagged_at=flagged_at,
            )
    return result


async def _corroboration_gated_resolve_with_llm(  # noqa: PLR0913 - replaces graphiti's function of the same signature
    llm_client: Any,
    extracted_nodes: list[EntityNode],
    indexes: Any,
    state: Any,
    episode: Any,
    previous_episodes: Any,
    entity_types: Any,
    **kwargs: Any,
) -> None:
    # **kwargs forwarded as-is, unvalidated - graphiti_core>=0.17.0 is an
    # open lower bound (see wi_common/pyproject.toml), so a newer
    # release picked up mid-build can add params to its own internal
    # resolve_extracted_nodes -> _resolve_with_llm call that this wrapper
    # has no reason to know about. Confirmed live (2026-11-02): a release
    # added a `clients` kwarg, and this wrapper's previously-fixed
    # positional-only signature turned every add_episode call into a
    # TypeError, 500ing graph writes end to end. Letting
    # _original_resolve_with_llm (captured pre-patch, so it's always
    # whatever's actually installed) see every kwarg the real call site
    # sends it is what keeps this patch from re-breaking on the next
    # graphiti_core bump.
    await _original_resolve_with_llm(
        llm_client, extracted_nodes, indexes, state, episode, previous_episodes, entity_types, **kwargs
    )

    episode_content = ((episode.content if episode is not None else "") or "").lower()
    episode_uuid = episode.uuid if episode is not None else None
    candidates_by_value = _candidates_by_corroboration_value(indexes)

    for idx in state.unresolved_indices:
        node = extracted_nodes[idx]
        label = next((l for l in node.labels if l in _CORROBORATION_BY_LABEL), None)
        if label is None:
            continue
        get_corroboration_value = _CORROBORATION_BY_LABEL[label]
        resolved = state.resolved_nodes[idx]

        if resolved is not None and resolved.uuid != node.uuid:
            # The LLM proposed a merge - reject it if the candidate's own
            # corroborating value isn't actually confirmed in this
            # episode's text (original check, unchanged). Reset to
            # unresolved (None), not back to itself, so the force-merge
            # check just below still gets a chance to find the RIGHT
            # candidate in the same pool, if there is one.
            value = get_corroboration_value(resolved.attributes)
            if value and str(value).lower() not in episode_content:
                state.resolved_nodes[idx] = None
                state.uuid_map.pop(node.uuid, None)
                state.duplicate_pairs = [
                    pair for pair in state.duplicate_pairs if pair[0].uuid != node.uuid
                ]
            elif value:
                await _flag_resolution_confidence(resolved.uuid, "corroborated", episode_uuid)
                continue  # a real, confirmed merge - accepted as-is
            else:
                # The LLM proposed this merge with NOTHING on file to
                # check it against - not rejected (nothing contradicts
                # it), not confirmed either, just the LLM's own
                # name-based judgment (tier 3 - see this module's opening
                # docstring). Flag it rather than silently trusting
                # silence as proof (Fourth patch - see this module's
                # docstring), so it surfaces via list_low_confidence_people
                # instead of being indistinguishable from a truly
                # corroborated merge.
                await _flag_resolution_confidence(resolved.uuid, "name_only", episode_uuid)
                continue

        # "Still unmerged" is NOT the same as state.resolved_nodes[idx] is
        # None. graphiti_core's own _resolve_with_llm, when the LLM returns
        # duplicate_candidate_id < 0 ("not a duplicate"), sets
        # resolved_node = extracted_node - i.e. resolved_nodes[idx].uuid ==
        # node.uuid, a SELF-reference, never None. Confirmed live
        # (2026-09 diagnostic trace): a real duplicate sitting right in
        # indexes.existing_nodes with an exact name match was missed by the
        # LLM on 2/2 opportunities, and the original `is None` check here
        # silently never fired because resolved_nodes[idx] was the node
        # itself, not None - the force-merge check below was dead code for
        # this, the dominant, case. Both must be treated as "not merged".
        still_unmerged = (
            state.resolved_nodes[idx] is None or state.resolved_nodes[idx].uuid == node.uuid
        )
        if still_unmerged:
            # Check deterministically: does any candidate in the SAME pool
            # the LLM saw have a corroborating value that's also literally
            # present in this episode's own text? If so, merge regardless
            # of what the LLM itself concluded - its silence here carries
            # the same risk as its false positive already guarded against
            # above. Collect ALL matches first (Fourth patch) - taking the
            # first one found, as before, risks a wrong merge whenever a
            # SECOND distinct candidate's value is also textually present
            # (e.g. a quoted/forwarded reply containing a third party's own
            # email) - exactly the cascading/transitive-merge risk flagged
            # in the entity-resolution literature. Only an unambiguous,
            # single match is safe to act on automatically.
            matches = [
                candidate
                for value_lower, candidate in candidates_by_value.get(label, {}).items()
                if value_lower in episode_content
            ]
            if len(matches) == 1:
                candidate = matches[0]
                state.resolved_nodes[idx] = candidate
                state.uuid_map[node.uuid] = candidate.uuid
                state.duplicate_pairs.append((node, candidate))
                await _flag_resolution_confidence(candidate.uuid, "corroborated", episode_uuid)
            elif len(matches) > 1:
                logger.warning(
                    "Ambiguous force-merge for %r (%s): %d candidates' corroborating "
                    "values all matched this episode's text - leaving unresolved rather "
                    "than guessing which one is right (episode=%s).",
                    node.name, label, len(matches), episode_uuid,
                )


# setattr: node_operations only imports _resolve_with_similarity from
# dedup_helpers (no explicit re-export), but its own binding is the one to
# replace; plain attribute assignment is a mypy attr-defined error.
setattr(node_operations, "_resolve_with_similarity", _name_unreliable_safe_resolve_with_similarity)  # noqa: B010 - see comment above
node_operations._resolve_with_llm = _corroboration_gated_resolve_with_llm
graphiti_core.Graphiti.add_episode = _flushed_add_episode  # type: ignore[method-assign]  # deliberate patch, see module docstring
