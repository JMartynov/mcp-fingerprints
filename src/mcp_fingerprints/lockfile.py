"""Shared Cross-OS Two-Level Lockfile (schema 1.0.0) for MCP integrity pinning."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LOCKFILE_SCHEMA_VERSION = "1.0.0"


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
    return tuple(sorted(str(k) for k in env.keys()))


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

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "canonical_hash": self.canonical_hash,
            "description_hash": self.description_hash,
            "description_length": self.description_length,
            "canonicalizer_version": self.canonicalizer_version,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LockedToolRecord":
        return cls(
            name=data.get("name", ""),
            canonical_hash=data.get("canonical_hash", ""),
            description_hash=data.get("description_hash"),
            description_length=int(data.get("description_length", 0) or 0),
            canonicalizer_version=data.get("canonicalizer_version", "2.0.0"),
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
    def from_dict(cls, data: dict[str, Any]) -> "LockedServerContract":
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
    def from_dict(cls, data: dict[str, Any]) -> "HostBinding":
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
    def from_dict(cls, data: dict[str, Any] | None) -> "LockfileDocument":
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
    def load(cls, path: Path | str) -> "LockfileDocument":
        p = Path(path)
        text = p.read_text(encoding="utf-8").strip()
        if not text:
            return cls()
        return cls.from_dict(json.loads(text))


@dataclass
class LockfileVerificationResult:
    status: str
    drift_details: list[str] = field(default_factory=list)
    truncation_warnings: list[str] = field(default_factory=list)
    schema_drift_tools: list[str] = field(default_factory=list)
    description_drift_tools: list[str] = field(default_factory=list)


@dataclass
class _SimpleSig:
    name: str
    canonical_hash: str | None
    description_hash: str | None = None
    description: str = ""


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
                )
        elif isinstance(item, dict):
            from mcp_fingerprints.canonicalizer import extract_tool_signature

            try:
                sig = extract_tool_signature(
                    item, canonicalizer_version=canonicalizer_version
                )
            except Exception:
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
) -> LockfileVerificationResult:
    """Verify observed tools against a locked contract."""
    from mcp_fingerprints.canonicalizer import (
        CANONICALIZER_VERSION,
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

    if contract.canonicalizer_version != CANONICALIZER_VERSION:
        result.status = "DRIFT_DETECTED"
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
        except Exception:
            current_ts = None
        if current_ts != contract.toolset_canonical_hash:
            if not result.schema_drift_tools:
                result.drift_details.append(
                    "toolset_canonical_hash drift "
                    f"({contract.toolset_canonical_hash} -> {current_ts})"
                )

    if all_raw and (contract.toolset_description_hash is not None or raw_tools):
        try:
            current_ds = compute_toolset_description_hash(
                raw_tools, canonicalizer_version=contract.canonicalizer_version
            )
        except Exception:
            current_ds = None
        if current_ds != contract.toolset_description_hash:
            if not result.description_drift_tools:
                result.drift_details.append(
                    "toolset_description_hash drift "
                    f"({contract.toolset_description_hash} -> {current_ds})"
                )

    if result.drift_details:
        result.status = "DRIFT_DETECTED"
    return result


def build_lockfile_from_servers(
    servers: list[dict[str, Any]],
    existing: LockfileDocument | None = None,
    workspace_dir: str | Path | None = None,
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

        records: dict[str, LockedToolRecord] = {}
        for name, sig in sigs.items():
            desc = getattr(sig, "description", "") or ""
            records[name] = LockedToolRecord(
                name=name,
                canonical_hash=getattr(sig, "canonical_hash", "") or "",
                description_hash=getattr(sig, "description_hash", None),
                description_length=len(desc),
                canonicalizer_version=CANONICALIZER_VERSION,
            )

        ts_hash = ""
        td_hash: str | None = None
        if raw_tools and all_raw:
            try:
                ts_hash = compute_toolset_canonical_hash(
                    raw_tools, canonicalizer_version=CANONICALIZER_VERSION
                )
                td_hash = compute_toolset_description_hash(raw_tools)
            except Exception:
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
