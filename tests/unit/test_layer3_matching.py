"""Locked ATDD tests for TASK-101 Subtask 101.3 (AC-101.3 and AC-101.4).

These tests lock two behaviors required by the contract:

1. ``compute_capability_similarity`` must return ``0.0`` (never ``1.0``) when
   both observed and known have empty prompts AND empty resources.
2. ``FingerprintMatcher.match`` must require ``matched_tool_count >= 2`` and an
   overlap gate (``matched_tool_count / len(observed_tools) >= 0.4`` OR
   ``jaccard >= 0.35``) for a confident match. Partial overlap that fails the
   gate yields ``matched=False`` with ``match_layer="AMBIGUOUS_PARTIAL"``; zero
   overlap yields ``matched=False`` with ``match_layer="NO_CONFIDENT_MATCH"``.
"""

from __future__ import annotations

import json
from pathlib import Path

from mcp_fingerprints.distance import compute_capability_similarity
from mcp_fingerprints.matcher import FingerprintMatcher
from mcp_fingerprints.models import ServerPackageSpec, VersionFingerprint

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "fingerprints"
KLANEX_PASSPORT_PATH = DATA_DIR / "chrassy_klanex-mcp.json"
STUDIO3T_PASSPORT_PATH = DATA_DIR / "studio3t-mcp.json"

CONFIDENT_LAYERS = {
    "LAYER_1_EXACT",
    "LAYER_2_TOPOLOGY",
    "LAYER_3_CAPABILITY",
}

STUDIO3T_TOOLS: list[dict] = [
    {
        "name": "list_indexes",
        "description": "List indexes for a collection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "database": {"type": "string"},
                "collection": {"type": "string"},
            },
            "required": ["connection_id", "database", "collection"],
        },
    },
    {
        "name": "list_connections",
        "description": "List configured Studio 3T connections.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_collection_stats",
        "description": "Get storage and document statistics for a collection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "database": {"type": "string"},
                "collection": {"type": "string"},
            },
            "required": ["connection_id", "database", "collection"],
        },
    },
    {
        "name": "explain_query",
        "description": "Explain the execution plan for a MongoDB query.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "database": {"type": "string"},
                "collection": {"type": "string"},
                "filter": {"type": "object"},
            },
            "required": ["connection_id", "database", "collection", "filter"],
        },
    },
    {
        "name": "list_collections",
        "description": "List collections in a database.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "database": {"type": "string"},
            },
            "required": ["connection_id", "database"],
        },
    },
    {
        "name": "list_databases",
        "description": "List databases for a connection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
            },
            "required": ["connection_id"],
        },
    },
    {
        "name": "assess_collection_health",
        "description": "Assess the health and integrity of a collection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "database": {"type": "string"},
                "collection": {"type": "string"},
            },
            "required": ["connection_id", "database", "collection"],
        },
    },
    {
        "name": "analyze_schema",
        "description": "Infer and analyze the schema of a collection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "database": {"type": "string"},
                "collection": {"type": "string"},
                "sample_size": {"type": "integer"},
            },
            "required": ["connection_id", "database", "collection"],
        },
    },
    {
        "name": "find_documents",
        "description": "Find documents in a collection matching a filter.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
                "database": {"type": "string"},
                "collection": {"type": "string"},
                "filter": {"type": "object"},
                "limit": {"type": "integer"},
                "skip": {"type": "integer"},
            },
            "required": ["connection_id", "database", "collection", "filter"],
        },
    },
    {
        "name": "connect",
        "description": "Connect to a MongoDB deployment using a saved connection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connection_id": {"type": "string"},
            },
            "required": ["connection_id"],
        },
    },
]

DUMMY_TOOLS: list[dict] = [
    {
        "name": "foo_tool",
        "description": "Dummy tool foo.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "bar_tool",
        "description": "Dummy tool bar.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "baz_tool",
        "description": "Dummy tool baz.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
]


def _load_passport(path: Path) -> ServerPackageSpec:
    """Load a passport JSON file from disk into a ServerPackageSpec."""
    with path.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return ServerPackageSpec.from_dict(raw)


def test_compute_capability_similarity_empty_prompts_and_resources_returns_zero() -> None:
    """AC-101.3: empty prompts AND empty resources yield 0.0, never 1.0."""
    version = VersionFingerprint(
        version="1.0.0",
        toolset_canonical_hash="sha256:" + "0" * 64,
        prompt_signatures=(),
        resource_signatures=(),
    )

    score = compute_capability_similarity(
        observed_prompts=(),
        observed_resources=(),
        known_version=version,
    )

    assert score == 0.0


def test_layer3_thresholds_and_studio3t_passport() -> None:
    """AC-101.4: overlap gate behavior across four paired subcases."""
    # ------------------------------------------------------------------
    # Subcase (a): 1/10 overlap -> AMBIGUOUS_PARTIAL
    # ------------------------------------------------------------------
    klanex_passport = _load_passport(KLANEX_PASSPORT_PATH)
    klanex_matcher = FingerprintMatcher()
    klanex_matcher.register_package(klanex_passport)

    partial_result = klanex_matcher.match(tools=STUDIO3T_TOOLS)
    assert partial_result.matched is False
    assert partial_result.match_layer == "AMBIGUOUS_PARTIAL"

    # ------------------------------------------------------------------
    # Subcase (b): zero overlap -> NO_CONFIDENT_MATCH
    # ------------------------------------------------------------------
    zero_result = klanex_matcher.match(tools=DUMMY_TOOLS)
    assert zero_result.matched is False
    assert zero_result.match_layer == "NO_CONFIDENT_MATCH"

    # ------------------------------------------------------------------
    # Subcase (c): paired benign control -> klanex's own tools match
    # ------------------------------------------------------------------
    klanex_version = next(
        v for v in klanex_passport.versions if v.tool_signatures
    )
    klanex_tools = [
        {
            "name": sig.name,
            "description": sig.description,
            "inputSchema": sig.input_schema,
        }
        for sig in klanex_version.tool_signatures
    ]

    control_result = klanex_matcher.match(tools=klanex_tools)
    assert control_result.matched is True
    assert control_result.package_name == "chrassy/klanex-mcp"
    assert control_result.match_layer in CONFIDENT_LAYERS

    # ------------------------------------------------------------------
    # Subcase (d): studio3t passport matches the 10 STUDIO3T_TOOLS
    # ------------------------------------------------------------------
    studio3t_passport = _load_passport(STUDIO3T_PASSPORT_PATH)
    studio3t_matcher = FingerprintMatcher()
    studio3t_matcher.register_package(studio3t_passport)

    studio3t_result = studio3t_matcher.match(tools=STUDIO3T_TOOLS)
    assert studio3t_result.matched is True
    assert studio3t_result.package_name is not None
    assert "studio3t" in studio3t_result.package_name.lower()
    assert studio3t_result.matched_version == "100.0.0"
