"""Unit tests for audit_200 deep verification fixes (issue 1611)."""

from __future__ import annotations

import json
import ssl
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import scripts.audit_200_deep_verification as audit
from mcp_fingerprints.ast_parser import dispatcher
from mcp_fingerprints.canonicalizer import build_version_fingerprint
from mcp_fingerprints.sync import http_client


def test_verify_passport_passes_with_build_version_fingerprint_hash(
    monkeypatch,
) -> None:
    raw_tool = {
        "name": "ping",
        "title": "Ping",
        "description": "Ping the server.",
        "inputSchema": {"type": "object", "properties": {}},
        "outputSchema": {
            "type": "object",
            "properties": {"result": {"type": "string"}},
        },
        "annotations": {"readOnlyHint": True},
    }
    fingerprint = build_version_fingerprint("1.0.0", tools=[raw_tool])
    passport = {
        "package_name": "example-server",
        "ecosystem": "pypi",
        "versions": [
            {
                "version": "1.0.0",
                "tool_signatures": [
                    {"name": "ping", "description": raw_tool["description"]}
                ],
                "tool_count": 1,
                "toolset_canonical_hash": fingerprint.toolset_canonical_hash,
            }
        ],
    }

    monkeypatch.setattr(
        dispatcher,
        "parse_mcp_source_code",
        lambda code, language=None: [dict(raw_tool)],
    )

    result = audit.verify_passport_against_source(
        passport,
        Path("data/fingerprints/example-server.json"),
        fetcher=lambda *_args, **_kwargs: "source",
    )
    assert result["status"] == "PASS"
    assert result["hash_match"] is True
    assert result["extracted_tool_count"] == 1


def test_get_ssl_context_delegates_to_http_client_helper(monkeypatch) -> None:
    sentinel = ssl.create_default_context()
    calls: list[str] = []

    def fake_create_ssl_context() -> ssl.SSLContext:
        calls.append("called")
        return sentinel

    monkeypatch.setenv("SSL_CERT_FILE", "/tmp/custom-ca.pem")
    monkeypatch.setattr(http_client, "_create_ssl_context", fake_create_ssl_context)

    ctx = audit._get_ssl_context()
    assert ctx is sentinel
    assert calls == ["called"]


def test_verify_passport_deduplicates_empty_named_tools(monkeypatch) -> None:
    empty_tool = {
        "name": "",
        "description": "Anonymous tool.",
        "parameters": {"type": "object", "properties": {}},
    }

    monkeypatch.setattr(
        dispatcher,
        "parse_mcp_source_code",
        lambda code, language=None: [dict(empty_tool)],
    )
    monkeypatch.setattr(
        audit, "_resolve_owner_repo", lambda passport: ("owner", "repo", None)
    )
    monkeypatch.setattr(
        audit,
        "_fetch_github_sources",
        lambda owner, repo: (
            [(f"code{i}", "py") for i in range(3)],
            None,
        ),
    )

    passport: dict[str, Any] = {
        "package_name": "example-server",
        "ecosystem": "pypi",
        "repository_url": "https://github.com/owner/repo",
        "versions": [
            {
                "version": "1.0.0",
                "tool_signatures": [],
                "tool_count": 0,
                "toolset_canonical_hash": "",
            }
        ],
    }
    result = audit.verify_passport_against_source(
        passport, Path("data/fingerprints/example-server.json")
    )
    assert result["extracted_tool_count"] == 1


def test_fetch_github_sources_cap_allows_15_files(monkeypatch) -> None:
    paths = [f"src/file{i}.py" for i in range(20)]
    tree = json.dumps({"tree": [{"path": p, "type": "blob"} for p in paths]})

    def fake_get(url: str, headers=None, timeout: float = 10.0) -> str:
        if "git/trees" in url:
            return tree
        return "def handler():\n    return None\n"

    monkeypatch.setattr(audit, "_http_get_text", fake_get)
    sources, error = audit._fetch_github_sources("owner", "repo")
    assert error is None
    assert len(sources) == 15
