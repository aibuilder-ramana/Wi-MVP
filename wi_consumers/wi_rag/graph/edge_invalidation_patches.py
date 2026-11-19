"""Monkeypatch: graphiti_core's edge-contradiction detection gathers
"invalidation candidates" via a text-similarity search over ALL of a source
entity's edges sharing a relation name, with no restriction to the same
target entity (see edge_operations.resolve_extracted_edges' unfiltered
`SearchFilters()` invalidation-candidate search).

Confirmed live (progressive graph-growth test, 2026-09): 10 independent
"PAID" transactions from HDFC Bank to 10 different merchants collapsed to
only the single most-recent one ever staying live - each new, similarly-
worded payment fact caused the LLM's dedupe_edges.resolve_edge call to mark
the PRIOR payment (a different merchant, an unrelated real event) as
contradicted, chaining all the way down. The prompt's own worked example
("Bob ran 5 miles on Tuesday" / "Bob ran 3 miles on Wednesday" -> neither
duplicate nor contradiction) is exactly this shape and still didn't prevent
it, 9 times out of 9, on real templated data - a prompt instruction alone
isn't reliable here.

Fix: for any edge type classified "repeatable" in ontology.EDGE_INVALIDATION_MODE,
invalidation never happens at all, regardless of what the LLM decided - a
repeatable event never contradicts another one. Same source AND same target
still isn't proof of "one relationship being updated" here: confirmed live,
two separate real Uber rides on different dates, to the same (correctly
deduped) Uber node, still got treated as one contradicting the other under
an earlier same-target-only version of this rule - repeated payments to the
same merchant are exactly as independent as payments to different merchants.
Edge types classified "current_state" (LOCATED_AT, EMPLOYED_BY) are
untouched - a new target legitimately superseding an old one (e.g. an office
move) is real, correct behavior there, not a bug.

resolve_extracted_edge (singular) is imported directly into three separate
modules (edge_operations itself, graphiti.py's add_triplet path, and
bulk_utils.py's bulk-ingestion path) - each `from X import
resolve_extracted_edge` copies its own binding at import time, so all three
must be patched; patching edge_operations alone would silently miss the
other two call sites.

Import this module once, before any add_episode call, to apply the patch -
GraphService does this at import time (see service.py).
"""
from typing import Any

from graphiti_core import graphiti as _graphiti_module
from graphiti_core.edges import EntityEdge
from graphiti_core.utils import bulk_utils as _bulk_utils_module
from graphiti_core.utils.maintenance import edge_operations

from .ontology import EDGE_INVALIDATION_MODE

_original_resolve_extracted_edge = edge_operations.resolve_extracted_edge


async def _target_safe_resolve_extracted_edge(  # noqa: PLR0913 - replaces graphiti's function of the same signature
    llm_client: Any,
    extracted_edge: EntityEdge,
    related_edges: list[EntityEdge],
    existing_edges: list[EntityEdge],
    episode: Any,
    edge_type_candidates: Any = None,
) -> tuple[EntityEdge, list[EntityEdge], list[EntityEdge]]:
    resolved_edge, invalidated_edges, duplicate_edges = await _original_resolve_extracted_edge(
        llm_client, extracted_edge, related_edges, existing_edges, episode, edge_type_candidates
    )

    if EDGE_INVALIDATION_MODE.get(resolved_edge.name) == "repeatable":
        # Same source AND same target isn't enough to prove "this is one
        # relationship being updated" for a repeatable type - confirmed live:
        # two separate real Uber rides on different dates, to the same
        # (correctly deduped) Uber node, still got treated as one contradicting
        # the other under a same-target-only rule. A repeatable event never
        # contradicts another one, full stop, regardless of shared endpoints.
        invalidated_edges = []

    return resolved_edge, invalidated_edges, duplicate_edges


edge_operations.resolve_extracted_edge = _target_safe_resolve_extracted_edge
# setattr: these two modules only import resolve_extracted_edge (no explicit
# re-export), but their own copied bindings are what need replacing; plain
# attribute assignment is a mypy attr-defined error.
setattr(_graphiti_module, "resolve_extracted_edge", _target_safe_resolve_extracted_edge)  # noqa: B010 - see comment above
setattr(_bulk_utils_module, "resolve_extracted_edge", _target_safe_resolve_extracted_edge)  # noqa: B010 - see comment above
