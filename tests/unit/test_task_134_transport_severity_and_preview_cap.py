"""ATDD acceptance tests for TASK-134 (transport severity + preview cap).

Covers TODO-4 (canonical severity constants shared between
``mcp_fingerprints.transport`` and ``mcp_fingerprints.transport.protocol``)
and TODO-9 (``body_preview`` capped at ``DEFAULT_BODY_PREVIEW_CHARS`` with a
``body_truncated`` flag on :class:`HttpExchangeDiagnostic`).

Every test runs fully offline: HTTP interactions go through a local
``http.server`` listening on an ephemeral ``127.0.0.1`` port.

These tests are expected to fail against current ``main`` until TODO-4 and
TODO-9 are implemented.
"""

from __future__ import annotations

import dataclasses
import inspect
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

HandlerFn = Callable[[dict[str, Any]], tuple[int, dict[str, str], bytes]]

EXPECTED_MAX_ERROR_BODY_BYTES = 8192
EXPECTED_BODY_PREVIEW_CHARS = 1024

PY_STACK = (
    "Traceback (most recent call last):\n"
    '  File "/app/server.py", line 42, in handler\n'
    "    raise RuntimeError('boom')\n"
    "RuntimeError: boom\n"
)
JAVA_STACK = (
    "java.lang.NullPointerException\n"
    "\tat com.example.Server.handle(Server.java:42)\n"
)

SMALL_ERROR_BODY = b"Bad request: missing session header"
DEEP_PADDING = 1600
DEEP_PREFIX = b"\n"
OVERSIZED_ERROR_BODY = b"B" * 20000

_MISSING = object()


class _TestServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True

    def __init__(self, handler_cls: type[BaseHTTPRequestHandler]) -> None:
        super().__init__(("127.0.0.1", 0), handler_cls)
        self.requests: list[dict[str, Any]] = []
        self.behavior: HandlerFn | None = None


class _TestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def send_response(self, code: int, message: str | None = None) -> None:
        self.send_response_only(code, message)
        self.send_header("Date", self.date_time_string())

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return b""
        return self.rfile.read(length)

    def _dispatch(self, method: str) -> None:
        body = self._read_body() if method == "POST" else b""
        request = {
            "method": method,
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body,
        }
        self.server.requests.append(request)
        behavior = self.server.behavior
        if behavior is None:
            status, headers, resp_body = 500, {}, b"no behavior"
        else:
            status, headers, resp_body = behavior(request)
        self.close_connection = True
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(resp_body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if resp_body:
            self.wfile.write(resp_body)

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")


class _LocalEndpoint:
    def __init__(self, behavior: HandlerFn) -> None:
        self.server = _TestServer(_TestHandler)
        self.server.behavior = behavior
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.thread.start()

    @property
    def url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}/mcp"

    @property
    def requests(self) -> list[dict[str, Any]]:
        return self.server.requests

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)


@pytest.fixture()
def local_endpoint_factory() -> Iterator[Callable[[HandlerFn], _LocalEndpoint]]:
    endpoints: list[_LocalEndpoint] = []

    def _make(behavior: HandlerFn) -> _LocalEndpoint:
        endpoint = _LocalEndpoint(behavior)
        endpoints.append(endpoint)
        return endpoint

    yield _make

    for endpoint in endpoints:
        endpoint.close()


def _error_behavior(
    status: int,
    headers: dict[str, str],
    body: bytes,
) -> HandlerFn:
    def handler(_request: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
        hdrs = {"Content-Type": "text/plain"}
        hdrs.update(headers)
        return status, hdrs, body

    return handler


def _exported_constant(module: object, name: str) -> Any:
    value = getattr(module, name, _MISSING)
    assert value is not _MISSING, (
        f"{getattr(module, '__name__', module)} must export {name}"
    )
    return value


def _stack_trace_findings(
    findings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        finding
        for finding in findings
        if finding.get("rule_id") == "MCP-HTTP-STACK-TRACE-LEAK"
    ]


def _finding_severity(finding: dict[str, Any]) -> str:
    for key in ("severity", "severity_level", "level"):
        value = finding.get(key)
        if isinstance(value, str):
            return value
    raise AssertionError(f"finding does not expose a severity: {finding!r}")


def _has_indicator(indicators: list[str], *needles: str) -> bool:
    lowered = [str(indicator).lower() for indicator in indicators]
    return any(
        needle in indicator for indicator in lowered for needle in needles
    )


def _diagnostic_constructor_kwargs(
    diag: object, *, omit: str | None = None
) -> dict[str, Any]:
    if dataclasses.is_dataclass(diag) and not isinstance(diag, type):
        kwargs: dict[str, Any] = {}
        for field in dataclasses.fields(diag):
            if not field.init or field.name == omit:
                continue
            kwargs[field.name] = getattr(diag, field.name)
        return kwargs
    return {
        name: getattr(diag, name)
        for name in inspect.signature(type(diag)).parameters
        if name not in {"self", "cls", omit} and hasattr(diag, name)
    }


def _call_build_stack_trace_findings(
    *,
    indicators: list[str],
    status_code: int = 500,
    url: str = "http://127.0.0.1/mcp",
    headers: dict[str, str] | None = None,
    server: str | None = None,
) -> list[dict[str, Any]]:
    from mcp_fingerprints.transport import protocol

    builder = getattr(protocol, "build_stack_trace_findings", None)
    assert callable(builder), (
        "protocol.build_stack_trace_findings must be callable"
    )

    positional_attempts: tuple[tuple[Any, ...], ...] = (
        (indicators,),
        (indicators, status_code, url),
        (indicators, status_code, url, headers or {}),
    )
    last_error: TypeError | None = None
    for args in positional_attempts:
        try:
            result = builder(*args)
        except TypeError as exc:
            last_error = exc
            continue
        return list(result or [])

    available: dict[str, Any] = {
        "indicators": indicators,
        "leak_indicators": indicators,
        "indicator": indicators,
        "status_code": status_code,
        "status": status_code,
        "url": url,
        "target": url,
        "headers": headers or {},
        "server": server,
        "server_header": server,
        "body_preview": "",
    }
    kwargs: dict[str, Any] = {}
    for name, param in inspect.signature(builder).parameters.items():
        if name in available:
            kwargs[name] = available[name]
            continue
        if param.default is not inspect.Parameter.empty:
            continue
        if param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        raise AssertionError(
            f"cannot bind build_stack_trace_findings parameter {name!r}"
        ) from last_error
    return list(builder(**kwargs) or [])


def test_body_preview_cap_constants_exported() -> None:
    import mcp_fingerprints.transport as transport_pkg
    from mcp_fingerprints.transport import contract

    for module in (transport_pkg, contract):
        assert (
            _exported_constant(module, "DEFAULT_MAX_ERROR_BODY_BYTES")
            == EXPECTED_MAX_ERROR_BODY_BYTES
        )
        assert (
            _exported_constant(module, "DEFAULT_BODY_PREVIEW_CHARS")
            == EXPECTED_BODY_PREVIEW_CHARS
        )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("SEVERITY_BANNER_ONLY", "LOW"),
        ("SEVERITY_STACK_TRACE", "MEDIUM"),
        ("SEVERITY_UNADVERTISED_METHOD", "MEDIUM"),
        ("SEVERITY_UNADVERTISED_HANG", "LOW"),
    ],
)
def test_canonical_severity_constants_exported(name: str, expected: str) -> None:
    import mcp_fingerprints.transport as transport_pkg
    from mcp_fingerprints.transport import protocol

    for module in (transport_pkg, protocol):
        assert _exported_constant(module, name) == expected


def test_canonical_transport_severities_mapping() -> None:
    import mcp_fingerprints.transport as transport_pkg
    from mcp_fingerprints.transport import protocol

    expected = {
        "banner-only": "LOW",
        "stack-trace": "MEDIUM",
        "MCP-HTTP-STACK-TRACE-LEAK": "MEDIUM",
        "error-banner-disclosure": "LOW",
        "unadvertised-method": "MEDIUM",
        "MCP-HTTP-UNADVERTISED-HANG": "LOW",
    }
    for module in (transport_pkg, protocol):
        mapping = _exported_constant(module, "CANONICAL_TRANSPORT_SEVERITIES")
        assert isinstance(mapping, dict), (
            f"{getattr(module, '__name__', module)} must export "
            "CANONICAL_TRANSPORT_SEVERITIES as a dict"
        )
        for key, severity in expected.items():
            assert mapping.get(key) == severity, (
                f"{getattr(module, '__name__', module)} has wrong severity "
                f"for {key!r}"
            )


def test_http_exchange_diagnostic_body_truncated_default(
    local_endpoint_factory: Any,
) -> None:
    from mcp_fingerprints.transport import HttpExchangeDiagnostic, McpHttpClient

    endpoint = local_endpoint_factory(
        _error_behavior(400, {"Content-Type": "text/plain"}, SMALL_ERROR_BODY)
    )
    diag = McpHttpClient().raw_request(endpoint.url, method="POST", body=b"{}")
    assert isinstance(diag, HttpExchangeDiagnostic)
    assert endpoint.requests

    signature = inspect.signature(HttpExchangeDiagnostic)
    assert "body_truncated" in signature.parameters, (
        "HttpExchangeDiagnostic must accept body_truncated"
    )

    kwargs = _diagnostic_constructor_kwargs(diag, omit="body_truncated")
    defaulted = HttpExchangeDiagnostic(**kwargs)
    assert defaulted.body_truncated is False

    flagged = HttpExchangeDiagnostic(**kwargs, body_truncated=True)
    assert flagged.body_truncated is True


def test_build_stack_trace_findings_uses_canonical_medium_severity() -> None:
    from mcp_fingerprints.transport import protocol
    from mcp_fingerprints.transport.protocol import detect_leak_indicators

    assert _exported_constant(protocol, "SEVERITY_STACK_TRACE") == "MEDIUM"

    detected = list(
        detect_leak_indicators({"content-type": "text/plain"}, PY_STACK)
    )
    indicators = detected or ["python-traceback"]
    if not _has_indicator(indicators, "traceback", "stack"):
        indicators.append("python-traceback")

    findings = _call_build_stack_trace_findings(indicators=indicators)

    assert findings, f"expected findings for indicators {indicators!r}"
    for finding in findings:
        assert _finding_severity(finding) == "MEDIUM"
        assert "CWE-209" in str(finding)


def test_build_stack_trace_findings_ignores_benign_header_banner() -> None:
    from mcp_fingerprints.transport.protocol import detect_leak_indicators

    detected = list(
        detect_leak_indicators(
            {"content-type": "text/plain", "server": "Werkzeug/3.0"},
            "Bad request",
        )
    )
    indicators = detected or ["header:Server=Werkzeug/3.0"]
    if "header:Server=Werkzeug/3.0" not in indicators:
        indicators.append("header:Server=Werkzeug/3.0")
    assert not _has_indicator(indicators, "traceback", "stack")

    findings = _call_build_stack_trace_findings(
        indicators=indicators,
        headers={"Server": "Werkzeug/3.0"},
        server="Werkzeug/3.0",
    )

    assert findings == []


def test_small_error_body_is_not_truncated(
    local_endpoint_factory: Any,
) -> None:
    from mcp_fingerprints.transport import McpHttpClient

    endpoint = local_endpoint_factory(
        _error_behavior(400, {"Content-Type": "text/plain"}, SMALL_ERROR_BODY)
    )
    diag = McpHttpClient().raw_request(endpoint.url, method="POST", body=b"{}")

    assert endpoint.requests
    assert diag.status_code == 400
    assert diag.body_truncated is False
    assert SMALL_ERROR_BODY.decode("utf-8") in diag.body_preview
    assert _stack_trace_findings(diag.findings) == []


def test_large_error_body_preview_capped_with_deep_leak_detected(
    local_endpoint_factory: Any,
) -> None:
    from mcp_fingerprints.transport import McpHttpClient
    from mcp_fingerprints.transport.protocol import detect_leak_indicators

    body = b"A" * DEEP_PADDING + DEEP_PREFIX + PY_STACK.encode("utf-8")
    endpoint = local_endpoint_factory(
        _error_behavior(500, {"Content-Type": "text/plain"}, body)
    )
    diag = McpHttpClient().raw_request(endpoint.url, method="POST", body=b"{}")

    assert diag.status_code == 500
    assert diag.body_truncated is True
    assert len(diag.body_preview) <= EXPECTED_BODY_PREVIEW_CHARS
    assert "Traceback" not in diag.body_preview

    expected = list(
        detect_leak_indicators(
            {"content-type": "text/plain"}, body.decode("utf-8")
        )
    )
    assert _has_indicator(expected, "traceback", "stack")
    assert set(expected) <= set(diag.leak_indicators)
    assert _has_indicator(diag.leak_indicators, "traceback", "stack")

    findings = _stack_trace_findings(diag.findings)
    assert findings
    for finding in findings:
        assert _finding_severity(finding) == "MEDIUM"
        assert "CWE-209" in str(finding)


def test_oversized_error_body_is_capped_and_flagged(
    local_endpoint_factory: Any,
) -> None:
    from mcp_fingerprints.transport import McpHttpClient

    assert len(OVERSIZED_ERROR_BODY) > EXPECTED_MAX_ERROR_BODY_BYTES
    endpoint = local_endpoint_factory(
        _error_behavior(
            500, {"Content-Type": "text/plain"}, OVERSIZED_ERROR_BODY
        )
    )
    diag = McpHttpClient().raw_request(endpoint.url, method="POST", body=b"{}")

    assert diag.status_code == 500
    assert diag.body_truncated is True
    assert len(diag.body_preview) <= EXPECTED_BODY_PREVIEW_CHARS
    assert diag.elapsed_ms >= 0


def test_large_error_body_java_stacktrace_detected(
    local_endpoint_factory: Any,
) -> None:
    from mcp_fingerprints.transport import McpHttpClient

    body = b"J" * DEEP_PADDING + DEEP_PREFIX + JAVA_STACK.encode("utf-8")
    endpoint = local_endpoint_factory(
        _error_behavior(500, {"Content-Type": "text/plain"}, body)
    )
    diag = McpHttpClient().raw_request(endpoint.url, method="POST", body=b"{}")

    assert diag.status_code == 500
    assert diag.body_truncated is True
    assert len(diag.body_preview) <= EXPECTED_BODY_PREVIEW_CHARS
    assert "java.lang.NullPointerException" not in diag.body_preview

    assert _has_indicator(diag.leak_indicators, "java-stacktrace", "java")
    findings = _stack_trace_findings(diag.findings)
    assert findings
    for finding in findings:
        assert _finding_severity(finding) == "MEDIUM"
        assert "CWE-209" in str(finding)
