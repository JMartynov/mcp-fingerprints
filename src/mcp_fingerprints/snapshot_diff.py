from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp_fingerprints.canonicalizer import (
    canonicalize_json,
    collect_instruction_surface,
)
from mcp_fingerprints.models import ToolContractSignature


@dataclass
class DiscoveredServer:
    server_name: str
    client_name: str
    package_name: str | None = None
    version: str | None = None
    tools: list[ToolContractSignature] = field(default_factory=list)
    toolset_canonical_hash: str | None = None
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    canonicalizer_version: str = "2.0.0"
    trust_source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "server_name": self.server_name,
            "client_name": self.client_name,
            "package_name": self.package_name,
            "version": self.version,
            "tools": [t.to_dict() for t in self.tools],
            "toolset_canonical_hash": self.toolset_canonical_hash,
            "command": self.command,
            "args": self.args,
            "env": self.env,
            "url": self.url,
            "headers": self.headers,
            "canonicalizer_version": self.canonicalizer_version,
            "trust_source": self.trust_source,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DiscoveredServer:
        tools = [ToolContractSignature.from_dict(t) for t in data.get("tools", [])]
        return cls(
            server_name=data.get("server_name", "unknown"),
            client_name=data.get("client_name", "unknown"),
            package_name=data.get("package_name"),
            version=data.get("version"),
            tools=tools,
            toolset_canonical_hash=data.get("toolset_canonical_hash"),
            command=data.get("command"),
            args=data.get("args", []),
            env=data.get("env", {}),
            url=data.get("url"),
            headers=data.get("headers", {}),
            canonicalizer_version=str(data.get("canonicalizer_version") or "1.x"),
            trust_source=data.get("trust_source"),
        )


@dataclass
class ServerDriftDetail:
    server_name: str
    client_name: str
    old_version: str | None
    new_version: str | None
    old_hash: str | None
    new_hash: str | None
    changes: list[str] = field(default_factory=list)
    description_changes: list[str] = field(default_factory=list)
    skipped_version_mismatch: bool = False

    @property
    def has_drift(self) -> bool:
        return bool(
            self.old_version != self.new_version
            or self.old_hash != self.new_hash
            or self.changes
            or self.description_changes
        )


@dataclass
class InventorySnapshot:
    snapshot_version: str = "1.0.0"
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    host_identifier: str = "local"
    servers: list[DiscoveredServer] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_version": self.snapshot_version,
            "timestamp": self.timestamp,
            "host_identifier": self.host_identifier,
            "servers": [s.to_dict() for s in self.servers],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> InventorySnapshot:
        servers = [DiscoveredServer.from_dict(s) for s in data.get("servers", [])]
        return cls(
            snapshot_version=data.get("snapshot_version", "1.0.0"),
            timestamp=data.get(
                "timestamp", datetime.now(timezone.utc).isoformat()
            ),
            host_identifier=data.get("host_identifier", "local"),
            servers=servers,
        )

    def save(self, path: str | Path) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)

    @classmethod
    def load(cls, path: str | Path) -> InventorySnapshot:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return cls.from_dict(data)

    @classmethod
    def load_file(cls, path: str | Path) -> InventorySnapshot:
        return cls.load(path)


@dataclass
class DiffResult:
    added_servers: list[DiscoveredServer] = field(default_factory=list)
    removed_servers: list[DiscoveredServer] = field(default_factory=list)
    modified_servers: list[ServerDriftDetail] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(self.added_servers or self.removed_servers or self.modified_servers)

    @property
    def schema_drift_count(self) -> int:
        return len(self.modified_servers)


class InventoryDiffer:
    @staticmethod
    def compare(baseline: InventorySnapshot, current: InventorySnapshot) -> DiffResult:
        baseline_servers = {(s.client_name, s.server_name): s for s in baseline.servers}
        current_servers = {(s.client_name, s.server_name): s for s in current.servers}

        added = []
        removed = []
        modified = []

        for key, s_curr in current_servers.items():
            if key not in baseline_servers:
                added.append(s_curr)
            else:
                s_base = baseline_servers[key]
                drift = InventoryDiffer._compare_server(s_base, s_curr)
                if drift.has_drift:
                    modified.append(drift)

        for key, s_base in baseline_servers.items():
            if key not in current_servers:
                removed.append(s_base)

        return DiffResult(
            added_servers=added,
            removed_servers=removed,
            modified_servers=modified,
        )

    @staticmethod
    def _surface_for_signature(sig: ToolContractSignature) -> dict[str, Any]:
        tool_def: dict[str, Any] = {
            "name": sig.name,
            "description": sig.description,
            "annotations": sig.annotations,
        }
        if sig.input_schema:
            tool_def["inputSchema"] = sig.input_schema
        if sig.output_schema:
            tool_def["outputSchema"] = sig.output_schema
        return collect_instruction_surface(tool_def)

    @staticmethod
    def _relocations(
        old: ToolContractSignature, new: ToolContractSignature
    ) -> list[tuple[str, str]]:
        old_surface = InventoryDiffer._surface_for_signature(old)
        new_surface = InventoryDiffer._surface_for_signature(new)
        old_groups: dict[str, list[str]] = {}
        new_groups: dict[str, list[str]] = {}
        for path, value in old_surface.items():
            old_groups.setdefault(canonicalize_json(value), []).append(path)
        for path, value in new_surface.items():
            new_groups.setdefault(canonicalize_json(value), []).append(path)
        relocations: list[tuple[str, str]] = []
        for key, old_paths in old_groups.items():
            new_paths = new_groups.get(key)
            if not new_paths:
                continue
            old_sorted = sorted(old_paths)
            new_sorted = sorted(new_paths)
            moved_out = [p for p in old_sorted if p not in new_sorted]
            moved_in = [p for p in new_sorted if p not in old_sorted]
            for src, dst in zip(moved_out, moved_in):
                relocations.append((src, dst))
        return relocations

    @staticmethod
    def _compare_server(old: DiscoveredServer, new: DiscoveredServer) -> ServerDriftDetail:
        changes = []
        description_changes = []
        skipped_version_mismatch = False

        old_tools = {t.name: t for t in old.tools}
        new_tools = {t.name: t for t in new.tools}

        for t_name, t_new in new_tools.items():
            if t_name not in old_tools:
                changes.append(f"Tool '{t_name}' added")
                continue

            t_old = old_tools[t_name]
            t_old_cv = (
                getattr(t_old, "canonicalizer_version", None)
                or getattr(old, "canonicalizer_version", "1.x")
                or "1.x"
            )
            t_new_cv = (
                getattr(t_new, "canonicalizer_version", None)
                or getattr(new, "canonicalizer_version", "1.x")
                or "1.x"
            )
            same_family = str(t_old_cv).split(".")[0] == str(t_new_cv).split(".")[0]

            if not same_family:
                skipped_version_mismatch = True
                if t_old.description != t_new.description:
                    changes.append(
                        f"Tool '{t_name}': Description changed (cross-canonicalizer version)"
                    )
                    description_changes.append(
                        f"Tool '{t_name}': Description changed (cross-canonicalizer version)"
                    )
                old_props = set(t_old.property_keys)
                new_props = set(t_new.property_keys)
                for prop in new_props - old_props:
                    prop_type = t_new.parameter_types.get(prop, "unknown")
                    req = "required" if prop in t_new.required_keys else "optional"
                    changes.append(
                        f"Tool '{t_name}': Parameter '{prop}' added (type: {prop_type}, {req})"
                    )
                for prop in old_props - new_props:
                    changes.append(f"Tool '{t_name}': Parameter '{prop}' removed")
                for prop in new_props.intersection(old_props):
                    if t_old.parameter_types.get(prop) != t_new.parameter_types.get(prop):
                        changes.append(
                            f"Tool '{t_name}': Parameter '{prop}' type changed from "
                            f"{t_old.parameter_types.get(prop)} to {t_new.parameter_types.get(prop)}"
                        )
                    old_req = prop in t_old.required_keys
                    new_req = prop in t_new.required_keys
                    if old_req != new_req:
                        changes.append(
                            f"Tool '{t_name}': Parameter '{prop}' required status changed "
                            f"from {old_req} to {new_req}"
                        )
                continue

            # Description / instruction surface drift (un-nested from canonical_hash check)
            if t_old.description != t_new.description:
                diff_lines = list(
                    difflib.unified_diff(
                        (t_old.description or "").splitlines(),
                        (t_new.description or "").splitlines(),
                        fromfile=f"{t_name}:old.description",
                        tofile=f"{t_name}:new.description",
                        lineterm="",
                    )
                )
                description_changes.append(
                    f"Tool '{t_name}': Description changed\n" + "\n".join(diff_lines)
                )
                changes.append(f"Tool '{t_name}': Description changed")
            elif t_old.description_hash != t_new.description_hash:
                description_changes.append(
                    f"Tool '{t_name}': Nested instruction surface changed (description_hash differ)"
                )
                changes.append(f"Tool '{t_name}': Instruction surface changed")

            if t_old.annotations != t_new.annotations:
                changed_keys = sorted(
                    k
                    for k in (set(t_old.annotations) | set(t_new.annotations))
                    if t_old.annotations.get(k) != t_new.annotations.get(k)
                )
                changes.append(
                    f"Tool '{t_name}': Annotations changed "
                    f"({', '.join(changed_keys) or 'differences'})"
                )

            if (
                t_old.description_hash != t_new.description_hash
                and t_old.instruction_content_hash is not None
                and t_old.instruction_content_hash
                == t_new.instruction_content_hash
            ):
                for src_path, dst_path in InventoryDiffer._relocations(
                    t_old, t_new
                ):
                    message = (
                        f"Tool '{t_name}': PURE_RELOCATION "
                        f"{src_path} -> {dst_path}"
                    )
                    changes.append(message)
                    description_changes.append(message)

            if t_old.canonical_hash != t_new.canonical_hash:
                old_props = set(t_old.property_keys)
                new_props = set(t_new.property_keys)
                for prop in new_props - old_props:
                    prop_type = t_new.parameter_types.get(prop, "unknown")
                    req = "required" if prop in t_new.required_keys else "optional"
                    changes.append(
                        f"Tool '{t_name}': Parameter '{prop}' added (type: {prop_type}, {req})"
                    )
                for prop in old_props - new_props:
                    changes.append(f"Tool '{t_name}': Parameter '{prop}' removed")
                for prop in new_props.intersection(old_props):
                    if t_old.parameter_types.get(prop) != t_new.parameter_types.get(prop):
                        changes.append(
                            f"Tool '{t_name}': Parameter '{prop}' type changed from "
                            f"{t_old.parameter_types.get(prop)} to {t_new.parameter_types.get(prop)}"
                        )
                    old_req = prop in t_old.required_keys
                    new_req = prop in t_new.required_keys
                    if old_req != new_req:
                        changes.append(
                            f"Tool '{t_name}': Parameter '{prop}' required status changed "
                            f"from {old_req} to {new_req}"
                        )

        for t_name in old_tools:
            if t_name not in new_tools:
                changes.append(f"Tool '{t_name}' removed")

        return ServerDriftDetail(
            server_name=new.server_name,
            client_name=new.client_name,
            old_version=old.version,
            new_version=new.version,
            old_hash=old.toolset_canonical_hash,
            new_hash=new.toolset_canonical_hash,
            changes=changes,
            description_changes=description_changes,
            skipped_version_mismatch=skipped_version_mismatch,
        )


def compare_snapshots(baseline: InventorySnapshot, current: InventorySnapshot) -> DiffResult:
    return InventoryDiffer.compare(baseline, current)

def save_inventory_snapshot(inventory: InventorySnapshot, path: str | Path) -> None:
    inventory.save(path)
