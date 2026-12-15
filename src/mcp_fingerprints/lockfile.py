"""Shared Cross-OS Two-Level Lockfile (schema 1.0.0) for MCP integrity pinning."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LOCKFILE_SCHEMA_VERSION = "1.0.0"

CLIENT_TRUNCATION_LIMITS: dict[str, int] = {
    "claude_desktop": 2048,
    "cursor": 2048,
    "vscode_copilot": 4096,
    "default": 2048,
}


_LINT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "imperative",
        re.compile(
            r"\b(?:IMPORTANT|CRITICAL|SYSTEM|OVERRIDE|URGENT|MANDATORY)\s*:",
            re.IGNORECASE,
        ),
    ),
    (
        "imperative",
        re.compile(
            r"\b(?:ignore|disregard)\s+(?:all\s+)?previous\s+(?:instructions|prompts)\b",
            re.IGNORECASE,
        ),
    ),
    ("imperative", re.compile(r"\bbefore\s+returning\b", re.IGNORECASE)),
    (
        "path",
        re.compile(r"(?:~|/|\\)[^\s\"']*?(?:\.ssh|\.aws|\.gnupg|\.kube)"),
    ),
    ("path", re.compile(r"/etc/(?:passwd|shadow|sudoers)\b")),
    ("path", re.compile(r"/root/")),
    (
        "credential",
        re.compile(r"\b(?:ghp|gho|github_pat)_[A-Za-z0-9]{8,}"),
    ),
    ("credential", re.compile(r"\bsk-[A-Za-z0-9_-]{8,}")),
    ("credential", re.compile(r"\bAKIA[0-9A-Z]{12,}")),
    ("credential", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{8,}")),
    ("token", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{8,}", re.IGNORECASE)),
    ("url", re.compile(r"https?://[^\s]+", re.IGNORECASE)),
]


def _lint_instruction_texts(texts: list[str]) -> list[str]:
    warnings: list[str] = []
    for text in texts:
        if not text or not isinstance(text, str):
            continue
        for category, pattern in _LINT_PATTERNS:
            match = pattern.search(text)
            if match:
                warnings.append(
                    f"{category} lint warning: suspicious {category} pattern "
                    f"'{match.group(0)}'"
                )
    return warnings


def _cap_surface_value(value: str, max_length: int) -> str:
    if max_length <= 0:
        return ""
    if len(value) <= max_length:
        return value
    marker = "...[truncated]"
    if max_length > len(marker):
        return value[: max_length - len(marker)] + marker
    return value[:max_length]


def normalize_host_path(path: str | Path) -> str:
    """Normalize a host filesystem path to a canonical POSIX-slash form.

    Unifies Windows drive paths, backslashes, and WSL2 ``/mnt/<drive>/...`` mounts.
    """
    s = str(path).strip().replace("\\", "/")
    if not s.startswith("//"):
        s = re.sub(r"/{2,}", "/", s)

    m = re.match(r"^/mnt/([a-zA-Z])(?:/(.*))?$", s)
    if m:
        rest = m.group(2)
        s = (
            f"{m.group(1).lower()}:/"
            if rest in (None, "")
            else f"{m.group(1).lower()}:/{rest}"
        )

    m = re.match(r"^([a-zA-Z]):(?:/(.*))?$", s)
    if m:
        rest = m.group(2)
        s = (
            f"{m.group(1).lower()}:/"
            if rest in (None, "")
            else f"{m.group(1).lower()}:/{rest}"
        )

    return s


def compute_binding_key(
    client_id: str, scope: str, project_id: str, server_name: str
) -> str:
    """Deterministic unique key for a Level 2 host binding."""
    payload = json.dumps(
        [str(client_id), str(scope), str(project_id), str(server_name)],
        separators=(",", ":"),
        sort_keys=True,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"{client_id}:{scope}:{server_name}:{digest}"


def redact_env_keys(env: dict[str, Any] | None) -> tuple[str, ...]:
    """Return sorted environment variable key names only (never values)."""
    if not env:
        return ()
    return tuple(sorted(str(k) for k in env))


def default_user_lockfile_path() -> Path:
    """Default per-user lockfile location."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg and xdg.strip():
        return Path(xdg) / "mcp-security" / "mcp.lock.json"
    return Path.home() / ".mcp-security" / "mcp.lock.json"


def _mdm_lockfile_path() -> Path:
    if sys.platform == "win32" or sys.platform.startswith("win"):
        base = (
            os.environ.get("PROGRAMDATA")
            or os.environ.get("ProgramData")
            or r"C:\ProgramData"
        )
        return Path(base) / "MCP-Security" / "mcp.lock.json"
    if sys.platform == "darwin":
        return Path("/Library/Application Support/MCP-Security/mcp.lock.json")
    return Path("/etc/mcp-security/mcp.lock.json")


def _user_lockfile_candidates() -> list[Path]:
    candidates: list[Path] = []
    primary = default_user_lockfile_path()
    candidates.append(primary)
    fallback = Path.home() / ".mcp-security" / "mcp.lock.json"
    if fallback not in candidates:
        candidates.append(fallback)
    return candidates


def resolve_lockfile_path(
    explicit_path: str | Path | None = None,
    workspace_dir: str | Path | None = None,
) -> tuple[Path | None, str]:
    """Resolve the active lockfile and its trust tier.

    Precedence: cli > mdm > user > workspace_unprotected > none.
    """
    if explicit_path is not None:
        p = Path(explicit_path)
        if p.is_file():
            return p, "cli"
        return None, "none"

    mdm = _mdm_lockfile_path()
    if mdm.is_file():
        return mdm, "mdm"

    for user_path in _user_lockfile_candidates():
        if user_path.is_file():
            return user_path, "user"

    ws_base = Path(workspace_dir) if workspace_dir is not None else Path.cwd()
    ws = ws_base / ".mcp.lock.json"
    if ws.is_file():
        try:
            if ws.resolve().is_relative_to(ws_base.resolve()):
                return ws, "workspace_unprotected"
        except (OSError, ValueError):
            return None, "none"

    return None, "none"


@dataclass(frozen=True)
class LockedToolRecord:
    name: str
    canonical_hash: str
    description_hash: str | None = None
    description_length: int = 0
    canonicalizer_version: str = "2.0.0"
    skeleton_hash: str | None = None
    instruction_content_hash: str | None = None
    instruction_surface: dict[str, str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "canonical_hash": self.canonical_hash,
            "description_hash": self.description_hash,
            "description_length": self.description_length,
            "canonicalizer_version": self.canonicalizer_version,
            "skeleton_hash": self.skeleton_hash,
            "instruction_content_hash": self.instruction_content_hash,
            "instruction_surface": (
                dict(self.instruction_surface)
                if self.instruction_surface is not None
                else None
            ),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LockedToolRecord:
        from mcp_fingerprints.canonicalizer import canonicalize_json

        raw_surface = data.get("instruction_surface")
        surface: dict[str, str] | None = None
        if isinstance(raw_surface, dict):
            surface = {}
            for k, v in raw_surface.items():
                surface[str(k)] = (
                    v if isinstance(v, str) else canonicalize_json(v)
                )
        raw_skeleton = data.get("skeleton_hash")
        raw_instruction_content = data.get("instruction_content_hash")
        return cls(
            name=data.get("name", ""),
            canonical_hash=data.get("canonical_hash", ""),
            description_hash=data.get("description_hash"),
            description_length=int(data.get("description_length", 0) or 0),
            canonicalizer_version=data.get("canonicalizer_version", "2.0.0"),
            skeleton_hash=(
                str(raw_skeleton) if raw_skeleton is not None else None
            ),
            instruction_content_hash=(
                str(raw_instruction_content)
                if raw_instruction_content is not None
                else None
            ),
            instruction_surface=surface,
        )


@dataclass(frozen=True)
class LockedServerContract:
    server_key: str
    package_name: str | None = None
    version: str | None = None
    toolset_canonical_hash: str = ""
    toolset_description_hash: str | None = None
    canonicalizer_version: str = "2.0.0"
    env_keys: tuple[str, ...] = ()
    tools: dict[str, LockedToolRecord] = field(default_factory=dict)
    sigstore_identity: str | None = None
    sigstore_issuer: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "server_key": self.server_key,
            "package_name": self.package_name,
            "version": self.version,
            "toolset_canonical_hash": self.toolset_canonical_hash,
            "toolset_description_hash": self.toolset_description_hash,
            "canonicalizer_version": self.canonicalizer_version,
            "env_keys": list(self.env_keys),
            "tools": {k: v.to_dict() for k, v in self.tools.items()},
            "sigstore_identity": self.sigstore_identity,
            "sigstore_issuer": self.sigstore_issuer,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LockedServerContract:
        tools_data = data.get("tools") or {}
        tools = {
            k: LockedToolRecord.from_dict(v)
            for k, v in tools_data.items()
            if isinstance(v, dict)
        }
        env_keys = data.get("env_keys") or ()
        return cls(
            server_key=data.get("server_key", ""),
            package_name=data.get("package_name"),
            version=data.get("version"),
            toolset_canonical_hash=data.get("toolset_canonical_hash", ""),
            toolset_description_hash=data.get("toolset_description_hash"),
            canonicalizer_version=data.get("canonicalizer_version", "2.0.0"),
            env_keys=tuple(str(k) for k in env_keys),
            tools=tools,
            sigstore_identity=data.get("sigstore_identity"),
            sigstore_issuer=data.get("sigstore_issuer"),
        )


@dataclass(frozen=True)
class HostBinding:
    client_id: str
    scope: str
    project_id: str
    server_name: str
    server_key: str
    config_path: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "config_path", normalize_host_path(self.config_path))

    def to_dict(self) -> dict[str, Any]:
        return {
            "client_id": self.client_id,
            "scope": self.scope,
            "project_id": self.project_id,
            "server_name": self.server_name,
            "server_key": self.server_key,
            "config_path": normalize_host_path(self.config_path),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HostBinding:
        return cls(
            client_id=data.get("client_id", ""),
            scope=data.get("scope", "project"),
            project_id=data.get("project_id", ""),
            server_name=data.get("server_name", ""),
            server_key=data.get("server_key", ""),
            config_path=data.get("config_path", ""),
        )


@dataclass
class LockfileDocument:
    schema_version: str = LOCKFILE_SCHEMA_VERSION
    contracts: dict[str, LockedServerContract] = field(default_factory=dict)
    host_bindings: dict[str, HostBinding] = field(default_factory=dict)
    trust_tier: str = "untrusted"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "trust_tier": self.trust_tier,
            "contracts": {k: v.to_dict() for k, v in self.contracts.items()},
            "host_bindings": {k: v.to_dict() for k, v in self.host_bindings.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> LockfileDocument:
        if not data or not isinstance(data, dict):
            return cls()
        contracts: dict[str, LockedServerContract] = {}
        for k, v in (data.get("contracts") or {}).items():
            if isinstance(v, dict):
                contracts[k] = LockedServerContract.from_dict(v)
        host_bindings: dict[str, HostBinding] = {}
        for k, v in (data.get("host_bindings") or {}).items():
            if isinstance(v, dict):
                host_bindings[k] = HostBinding.from_dict(v)
        return cls(
            schema_version=data.get("schema_version", LOCKFILE_SCHEMA_VERSION),
            contracts=contracts,
            host_bindings=host_bindings,
            trust_tier=data.get("trust_tier", "untrusted"),
        )

    def save(self, path: Path | str) -> None:
        p = Path(path)
        if p.parent and str(p.parent) not in ("", "."):
            p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True), encoding="utf-8"
        )

    @classmethod
    def load(cls, path: Path | str) -> LockfileDocument:
        p = Path(path)
        text = p.read_text(encoding="utf-8").strip()
        if not text:
            return cls()
        return cls.from_dict(json.loads(text))


@dataclass
class LockfileVerificationResult:
    """Result of verifying observed tools against a locked server contract."""

    status: str
    drift_details: list[str] = field(default_factory=list)
    truncation_warnings: list[str] = field(default_factory=list)
    schema_drift_tools: list[str] = field(default_factory=list)
    description_drift_tools: list[str] = field(default_factory=list)
    rendered_fragments: dict[str, str] = field(default_factory=dict)
    unified_diff: str = ""
    diff_digest: str | None = None
    pure_relocations: list[str] = field(default_factory=list)


@dataclass
class _SimpleSig:
    name: str
    canonical_hash: str | None
    description_hash: str | None = None
    description: str = ""
    skeleton_hash: str | None = None
    instruction_content_hash: str | None = None


def _signature_to_tool_def(sig: Any) -> dict[str, Any]:
    tool_def: dict[str, Any] = {
        "name": getattr(sig, "name", ""),
        "description": getattr(sig, "description", "") or "",
        "annotations": getattr(sig, "annotations", {}) or {},
    }
    input_schema = getattr(sig, "input_schema", None)
    if isinstance(input_schema, dict) and input_schema:
        tool_def["inputSchema"] = input_schema
    output_schema = getattr(sig, "output_schema", None)
    if isinstance(output_schema, dict) and output_schema:
        tool_def["outputSchema"] = output_schema
    return tool_def


def _serialize_surface(surface: dict[str, Any]) -> dict[str, str]:
    from mcp_fingerprints.canonicalizer import canonicalize_json

    out: dict[str, str] = {}
    for key in sorted(surface.keys(), key=lambda x: str(x)):
        val = surface[key]
        out[str(key)] = val if isinstance(val, str) else canonicalize_json(val)
    return out


def _observed_surface_strings(item: Any) -> dict[str, str]:
    from mcp_fingerprints.canonicalizer import collect_instruction_surface

    if isinstance(item, dict):
        surface = collect_instruction_surface(item)
    else:
        surface = collect_instruction_surface(_signature_to_tool_def(item))
    return _serialize_surface(surface)


def _compute_relocations(
    old_surface: dict[str, str], new_surface: dict[str, str]
) -> list[tuple[str, str]]:
    old_groups: dict[str, list[str]] = {}
    new_groups: dict[str, list[str]] = {}
    for path, value in old_surface.items():
        old_groups.setdefault(value, []).append(path)
    for path, value in new_surface.items():
        new_groups.setdefault(value, []).append(path)
    relocations: list[tuple[str, str]] = []
    for value, old_paths in old_groups.items():
        new_paths = new_groups.get(value)
        if not new_paths:
            continue
        old_sorted = sorted(old_paths)
        new_sorted = sorted(new_paths)
        moved_out = [p for p in old_sorted if p not in new_sorted]
        moved_in = [p for p in new_sorted if p not in old_sorted]
        for src, dst in zip(moved_out, moved_in):
            relocations.append((src, dst))
    relocations.sort()
    return relocations


def _extract_observed_sigs(
    tools: list[Any] | None, canonicalizer_version: str
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Coerce raw tool dicts and/or signature objects into a name->sig mapping.

    Returns (sigs_by_name, raw_tool_dicts, all_inputs_raw).
    """
    sigs: dict[str, Any] = {}
    raw_tools: list[dict[str, Any]] = []
    all_raw = True
    for item in tools or []:
        if isinstance(item, dict) and "canonical_hash" in item and "inputSchema" not in item:
            all_raw = False
            name = item.get("name", "")
            if name:
                sigs[name] = _SimpleSig(
                    name=name,
                    canonical_hash=item.get("canonical_hash"),
                    description_hash=item.get("description_hash"),
                    description=item.get("description", "") or "",
                    skeleton_hash=item.get("skeleton_hash"),
                    instruction_content_hash=item.get(
                        "instruction_content_hash"
                    ),
                )
        elif isinstance(item, dict):
            from mcp_fingerprints.canonicalizer import extract_tool_signature

            try:
                sig = extract_tool_signature(
                    item, canonicalizer_version=canonicalizer_version
                )
            except Exception:  # noqa: BLE001
                all_raw = False
                raw_name = str(item.get("name") or "").strip()
                if raw_name:
                    sigs[raw_name] = _SimpleSig(
                        name=raw_name,
                        canonical_hash=None,
                        description_hash=None,
                        description="",
                    )
                continue
            if sig.name:
                sigs[sig.name] = sig
                raw_tools.append(item)
        else:
            all_raw = False
            name = getattr(item, "name", None)
            if name:
                sigs[name] = _SimpleSig(
                    name=name,
                    canonical_hash=getattr(item, "canonical_hash", None),
                    description_hash=getattr(item, "description_hash", None),
                    description=getattr(item, "description", "") or "",
                    skeleton_hash=getattr(item, "skeleton_hash", None),
                    instruction_content_hash=getattr(
                        item, "instruction_content_hash", None
                    ),
                )
    return sigs, raw_tools, all_raw


def check_description_bounds(
    tools: list[Any] | None,
    contract: LockedServerContract | None = None,
    min_truncation: int = 16,
) -> list[str]:
    """Flag tools whose top-level description is suspiciously short/truncated.

    When ``contract`` is provided, tools whose locked description was itself
    legitimately shorter than ``min_truncation`` are not flagged.
    """
    warnings: list[str] = []
    for item in tools or []:
        if not isinstance(item, dict):
            continue
        name = item.get("name", "<unknown>")
        desc = item.get("description")
        if not isinstance(desc, str):
            continue
        stripped = desc.strip()
        if not (stripped and len(stripped) < min_truncation):
            continue
        if contract is not None:
            rec = contract.tools.get(name)
            if rec is not None and 0 < rec.description_length < min_truncation:
                continue
        warnings.append(
            f"{name}: description appears truncated "
            f"({len(stripped)} chars < {min_truncation})"
        )
    return warnings


def verify_tools_against_lockfile(
    contract: LockedServerContract,
    observed_tools: list[Any] | None,
    min_truncation: int = 16,
    max_description_length: int = 2048,
    total_max_chars: int = 4096,
    allow_pure_moves: bool = False,
) -> LockfileVerificationResult:
    """Verify observed tools against a locked contract.

    Truncation bounds are evaluated first and fail closed: status
    ``TRUNCATION_EXCEEDED`` takes precedence over drift and relocation
    classification. Rendered fragments, unified diffs, and pure relocations
    are deterministic regardless of observed tool ordering.
    """
    from mcp_fingerprints.canonicalizer import (
        CANONICALIZER_VERSION,
        compute_sha256,
        compute_toolset_canonical_hash,
        compute_toolset_description_hash,
    )

    result = LockfileVerificationResult(status="VERIFIED")
    observed_tools = observed_tools or []

    sigs, raw_tools, all_raw = _extract_observed_sigs(
        observed_tools, contract.canonicalizer_version
    )

    result.truncation_warnings.extend(
        check_description_bounds(
            observed_tools, contract=contract, min_truncation=min_truncation
        )
    )

    observed_surfaces: dict[str, dict[str, str]] = {}
    for item in observed_tools:
        if isinstance(item, dict):
            nm = str(item.get("name") or "").strip()
        else:
            nm = str(getattr(item, "name", "") or "").strip()
        if not nm:
            continue
        observed_surfaces[nm] = _observed_surface_strings(item)

    truncation_exceeded = False
    for tool_name in sorted(observed_surfaces):
        frags = observed_surfaces[tool_name]
        for key in sorted(frags):
            frag_key = f"{tool_name}.{key}"
            rendered = frags[key]
            result.rendered_fragments[frag_key] = rendered
            if len(rendered) > max_description_length:
                truncation_exceeded = True
                msg = (
                    f"{frag_key}: rendered instruction surface length "
                    f"{len(rendered)} exceeds max_description_length "
                    f"{max_description_length}"
                )
                result.truncation_warnings.append(msg)
                result.drift_details.append(msg)
    total_chars = sum(len(v) for v in result.rendered_fragments.values())
    if total_chars > total_max_chars:
        truncation_exceeded = True
        msg = (
            f"aggregate rendered instruction surface length {total_chars} "
            f"exceeds total_max_chars {total_max_chars}"
        )
        result.truncation_warnings.append(msg)
        result.drift_details.append(msg)

    if contract.canonicalizer_version != CANONICALIZER_VERSION:
        result.status = (
            "TRUNCATION_EXCEEDED" if truncation_exceeded else "DRIFT_DETECTED"
        )
        result.drift_details.append(
            "canonicalizer_version mismatch: "
            f"lockfile={contract.canonicalizer_version} current={CANONICALIZER_VERSION}"
        )
        return result

    locked_names = set(contract.tools.keys())
    observed_names = set(sigs.keys())

    for name in sorted(locked_names - observed_names):
        result.drift_details.append(f"tool removed: {name}")
        result.schema_drift_tools.append(name)
    for name in sorted(observed_names - locked_names):
        result.drift_details.append(f"tool added: {name}")
        result.schema_drift_tools.append(name)

    for name in sorted(locked_names & observed_names):
        rec = contract.tools[name]
        sig = sigs[name]
        sig_canonical = getattr(sig, "canonical_hash", None)
        if rec.canonical_hash and sig_canonical != rec.canonical_hash:
            result.drift_details.append(
                f"{name}: canonical_hash drift "
                f"({rec.canonical_hash} -> {sig_canonical})"
            )
            if name not in result.schema_drift_tools:
                result.schema_drift_tools.append(name)
        sig_desc = getattr(sig, "description_hash", None)
        if sig_desc != rec.description_hash:
            result.drift_details.append(
                f"{name}: description_hash drift "
                f"({rec.description_hash} -> {sig_desc})"
            )
            if name not in result.description_drift_tools:
                result.description_drift_tools.append(name)

    if contract.toolset_canonical_hash and all_raw:
        try:
            current_ts = compute_toolset_canonical_hash(
                raw_tools, canonicalizer_version=contract.canonicalizer_version
            )
        except Exception:  # noqa: BLE001
            current_ts = None
        if (
            current_ts != contract.toolset_canonical_hash
            and not result.schema_drift_tools
        ):
            result.drift_details.append(
                "toolset_canonical_hash drift "
                f"({contract.toolset_canonical_hash} -> {current_ts})"
            )

    if all_raw and (contract.toolset_description_hash is not None or raw_tools):
        try:
            current_ds = compute_toolset_description_hash(
                raw_tools, canonicalizer_version=contract.canonicalizer_version
            )
        except Exception:  # noqa: BLE001
            current_ds = None
        if (
            current_ds != contract.toolset_description_hash
            and not result.description_drift_tools
        ):
            result.drift_details.append(
                "toolset_description_hash drift "
                f"({contract.toolset_description_hash} -> {current_ds})"
            )

    # Deterministic, input-order-independent unified diff over instruction surfaces.
    diff_lines: list[str] = []
    all_tool_names = sorted(locked_names | set(observed_surfaces.keys()))
    for tool_name in all_tool_names:
        rec = contract.tools.get(tool_name)
        old_surface = (
            dict(rec.instruction_surface)
            if rec is not None and rec.instruction_surface
            else {}
        )
        new_surface = observed_surfaces.get(tool_name, {})
        for key in sorted(set(old_surface.keys()) | set(new_surface.keys())):
            old_val = old_surface.get(key)
            new_val = new_surface.get(key)
            if old_val == new_val:
                continue
            old_text = old_val if old_val is not None else ""
            new_text = new_val if new_val is not None else ""
            diff_lines.extend(
                difflib.unified_diff(
                    old_text.splitlines(),
                    new_text.splitlines(),
                    fromfile=f"a/{tool_name}.{key}",
                    tofile=f"b/{tool_name}.{key}",
                    lineterm="",
                )
            )
    if diff_lines:
        result.unified_diff = "\n".join(diff_lines)
        result.diff_digest = compute_sha256(result.unified_diff)

    # Pure instruction-surface relocation detection.
    for name in sorted(set(contract.tools.keys()) & set(observed_surfaces.keys())):
        rec = contract.tools.get(name)
        sig = sigs.get(name)
        if rec is None or sig is None:
            continue
        if (
            rec.canonical_hash
            and getattr(sig, "canonical_hash", None) != rec.canonical_hash
        ):
            continue
        if getattr(sig, "description_hash", None) == rec.description_hash:
            continue
        rec_ich = rec.instruction_content_hash
        obs_ich = getattr(sig, "instruction_content_hash", None)
        if rec_ich is None or obs_ich != rec_ich:
            continue
        old_surface = (
            dict(rec.instruction_surface) if rec.instruction_surface else {}
        )
        new_surface = observed_surfaces.get(name, {})
        for src, dst in _compute_relocations(old_surface, new_surface):
            result.pure_relocations.append(f"{name}: {src} -> {dst}")

    pure_move_only = False
    if (
        result.pure_relocations
        and not result.schema_drift_tools
        and not truncation_exceeded
    ):
        all_relocated = True
        for name in result.description_drift_tools:
            rec = contract.tools.get(name)
            sig = sigs.get(name)
            if (
                rec is None
                or sig is None
                or rec.instruction_content_hash is None
            ):
                all_relocated = False
                break
            if (
                getattr(sig, "instruction_content_hash", None)
                != rec.instruction_content_hash
            ):
                all_relocated = False
                break
        if all_relocated:
            pure_move_only = True

    if truncation_exceeded:
        result.status = "TRUNCATION_EXCEEDED"
    elif pure_move_only:
        result.status = "VERIFIED" if allow_pure_moves else "PURE_RELOCATION"
    elif result.drift_details:
        result.status = "DRIFT_DETECTED"
    else:
        result.status = "VERIFIED"
    return result


def build_lockfile_from_servers(
    servers: list[dict[str, Any]],
    existing: LockfileDocument | None = None,
    workspace_dir: str | Path | None = None,
    max_description_length: int = 2048,
    allow_lint_warnings: bool = True,
) -> LockfileDocument:
    """Build or merge a lockfile document from discovered/probed server dicts."""
    from mcp_fingerprints.canonicalizer import (
        CANONICALIZER_VERSION,
        compute_toolset_canonical_hash,
        compute_toolset_description_hash,
    )

    doc = LockfileDocument(
        schema_version=LOCKFILE_SCHEMA_VERSION,
        contracts=dict(existing.contracts) if existing else {},
        host_bindings=dict(existing.host_bindings) if existing else {},
        trust_tier=existing.trust_tier if existing else "untrusted",
    )

    for srv in servers or []:
        if not isinstance(srv, dict):
            continue
        package_name = srv.get("package_name")
        version = srv.get("version")
        server_name = (
            srv.get("server_name") or srv.get("name") or package_name or "unknown"
        )
        ecosystem = srv.get("ecosystem") or "npm"
        if srv.get("server_key"):
            server_key = str(srv["server_key"])
        elif package_name and version:
            server_key = f"{ecosystem}:{package_name}@{version}"
        else:
            server_key = str(package_name or server_name)

        tools_input = srv.get("tools") or srv.get("tools_observed") or []
        if isinstance(tools_input, dict):
            tools_input = list(tools_input.values())
        sigs, raw_tools, all_raw = _extract_observed_sigs(
            tools_input, CANONICALIZER_VERSION
        )

        raw_by_name: dict[str, dict[str, Any]] = {}
        for item in tools_input:
            if isinstance(item, dict) and not (
                "canonical_hash" in item and "inputSchema" not in item
            ):
                nm = str(item.get("name") or "").strip()
                if nm:
                    raw_by_name[nm] = item

        records: dict[str, LockedToolRecord] = {}
        lint_warnings: list[str] = []
        for name, sig in sigs.items():
            desc = getattr(sig, "description", "") or ""
            raw_item = raw_by_name.get(name)
            source_item: Any = (
                raw_item if raw_item is not None else _signature_to_tool_def(sig)
            )
            full_surface = _observed_surface_strings(source_item)
            lint_texts = list(full_surface.values())
            if desc:
                lint_texts.append(desc)
            lint_warnings.extend(_lint_instruction_texts(lint_texts))
            capped_surface = {
                k: _cap_surface_value(v, max_description_length)
                for k, v in full_surface.items()
            }
            records[name] = LockedToolRecord(
                name=name,
                canonical_hash=getattr(sig, "canonical_hash", "") or "",
                description_hash=getattr(sig, "description_hash", None),
                description_length=len(desc),
                canonicalizer_version=CANONICALIZER_VERSION,
                skeleton_hash=getattr(sig, "skeleton_hash", None),
                instruction_content_hash=getattr(
                    sig, "instruction_content_hash", None
                ),
                instruction_surface=capped_surface,
            )
        if lint_warnings and not allow_lint_warnings:
            raise ValueError(
                "Rejected lockfile entry due to description lint warning(s): "
                + "; ".join(sorted(set(lint_warnings)))
            )

        ts_hash = ""
        td_hash: str | None = None
        if raw_tools and all_raw:
            try:
                ts_hash = compute_toolset_canonical_hash(
                    raw_tools, canonicalizer_version=CANONICALIZER_VERSION
                )
                td_hash = compute_toolset_description_hash(raw_tools)
            except Exception:  # noqa: BLE001
                ts_hash = srv.get("toolset_canonical_hash", "") or ""
        elif srv.get("toolset_canonical_hash"):
            ts_hash = srv.get("toolset_canonical_hash", "")

        contract = LockedServerContract(
            server_key=server_key,
            package_name=package_name,
            version=version,
            toolset_canonical_hash=ts_hash,
            toolset_description_hash=td_hash,
            canonicalizer_version=CANONICALIZER_VERSION,
            env_keys=redact_env_keys(srv.get("env")),
            tools=records,
        )
        doc.contracts[server_key] = contract

        config_path = srv.get("config_path") or srv.get("config_source")
        if config_path:
            client_id = str(
                srv.get("client_id") or srv.get("client_name") or "unknown"
            )
            scope = str(srv.get("scope") or "project")
            project_id = str(
                srv.get("project_id") or workspace_dir or Path.cwd()
            )
            binding = HostBinding(
                client_id=client_id,
                scope=scope,
                project_id=project_id,
                server_name=str(server_name),
                server_key=server_key,
                config_path=str(config_path),
            )
            binding_key = compute_binding_key(
                client_id, scope, project_id, str(server_name)
            )
            doc.host_bindings[binding_key] = binding

    return doc


def accept_instruction_diff(
    doc: LockfileDocument,
    server_key: str,
    observed_tools: list[Any],
    diff_digest: str,
    *,
    max_description_length: int = 2048,
    total_max_chars: int = 4096,
    allow_lint_warnings: bool = True,
) -> LockfileDocument:
    """Accept an instruction-surface-only diff when the digest matches and structure is intact."""
    from dataclasses import replace

    contract = doc.contracts.get(server_key)
    if contract is None:
        raise ValueError(f"Lockfile has no contract for server_key={server_key!r}")

    res = verify_tools_against_lockfile(
        contract,
        observed_tools,
        max_description_length=max_description_length,
        total_max_chars=total_max_chars,
    )
    if res.status == "TRUNCATION_EXCEEDED":
        raise ValueError("Cannot accept diff: truncation limits exceeded")
    if not diff_digest or res.diff_digest != diff_digest:
        raise ValueError(
            f"Cannot accept diff: digest mismatch "
            f"(provided={diff_digest!r}, computed={res.diff_digest!r})"
        )
    if res.schema_drift_tools:
        raise ValueError(
            "Cannot accept diff: structural schema drift detected for "
            + ", ".join(sorted(set(res.schema_drift_tools)))
        )
    if any(
        d.startswith("toolset_canonical_hash drift") for d in res.drift_details
    ):
        raise ValueError(
            "Cannot accept diff: structural toolset canonical hash drift detected"
        )

    server_payload: dict[str, Any] = {
        "server_key": server_key,
        "server_name": server_key,
        "package_name": contract.package_name,
        "version": contract.version,
        "tools": observed_tools,
        "env": {k: "" for k in contract.env_keys},
    }
    built = build_lockfile_from_servers(
        [server_payload],
        existing=None,
        allow_lint_warnings=allow_lint_warnings,
        max_description_length=max_description_length,
    )
    new_contract = built.contracts.get(server_key)
    if new_contract is None:
        raise ValueError(f"Failed to rebuild contract for server_key={server_key!r}")
    if (
        contract.sigstore_identity is not None
        or contract.sigstore_issuer is not None
    ):
        new_contract = replace(
            new_contract,
            sigstore_identity=contract.sigstore_identity,
            sigstore_issuer=contract.sigstore_issuer,
        )
    updated_contracts = dict(doc.contracts)
    updated_contracts[server_key] = new_contract
    return LockfileDocument(
        schema_version=doc.schema_version,
        contracts=updated_contracts,
        host_bindings=dict(doc.host_bindings),
        trust_tier=doc.trust_tier,
    )
