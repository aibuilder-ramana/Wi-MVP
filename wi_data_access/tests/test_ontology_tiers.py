"""Covers the tiered-ontology invariant added 2026-09 (see
wi_data_access/graphiti/ontology.py's module docstring): every entity/edge
type must be classified into a tier (core/domain/experimental), enforced
by an assert at import time already - this test exists so a violation
shows up as a normal, readable test failure in CI/local test runs too,
not only as an import-time crash the first time someone happens to import
the module.
"""
from wi_data_access.graphiti import ontology


def test_every_entity_type_has_a_tier():
    assert set(ontology.ENTITY_TIERS) == set(ontology.ENTITY_TYPES)


def test_every_edge_type_has_a_tier():
    assert set(ontology.EDGE_TIERS) == set(ontology.EDGE_TYPES)


def test_tier_values_are_one_of_the_three_known_tiers():
    valid = {"core", "domain", "experimental"}
    for name, tier in {**ontology.ENTITY_TIERS, **ontology.EDGE_TIERS}.items():
        assert tier in valid, f"{name!r} has unknown tier {tier!r}"


def test_edge_type_map_only_references_real_types():
    for (src, dst), edges in ontology.EDGE_TYPE_MAP.items():
        assert src in ontology.ENTITY_TYPES, f"unknown source entity type {src!r}"
        assert dst in ontology.ENTITY_TYPES, f"unknown target entity type {dst!r}"
        for edge in edges:
            assert edge in ontology.EDGE_TYPES, f"unknown edge type {edge!r}"
