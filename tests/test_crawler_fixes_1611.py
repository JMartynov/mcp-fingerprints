"""Regression tests for crawler fixes (Batch A / issue 1611)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcp_fingerprints.crawler import FingerprintGenerator
from mcp_fingerprints.crawler.docker_mcp_registry import (
    fetch_docker_mcp_registry_servers,
)
from mcp_fingerprints.crawler.mcp_registry import fetch_official_registry_servers
from mcp_fingerprints.models import ServerPackageSpec


def _registry_entry(
    name: Any,
    version: str = "1.0.0",
    is_latest: bool = True,
) -> dict[str, Any]:
    server: dict[str, Any] = {
        "name": name,
        "version": version,
        "description": "desc",
        "packages": [{"registryType": "npm", "identifier": str(name)}],
    }
    return {
        "server": server,
        "_meta": {
            "io.modelcontextprotocol.registry/official": {"isLatest": is_latest}
        },
    }


def _make_page_fetcher(
    pages: list[dict[str, Any]],
) -> tuple[Callable[[str], dict[str, Any]], list[str]]:
    state = {"index": 0}
    urls: list[str] = []

    def fetcher(url: str) -> dict[str, Any]:
        urls.append(url)
        page = pages[state["index"]]
        state["index"] += 1
        return page

    return fetcher, urls


def test_add_version_to_spec_preserves_all_metadata() -> None:
    existing = ServerPackageSpec(
        package_name="pkg",
        purl="pkg:npm/pkg",
        ecosystem="npm",
        display_name="Pkg Display",
        description="desc",
        author="Author",
        repository_url="https://github.com/example/pkg",
        homepage_url="https://example.com",
        license="MIT",
        keywords=("kw1", "kw2"),
        aliases=("alias",),
        sources_merged=("npm",),
        dist_tags={"latest": "1.0.0"},
        versions=(),
        transport="streamable-http",
        remote_endpoint="https://remote.example/mcp",
        auth_type="bearer",
        headers_schema={"X-Api-Key": "value"},
        commit_sha="abc123",
        sigstore={"rekor_log_index": 42},
    )

    updated = FingerprintGenerator.add_version_to_spec(
        existing, version="1.0.0", tools=[]
    )

    assert updated.display_name == "Pkg Display"
    assert updated.author == "Author"
    assert updated.homepage_url == "https://example.com"
    assert updated.license == "MIT"
    assert updated.keywords == ("kw1", "kw2")
    assert updated.aliases == ("alias",)
    assert updated.sources_merged == ("npm",)
    assert updated.dist_tags == {"latest": "1.0.0"}
    assert updated.transport == "streamable-http"
    assert updated.remote_endpoint == "https://remote.example/mcp"
    assert updated.auth_type == "bearer"
    assert updated.headers_schema == {"X-Api-Key": "value"}
    assert updated.commit_sha == "abc123"
    assert updated.sigstore == {"rekor_log_index": 42}


def test_fetch_picks_latest_entry_later_on_page_with_limit() -> None:
    pages = [
        {
            "servers": [
                _registry_entry("dup", version="1.0.0", is_latest=False),
                _registry_entry("dup", version="2.0.0", is_latest=True),
            ],
            "metadata": {"nextCursor": None},
        }
    ]
    fetcher, _urls = _make_page_fetcher(pages)
    servers = fetch_official_registry_servers(
        max_pages=5, limit=1, fetcher=fetcher
    )
    assert len(servers) == 1
    assert servers[0]["version"] == "2.0.0"
    assert servers[0]["is_latest"] is True


def test_fetch_skips_non_string_name() -> None:
    pages = [
        {
            "servers": [
                {"server": {"name": 123, "version": "1.0.0"}},
                _registry_entry("valid"),
            ],
            "metadata": {"nextCursor": None},
        }
    ]
    fetcher, _urls = _make_page_fetcher(pages)
    servers = fetch_official_registry_servers(
        max_pages=1, limit=10, fetcher=fetcher
    )
    assert [s["name"] for s in servers] == ["valid"]


def test_fetch_stops_when_next_cursor_repeats() -> None:
    pages = [
        {"servers": [_registry_entry("a")], "metadata": {"nextCursor": "same"}},
        {"servers": [_registry_entry("b")], "metadata": {"nextCursor": "same"}},
        {"servers": [_registry_entry("c")], "metadata": {"nextCursor": None}},
    ]
    fetcher, urls = _make_page_fetcher(pages)
    servers = fetch_official_registry_servers(
        max_pages=5, limit=100, fetcher=fetcher
    )
    assert len(urls) == 2
    assert [s["name"] for s in servers] == ["a", "b"]


_SAMPLE_DOCKER_YAML = """
name: real
image: mcp/real
about:
  description: "Real"
"""


def test_fetch_rejects_traversal_and_encodes_paths() -> None:
    tree_payload = {
        "tree": [
            {"path": "servers/../server.yaml", "type": "blob"},
            {"path": "servers/./server.yaml", "type": "blob"},
            {"path": "servers/real/server.yaml", "type": "blob"},
            {"path": "servers/my server/server.yaml", "type": "blob"},
        ]
    }
    requested: list[str] = []

    def fetcher(url: str) -> object:
        requested.append(url)
        if "git/trees/main" in url:
            return tree_payload
        return _SAMPLE_DOCKER_YAML

    servers = fetch_docker_mcp_registry_servers(limit=10, fetcher=fetcher)
    assert len(servers) == 2
    assert any("servers/real/server.yaml" in u for u in requested)
    assert any("servers/my%20server/server.yaml" in u for u in requested)
    assert all(".." not in u for u in requested if "server.yaml" in u)
