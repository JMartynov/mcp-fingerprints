"""Supply-Chain Drift and Tamper Detection Engine for MCP Server Passports."""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("mcp_fingerprints.drift_detector")


@dataclass
class TamperIncident:
    """An incident where a package's canonical tool hash or tools drifted on the same version."""

    package_name: str
    version: str
    incident_type: str  # "hash_tamper", "description_tamper", "annotation_tamper", "tool_added", "tool_removed"
    severity: str  # "critical", "high", "medium", "low"
    details: str
    old_hash: str | None = None
    new_hash: str | None = None
    affected_tools: list[str] = field(default_factory=list)


@dataclass
class DriftAuditReport:
    """Audit report analyzing changes and supply-chain drift between two passport states."""

    packages_compared: int
    unaltered_packages: int
    version_bumps: int
    incidents: list[TamperIncident] = field(default_factory=list)
    has_tamper_incidents: bool = False
    is_clean: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "packages_compared": self.packages_compared,
            "unaltered_packages": self.unaltered_packages,
            "version_bumps": self.version_bumps,
            "is_clean": self.is_clean,
            "has_tamper_incidents": self.has_tamper_incidents,
            "incident_count": len(self.incidents),
            "incidents": [
                {
                    "package_name": inc.package_name,
                    "version": inc.version,
                    "incident_type": inc.incident_type,
                    "severity": inc.severity,
                    "details": inc.details,
                    "old_hash": inc.old_hash,
                    "new_hash": inc.new_hash,
                    "affected_tools": inc.affected_tools,
                }
                for inc in self.incidents
            ],
        }


def load_passports_map(
    source: Path | str | dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Load passports from directory, snapshot gzip, or dictionary into a pkg_name -> dict map."""
    if isinstance(source, dict):
        return source

    p = Path(source)
    result: dict[str, dict[str, Any]] = {}

    if p.is_dir():
        for f in p.rglob("*.json"):
            if f.name in ("sync_state.json", "index.json", ".passport_index.pickle"):
                continue
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.debug("Skipping unreadable passport file %s: %s", f, exc)
                continue
            if isinstance(data, dict) and data.get("package_name"):
                result[data["package_name"]] = data
    elif p.is_file():
        if p.name.endswith(".gz"):
            import gzip

            with gzip.open(p, "rt", encoding="utf-8") as gz_f:
                snapshot = json.load(gz_f)
                if isinstance(snapshot, list):
                    for pass_data in snapshot:
                        if isinstance(pass_data, dict):
                            pkg = pass_data.get("package_name") or pass_data.get("name")
                            if pkg:
                                result[pkg] = pass_data
                elif isinstance(snapshot, dict):
                    passports = snapshot.get("passports", snapshot)
                    if isinstance(passports, dict):
                        result.update(passports)
                    elif isinstance(passports, list):
                        for pass_data in passports:
                            if isinstance(pass_data, dict):
                                pkg = pass_data.get("package_name") or pass_data.get("name")
                                if pkg:
                                    result[pkg] = pass_data
        else:
            with open(p, "r", encoding="utf-8") as json_f:
                data = json.load(json_f)
                if isinstance(data, list):
                    for pass_data in data:
                        pkg = pass_data.get("package_name")
                        if pkg:
                            result[pkg] = pass_data
                elif isinstance(data, dict):
                    if "passports" in data:
                        passports = data["passports"]
                        if isinstance(passports, dict):
                            result.update(passports)
                        elif isinstance(passports, list):
                            for pass_data in passports:
                                pkg = pass_data.get("package_name")
                                if pkg:
                                    result[pkg] = pass_data
                    elif data.get("package_name"):
                        result[data["package_name"]] = data

    return result


def compare_passports_for_drift(
    old_source: Path | str | dict[str, Any],
    new_source: Path | str | dict[str, Any],
) -> DriftAuditReport:
    """
    Detect unexpected hash mutations, silent tool additions, and silent tool removals on identical versions.
    """
    old_map = load_passports_map(old_source)
    new_map = load_passports_map(new_source)

    packages_compared = 0
    unaltered = 0
    version_bumps = 0
    incidents: list[TamperIncident] = []

    for pkg_name, new_passport in new_map.items():
        if pkg_name not in old_map:
            continue

        packages_compared += 1
        old_passport = old_map[pkg_name]

        old_versions = {
            v.get("version"): v
            for v in old_passport.get("versions", [])
            if v.get("version")
        }
        new_versions = {
            v.get("version"): v
            for v in new_passport.get("versions", [])
            if v.get("version")
        }

        pkg_has_drift = False

        # Check identical versions for tamper
        for ver, new_v in new_versions.items():
            if ver in old_versions:
                old_v = old_versions[ver]

                old_cv = str(old_v.get("canonicalizer_version") or "1.x")
                new_cv = str(new_v.get("canonicalizer_version") or "1.x")
                same_family = old_cv.split(".")[0] == new_cv.split(".")[0]

                old_hash = old_v.get("toolset_canonical_hash")
                new_hash = new_v.get("toolset_canonical_hash")

                # Canonical hash drift check (only comparable within same canonicalizer family).
                # Ignore harmless transitions from empty hash to populated hash during initial enrichment.
                empty_hash = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
                if (
                    same_family
                    and old_hash
                    and new_hash
                    and old_hash != new_hash
                    and old_hash != empty_hash
                ):
                    incidents.append(
                        TamperIncident(
                            package_name=pkg_name,
                            version=ver,
                            incident_type="hash_tamper",
                            severity="critical",
                            details=f"Canonical toolset hash altered for version {ver} without version bump.",
                            old_hash=old_hash,
                            new_hash=new_hash,
                        )
                    )
                    pkg_has_drift = True

                # Check individual tool signatures
                old_tools_by_name = {
                    t.get("name"): t
                    for t in old_v.get("tool_signatures", [])
                    if isinstance(t, dict) and t.get("name")
                }
                new_tools_by_name = {
                    t.get("name"): t
                    for t in new_v.get("tool_signatures", [])
                    if isinstance(t, dict) and t.get("name")
                }
                old_tool_names = set(old_tools_by_name.keys())
                new_tool_names = set(new_tools_by_name.keys())

                added_tools = new_tool_names - old_tool_names
                removed_tools = old_tool_names - new_tool_names

                if added_tools and old_tool_names:
                    incidents.append(
                        TamperIncident(
                            package_name=pkg_name,
                            version=ver,
                            incident_type="tool_added",
                            severity="high",
                            details=f"Silent addition of tools {sorted(added_tools)} on version {ver}.",
                            affected_tools=sorted(added_tools),
                        )
                    )
                    pkg_has_drift = True

                if removed_tools and new_tool_names:
                    incidents.append(
                        TamperIncident(
                            package_name=pkg_name,
                            version=ver,
                            incident_type="tool_removed",
                            severity="medium",
                            details=f"Silent removal of tools {sorted(removed_tools)} on version {ver}.",
                            affected_tools=sorted(removed_tools),
                        )
                    )
                    pkg_has_drift = True

                if same_family:
                    desc_tampered: list[str] = []
                    annot_tampered: list[str] = []
                    for t_name in sorted(old_tool_names & new_tool_names):
                        ot = old_tools_by_name[t_name]
                        nt = new_tools_by_name[t_name]
                        t_old_cv = str(ot.get("canonicalizer_version") or old_cv)
                        t_new_cv = str(nt.get("canonicalizer_version") or new_cv)
                        if t_old_cv.split(".")[0] != t_new_cv.split(".")[0]:
                            continue
                        old_dh = ot.get("description_hash")
                        new_dh = nt.get("description_hash")
                        if old_dh and new_dh and old_dh != new_dh:
                            desc_tampered.append(t_name)
                        old_ann = ot.get("annotations")
                        new_ann = nt.get("annotations")
                        if (
                            isinstance(old_ann, dict)
                            and isinstance(new_ann, dict)
                            and old_ann != new_ann
                        ):
                            annot_tampered.append(t_name)

                    if desc_tampered:
                        incidents.append(
                            TamperIncident(
                                package_name=pkg_name,
                                version=ver,
                                incident_type="description_tamper",
                                severity="high",
                                details=(
                                    f"Tool instruction/description hash altered for "
                                    f"{sorted(desc_tampered)} on version {ver}."
                                ),
                                affected_tools=sorted(desc_tampered),
                            )
                        )
                        pkg_has_drift = True

                    if annot_tampered:
                        incidents.append(
                            TamperIncident(
                                package_name=pkg_name,
                                version=ver,
                                incident_type="annotation_tamper",
                                severity="high",
                                details=(
                                    f"Tool annotations altered for "
                                    f"{sorted(annot_tampered)} on version {ver}."
                                ),
                                affected_tools=sorted(annot_tampered),
                            )
                        )
                        pkg_has_drift = True

            else:
                version_bumps += 1

        if not pkg_has_drift:
            unaltered += 1

    has_tamper = any(
        inc.incident_type
        in ("hash_tamper", "description_tamper", "annotation_tamper", "tool_added")
        for inc in incidents
    )
    is_clean = len(incidents) == 0

    return DriftAuditReport(
        packages_compared=packages_compared,
        unaltered_packages=unaltered,
        version_bumps=version_bumps,
        incidents=incidents,
        has_tamper_incidents=has_tamper,
        is_clean=is_clean,
    )


def format_drift_report(report: DriftAuditReport) -> str:
    """Format a human-readable drift report for CLI or GitHub Actions summary."""
    lines = [
        "==================================================",
        "      MCP SUPPLY-CHAIN DRIFT & AUDIT REPORT       ",
        "==================================================",
        f"Packages Compared:  {report.packages_compared}",
        f"Unaltered Packages: {report.unaltered_packages}",
        f"Version Bumps:      {report.version_bumps}",
        f"Incidents Detected: {len(report.incidents)}",
    ]

    if report.is_clean:
        lines.append(
            "Status:             ✅ CLEAN (No hash tampering or silent mutations)"
        )
        lines.append("==================================================")
        return "\n".join(lines)

    status_str = (
        "🚨 CRITICAL TAMPER DETECTED"
        if report.has_tamper_incidents
        else "⚠️  DRIFT DETECTED"
    )
    lines.append(f"Status:             {status_str}")
    lines.append("--------------------------------------------------")
    lines.append("DETECTED DRIFT INCIDENTS:")

    for idx, inc in enumerate(report.incidents, 1):
        icon = "🚨" if inc.severity in ("critical", "high") else "⚠️"
        lines.append(
            f"\n{idx}. [{inc.severity.upper()}] {inc.package_name} (v{inc.version}) {icon}"
        )
        lines.append(f"   Type:    {inc.incident_type}")
        lines.append(f"   Details: {inc.details}")
        if inc.old_hash and inc.new_hash:
            lines.append(f"   Old Hash: {inc.old_hash}")
            lines.append(f"   New Hash: {inc.new_hash}")
        if inc.affected_tools:
            lines.append(f"   Tools:    {', '.join(inc.affected_tools)}")

    lines.append("==================================================")
    return "\n".join(lines)


def dispatch_drift_webhook(
    report: DriftAuditReport,
    webhook_url: str | None = None,
    timeout: float = 5.0,
) -> bool:
    """Dispatch drift audit notification payload to a configured webhook (Slack, Discord, generic)."""
    target_url = (
        webhook_url
        or os.environ.get("DRIFT_WEBHOOK_URL")
        or os.environ.get("WEBHOOK_URL")
        or os.environ.get("SLACK_WEBHOOK_URL")
    )
    if not target_url:
        logger.info("No webhook URL configured; skipping notification dispatch.")
        return False

    summary_text = (
        f"🚨 MCP Supply-Chain Tamper Alert: {len(report.incidents)} incident(s) detected across {report.packages_compared} packages!"
        if report.has_tamper_incidents
        else f"⚠️ MCP Drift Notification: {len(report.incidents)} drift event(s) detected."
    )

    payload = {
        "text": summary_text,
        "report": report.to_dict(),
    }

    try:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            target_url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "MCP-Passport-DriftDetector/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status in (200, 204)
    except (urllib.error.URLError, OSError, ValueError) as e:
        logger.warning("Failed to dispatch webhook: %s", e)
        return False


def extract_package_from_server_config(server_conf: dict[str, Any], server_key: str) -> str:
    """Infer the likely package name from a client's server configuration block."""
    args = server_conf.get("args", [])
    cmd = server_conf.get("command", "")

    # Handle Zed format where command is a dict
    if isinstance(cmd, dict):
        args = cmd.get("args", [])
        cmd = cmd.get("path", "")

    # Check args for package names (e.g. npx -y @scope/pkg or uvx pkg)
    for arg in args:
        if isinstance(arg, str):
            if arg.startswith("@") and "/" in arg:
                return arg
            if not arg.startswith("-") and not arg.endswith((".js", ".ts", ".py", ".json")):
                return arg

    return server_key

