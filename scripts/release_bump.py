"""Deterministic release version bumper for mcp-fingerprints."""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

from packaging.version import InvalidVersion, Version

PYPROJECT_REL = "pyproject.toml"
INIT_REL = "src/mcp_fingerprints/__init__.py"
UV_LOCK_REL = "uv.lock"

TARGETS = [
    {
        "rel": PYPROJECT_REL,
        "pattern": re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE),
        "group": 1,
    },
    {
        "rel": INIT_REL,
        "pattern": re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE),
        "group": 1,
    },
    {
        "rel": UV_LOCK_REL,
        "pattern": re.compile(
            r'(name\s*=\s*"mcp-fingerprints"\r?\nversion\s*=\s*")([^"]+)(")'
        ),
        "group": 2,
    },
]


def normalize_version(raw: str) -> str:
    value = raw.strip()
    if value[:1] in ("v", "V"):
        value = value[1:]
    return value


def _replace_version(content: str, pattern: re.Pattern, group: int, new_version: str) -> str:
    def _repl(match: re.Match) -> str:
        start, end = match.span(group)
        return content[match.start():start] + new_version + content[end:match.end()]

    return pattern.sub(_repl, content)


def _read_version(content: str, pattern: re.Pattern, group: int) -> str | None:
    match = pattern.search(content)
    return match.group(group) if match else None


def _collect_existing(root: Path) -> list[tuple[dict, Path]]:
    collected: list[tuple[dict, Path]] = []
    for spec in TARGETS:
        path = root / spec["rel"]
        if path.exists():
            collected.append((spec, path))
    return collected


def _check(existing: list[tuple[dict, Path]], new_version: str | None) -> int:
    versions: list[tuple[str, str | None]] = []
    for spec, path in existing:
        content = path.read_text(encoding="utf-8")
        versions.append(
            (spec["rel"], _read_version(content, spec["pattern"], spec["group"]))
        )

    if new_version is not None:
        reference = new_version
    else:
        reference = None
        for rel, ver in versions:
            if rel == PYPROJECT_REL:
                reference = ver
                break
        if reference is None:
            print(
                "Error: cannot determine reference version from pyproject.toml",
                file=sys.stderr,
            )
            return 1

    if not existing:
        print("Error: no release version files found", file=sys.stderr)
        return 1

    ok = True
    for rel, ver in versions:
        if ver is None:
            print(f"{rel}: (missing)")
            ok = False
        else:
            print(f"{rel}: {ver}")
            if ver != reference:
                ok = False
    return 0 if ok else 1


def _dry_run(existing: list[tuple[dict, Path]], new_version: str) -> int:
    changed_any = False
    for spec, path in existing:
        content = path.read_text(encoding="utf-8")
        updated = _replace_version(content, spec["pattern"], spec["group"], new_version)
        if updated == content:
            continue
        changed_any = True
        diff = difflib.unified_diff(
            content.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=str(path),
            tofile=str(path),
        )
        for line in diff:
            sys.stdout.write(line)
            if not line.endswith("\n"):
                sys.stdout.write("\n")
    if not changed_any:
        print(f"No changes needed (already at {new_version}).")
    return 0


def _apply(existing: list[tuple[dict, Path]], new_version: str) -> int:
    for spec, path in existing:
        content = path.read_text(encoding="utf-8")
        updated = _replace_version(content, spec["pattern"], spec["group"], new_version)
        if updated != content:
            path.write_text(updated, encoding="utf-8")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Bump or check release versions in mcp-fingerprints."
    )
    parser.add_argument(
        "new_version",
        nargs="?",
        help="New version, e.g. 1.4.38 or v1.4.38",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show unified diffs without writing files",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify versions are consistent without writing files",
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Repository root (default: .)",
    )
    args = parser.parse_args(argv)

    new_version = None
    if args.new_version is not None:
        new_version = normalize_version(args.new_version)
        try:
            Version(new_version)
        except InvalidVersion:
            print(f"Error: invalid version: {args.new_version}", file=sys.stderr)
            return 1

    if new_version is None and not args.check:
        print(
            "Error: new_version is required unless --check is used",
            file=sys.stderr,
        )
        return 1

    existing = _collect_existing(Path(args.root))

    if args.check:
        return _check(existing, new_version)
    if args.dry_run:
        return _dry_run(existing, new_version)
    return _apply(existing, new_version)


if __name__ == "__main__":
    sys.exit(main())
