"""Public transport package API."""

from mcp_fingerprints.transport.client import AsyncMcpHttpClient, McpHttpClient
from mcp_fingerprints.transport.contract import (
    DEFAULT_BODY_PREVIEW_CHARS,
    DEFAULT_MAX_ERROR_BODY_BYTES,
    DiscoveryResult,
    HttpExchangeDiagnostic,
    SsrfBlockedError,
    TransportConfig,
    TransportError,
)
from mcp_fingerprints.transport.protocol import (
    CANONICAL_TRANSPORT_SEVERITIES,
    SEVERITY_BANNER_ONLY,
    SEVERITY_STACK_TRACE,
    SEVERITY_UNADVERTISED_HANG,
    SEVERITY_UNADVERTISED_METHOD,
)

__all__ = [
    "CANONICAL_TRANSPORT_SEVERITIES",
    "DEFAULT_BODY_PREVIEW_CHARS",
    "DEFAULT_MAX_ERROR_BODY_BYTES",
    "SEVERITY_BANNER_ONLY",
    "SEVERITY_STACK_TRACE",
    "SEVERITY_UNADVERTISED_HANG",
    "SEVERITY_UNADVERTISED_METHOD",
    "AsyncMcpHttpClient",
    "DiscoveryResult",
    "HttpExchangeDiagnostic",
    "McpHttpClient",
    "SsrfBlockedError",
    "TransportConfig",
    "TransportError",
]
