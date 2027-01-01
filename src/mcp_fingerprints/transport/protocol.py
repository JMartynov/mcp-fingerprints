"""Sans-I/O SSE + JSON-RPC parsing and leak detection helpers."""

from __future__ import annotations

import json
import re
from typing import Any

SEVERITY_BANNER_ONLY = "LOW"
SEVERITY_STACK_TRACE = "MEDIUM"
SEVERITY_UNADVERTISED_METHOD = "MEDIUM"
SEVERITY_UNADVERTISED_HANG = "LOW"

CANONICAL_TRANSPORT_SEVERITIES: dict[str, str] = {
    "banner-only": SEVERITY_BANNER_ONLY,
    "stack-trace": SEVERITY_STACK_TRACE,
    "MCP-HTTP-STACK-TRACE-LEAK": SEVERITY_STACK_TRACE,
    "error-banner-disclosure": SEVERITY_BANNER_ONLY,
    "unadvertised-method": SEVERITY_UNADVERTISED_METHOD,
    "MCP-HTTP-UNADVERTISED-HANG": SEVERITY_UNADVERTISED_HANG,
}


def parse_sse_events(text: str) -> list[dict[str, Any]]:
    """Parse a buffered SSE body into ``{event, data, id}`` event dicts."""
    events: list[dict[str, Any]] = []
    cur: dict[str, Any] = {"data": [], "event": None, "id": None}

    def _flush() -> None:
        if cur["data"] or cur["event"] is not None or cur["id"] is not None:
            events.append(
                {
                    "event": cur["event"] or "message",
                    "data": "\n".join(cur["data"]),
                    "id": cur["id"],
                }
            )

    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if line == "":
            _flush()
            cur = {"data": [], "event": None, "id": None}
            continue
        if ":" not in line:
            continue
        field_name, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field_name == "data":
            cur["data"].append(value)
        elif field_name == "event":
            cur["event"] = value
        elif field_name == "id":
            cur["id"] = value
    _flush()
    return events


def is_jsonrpc_message(obj: Any) -> bool:
    """Return True if ``obj`` looks like a JSON-RPC 2.0 message."""
    if not isinstance(obj, dict):
        return False
    if obj.get("jsonrpc") == "2.0":
        return True
    return "id" in obj and ("result" in obj or "error" in obj)


def extract_jsonrpc_from_sse(text: str) -> list[dict[str, Any]]:
    """Extract parsed JSON-RPC messages from an SSE body."""
    messages: list[dict[str, Any]] = []
    for ev in parse_sse_events(text):
        data = (ev.get("data") or "").strip()
        if not data:
            continue
        try:
            parsed = json.loads(data)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            messages.append(parsed)
    return messages


def extract_endpoint_from_sse(text: str) -> str | None:
    """Extract the ``endpoint`` event payload from an SSE body."""
    for ev in parse_sse_events(text):
        if ev.get("event") == "endpoint":
            data = (ev.get("data") or "").strip()
            if data:
                return data
    return None


def extract_jsonrpc_from_body(content_type: str, body: str) -> list[dict[str, Any]]:
    """Parse JSON-RPC messages from an HTTP response body."""
    ct = (content_type or "").lower()
    if "text/event-stream" in ct:
        return extract_jsonrpc_from_sse(body)
    if "json" in ct or body.lstrip().startswith(("{", "[")):
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, dict):
            return [parsed]
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, dict)]
    return []


_LEAK_HEADER_NAMES = (
    "server",
    "x-powered-by",
    "x-aspnet-version",
    "x-aspnetmvc-version",
    "x-generator",
)
_PY_TRACEBACK_RE = re.compile(r"Traceback \(most recent call last\)", re.IGNORECASE)
_PY_TRACEBACK_FILE_RE = re.compile(r'File "[^"]+", line \d+')
_JAVA_STACK_RE = re.compile(r"\bat\s+[A-Za-z_$][\w.$]*\.[A-Za-z_$][\w$]*\(")
_JAVA_EXCEPTION_RE = re.compile(
    r"\b(?:java|javax|jakarta|kotlin|scala)\.[A-Za-z0-9_.$]*(?:Exception|Error)\b"
)
_NODE_STACK_RE = re.compile(r"\bat\s+[\w.$]+\s+\([^)]+:\d+:\d+\)")
_JAVA_JSON_STACKTRACE_RE = re.compile(
    r'"stackTrace"\s*:\s*\[[^\]]*?'
    r'(?:"className"|"methodName"|"fileName")\s*:'
)


_STACK_TRACE_INDICATOR_PREFIXES = (
    "python-traceback",
    "java-stacktrace",
    "java-exception",
    "node-stacktrace",
)


def build_stack_trace_findings(
    leak_indicators: list[str],
    *,
    status_code: int | None = None,
    url: str = "",
) -> list[dict[str, Any]]:
    """Build leak findings for stack-trace indicators only.

    Bare server banners (``header:*``) and benign JSON error responses are
    ignored; only Python/Java/Node stack-trace indicators produce findings.
    """
    stack_indicators = [
        ind
        for ind in leak_indicators
        if any(
            ind.startswith(prefix)
            for prefix in _STACK_TRACE_INDICATOR_PREFIXES
        )
    ]
    if not stack_indicators:
        return []
    finding: dict[str, Any] = {
        "rule_id": "MCP-HTTP-STACK-TRACE-LEAK",
        "cwe": "CWE-209",
        "severity": SEVERITY_STACK_TRACE,
        "indicators": list(stack_indicators),
        "evidence": list(stack_indicators),
    }
    if status_code is not None:
        finding["status_code"] = status_code
    if url:
        finding["url"] = url
    return [finding]


def detect_leak_indicators(headers: dict[str, str], body: str) -> list[str]:
    """Detect stack traces and server banner leaks in an HTTP response."""
    indicators: list[str] = []
    for name in _LEAK_HEADER_NAMES:
        val = headers.get(name)
        if val:
            indicators.append(f"header:{name}={val}")
    if body:
        if _PY_TRACEBACK_RE.search(body):
            indicators.append("python-traceback")
        if _PY_TRACEBACK_FILE_RE.search(body):
            indicators.append("python-traceback-file")
        if _JAVA_STACK_RE.search(body) or _JAVA_JSON_STACKTRACE_RE.search(body):
            indicators.append("java-stacktrace")
        if _JAVA_EXCEPTION_RE.search(body):
            indicators.append("java-exception")
        if _NODE_STACK_RE.search(body):
            indicators.append("node-stacktrace")
    return indicators
