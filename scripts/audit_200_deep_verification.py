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
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp_fingerprints.canonicalizer import compute_toolset_canonical_hash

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
    if not versions or not isinstance(versions[-1], dict):
        return False
    return not (versions[-1].get("tool_signatures") or [])


def _passport_key(passport: dict[str, Any]) -> Any:
    name = passport.get("package_name") or passport.get("name")
    if not name:
        return id(passport)
    ecosystem = str(passport.get("ecosystem", "") or "").lower()
    return (ecosystem, str(name))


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


def _get_ssl_context() -> ssl.SSLContext:
    """Return an SSL context that works on macOS (certifi / project helper)."""
    try:
        from mcp_fingerprints.sync.http_client import _create_ssl_context

        ctx = _create_ssl_context()
        if ctx is not None:
            return ctx
    except Exception:
        pass
    return ssl.create_default_context()


def _build_github_headers(
    token: str | None = None, raw: bool = False
) -> dict[str, str]:
    headers = {"User-Agent": "VerityRedTeam-Audit/1.0"}
    headers["Accept"] = "*/*" if raw else "application/vnd.github+json"
    tok = token if token is not None else os.environ.get("GH_TOKEN")
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    return headers


def _http_get_text(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> str:
    req = urllib.request.Request(
        url, headers=headers or {"User-Agent": "VerityRedTeam-Audit/1.0"}
    )
    with urllib.request.urlopen(
        req, context=_get_ssl_context(), timeout=timeout
    ) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _parse_github_slug(url: str) -> tuple[str, str] | None:
    match = re.search(r"github\.com[/:]([^/]+)/([^/#?]+)", url or "")
    if not match:
        return None
    owner = match.group(1)
    repo = match.group(2).removesuffix(".git").strip()
    if not owner or not repo:
        return None
    return owner, repo


def _extract_github_from_npm(package_name: str) -> str | None:
    url = f"https://registry.npmjs.org/{urllib.parse.quote(package_name, safe='@')}"
    try:
        data = json.loads(
            _http_get_text(
                url,
                {"User-Agent": "VerityRedTeam-Audit/1.0", "Accept": "application/json"},
            )
        )
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    candidates: list[str] = []
    repository = data.get("repository")
    if isinstance(repository, str):
        candidates.append(repository)
    elif isinstance(repository, dict):
        repo_url = repository.get("url")
        if isinstance(repo_url, str):
            candidates.append(repo_url)
    if isinstance(data.get("homepage"), str):
        candidates.append(data["homepage"])
    bugs = data.get("bugs")
    if isinstance(bugs, dict) and isinstance(bugs.get("url"), str):
        candidates.append(bugs["url"])
    for candidate in candidates:
        if "github.com" in candidate:
            return candidate
    return None


def _extract_github_from_pypi(package_name: str) -> str | None:
    url = f"https://pypi.org/pypi/{urllib.parse.quote(package_name)}/json"
    try:
        data = json.loads(
            _http_get_text(
                url,
                {"User-Agent": "VerityRedTeam-Audit/1.0", "Accept": "application/json"},
            )
        )
    except Exception:
        return None
    info = data.get("info") if isinstance(data, dict) else None
    if not isinstance(info, dict):
        return None
    candidates: list[str] = []
    project_urls = info.get("project_urls")
    if isinstance(project_urls, dict):
        for key in (
            "Source",
            "Repository",
            "Homepage",
            "Code",
            "GitHub",
            "Source Code",
        ):
            value = project_urls.get(key)
            if isinstance(value, str):
                candidates.append(value)
        for value in project_urls.values():
            if isinstance(value, str):
                candidates.append(value)
    home_page = info.get("home_page")
    if isinstance(home_page, str):
        candidates.append(home_page)
    for candidate in candidates:
        if "github.com" in candidate:
            return candidate
    return None


def _resolve_owner_repo(
    passport: dict[str, Any],
) -> tuple[str | None, str | None, str | None]:
    repository_url = str(passport.get("repository_url") or "").strip()
    if repository_url:
        parsed = _parse_github_slug(repository_url)
        if parsed:
            return parsed[0], parsed[1], None

    ecosystem = str(passport.get("ecosystem") or "").lower()
    package_name = str(passport.get("package_name") or "").strip()
    derived: str | None = None
    if package_name and ecosystem == "npm":
        derived = _extract_github_from_npm(package_name)
    elif package_name and ecosystem in ("pypi", "python"):
        derived = _extract_github_from_pypi(package_name)
    if derived:
        parsed = _parse_github_slug(derived)
        if parsed:
            return parsed[0], parsed[1], None

    if not repository_url:
        return None, None, "no repository_url"
    return None, None, f"non-GitHub repository_url: {repository_url}"


_SUPPORTED_SOURCE_EXTS = {
    "ts",
    "js",
    "mjs",
    "py",
    "go",
    "rs",
    "java",
    "kt",
    "cs",
    "php",
    "rb",
    "swift",
}
_EXCLUDED_DIR_NAMES = {
    "node_modules",
    "dist",
    "build",
    ".venv",
    "venv",
    "__pycache__",
    "vendor",
    "target",
}
_FALLBACK_SOURCE_FILES = (
    "src/index.ts",
    "src/index.js",
    "index.ts",
    "index.js",
    "src/server.py",
    "src/main.py",
    "server.py",
    "main.py",
    "main.go",
    "src/main.rs",
    "src/lib.rs",
)


def _is_candidate_source(path: str) -> bool:
    lower = path.lower()
    parts = lower.split("/")
    if not parts:
        return False
    filename = parts[-1]
    if not filename.endswith(tuple(f".{ext}" for ext in _SUPPORTED_SOURCE_EXTS)):
        return False
    if filename.endswith(".d.ts"):
        return False
    directories = parts[:-1]
    if any(d in _EXCLUDED_DIR_NAMES for d in directories):
        return False
    if any(d in ("test", "tests") for d in directories):
        return False
    return not (
        filename.startswith("test_")
        or "_test." in filename
        or ".test." in filename
        or ".spec." in filename
    )


def _rank_candidate(path: str) -> tuple[int, int, str]:
    lower = path.lower()
    depth = lower.count("/")
    filename = lower.rsplit("/", 1)[-1]
    base = filename.rsplit(".", 1)[0]
    score = 100
    if base in ("index", "server", "main", "app"):
        score -= 30
    if any(segment in f"/{lower}" for segment in ("/tools/", "/tool/", "/handlers/")):
        score -= 20
    if lower.startswith("src/") or "/src/" in lower:
        score -= 10
    if "mcp" in lower:
        score -= 5
    return (score + depth, depth, path)


def _fetch_github_sources(
    owner: str, repo: str
) -> tuple[list[tuple[str, str]], str | None]:
    token = os.environ.get("GH_TOKEN")
    tree_url = f"https://api.github.com/repos/{owner}/{repo}/git/trees/HEAD?recursive=1"
    candidates: list[str] = []
    error_reason: str | None = None

    try:
        tree_text = _http_get_text(
            tree_url, _build_github_headers(token=token), timeout=10.0
        )
        tree_data = json.loads(tree_text)
        blobs = [
            entry.get("path", "")
            for entry in tree_data.get("tree", [])
            if isinstance(entry, dict) and entry.get("type") == "blob"
        ]
        candidates = [p for p in blobs if p and _is_candidate_source(p)]
    except urllib.error.HTTPError as exc:
        error_reason = f"HTTP {exc.code} from GitHub"
    except Exception as exc:
        error_reason = f"GitHub tree API error: {exc}"

    if error_reason is not None:
        for branch in ("main", "master"):
            for filename in _FALLBACK_SOURCE_FILES:
                url = (
                    f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{filename}"
                )
                try:
                    code = _http_get_text(
                        url,
                        _build_github_headers(token=token, raw=True),
                        timeout=10.0,
                    )
                except Exception:
                    continue
                if code:
                    ext = filename.rsplit(".", 1)[-1].lower()
                    if ext == "mjs":
                        ext = "js"
                    return [(code, ext)], None
        return [], error_reason

    if not candidates:
        return [], "no matching source files"

    candidates.sort(key=_rank_candidate)
    top_candidates = candidates[:15]

    sources: list[tuple[str, str]] = []
    for path in top_candidates:
        quoted = urllib.parse.quote(path, safe="/")
        url = f"https://raw.githubusercontent.com/{owner}/{repo}/HEAD/{quoted}"
        try:
            code = _http_get_text(
                url, _build_github_headers(token=token, raw=True), timeout=10.0
            )
        except Exception:
            continue
        if code:
            ext = path.rsplit(".", 1)[-1].lower()
            if ext == "mjs":
                ext = "js"
            sources.append((code, ext))

    if not sources:
        return [], "no source content retrieved from GitHub"
    return sources, None


def verify_passport_against_source(
    passport: dict[str, Any],
    passport_path: Path,
    fetcher: Callable[[dict[str, Any], Path], str | None] | None = None,
) -> dict[str, Any]:
    """Verify a single passport's stored tools against re-extracted upstream source."""
    pkg_name = passport.get("package_name", "") or ""
    eco = passport.get("ecosystem", "") or ""

    versions = passport.get("versions") or []
    version_entry = versions[-1] if versions and isinstance(versions[-1], dict) else {}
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

    single_source = fetcher is not None
    if fetcher is not None:
        try:
            source = fetcher(passport, passport_path)
        except Exception as exc:
            return _unreachable(f"fetcher error: {exc}")
        if not source:
            return _unreachable("no source retrieved from upstream")
        sources: list[tuple[str, str | None]] = [(source, None)]
    else:
        owner, repo, resolve_error = _resolve_owner_repo(passport)
        if not owner or not repo:
            return _unreachable(resolve_error or "no repository_url")
        fetched_sources, fetch_error = _fetch_github_sources(owner, repo)
        if not fetched_sources:
            return _unreachable(fetch_error or "no source retrieved from upstream")
        sources = [(code, ext) for code, ext in fetched_sources]

    from mcp_fingerprints.ast_parser.dispatcher import parse_mcp_source_code

    extracted: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    seen_empty_keys: set[tuple[str, str, str]] = set()
    for code, ext in sources:
        try:
            if ext:
                raw_tools = parse_mcp_source_code(code, language=ext)
            else:
                raw_tools = parse_mcp_source_code(code)
        except Exception as exc:
            if single_source:
                return _unreachable(f"source parse error: {exc}")
            continue

        for tool in raw_tools or []:
            if not isinstance(tool, dict):
                continue
            name = tool.get("name", "") or ""
            params = tool.get("parameters")
            if not isinstance(params, dict):
                params = tool.get("inputSchema") or tool.get("input_schema") or {}
            normalized_params = params if isinstance(params, dict) else {}

            if name:
                if name in seen_names:
                    continue
                seen_names.add(name)
            else:
                empty_key = (
                    name,
                    str(tool.get("description", "") or ""),
                    json.dumps(
                        normalized_params, sort_keys=True, separators=(",", ":")
                    ),
                )
                if empty_key in seen_empty_keys:
                    continue
                seen_empty_keys.add(empty_key)

            extracted_tool: dict[str, Any] = {
                "name": name,
                "description": tool.get("description", "") or "",
                "parameters": normalized_params,
            }
            for optional_key in ("outputSchema", "annotations", "title"):
                if optional_key in tool:
                    extracted_tool[optional_key] = tool[optional_key]
            extracted.append(extracted_tool)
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

    canonical_extracted = _canonicalize_tools(extracted)
    candidate_hashes = {
        compute_toolset_canonical_hash(
            canonical_extracted, canonicalizer_version="2.0.0"
        ),
        compute_toolset_canonical_hash(
            canonical_extracted, canonicalizer_version="1.x"
        ),
        compute_toolset_canonical_hash(
            extracted, canonicalizer_version="2.0.0"
        ),
        compute_toolset_canonical_hash(
            extracted, canonicalizer_version="1.x"
        ),
        _canonical_toolset_hash(extracted),
    }
    stored_names = sorted(
        (t.get("name") or "") for t in stored_tools if isinstance(t, dict)
    )
    extracted_names = sorted(t["name"] for t in extracted)
    names_match = stored_names == extracted_names

    if stored_tool_count == 0 and extracted_tool_count == 0:
        hash_match = (not stored_hash) or (stored_hash in candidate_hashes)
        status = "PASS" if hash_match else "DRIFT"
        details = (
            "empty toolset (0 == 0)"
            if status == "PASS"
            else f"names_match={names_match}, hash_match={hash_match}"
        )
    else:
        hash_match = bool(stored_hash) and stored_hash in candidate_hashes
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
