"""ATDD tests for the 200-server deep source-truth verification audit."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from mcp_fingerprints.canonicalizer import compute_toolset_canonical_hash
from scripts.audit_200_deep_verification import (
    render_audit_report,
    select_stratified_200,
    verify_passport_against_source,
)

_SOURCE_TWO_TOOLS = '''
from mcp.server import Server

server = Server("test")


@server.tool()
async def ping() -> str:
    """Ping the server."""
    return "pong"


@server.tool()
async def status() -> str:
    """Report server status."""
    return "ok"
'''

_SOURCE_NO_TOOLS = "MODULE_VERSION = 1\n"

_STORED_TOOLS: list[dict[str, Any]] = [
    {"name": "ping", "description": "Ping the server.", "parameters": {}},
    {"name": "status", "description": "Report server status.", "parameters": {}},
]


def _canonical_toolset_hash(tools: list[dict[str, Any]]) -> str:
    """Compute the canonical SHA-256 hash defined for the audit contract."""
    normalized = [
        {
            "name": tool.get("name", ""),
            "description": tool.get("description", ""),
            "parameters": tool.get("parameters", {}),
        }
        for tool in sorted(tools, key=lambda t: t.get("name", ""))
    ]
    payload = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _make_passport(
    package_name: str,
    ecosystem: str,
    tool_signatures: list[dict[str, Any]] | None = None,
    version: str = "1.0.0",
    **extra: Any,
) -> dict[str, Any]:
    """Build a synthetic passport for selection tests."""
    if tool_signatures is None:
        tool_signatures = [{"name": "tool_a", "description": "Tool A", "parameters": {}}]
    slug = package_name.strip("@").replace("/", "-")
    passport: dict[str, Any] = {
        "package_name": package_name,
        "ecosystem": ecosystem,
        "repository_url": f"https://github.com/example/{slug}",
        "versions": [
            {
                "version": version,
                "tool_signatures": tool_signatures,
                "tool_count": len(tool_signatures),
            }
        ],
    }
    passport.update(extra)
    return passport


def _build_corpus() -> list[dict[str, Any]]:
    """Build >= 200 passports spanning all required cohorts."""
    passports: list[dict[str, Any]] = []
    for i in range(60):
        passports.append(_make_passport(f"npm-std-{i}", "npm"))
        passports.append(_make_passport(f"@scope/pkg-{i}", "npm"))
        passports.append(_make_passport(f"pypi-pkg-{i}", "pypi"))
        passports.append(_make_passport(f"go-rust-{i}", "go"))
        passports.append(_make_passport(f"jvm-{i}", "maven"))
        docker = _make_passport(f"docker-{i}", "oci")
        docker["remotes"] = [
            {"transport": "streamable-http", "url": f"https://docker-{i}.example.com/mcp"}
        ]
        passports.append(docker)
        passports.append(_make_passport(f"zero-tool-{i}", "npm", tool_signatures=[]))
    return passports


def _verification_passport(
    tools: list[dict[str, Any]], hash_value: str | None = None
) -> dict[str, Any]:
    """Build a passport carrying stored tool signatures and hash for verification."""
    canonical = _canonical_toolset_hash(tools)
    resolved_hash = hash_value if hash_value is not None else canonical
    return {
        "package_name": "example-server",
        "ecosystem": "pypi",
        "versions": [
            {
                "version": "1.0.0",
                "tool_signatures": tools,
                "tool_count": len(tools),
                "toolset_canonical_hash": resolved_hash,
            }
        ],
    }


def _raising_fetcher(*_args: Any, **_kwargs: Any) -> str:
    """Fetcher that always raises to simulate an unreachable upstream."""
    raise RuntimeError("network down")


def test_select_stratified_200_is_deterministic_and_diverse() -> None:
    """select_stratified_200 deterministically picks 200 diverse passports."""
    corpus = _build_corpus()
    assert len(corpus) >= 200

    first = select_stratified_200(corpus, seed=42)
    second = select_stratified_200(corpus, seed=42)

    assert len(first) == 200
    assert [p["package_name"] for p in first] == [
        p["package_name"] for p in second
    ]

    ecosystems = {p["ecosystem"] for p in first}
    assert len(ecosystems) >= 3
    assert any(p["package_name"].startswith("@") for p in first)
    assert any(
        p["ecosystem"] == "npm" and not p["package_name"].startswith("@")
        for p in first
    )
    assert any(not p["versions"][0]["tool_signatures"] for p in first)


def test_verify_passport_pass() -> None:
    """Matching stored tools and hash yield a PASS result."""
    passport = _verification_passport(_STORED_TOOLS)
    result = verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=lambda *_args, **_kwargs: _SOURCE_TWO_TOOLS,
    )
    assert result["status"] == "PASS"
    assert result["stored_tool_count"] == 2
    assert result["extracted_tool_count"] == 2
    assert result["hash_match"] is True
    assert isinstance(result["details"], str)


def test_verify_passport_reports_mismatch_when_tools_differ() -> None:
    """Different tool sets yield DRIFT or MISMATCH."""
    stored = _STORED_TOOLS + [
        {"name": "ghost", "description": "Not in source.", "parameters": {}}
    ]
    passport = _verification_passport(stored)
    result = verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=lambda *_args, **_kwargs: _SOURCE_TWO_TOOLS,
    )
    assert result["status"] in {"DRIFT", "MISMATCH"}
    assert result["stored_tool_count"] == 3
    assert result["extracted_tool_count"] == 2
    assert result["hash_match"] is False


def test_verify_passport_reports_drift_on_hash_mismatch() -> None:
    """A wrong canonical hash yields DRIFT or MISMATCH with hash_match False."""
    wrong_hash = "sha256:" + "0" * 64
    passport = _verification_passport(_STORED_TOOLS, hash_value=wrong_hash)
    result = verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=lambda *_args, **_kwargs: _SOURCE_TWO_TOOLS,
    )
    assert result["status"] in {"DRIFT", "MISMATCH"}
    assert result["hash_match"] is False


def test_verify_passport_unreachable_when_fetcher_returns_none() -> None:
    """A None fetcher result yields UNREACHABLE."""
    passport = _verification_passport(_STORED_TOOLS)
    result = verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=lambda *_args, **_kwargs: None,
    )
    assert result["status"] == "UNREACHABLE"
    assert result["extracted_tool_count"] == 0


def test_verify_passport_unreachable_when_fetcher_raises() -> None:
    """A raising fetcher yields UNREACHABLE."""
    passport = _verification_passport(_STORED_TOOLS)
    result = verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=_raising_fetcher,
    )
    assert result["status"] == "UNREACHABLE"


def test_verify_passport_no_tools_upstream() -> None:
    """Zero extracted tools when stored has tools yields NO_TOOLS_UPSTREAM."""
    passport = _verification_passport(_STORED_TOOLS)
    result = verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=lambda *_args, **_kwargs: _SOURCE_NO_TOOLS,
    )
    assert result["status"] == "NO_TOOLS_UPSTREAM"
    assert result["stored_tool_count"] == 2
    assert result["extracted_tool_count"] == 0


def test_render_audit_report_includes_summary_and_table() -> None:
    """render_audit_report returns markdown with summary counts and a table."""
    results = [
        {
            "package_name": "pkg-pass",
            "status": "PASS",
            "details": "all good",
            "stored_tool_count": 2,
            "extracted_tool_count": 2,
            "hash_match": True,
        },
        {
            "package_name": "pkg-drift",
            "status": "DRIFT",
            "details": "hash differs",
            "stored_tool_count": 2,
            "extracted_tool_count": 2,
            "hash_match": False,
        },
        {
            "package_name": "pkg-unreachable",
            "status": "UNREACHABLE",
            "details": "timeout",
            "stored_tool_count": 1,
            "extracted_tool_count": 0,
            "hash_match": False,
        },
    ]
    report = render_audit_report(results)

    assert isinstance(report, str)
    assert "pkg-pass" in report
    assert "pkg-drift" in report
    assert "pkg-unreachable" in report
    assert "PASS" in report
    assert "DRIFT" in report
    assert "total" in report.lower()
    assert "3" in report
    assert "|" in report


def test_verify_passport_uses_latest_version() -> None:
    """Verification inspects versions[-1], the latest version."""
    stale_tool = {
        "name": "stale",
        "description": "Old tool.",
        "parameters": {},
    }
    passport = {
        "package_name": "example-server",
        "ecosystem": "pypi",
        "versions": [
            {
                "version": "1.0.0",
                "tool_signatures": [stale_tool],
                "tool_count": 1,
                "toolset_canonical_hash": _canonical_toolset_hash([stale_tool]),
            },
            {
                "version": "2.0.0",
                "tool_signatures": _STORED_TOOLS,
                "tool_count": len(_STORED_TOOLS),
                "toolset_canonical_hash": _canonical_toolset_hash(_STORED_TOOLS),
            },
        ],
    }
    result = verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=lambda *_args, **_kwargs: _SOURCE_TWO_TOOLS,
    )
    assert result["status"] == "PASS"
    assert result["stored_tool_count"] == 2


def test_verify_passport_accepts_canonicalizer_v2_hash() -> None:
    """A hash produced by the 2.0.0 canonicalizer yields PASS."""
    v2_hash = compute_toolset_canonical_hash(
        _STORED_TOOLS, canonicalizer_version="2.0.0"
    )
    passport = _verification_passport(_STORED_TOOLS, hash_value=v2_hash)
    result = verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=lambda *_args, **_kwargs: _SOURCE_TWO_TOOLS,
    )
    assert result["status"] == "PASS"
    assert result["hash_match"] is True


def test_verify_passport_empty_toolset_passes() -> None:
    """Zero stored and zero extracted tools yield PASS."""
    passport = _verification_passport([])
    result = verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=lambda *_args, **_kwargs: _SOURCE_NO_TOOLS,
    )
    assert result["status"] == "PASS"
    assert result["stored_tool_count"] == 0
    assert result["extracted_tool_count"] == 0


def test_verify_passport_zero_stored_but_tools_upstream() -> None:
    """Zero stored tools against non-empty upstream yields DRIFT."""
    passport = _verification_passport([])
    result = verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=lambda *_args, **_kwargs: _SOURCE_TWO_TOOLS,
    )
    assert result["status"] == "DRIFT"
    assert result["stored_tool_count"] == 0
    assert result["extracted_tool_count"] == 2
    assert result["hash_match"] is False
