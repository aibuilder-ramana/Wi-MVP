"""Entity-resolution backfill (Phase 3 of the hardening plan) - cleans up
already-fragmented nodes sharing the same corroborating value (see
dedup_patches.py). This is the one thing the ingestion-time patches in
that module can never fix on their own: they only prevent NEW
fragmentation on future episodes, they cannot un-split nodes that
already exist from before a patch landed, or from any failure mode not
yet covered.

Run once manually (2026-10) via a one-off script against the test
tenant before this module existed: merged 65 duplicate Person nodes
across 57 email-sharing groups, including the Jordan Blake/Marcus Webb
fragmentation found via calendar cross-source testing. This module turns
that one-off script into a reusable, idempotent function so it can run
on a schedule instead of needing another manual run every time new
fragmentation slips through - see wi_connectors/main.py's _run_triggered_sync,
which calls run_backfill_all_labels after every triggered sync, piggybacking
on the existing daily-batch-sync cadence (see the sync_cadence_design
project note) rather than needing new scheduling infra of its own.

Scoped strictly to ONE user's own group_id per call - never iterates
across group_ids itself, so it can never cross a tenant boundary even if
called in a loop over every user.
"""
import logging
import uuid
from typing import Dict, List, NotRequired, TypedDict

from wi_rag.graph import get_graph_service
from wi_rag.graph.service import group_id_for_user

logger = logging.getLogger(__name__)

# label -> the node property that's this label's corroborating identity
# value (mirrors dedup_patches.py's _CORROBORATION_BY_LABEL, but as a
# plain property name here since this module queries Neo4j directly
# rather than inspecting in-memory candidate objects during resolution).
# Deliberately NOT "Event": Event's one known real-world failure (see
# dedup_patches.py's docstring, the "Estate Planning review" case) is
# OVER-merging, the OPPOSITE problem from the duplicate-node case this
# backfill fixes - merging more same-date Event nodes together would
# make that worse, not better. Fixing an over-merged Event needs
# re-ingestion with corrected resolution logic, not a Cypher merge - there
# is nothing for a backfill script to safely do there (confirmed live,
# 2026-10: a direct check for duplicate same-name-same-date Event nodes
# in the test tenant found zero, consistent with this being an
# over-merging problem, not a fragmentation one).
_CORROBORATION_PROPERTY = {
    "Person": "email",
    "Organization": "domain",
    "Transaction": "reference_number",
    "Shipment": "tracking_number",
}


class DuplicateGroup(TypedDict):
    value: str
    names: list[str]
    canonical_uuid: str
    duplicate_uuids: list[str]


class BackfillFailure(TypedDict):
    error: str
    value: NotRequired[str]  # absent when the whole label's run crashed


class BackfillResult(TypedDict):
    label: str
    groups_merged: int
    nodes_merged: int
    failed: list[BackfillFailure]


async def find_duplicate_groups(user_id: uuid.UUID, label: str) -> list[DuplicateGroup]:
    """Dry-run: every group of >=2 nodes of this label sharing the same
    non-empty corroborating value within this one user's own group_id,
    with a canonical (earliest-created) node chosen per group. Never
    merges anything - see run_backfill for that."""
    property_name = _CORROBORATION_PROPERTY.get(label)
    if not property_name:
        raise ValueError(f"No corroboration property known for label {label!r}")

    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)

    records, _, _ = await gs._graphiti.driver.execute_query(
        f"""
        MATCH (n:Entity {{group_id: $group_id}}) WHERE '{label}' IN labels(n)
          AND n.{property_name} IS NOT NULL AND n.{property_name} <> ''
        WITH toLower(n.{property_name}) AS value, collect(n) AS nodes
        WHERE size(nodes) > 1
        RETURN value, [x IN nodes | x.uuid] AS uuids, [x IN nodes | x.created_at] AS created_ats,
               [x IN nodes | x.name] AS names
        ORDER BY value
        """,
        group_id=group_id,
    )

    groups: list[DuplicateGroup] = []
    for r in records:
        uuids, created_ats, names = r["uuids"], r["created_ats"], r["names"]
        order = sorted(range(len(uuids)), key=lambda i: str(created_ats[i] or ""))
        canonical_uuid = uuids[order[0]]
        dup_uuids = [uuids[i] for i in order[1:]]
        groups.append({
            "value": r["value"], "names": names,
            "canonical_uuid": canonical_uuid, "duplicate_uuids": dup_uuids,
        })
    return groups


async def run_backfill(user_id: uuid.UUID, label: str) -> BackfillResult:
    """Merges every duplicate group find_duplicate_groups finds for this
    label, via apoc.refactor.mergeNodes with properties="discard" (keeps
    the canonical/earliest node's own properties - including its uuid -
    exactly as-is; apoc's "combine" mode would otherwise turn a field
    that genuinely differs between merged nodes, like uuid itself, into
    an array) and mergeRels=true (redirects and combines relationships
    onto the canonical node). Idempotent: a group that's already merged
    (now size 1) simply won't appear in find_duplicate_groups's next
    call, so running this repeatedly on a schedule is always safe.
    """
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)

    groups = await find_duplicate_groups(user_id, label)
    merged_count = 0
    failed: list[BackfillFailure] = []
    for group in groups:
        try:
            await gs._graphiti.driver.execute_query(
                """
                MATCH (canonical:Entity {uuid: $canonical_uuid, group_id: $group_id})
                MATCH (dup:Entity {group_id: $group_id}) WHERE dup.uuid IN $dup_uuids
                WITH canonical, collect(dup) AS dups
                CALL apoc.refactor.mergeNodes([canonical] + dups, {properties: "discard", mergeRels: true})
                YIELD node
                RETURN node.uuid AS merged_uuid
                """,
                canonical_uuid=group["canonical_uuid"], dup_uuids=group["duplicate_uuids"],
                group_id=group_id,
            )
            merged_count += len(group["duplicate_uuids"])
        except Exception as exc:
            logger.exception(
                "Backfill merge failed for label=%s value=%r", label, group["value"],
            )
            failed.append({"value": group["value"], "error": str(exc)})

    return {
        "label": label,
        "groups_merged": len(groups) - len(failed),
        "nodes_merged": merged_count,
        "failed": failed,
    }


async def run_backfill_all_labels(user_id: uuid.UUID) -> dict[str, BackfillResult]:
    """Runs run_backfill for every label with a known corroboration
    property. Never raises - a failure here must never take down the
    sync pipeline it's piggybacking on; logs and returns per-label error
    info instead (same "additive, never a hard dependency" principle as
    wi_connectors/sync/steps.py's ExtractTopics step)."""
    results: dict[str, BackfillResult] = {}
    for label in _CORROBORATION_PROPERTY:
        try:
            results[label] = await run_backfill(user_id, label)
        except Exception:
            logger.exception("Entity-resolution backfill crashed for label=%s user=%s", label, user_id)
            results[label] = {"label": label, "groups_merged": 0, "nodes_merged": 0, "failed": [{"error": "crashed"}]}
    return results
