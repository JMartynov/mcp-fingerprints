"""Dataclasses and exceptions for the MCP HTTP transport layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

DEFAULT_MAX_ERROR_BODY_BYTES = 8192
DEFAULT_BODY_PREVIEW_CHARS = 1024


class TransportError(Exception):
    """Unrecoverable transport-level error."""


class SsrfBlockedError(TransportError):
    """Target URL resolved to a disallowed IP address."""


@dataclass
class HttpExchangeDiagnostic:
    """Single HTTP exchange diagnostic snapshot."""

    status_code: int | None = None
    headers: dict[str, str] = field(default_factory=dict)
    body_preview: str = ""
    elapsed_ms: float = 0.0
    leak_indicators: list[str] = field(default_factory=list)
    error: str | None = None
    resolved_ip: str | None = None
    findings: list[dict[str, Any]] = field(default_factory=list)
    body_truncated: bool = False


@dataclass
class DiscoveryResult:
    """Result of an MCP HTTP discovery handshake."""

    protocol_version: str | None = None
    server_info: dict[str, Any] = field(default_factory=dict)
    capabilities: dict[str, Any] = field(default_factory=dict)
    tools: list[dict[str, Any]] = field(default_factory=list)
    prompts: list[dict[str, Any]] = field(default_factory=list)
    resources: list[dict[str, Any]] = field(default_factory=list)
    transport: str = "http"
    session_id: str | None = None
    diagnostics: list[HttpExchangeDiagnostic] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


@dataclass
class TransportConfig:
    """Optional configuration bundle for McpHttpClient."""

    timeout: float = 10.0
    allow_private_ips: bool = False
    insecure: bool = False
    client_name: str = "mcp-fingerprints"
    headers: dict[str, str] = field(default_factory=dict)
