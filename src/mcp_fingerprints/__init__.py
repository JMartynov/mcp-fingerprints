"""Public exports for the MCP Structural Fingerprint Knowledge Base & Matcher."""

from __future__ import annotations

from pathlib import Path

from mcp_fingerprints.canonicalizer import (
    CANONICALIZER_VERSION,
    build_version_fingerprint,
    compute_sha256,
    compute_toolset_canonical_hash,
    compute_toolset_description_hash,
    extract_tool_signature,
)
from mcp_fingerprints.config_scanner import ConfigScanner, LocalInventoryReport
from mcp_fingerprints.crawler import FingerprintGenerator
from mcp_fingerprints.data_loader import get_passports_path, load_passports
from mcp_fingerprints.distance import (
    compute_capability_similarity,
    compute_tool_topology_similarity,
    compute_version_topology_similarity,
    jaccard_similarity,
)
from mcp_fingerprints.lockfile import (
    LockfileDocument,
    check_description_bounds,
    resolve_lockfile_path,
    verify_tools_against_lockfile,
)
from mcp_fingerprints.matcher import FingerprintMatcher
from mcp_fingerprints.models import (
    FingerprintMatchResult,
    PromptSignature,
    ResourceSignature,
    ServerPackageSpec,
    ToolContractSignature,
    VersionFingerprint,
)
from mcp_fingerprints.sanitizer import (
    sanitize_metadata,
    sanitize_tool_definition,
    sanitize_unicode_text,
)
from mcp_fingerprints.sbom_exporter import CycloneDXExporter, SBOMFormat
from mcp_fingerprints.snapshot_diff import InventorySnapshot, compare_snapshots

__version__ = "1.6.11"

from mcp_fingerprints.prober import McpProber, ProbeReport


class McpIdentifier:
    """Top-level unified MCP identifier for stdio and HTTP."""
    def __init__(self, passports_dir: str | Path | None = None):
        from mcp_fingerprints.matcher import FingerprintMatcher

        self.matcher = FingerprintMatcher()
        if passports_dir:
            p = Path(passports_dir)
            if p.is_dir():
                self.matcher.load_from_directory(p)
            else:
                self.matcher.load_from_snapshot(p)
        else:
            try:
                self.matcher.load_default(download_if_missing=False)
            except Exception:
                pass
        self.prober = McpProber(self.matcher)

def identify_stdio(command: list[str], timeout: float = 10.0, passports_dir: str | None = None, **kwargs) -> ProbeReport:
    """Identify a local subprocess over stdio."""
    identifier = McpIdentifier(passports_dir)
    return identifier.prober.probe(target=command, timeout=timeout, **kwargs)

def identify_http(url: str, headers: dict[str, str] | None = None, timeout: float = 10.0, passports_dir: str | None = None, **kwargs) -> ProbeReport:
    """Identify a remote server over HTTP/SSE."""
    identifier = McpIdentifier(passports_dir)
    return identifier.prober.probe(target=url, headers=headers, timeout=timeout, **kwargs)

def scan_local_configs(probe_live: bool = True, scan_global: bool = True, custom_clients_path: str | None = None) -> LocalInventoryReport:
    """Scans all standard system paths for known MCP client configurations."""
    scanner = ConfigScanner()
    return scanner.scan(probe_live=probe_live, scan_global=scan_global, custom_clients_path=custom_clients_path)

def scan_config_file(path: str | Path, probe_live: bool = True) -> LocalInventoryReport:
    """Scans a single configuration file."""
    scanner = ConfigScanner()
    return scanner.scan_file(Path(path), probe_live=probe_live)

__all__ = [
    "CANONICALIZER_VERSION",
    "ConfigScanner",
    "CycloneDXExporter",
    "FingerprintGenerator",
    "FingerprintMatchResult",
    "FingerprintMatcher",
    "InventorySnapshot",
    "LocalInventoryReport",
    "LockfileDocument",
    "McpIdentifier",
    "McpProber",
    "ProbeReport",
    "PromptSignature",
    "ResourceSignature",
    "SBOMFormat",
    "ServerPackageSpec",
    "ToolContractSignature",
    "VersionFingerprint",
    "build_version_fingerprint",
    "check_description_bounds",
    "compare_snapshots",
    "compute_capability_similarity",
    "compute_sha256",
    "compute_tool_topology_similarity",
    "compute_toolset_canonical_hash",
    "compute_toolset_description_hash",
    "compute_version_topology_similarity",
    "extract_tool_signature",
    "get_passports_path",
    "identify_http",
    "identify_stdio",
    "jaccard_similarity",
    "load_passports",
    "resolve_lockfile_path",
    "sanitize_metadata",
    "sanitize_tool_definition",
    "sanitize_unicode_text",
    "scan_config_file",
    "scan_local_configs",
    "verify_tools_against_lockfile",
]
