"""Docker MCP Registry (docker/mcp-registry) crawler and YAML parser."""

from __future__ import annotations

import json
import logging
import os
import ssl
import urllib.request
from collections.abc import Callable
from typing import Any

import yaml

logger = logging.getLogger(__name__)

_DOCKER_MCP_REGISTRY_TREE_URL = (
    "https://api.github.com/repos/docker/mcp-registry/git/trees/main?recursive=1"
)
_DOCKER_MCP_REGISTRY_RAW_BASE = (
    "https://raw.githubusercontent.com/docker/mcp-registry/main/"
)


def _get_ssl_context() -> ssl.SSLContext:
    """Return an SSL context that works on macOS (certifi fallback to default)."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def _default_fetch_text(url: str) -> str:
    headers = {"User-Agent": "VerityRedTeam-MCPPassportSync/1.0"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15, context=_get_ssl_context()) as resp:
        return resp.read().decode("utf-8")


def parse_docker_server_yaml(
    yaml_text: str, server_name: str | None = None
) -> dict[str, Any] | None:
    """Parse a docker/mcp-registry ``server.yaml`` document into a normalized dict."""
    if not yaml_text or not isinstance(yaml_text, str) or not yaml_text.strip():
        return None
    try:
        data = yaml.safe_load(yaml_text)
    except yaml.YAMLError:
        return None
    if not isinstance(data, dict):
        return None

    name = str(data.get("name") or server_name or "").strip()
    image = str(data.get("image") or "").strip()

    source = data.get("source") if isinstance(data.get("source"), dict) else {}
    repo_raw = source.get("project")
    repository_url = (
        repo_raw.strip() if isinstance(repo_raw, str) and repo_raw.strip() else None
    )
    commit_raw = source.get("commit")
    commit = (
        commit_raw.strip() if isinstance(commit_raw, str) and commit_raw.strip() else None
    )

    about = data.get("about") if isinstance(data.get("about"), dict) else {}
    title = about.get("title") or name
    description = about.get("description") or ""

    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    category = meta.get("category")

    config = data.get("config") if isinstance(data.get("config"), dict) else {}
    required_env_vars: list[str] = []
    for section_key in ("env", "secrets"):
        section = config.get(section_key)
        if not isinstance(section, list):
            continue
        for item in section:
            env_name = None
            if isinstance(item, dict):
                env_name = item.get("name")
            elif isinstance(item, str):
                env_name = item
            if (
                isinstance(env_name, str)
                and env_name.strip()
                and env_name.strip() not in required_env_vars
            ):
                required_env_vars.append(env_name.strip())

    return {
        "name": name,
        "image": image,
        "repository_url": repository_url,
        "commit": commit,
        "title": title,
        "description": description,
        "category": category,
        "required_env_vars": required_env_vars,
    }


def fetch_docker_mcp_registry_servers(
    limit: int = 100,
    fetcher: Callable[[str], Any] | None = None,
) -> list[dict[str, Any]]:
    """Enumerate and parse docker/mcp-registry servers via the GitHub tree API."""
    if limit <= 0:
        return []

    def _fetch(url: str) -> Any:
        if fetcher is not None:
            return fetcher(url)
        return _default_fetch_text(url)

    try:
        tree_raw = _fetch(_DOCKER_MCP_REGISTRY_TREE_URL)
    except Exception as exc:
        logger.warning("Failed fetching docker/mcp-registry tree: %s", exc)
        return []

    if isinstance(tree_raw, str):
        try:
            tree_data = json.loads(tree_raw)
        except Exception:
            return []
    elif isinstance(tree_raw, dict):
        tree_data = tree_raw
    else:
        return []

    tree = tree_data.get("tree") if isinstance(tree_data, dict) else None
    if not isinstance(tree, list):
        return []

    results: list[dict[str, Any]] = []
    for entry in tree:
        if len(results) >= limit:
            break
        if not isinstance(entry, dict):
            continue
        entry_type = entry.get("type")
        if entry_type is not None and entry_type != "blob":
            continue
        path = entry.get("path")
        if not isinstance(path, str):
            continue
        parts = path.split("/")
        if len(parts) != 3 or parts[0] != "servers" or parts[2] != "server.yaml":
            continue
        server_name = parts[1]
        raw_url = f"{_DOCKER_MCP_REGISTRY_RAW_BASE}{path}"
        try:
            yaml_text = _fetch(raw_url)
        except Exception as exc:
            logger.warning(
                "Failed fetching docker/mcp-registry yaml %s: %s", raw_url, exc
            )
            continue
        if not isinstance(yaml_text, str):
            continue
        parsed = parse_docker_server_yaml(yaml_text, server_name=server_name)
        if parsed is not None:
            results.append(parsed)

    return results
