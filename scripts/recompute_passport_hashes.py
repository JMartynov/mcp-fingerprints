"""Recompute deterministic canonical hashes for passport JSON files.

Usage:
    python scripts/recompute_passport_hashes.py data/fingerprints/studio3t-mcp.json
    python scripts/recompute_passport_hashes.py data/fingerprints/
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mcp_fingerprints.canonicalizer import (
    CANONICALIZER_VERSION,
    compute_toolset_canonical_hash,
    extract_tool_signature,
)


def _tool_payload(sig: dict) -> dict:
    """Build the raw MCP-shaped tool payload consumed by the canonicalizer."""
    return {
        "name": sig.get("name", ""),
        "description": sig.get("description", "") or "",
        "inputSchema": sig.get("inputSchema", {}) or {},
        "outputSchema": sig.get("outputSchema"),
        "annotations": sig.get("annotations", {}) or {},
    }


def refresh_version(version: dict) -> None:
    tool_sigs = list(version.get("tool_signatures") or [])
    raw_tools: list[dict] = []
    for sig in tool_sigs:
        if not isinstance(sig, dict):
            continue
        payload = _tool_payload(sig)
        raw_tools.append(payload)
        extracted = extract_tool_signature(
            payload, canonicalizer_version=CANONICALIZER_VERSION
        )
        # Only write the hash fields. Do NOT overwrite inputSchema/parameter
        # metadata with the canonicalizer's normalized form, otherwise the
        # stored hash (computed from the original schema) would no longer
        # match the validator's recomputation from the normalized schema.
        sig["canonical_hash"] = extracted.canonical_hash
        sig["description_hash"] = extracted.description_hash
    version["toolset_canonical_hash"] = compute_toolset_canonical_hash(
        raw_tools, canonicalizer_version=CANONICALIZER_VERSION
    )


def refresh_passport(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    for version in data.get("versions", []) or []:
        refresh_version(version)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str]) -> int:
    args = argv[1:] or [str(ROOT / "data" / "fingerprints")]
    targets: list[Path] = []
    for arg in args:
        p = Path(arg)
        if p.is_dir():
            targets.extend(sorted(p.glob("*.json")))
        else:
            targets.append(p)
    for path in targets:
        refresh_passport(path)
        print(f"Refreshed hashes: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
