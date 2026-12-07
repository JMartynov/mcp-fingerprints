"""Format human-readable sync deltas for release notes and pull requests.

Pure standard-library implementation: no third-party dependencies.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

try:
    from mention_guard import find_usernames as _find_usernames
except ImportError:  # pragma: no cover - importable as scripts.format_sync_delta
    from scripts.mention_guard import find_usernames as _find_usernames

logger = logging.getLogger("mcp_fingerprints.format_sync_delta")

MAX_CHARS = 50_000
DEFAULT_SOURCES = "mcp-registry, npm, pypi, github, docker"
_IGNORED_FILES = {"index.json", "sync_state.json"}


def version_sort_key(value: Any) -> list[tuple[int, int, str]]:
    """Return a ``str``/``int``-safe sort key for loosely formatted versions."""
    key: list[tuple[int, int, str]] = []
    for token in re.findall(r"\d+|[A-Za-z]+", str(value)):
        if token.isdigit():
            key.append((0, int(token), ""))
        else:
            key.append((1, 0, token.lower()))
    return key


def build_purl(ecosystem: str | None, name: str) -> str:
    """Build a package URL, encoding ``/`` in scoped names as ``%2F``."""
    eco = ecosystem or "generic"
    return f"pkg:{eco}/{str(name).replace('/', '%2F')}"


def load_updates(path: str) -> list[dict[str, Any]]:
    """Load update entries, tolerating missing, empty, or malformed input."""
    if not path:
        return []
    file_path = Path(path)
    if not file_path.is_file():
        logger.info("Updates JSON %s not found; treating as empty", path)
        return []
    try:
        raw = file_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.warning("Could not read updates JSON %s: %s", path, exc)
        return []
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.warning("Malformed updates JSON %s: %s", path, exc)
        return []
    if isinstance(data, dict):
        data = data.get("servers", [])
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def load_passports(dir_path: str) -> dict[str, dict[str, Any]]:
    """Index passports by ``package_name`` (with a lowercase fallback)."""
    index: dict[str, dict[str, Any]] = {}
    root = Path(dir_path)
    if not root.is_dir():
        logger.warning("Fingerprints directory %s does not exist", dir_path)
        return index
    for file_path in sorted(root.glob("*.json")):
        if file_path.name in _IGNORED_FILES:
            continue
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Skipping malformed passport %s: %s", file_path, exc)
            continue
        if not isinstance(data, dict):
            continue
        name = data.get("package_name") or data.get("name")
        if not name:
            continue
        index[str(name)] = data
        index.setdefault(str(name).lower(), data)
    return index


def _latest_version(versions: list[dict[str, Any]]) -> str | None:
    if not versions:
        return None
    best = max(versions, key=lambda item: version_sort_key(item.get("version", "")))
    latest = best.get("version")
    return str(latest) if latest is not None else None


def _find_version_obj(
    versions: list[dict[str, Any]], version: str
) -> dict[str, Any] | None:
    target = str(version)
    for item in versions:
        if isinstance(item, dict) and str(item.get("version")) == target:
            return item
    return None


def _toolset_change(
    entry: dict[str, Any],
    badges: list[Any],
    old_obj: dict[str, Any] | None,
    new_obj: dict[str, Any] | None,
) -> str:
    if entry.get("toolset_change"):
        return str(entry["toolset_change"])

    parts: list[str] = []
    for badge in badges:
        text = str(badge)
        match = re.match(r"\+(\d+)\s+TOOLS?\s+ADDED", text, re.IGNORECASE)
        if match:
            parts.append(f"+{match.group(1)} tools added")
        elif text.strip().upper() == "PARAMETERS UPDATED":
            parts.append("parameters updated")

    if old_obj is not None and new_obj is not None:
        old_tools = [
            tool
            for tool in (old_obj.get("tool_signatures") or [])
            if isinstance(tool, dict)
        ]
        new_tools = [
            tool
            for tool in (new_obj.get("tool_signatures") or [])
            if isinstance(tool, dict)
        ]
        if len(old_tools) != len(new_tools):
            delta = len(new_tools) - len(old_tools)
            sign = "+" if delta > 0 else ""
            parts.append(
                f"tools: {len(old_tools)} → {len(new_tools)} ({sign}{delta})"
            )
            old_names = {tool.get("name") for tool in old_tools}
            new_names = {tool.get("name") for tool in new_tools}
            added_names = sorted(str(name) for name in new_names - old_names if name)
            if added_names:
                shown = ", ".join(added_names[:5])
                if len(added_names) > 5:
                    shown = f"{shown}, +{len(added_names) - 5} more"
                parts.append(f"added: {shown}")

    seen: set[str] = set()
    unique: list[str] = []
    for part in parts:
        if part not in seen:
            seen.add(part)
            unique.append(part)
    return ", ".join(unique)


def collect_entries(
    updates: list[dict[str, Any]],
    passports_index: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split update entries into deterministic ``added`` and ``updated`` lists."""
    added: list[dict[str, Any]] = []
    updated: list[dict[str, Any]] = []

    for entry in updates:
        name = entry.get("name") or entry.get("package_name")
        if not name:
            continue
        name = str(name)
        passport = passports_index.get(name) or passports_index.get(name.lower()) or {}
        if not isinstance(passport, dict):
            passport = {}

        badges = entry.get("badges") or []
        if not isinstance(badges, list):
            badges = []
        is_added = "NEW SERVER" in badges or entry.get("change_type") == "added"

        versions = [
            item for item in (passport.get("versions") or []) if isinstance(item, dict)
        ]
        new_version = str(
            entry.get("version") or _latest_version(versions) or "unknown"
        )
        new_obj = _find_version_obj(versions, new_version)

        ecosystem = entry.get("ecosystem") or passport.get("ecosystem") or "generic"
        purl = (
            entry.get("purl")
            or passport.get("purl")
            or build_purl(ecosystem, name)
        )

        commit_sha = new_obj.get("commit_sha") if new_obj else None
        commit_sha = commit_sha or passport.get("commit_sha") or entry.get("commit_sha")

        item: dict[str, Any] = {
            "name": name,
            "purl": str(purl),
            "version": new_version,
            "repository_url": str(
                entry.get("repository_url")
                or passport.get("repository_url")
                or ""
            ),
            "commit_sha": str(commit_sha) if commit_sha else "",
        }

        if is_added:
            added.append(item)
            continue

        old_version = entry.get("old_version") or entry.get("previous_version")
        old_obj = _find_version_obj(versions, str(old_version)) if old_version else None
        if not old_version and versions:
            ordered = sorted(
                versions, key=lambda v: version_sort_key(v.get("version", ""))
            )
            names = [str(v.get("version")) for v in ordered]
            if new_version in names:
                idx = names.index(new_version)
                if idx > 0:
                    old_version = names[idx - 1]
                    old_obj = ordered[idx - 1]

        item["old_version"] = str(old_version) if old_version else ""
        item["toolset_change"] = _toolset_change(entry, badges, old_obj, new_obj)
        updated.append(item)

    added.sort(key=lambda item: item["name"].lower())
    updated.sort(key=lambda item: item["name"].lower())
    return added, updated


def _display_name(name: str) -> str:
    return f"`{name}`" if "@" in name else name


def _format_added(item: dict[str, Any]) -> str:
    parts = [
        f"**{_display_name(item['name'])}**",
        f"`{item['purl']}`",
        f"`{item['version']}`",
    ]
    if item.get("repository_url"):
        parts.append(f"— {item['repository_url']}")
    if item.get("commit_sha"):
        parts.append(f"— commit `{item['commit_sha'][:7]}`")
    return "- " + " ".join(parts)


def _format_updated(item: dict[str, Any]) -> str:
    parts = [f"**{_display_name(item['name'])}**", f"`{item['purl']}`"]
    if item.get("old_version"):
        parts.append(f"`{item['old_version']} → {item['version']}`")
    else:
        parts.append(f"`{item['version']}`")
    if item.get("toolset_change"):
        parts.append(f"({item['toolset_change']})")
    if item.get("repository_url"):
        parts.append(f"— {item['repository_url']}")
    return "- " + " ".join(parts)


def sanitize_mentions(text: str) -> str:
    """Neutralize any bare ``@username`` mentions so guardrails stay clean."""
    for mention in _find_usernames(text):
        text = text.replace(mention, f"`{mention[1:]}`")
    return text


def render_markdown(
    version: str,
    passports_count: int,
    sha256: str,
    sources: str,
    added: list[dict[str, Any]],
    updated: list[dict[str, Any]],
) -> str:
    """Render the full, uncapped Markdown delta (no tables)."""
    lines: list[str] = [
        f"# MCP Fingerprints — Release Delta v{version}",
        "",
        f"- **Version:** v{version}",
        f"- **Total Passports:** {passports_count}",
        f"- **Added Servers:** {len(added)}",
        f"- **Updated Servers:** {len(updated)}",
        f"- **Snapshot SHA-256:** `{sha256}`",
        f"- **Package-PURL:** `pkg:pypi/mcp-fingerprints@{version}`",
        f"- **Upstream-Sources:** {sources}",
        "",
        f"### Added Servers ({len(added)})",
        "",
    ]
    if added:
        lines.extend(_format_added(item) for item in added)
    else:
        lines.append("- None")
    lines.extend(["", f"### Updated Servers ({len(updated)})", ""])
    if updated:
        lines.extend(_format_updated(item) for item in updated)
    else:
        lines.append("- None")
    lines.append("")
    return sanitize_mentions("\n".join(lines))


def _fit(text: str, limit: int, make_notice) -> str:
    """Truncate ``text`` on line boundaries, appending a notice within ``limit``."""
    lines = text.splitlines()
    total = sum(1 for line in lines if line.startswith("- "))
    kept: list[str] = []
    kept_bullets = 0
    for line in lines:
        candidate = kept + [line]
        candidate_bullets = kept_bullets + (1 if line.startswith("- ") else 0)
        omitted = total - candidate_bullets
        if len("\n".join(candidate)) + len(make_notice(omitted)) > limit:
            break
        kept = candidate
        kept_bullets = candidate_bullets
    omitted = total - kept_bullets
    while kept and len("\n".join(kept)) + len(make_notice(omitted)) > limit:
        kept.pop()
        omitted = total - sum(1 for line in kept if line.startswith("- "))
    return "\n".join(kept) + make_notice(omitted)


def truncate_pr_body(markdown: str, version: str) -> str:
    """Cap the PR body at :data:`MAX_CHARS` with a link to the full delta."""
    if len(markdown) <= MAX_CHARS:
        return markdown
    link = f"web/updates/v{version}.md"

    def make_notice(omitted: int) -> str:
        return (
            f"\n\n> **Note:** Truncated at {MAX_CHARS:,} characters "
            f"({omitted} entries omitted). See the full delta in "
            f"[{link}]({link}) or the attached `RELEASE_DELTA.md`."
        )

    return _fit(markdown, MAX_CHARS, make_notice)


def build_commit_message(
    subject: str, markdown: str, version: str, sources: str
) -> str:
    """Build a capped commit message whose Git trailers are always preserved."""
    trailers = (
        f"Package-PURL: pkg:pypi/mcp-fingerprints@{version}\n"
        f"Upstream-Sources: {sources}\n"
    )
    prefix = f"{subject}\n\n"
    full = prefix + markdown + "\n\n" + trailers
    if len(full) <= MAX_CHARS:
        return full

    link = f"web/updates/v{version}.md"

    def make_notice(omitted: int) -> str:
        return (
            f"\n\n> Truncated ({omitted} entries omitted). "
            f"See the full delta in {link} or the attached RELEASE_DELTA.md."
        )

    body_limit = max(MAX_CHARS - len(prefix) - len("\n\n" + trailers), 0)
    body = _fit(markdown, body_limit, make_notice)
    return prefix + body + "\n\n" + trailers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--updates-json", default="")
    parser.add_argument("--fingerprints-dir", default="data/fingerprints")
    parser.add_argument("--version", required=True)
    parser.add_argument("--passports-count", type=int, default=0)
    parser.add_argument("--sha256", default="")
    parser.add_argument("--sources", default=DEFAULT_SOURCES)
    parser.add_argument("--commit-subject", default="")
    parser.add_argument("--commit-out", default="")
    parser.add_argument("--pr-body-out", default="")
    parser.add_argument("--delta-out", default="")
    parser.add_argument("--web-delta-out", default="")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s"
    )

    version = re.sub(r"^v", "", str(args.version))
    updates = load_updates(args.updates_json)
    passports = load_passports(args.fingerprints_dir)
    added, updated = collect_entries(updates, passports)
    markdown = render_markdown(
        version, args.passports_count, args.sha256, args.sources, added, updated
    )

    subject = args.commit_subject or (
        f"chore(release): bump version to v{version} and sync MCP fingerprints"
    )

    if args.delta_out:
        Path(args.delta_out).write_text(markdown + "\n", encoding="utf-8")

    web_delta_out = args.web_delta_out
    if not web_delta_out and args.delta_out and args.updates_json:
        parent = Path(args.updates_json).parent
        if parent.is_dir():
            candidate = parent / f"v{version}.md"
            if str(candidate) != str(Path(args.delta_out)):
                web_delta_out = str(candidate)
    if web_delta_out:
        target = Path(web_delta_out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(markdown + "\n", encoding="utf-8")

    if args.pr_body_out:
        Path(args.pr_body_out).write_text(
            truncate_pr_body(markdown, version), encoding="utf-8"
        )
    if args.commit_out:
        Path(args.commit_out).write_text(
            build_commit_message(subject, markdown, version, args.sources),
            encoding="utf-8",
        )

    logger.info(
        "Formatted delta for v%s: %d added, %d updated",
        version,
        len(added),
        len(updated),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
