"""200-server deep source-truth verification audit for MCP passports.

This script deterministically samples a stratified cohort of passports from a
fingerprints directory, re-fetches the upstream source code, re-extracts tool
signatures, and compares them (plus the canonical SHA-256 toolset hash) against
what is stored in each passport.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import random
import re
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

_PASSPORT_SKIP_FILES = {"sync_state.json", "index.json", ".passport_index.pickle"}


def _canonicalize_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize tools to ``{name, description, parameters}`` sorted by name."""
    normalized: list[dict[str, Any]] = []
    for tool in sorted(
        tools,
        key=lambda t: (t.get("name") or "") if isinstance(t, dict) else "",
    ):
        if not isinstance(tool, dict):
            continue
        params = tool.get("parameters")
        if params is None:
            params = tool.get("inputSchema") or tool.get("input_schema") or {}
        if not isinstance(params, dict):
            params = {}
        # Treat the empty object schema as equivalent to no parameters for stability.
        if params.get("type") == "object" and not params.get("properties"):
            params = {}
        normalized.append(
            {
                "name": tool.get("name", "") or "",
                "description": tool.get("description", "") or "",
                "parameters": params,
            }
        )
    return normalized


def _canonical_toolset_hash(tools: list[dict[str, Any]]) -> str:
    """Compute the canonical ``sha256:`` toolset fingerprint."""
    payload = json.dumps(
        _canonicalize_tools(tools), sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _is_zero_tool(passport: dict[str, Any]) -> bool:
    versions = passport.get("versions") or []
    if not versions or not isinstance(versions[0], dict):
        return False
    return not (versions[0].get("tool_signatures") or [])


def _passport_key(passport: dict[str, Any]) -> Any:
    name = passport.get("package_name") or passport.get("name")
    return name if name else id(passport)


def select_stratified_200(
    passports: list[dict[str, Any]],
    seed: int = 42,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Deterministically select up to ``limit`` diverse passports from ``passports``."""
    if limit <= 0:
        return []

    rng = random.Random(seed)

    unique: list[dict[str, Any]] = []
    seen_names: set[Any] = set()
    for passport in passports:
        key = _passport_key(passport)
        if key in seen_names:
            continue
        seen_names.add(key)
        unique.append(passport)

    def eco(p: dict[str, Any]) -> str:
        return str(p.get("ecosystem", "") or "").lower()

    def pname(p: dict[str, Any]) -> str:
        return str(p.get("package_name", "") or "")

    cohorts: list[list[dict[str, Any]]] = [
        [p for p in unique if eco(p) == "npm" and pname(p).startswith("@")],
        [p for p in unique if eco(p) == "npm" and not pname(p).startswith("@")],
        [p for p in unique if eco(p) in ("pypi", "python")],
        [p for p in unique if eco(p) in ("go", "golang", "rust", "cargo", "crates")],
        [
            p
            for p in unique
            if eco(p)
            in ("maven", "jvm", "java", "kotlin", "nuget", "dotnet", "csharp", "c#")
        ],
        [p for p in unique if eco(p) in ("oci", "docker", "remote") or p.get("remotes")],
        [p for p in unique if _is_zero_tool(p)],
    ]
    for group in cohorts:
        rng.shuffle(group)

    selected: list[dict[str, Any]] = []
    selected_keys: set[Any] = set()

    max_len = max((len(group) for group in cohorts), default=0)
    for index in range(max_len):
        if len(selected) >= limit:
            break
        for group in cohorts:
            if len(selected) >= limit:
                break
            if index < len(group):
                candidate = group[index]
                key = _passport_key(candidate)
                if key in selected_keys:
                    continue
                selected_keys.add(key)
                selected.append(candidate)

    if len(selected) < limit:
        remaining = [p for p in unique if _passport_key(p) not in selected_keys]
        rng.shuffle(remaining)
        for passport in remaining:
            if len(selected) >= limit:
                break
            key = _passport_key(passport)
            if key in selected_keys:
                continue
            selected_keys.add(key)
            selected.append(passport)

    return selected[:limit]


def _default_fetcher(passport: dict[str, Any], _passport_path: Path) -> str | None:
    """Best-effort upstream source fetcher for default (non-injected) runs."""
    repo = str(passport.get("repository_url") or "")
    headers = {"User-Agent": "VerityRedTeam-Audit/1.0"}
    token = os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    candidates: list[str] = []
    match = re.search(r"github\.com[/:]([^/]+)/([^/#?]+)", repo)
    if match:
        owner = match.group(1)
        repo_name = match.group(2).removesuffix(".git")
        source_files = (
            "src/index.ts",
            "src/index.js",
            "index.ts",
            "index.js",
            "src/server.py",
            "src/main.py",
            "server.py",
            "main.py",
        )
        for branch in ("main", "master"):
            for filename in source_files:
                candidates.append(
                    f"https://raw.githubusercontent.com/{owner}/{repo_name}/{branch}/{filename}"
                )

    for url in candidates:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status == 200:
                    return resp.read().decode("utf-8", errors="replace")
        except Exception:
            continue
    return None


def verify_passport_against_source(
    passport: dict[str, Any],
    passport_path: Path,
    fetcher: Callable[[dict[str, Any], Path], str | None] | None = None,
) -> dict[str, Any]:
    """Verify a single passport's stored tools against re-extracted upstream source."""
    pkg_name = passport.get("package_name", "") or ""
    eco = passport.get("ecosystem", "") or ""

    versions = passport.get("versions") or []
    version_entry = versions[0] if versions and isinstance(versions[0], dict) else {}
    stored_tools = version_entry.get("tool_signatures") or []
    stored_tool_count = len(stored_tools)
    stored_hash = version_entry.get("toolset_canonical_hash") or ""

    def _unreachable(details: str) -> dict[str, Any]:
        return {
            "package_name": pkg_name,
            "ecosystem": eco,
            "status": "UNREACHABLE",
            "stored_tool_count": stored_tool_count,
            "extracted_tool_count": 0,
            "hash_match": False,
            "details": details,
        }

    fetch = fetcher if fetcher is not None else _default_fetcher
    try:
        source = fetch(passport, passport_path)
    except Exception as exc:
        return _unreachable(f"fetcher error: {exc}")

    if not source:
        return _unreachable("no source retrieved from upstream")

    from mcp_fingerprints.ast_parser.dispatcher import parse_mcp_source_code

    try:
        raw_tools = parse_mcp_source_code(source)
    except Exception as exc:
        return _unreachable(f"source parse error: {exc}")

    extracted: list[dict[str, Any]] = []
    for tool in raw_tools or []:
        if not isinstance(tool, dict):
            continue
        params = tool.get("parameters")
        if not isinstance(params, dict):
            params = tool.get("inputSchema") or tool.get("input_schema") or {}
        extracted.append(
            {
                "name": tool.get("name", "") or "",
                "description": tool.get("description", "") or "",
                "parameters": params if isinstance(params, dict) else {},
            }
        )
    extracted_tool_count = len(extracted)

    if extracted_tool_count == 0 and stored_tool_count > 0:
        return {
            "package_name": pkg_name,
            "ecosystem": eco,
            "status": "NO_TOOLS_UPSTREAM",
            "stored_tool_count": stored_tool_count,
            "extracted_tool_count": 0,
            "hash_match": False,
            "details": "no tools extracted from upstream source",
        }

    computed_hash = _canonical_toolset_hash(extracted)
    stored_names = sorted(
        (t.get("name") or "") for t in stored_tools if isinstance(t, dict)
    )
    extracted_names = sorted(t["name"] for t in extracted)
    names_match = stored_names == extracted_names
    hash_match = bool(stored_hash) and computed_hash == stored_hash

    status = "PASS" if (names_match and hash_match) else "DRIFT"
    details = (
        "tool names and canonical hash match"
        if status == "PASS"
        else f"names_match={names_match}, hash_match={hash_match}"
    )
    return {
        "package_name": pkg_name,
        "ecosystem": eco,
        "status": status,
        "stored_tool_count": stored_tool_count,
        "extracted_tool_count": extracted_tool_count,
        "hash_match": hash_match,
        "details": details,
    }


def render_audit_report(results: list[dict[str, Any]]) -> str:
    """Render the audit results as a Markdown report."""
    total = len(results)
    status_counts: dict[str, int] = {}
    for result in results:
        status = str(result.get("status", "UNKNOWN"))
        status_counts[status] = status_counts.get(status, 0) + 1

    lines: list[str] = []
    lines.append("# 200-Server Deep Source-Truth Verification Audit\n")
    lines.append(f"**Total audited passports:** {total}\n")
    lines.append("## Status Summary\n")
    for status in sorted(status_counts):
        lines.append(f"- **{status}**: {status_counts[status]}")
    lines.append("")
    lines.append("## Results\n")
    lines.append(
        "| Package | Status | Stored Tools | Extracted Tools | Hash Match | Details |"
    )
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for result in results:
        pkg = str(result.get("package_name", ""))
        status = str(result.get("status", ""))
        stored = result.get("stored_tool_count", 0)
        extracted = result.get("extracted_tool_count", 0)
        hash_match = result.get("hash_match", False)
        details = str(result.get("details", "")).replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {pkg} | {status} | {stored} | {extracted} | {hash_match} | {details} |"
        )
    return "\n".join(lines) + "\n"


def _load_passports(directory: Path) -> list[tuple[Path, dict[str, Any]]]:
    passports: list[tuple[Path, dict[str, Any]]] = []
    for path in sorted(directory.rglob("*.json")):
        if path.name in _PASSPORT_SKIP_FILES:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict):
            passports.append((path, data))
    return passports


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Deep source-truth verification audit for MCP passports."
    )
    parser.add_argument("--dir", default="data/fingerprints", help="Directory of passport JSON files.")
    parser.add_argument("--limit", type=int, default=200, help="Number of passports to audit.")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic sampling seed.")
    parser.add_argument(
        "--output",
        default="docs/reports/audit_200_deep_verification_2026_12.md",
        help="Markdown report output path.",
    )
    parser.add_argument(
        "--json-output",
        default="docs/reports/audit_200_deep_verification_2026_12.json",
        help="JSON results output path.",
    )
    parser.add_argument("--max-workers", type=int, default=8, help="Concurrent worker threads.")
    args = parser.parse_args()

    directory = Path(args.dir)
    loaded = _load_passports(directory)
    passport_dicts = [data for _, data in loaded]
    path_by_key = {_passport_key(data): path for path, data in loaded}

    selected = select_stratified_200(passport_dicts, seed=args.seed, limit=args.limit)

    def _run(passport: dict[str, Any]) -> dict[str, Any]:
        path = path_by_key.get(_passport_key(passport), Path("unknown.json"))
        return verify_passport_against_source(passport, path)

    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.max_workers) as executor:
        futures = [executor.submit(_run, passport) for passport in selected]
        for future in futures:
            try:
                results.append(future.result())
            except Exception as exc:
                results.append(
                    {
                        "package_name": "unknown",
                        "ecosystem": "",
                        "status": "UNREACHABLE",
                        "stored_tool_count": 0,
                        "extracted_tool_count": 0,
                        "hash_match": False,
                        "details": f"worker error: {exc}",
                    }
                )

    report = render_audit_report(results)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")

    json_path = Path(args.json_output)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Audited {len(results)} passports. Report: {out_path}, JSON: {json_path}")


if __name__ == "__main__":
    main()
