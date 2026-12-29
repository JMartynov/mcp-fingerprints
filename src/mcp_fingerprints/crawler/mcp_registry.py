"""Official MCP Registry v0.1 crawler and entry parser."""

from __future__ import annotations

import json
import logging
import ssl
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

_OFFICIAL_REGISTRY_BASE_URL = "https://registry.modelcontextprotocol.io/v0.1/servers"


def _get_ssl_context() -> ssl.SSLContext:
    """Return an SSL context that works on macOS (certifi fallback to default)."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def parse_official_registry_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Parse a single Official MCP Registry v0.1 entry into a normalized dict.

    Handles both wrapped entries (``{"server": {...}, "_meta": {...}}``) and
    bare server dicts gracefully.
    """
    entry = entry if isinstance(entry, dict) else {}
    server = entry.get("server")
    if not isinstance(server, dict):
        server = entry

    name = server.get("name", "") or ""
    version = server.get("version", "") or ""
    description = server.get("description", "") or ""

    repository = server.get("repository") or {}
    repository_url = repository.get("url") if isinstance(repository, dict) else None

    raw_packages = server.get("packages")
    packages = list(raw_packages) if isinstance(raw_packages, list) else []
    raw_remotes = server.get("remotes")
    remotes = list(raw_remotes) if isinstance(raw_remotes, list) else []

    meta = entry.get("_meta") if isinstance(entry, dict) else None
    official_meta = {}
    if isinstance(meta, dict):
        official_meta = meta.get("io.modelcontextprotocol.registry/official") or {}
    is_latest = bool(
        official_meta.get("isLatest", False) if isinstance(official_meta, dict) else False
    )

    ecosystem = "generic"
    if packages and isinstance(packages[0], dict):
        registry_type = packages[0].get("registryType")
        if isinstance(registry_type, str) and registry_type.strip():
            ecosystem = registry_type.strip().lower()
        elif remotes:
            ecosystem = "remote"
    elif remotes:
        ecosystem = "remote"

    return {
        "name": name,
        "version": version,
        "description": description,
        "repository_url": repository_url,
        "packages": packages,
        "remotes": remotes,
        "is_latest": is_latest,
        "ecosystem": ecosystem,
    }


def fetch_official_registry_servers(
    max_pages: int = 50,
    limit: int = 100,
    updated_since: str | None = None,
    fetcher: Callable[[str], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Fetch and parse servers from the Official MCP Registry with cursor pagination."""
    if max_pages <= 0 or limit <= 0:
        return []

    results: list[dict[str, Any]] = []
    name_to_index: dict[str, int] = {}
    cursor: str | None = None

    for _ in range(max_pages):
        query_params: list[str] = []
        if cursor:
            query_params.append("cursor=" + urllib.parse.quote(cursor, safe=""))
        if updated_since:
            query_params.append("updated_since=" + urllib.parse.quote(updated_since, safe=""))
        url = _OFFICIAL_REGISTRY_BASE_URL
        if query_params:
            url += "?" + "&".join(query_params)

        try:
            if fetcher is not None:
                data = fetcher(url)
            else:
                req = urllib.request.Request(
                    url, headers={"User-Agent": "VerityRedTeam-MCPPassportSync/1.0"}
                )
                with urllib.request.urlopen(
                    req, timeout=15, context=_get_ssl_context()
                ) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            logger.warning("Failed fetching official registry page %s: %s", url, exc)
            break

        if not isinstance(data, dict):
            break

        servers_on_page = data.get("servers") or []
        if not isinstance(servers_on_page, list):
            break
        for entry in servers_on_page:
            parsed = parse_official_registry_entry(entry)
            name = parsed.get("name", "")
            if not name:
                continue
            if name in name_to_index:
                existing_idx = name_to_index[name]
                existing = results[existing_idx]
                if (
                    existing.get("is_latest") is not True
                    and parsed.get("is_latest") is True
                ):
                    results[existing_idx] = parsed
                continue
            name_to_index[name] = len(results)
            results.append(parsed)
            if len(results) >= limit:
                return results[:limit]

        if not servers_on_page:
            break

        metadata = data.get("metadata") or {}
        next_cursor = metadata.get("nextCursor") if isinstance(metadata, dict) else None
        if not isinstance(next_cursor, str) or not next_cursor:
            break
        cursor = next_cursor

    return results[:limit]
