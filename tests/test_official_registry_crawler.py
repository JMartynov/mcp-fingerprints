"""ATDD tests for the official MCP registry crawler."""

from __future__ import annotations

import json
import urllib.request
from unittest.mock import patch

import pytest
from typing_extensions import Self

from mcp_fingerprints.crawler.mcp_registry import (
    fetch_official_registry_servers,
    parse_official_registry_entry,
)


class _FakeResponse:
    """Minimal context-managed urllib response stub."""

    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def _entry(
    name: str = "io.example/server",
    version: str = "1.0.0",
    description: str = "Example MCP server",
    repository_url: str | None = "https://github.com/example/server",
    packages: list[dict] | None = None,
    remotes: list[dict] | None = None,
    is_latest: bool | None = True,
) -> dict:
    """Build a realistic Official MCP Registry v0.1 entry."""
    server: dict = {
        "name": name,
        "version": version,
        "description": description,
    }
    if repository_url is not None:
        server["repository"] = {"url": repository_url}
    if packages is not None:
        server["packages"] = packages
    if remotes is not None:
        server["remotes"] = remotes
    entry: dict = {"server": server}
    if is_latest is not None:
        entry["_meta"] = {
            "io.modelcontextprotocol.registry/official": {"isLatest": is_latest}
        }
    return entry


def _make_server(name: str, version: str = "1.0.0", is_latest: bool = True) -> dict:
    """Create a registry server entry suitable for list responses."""
    return _entry(
        name=name,
        version=version,
        packages=[{"registryType": "npm", "identifier": name}],
        is_latest=is_latest,
    )


def _fake_urlopen_factory(pages: list[dict], recorded: list[str]):
    """Return a fake urlopen that yields pages in order and records URLs."""
    state = {"index": 0}

    def _fake_urlopen(req, *args, **kwargs):
        url = getattr(req, "full_url", req)
        recorded.append(url)
        page = pages[state["index"]]
        state["index"] += 1
        return _FakeResponse(page)

    return _fake_urlopen


def test_parse_entry_extracts_core_fields_npm() -> None:
    """Parsing an npm entry extracts core fields, remotes, and is_latest."""
    entry = _entry(
        packages=[{"registryType": "npm", "identifier": "@example/server"}],
        remotes=[{"type": "streamable-http", "url": "https://api.example.com/mcp"}],
        is_latest=True,
    )
    parsed = parse_official_registry_entry(entry)

    assert parsed["name"] == "io.example/server"
    assert parsed["version"] == "1.0.0"
    assert parsed["description"] == "Example MCP server"
    assert parsed["repository_url"] == "https://github.com/example/server"
    assert parsed["ecosystem"] == "npm"
    assert parsed["is_latest"] is True
    assert isinstance(parsed["packages"], list)
    assert parsed["packages"][0]["registryType"] == "npm"
    assert parsed["packages"][0]["identifier"] == "@example/server"

    assert len(parsed["remotes"]) == 1
    remote = parsed["remotes"][0]
    assert remote.get("url") == "https://api.example.com/mcp"
    assert remote.get("transport", remote.get("type")) == "streamable-http"


@pytest.mark.parametrize(
    ("registry_type", "expected_ecosystem"),
    [
        ("npm", "npm"),
        ("pypi", "pypi"),
        ("oci", "oci"),
        ("nuget", "nuget"),
    ],
)
def test_parse_entry_infers_ecosystem_from_package_registry_type(
    registry_type: str, expected_ecosystem: str
) -> None:
    """Ecosystem is inferred from the first package registryType."""
    entry = _entry(packages=[{"registryType": registry_type, "identifier": "pkg"}])
    parsed = parse_official_registry_entry(entry)
    assert parsed["ecosystem"] == expected_ecosystem


def test_parse_entry_infers_remote_ecosystem_when_no_packages() -> None:
    """Ecosystem is 'remote' when only remotes are present."""
    entry = _entry(
        packages=[],
        remotes=[{"type": "sse", "url": "https://x.example/sse"}],
    )
    parsed = parse_official_registry_entry(entry)
    assert parsed["ecosystem"] == "remote"


def test_parse_entry_infers_generic_ecosystem_when_no_sources() -> None:
    """Ecosystem is 'generic' when packages and remotes are both empty."""
    entry = _entry(packages=[], remotes=[])
    parsed = parse_official_registry_entry(entry)
    assert parsed["ecosystem"] == "generic"


def test_parse_entry_infers_generic_when_packages_and_remotes_absent() -> None:
    """Ecosystem is 'generic' when packages/remotes are absent entirely."""
    entry = _entry(packages=None, remotes=None)
    parsed = parse_official_registry_entry(entry)
    assert parsed["ecosystem"] == "generic"


def test_parse_entry_is_latest_defaults_false_when_meta_missing() -> None:
    """is_latest defaults to False when the official _meta block is absent."""
    entry = _entry(is_latest=None)
    parsed = parse_official_registry_entry(entry)
    assert parsed["is_latest"] is False


def test_fetch_follows_next_cursor_across_pages() -> None:
    """fetch follows metadata.nextCursor across pages."""
    pages = [
        {"servers": [_make_server("a")], "metadata": {"nextCursor": "cursor-1"}},
        {"servers": [_make_server("b")], "metadata": {"nextCursor": None}},
    ]
    recorded: list[str] = []
    with patch.object(
        urllib.request, "urlopen", new=_fake_urlopen_factory(pages, recorded)
    ):
        servers = fetch_official_registry_servers(max_pages=5, limit=100)

    assert [s["name"] for s in servers] == ["a", "b"]
    assert len(recorded) == 2
    assert "cursor-1" in recorded[1]


def test_fetch_stops_when_no_next_cursor() -> None:
    """fetch stops when metadata.nextCursor is absent."""
    pages = [{"servers": [_make_server("only")], "metadata": {}}]
    recorded: list[str] = []
    with patch.object(
        urllib.request, "urlopen", new=_fake_urlopen_factory(pages, recorded)
    ):
        servers = fetch_official_registry_servers(max_pages=5, limit=100)

    assert len(recorded) == 1
    assert [s["name"] for s in servers] == ["only"]


def test_fetch_stops_at_max_pages() -> None:
    """fetch never requests more than max_pages pages."""
    pages = [
        {"servers": [_make_server(f"s{i}")], "metadata": {"nextCursor": f"c{i}"}}
        for i in range(5)
    ]
    recorded: list[str] = []
    with patch.object(
        urllib.request, "urlopen", new=_fake_urlopen_factory(pages, recorded)
    ):
        servers = fetch_official_registry_servers(max_pages=2, limit=100)

    assert len(recorded) == 2
    assert [s["name"] for s in servers] == ["s0", "s1"]


def test_fetch_stops_at_limit() -> None:
    """fetch stops once limit servers are collected."""
    pages = [
        {
            "servers": [_make_server("s0"), _make_server("s1")],
            "metadata": {"nextCursor": "c0"},
        },
        {"servers": [_make_server("s2")], "metadata": {"nextCursor": None}},
    ]
    recorded: list[str] = []
    with patch.object(
        urllib.request, "urlopen", new=_fake_urlopen_factory(pages, recorded)
    ):
        servers = fetch_official_registry_servers(max_pages=5, limit=1)

    assert len(servers) == 1
    assert servers[0]["name"] == "s0"


def test_fetch_deduplicates_by_name() -> None:
    """Servers with duplicate names are deduplicated."""
    pages = [
        {
            "servers": [_make_server("dup", version="1.0.0"), _make_server("unique")],
            "metadata": {"nextCursor": "c0"},
        },
        {
            "servers": [_make_server("dup", version="2.0.0"), _make_server("other")],
            "metadata": {"nextCursor": None},
        },
    ]
    recorded: list[str] = []
    with patch.object(
        urllib.request, "urlopen", new=_fake_urlopen_factory(pages, recorded)
    ):
        servers = fetch_official_registry_servers(max_pages=5, limit=100)

    names = [s["name"] for s in servers]
    assert names.count("dup") == 1
    assert set(names) == {"dup", "unique", "other"}
    assert len(servers) == 3
