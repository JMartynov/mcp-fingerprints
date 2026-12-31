"""ATDD acceptance tests for TASK-127 (call_rpc + leak findings)."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

SERVER_INFO = {"name": "mock-server", "version": "1.0"}

JAVA_STACK = (
    "java.lang.NullPointerException\n"
    "\tat com.example.Server.handle(Server.java:42)\n"
)
PY_STACK = (
    "Traceback (most recent call last):\n"
    '  File "/app/server.py", line 10, in <module>\n'
)
NODE_STACK = (
    "Error: boom\n"
    "    at Module._compile (/app/server.js:12:3)\n"
)

HandlerFn = Callable[[dict[str, Any]], tuple[int, dict[str, str], bytes]]


class _MockServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True

    def __init__(self, handler_cls: type[BaseHTTPRequestHandler]) -> None:
        super().__init__(("127.0.0.1", 0), handler_cls)
        self.requests: list[dict[str, Any]] = []
        self.behavior: HandlerFn | None = None


class _RequestHandler(BaseHTTPRequestHandler):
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


class _Mock:
    def __init__(self, behavior: HandlerFn) -> None:
        self.server = _MockServer(_RequestHandler)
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
def mock_server_factory() -> Iterator[Callable[[HandlerFn], _Mock]]:
    servers: list[_Mock] = []

    def _make(behavior: HandlerFn) -> _Mock:
        srv = _Mock(behavior)
        servers.append(srv)
        return srv

    yield _make

    for srv in servers:
        srv.close()


def _parse_json(request: dict[str, Any]) -> dict[str, Any]:
    try:
        data = json.loads(request["body"].decode("utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _json_response(
    status: int,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    return status, hdrs, json.dumps(payload).encode("utf-8")


def _rpc_result(
    request: dict[str, Any],
    result: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    payload = _parse_json(request)
    return _json_response(
        200,
        {"jsonrpc": "2.0", "id": payload.get("id"), "result": result},
        headers,
    )


def _behavior(
    status: int,
    headers: dict[str, str],
    body: bytes,
) -> HandlerFn:
    def handler(_request: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
        hdrs = {"Content-Type": "application/json"}
        hdrs.update(headers)
        return status, hdrs, body

    return handler


def _tool_handler() -> HandlerFn:
    def handler(request: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
        if request["method"] != "POST":
            return 405, {"Content-Type": "text/plain"}, b"method not allowed"
        payload = _parse_json(request)
        method = payload.get("method")
        if method == "server/discover":
            return _json_response(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": payload.get("id"),
                    "error": {"code": -32601, "message": "Method not found"},
                },
            )
        if method == "initialize":
            result = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            }
            return _rpc_result(
                request, result, headers={"Mcp-Session-Id": "sess-abc"}
            )
        if method == "notifications/initialized":
            return 202, {"Content-Type": "application/json"}, b""
        if method == "tools/list":
            return _rpc_result(request, {"tools": [{"name": "echo"}]})
        return _json_response(
            200,
            {
                "jsonrpc": "2.0",
                "id": payload.get("id"),
                "error": {"code": -32601, "message": "Method not found"},
            },
        )

    return handler


def _stack_trace_findings(
    findings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        f for f in findings if f.get("rule_id") == "MCP-HTTP-STACK-TRACE-LEAK"
    ]


def _assert_leak(findings: list[dict[str, Any]]) -> None:
    matched = _stack_trace_findings(findings)
    assert matched, f"expected MCP-HTTP-STACK-TRACE-LEAK finding, got {findings}"
    for finding in matched:
        assert "CWE-209" in str(
            finding.get("cwe") or finding.get("cwe_id") or finding
        )


def test_ac_127_1_call_rpc_signature_and_return_shape(
    mock_server_factory: Any,
) -> None:
    from mcp_fingerprints.transport import (
        AsyncMcpHttpClient,
        HttpExchangeDiagnostic,
        McpHttpClient,
    )

    srv = mock_server_factory(_tool_handler())

    sync_client = McpHttpClient()
    discovery = sync_client.discover(srv.url, timeout=2.0)
    assert discovery.error is None

    sync_out = sync_client.call_rpc(
        method="tools/list", params={}, timeout=2.0
    )
    assert isinstance(sync_out, dict)
    assert {"response", "diagnostic", "findings"} <= set(sync_out)
    assert isinstance(sync_out["diagnostic"], HttpExchangeDiagnostic)
    assert isinstance(sync_out["findings"], list)
    assert sync_out["diagnostic"].status_code == 200
    assert sync_out["response"]["result"]["tools"] == [{"name": "echo"}]

    async def _explicit() -> dict[str, Any]:
        client = AsyncMcpHttpClient()
        return await client.call_rpc(
            srv.url, method="tools/list", params={}, timeout=2.0
        )

    async_out = asyncio.run(_explicit())
    assert isinstance(async_out, dict)
    assert async_out["diagnostic"].status_code == 200
    assert async_out["response"]["result"]["tools"] == [{"name": "echo"}]

    async def _implicit() -> dict[str, Any]:
        client = AsyncMcpHttpClient()
        res = await client.discover(srv.url, timeout=2.0)
        assert res.error is None
        return await client.call_rpc(method="tools/list", timeout=2.0)

    implicit_out = asyncio.run(_implicit())
    assert implicit_out["diagnostic"].status_code == 200
    assert implicit_out["response"]["result"]["tools"] == [{"name": "echo"}]

    error_srv = mock_server_factory(
        _behavior(500, {"Content-Type": "text/html"}, b"<html>boom</html>")
    )
    error_out = McpHttpClient().call_rpc(
        error_srv.url, method="tools/list", timeout=2.0
    )
    assert error_out["response"] is None
    assert error_out["diagnostic"].status_code == 500


def test_ac_127_2_strip_headers_and_override_host(
    mock_server_factory: Any,
) -> None:
    from mcp_fingerprints.transport import HttpExchangeDiagnostic, McpHttpClient

    srv = mock_server_factory(_tool_handler())
    client = McpHttpClient(default_headers={"Mcp-Session-Id": "from-default"})

    diag = client.raw_request(
        srv.url,
        method="POST",
        headers={"Content-Type": "application/json"},
        body=b"{}",
        strip_headers=["mcp-session-id"],
    )
    assert isinstance(diag, HttpExchangeDiagnostic)
    assert diag.status_code == 200
    assert "mcp-session-id" not in srv.requests[-1]["headers"]

    out = client.call_rpc(
        srv.url,
        method="tools/list",
        headers={"Mcp-Session-Id": "explicit"},
        session_id="sess-abc",
        strip_headers=["Mcp-Session-Id"],
        timeout=2.0,
    )
    assert out["diagnostic"].status_code == 200
    assert "mcp-session-id" not in srv.requests[-1]["headers"]

    diag_host = client.raw_request(
        srv.url,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Host": "wrong.example:1234",
        },
        body=b"{}",
        override_host="override.example:8443",
    )
    assert diag_host.status_code == 200
    assert srv.requests[-1]["headers"]["host"] == "override.example:8443"

    out_host = client.call_rpc(
        srv.url,
        method="tools/list",
        override_host="override.example:8443",
        timeout=2.0,
    )
    assert out_host["diagnostic"].status_code == 200
    assert srv.requests[-1]["headers"]["host"] == "override.example:8443"

    err_srv = mock_server_factory(
        _behavior(
            500,
            {"Content-Type": "text/html"},
            b"<html>Internal Server Error</html>",
        )
    )
    err_diag = McpHttpClient().raw_request(
        err_srv.url, method="POST", body=b"{}"
    )
    assert isinstance(err_diag, HttpExchangeDiagnostic)
    assert err_diag.status_code == 500
    assert "Internal Server Error" in err_diag.body_preview


@pytest.mark.parametrize(
    ("headers", "body"),
    [
        (
            {"Content-Type": "text/plain", "Server": "Jetty(12.1.10)"},
            JAVA_STACK.encode("utf-8"),
        ),
        (
            {"Content-Type": "text/plain", "Server": "uvicorn"},
            PY_STACK.encode("utf-8"),
        ),
        (
            {"Content-Type": "text/plain", "Server": "node"},
            NODE_STACK.encode("utf-8"),
        ),
    ],
    ids=["java", "python", "node"],
)
def test_ac_127_3_leak_findings(
    mock_server_factory: Any,
    headers: dict[str, str],
    body: bytes,
) -> None:
    from mcp_fingerprints.transport import McpHttpClient

    srv = mock_server_factory(_behavior(400, headers, body))

    diag = McpHttpClient().raw_request(
        srv.url, method="POST", body=b"{}"
    )
    _assert_leak(diag.findings)

    out = McpHttpClient().call_rpc(srv.url, method="tools/list", timeout=2.0)
    assert out["diagnostic"].status_code == 400
    _assert_leak(out["findings"])

    discovery = McpHttpClient().discover(srv.url, timeout=2.0)
    _assert_leak(discovery.findings)


def test_ac_127_4_benign_control(
    mock_server_factory: Any,
) -> None:
    from mcp_fingerprints.transport import McpHttpClient

    auth_srv = mock_server_factory(_tool_handler())
    out = McpHttpClient().call_rpc(
        auth_srv.url,
        method="tools/list",
        session_id="sess-42",
        timeout=2.0,
    )
    assert out["findings"] == []
    assert auth_srv.requests[-1]["headers"].get("mcp-session-id") == "sess-42"

    rpc_error_body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": -32600, "message": "Invalid Request"},
        }
    ).encode("utf-8")
    json_srv = mock_server_factory(
        _behavior(400, {"Content-Type": "application/json"}, rpc_error_body)
    )
    err_diag = McpHttpClient().raw_request(
        json_srv.url, method="POST", body=b"{bad"
    )
    assert err_diag.status_code == 400
    assert err_diag.findings == []
    err_out = McpHttpClient().call_rpc(
        json_srv.url, method="tools/list", timeout=2.0
    )
    assert err_out["findings"] == []

    nginx_srv = mock_server_factory(
        _behavior(
            200,
            {"Content-Type": "application/json", "Server": "nginx"},
            b'{"jsonrpc":"2.0","id":1,"result":{"tools":[]}}',
        )
    )
    nginx_diag = McpHttpClient().raw_request(
        nginx_srv.url, method="POST", body=b"{}"
    )
    assert nginx_diag.findings == []
    nginx_out = McpHttpClient().call_rpc(
        nginx_srv.url, method="tools/list", timeout=2.0
    )
    assert nginx_out["findings"] == []

    benign_srv = mock_server_factory(_tool_handler())
    discovery = McpHttpClient().discover(benign_srv.url, timeout=2.0)
    assert discovery.error is None
    assert discovery.protocol_version == "2025-06-18"
    assert discovery.findings == []


def test_json_serialized_java_stacktrace_array_leak(
    mock_server_factory: Any,
) -> None:
    from mcp_fingerprints.transport import McpHttpClient
    from mcp_fingerprints.transport.protocol import detect_leak_indicators

    payload = json.dumps(
        {
            "error": "Bad Request",
            "stackTrace": [
                {
                    "className": "com.studio3t.SingleSessionFilter",
                    "methodName": "doFilter",
                    "fileName": "SingleSessionFilter.java",
                    "lineNumber": 42,
                }
            ],
        }
    )
    indicators = detect_leak_indicators(
        {"content-type": "application/json"}, payload
    )
    assert "java-stacktrace" in indicators

    srv = mock_server_factory(
        _behavior(
            400,
            {"Content-Type": "application/json"},
            payload.encode("utf-8"),
        )
    )
    diag = McpHttpClient().raw_request(
        srv.url, method="POST", body=b"{}"
    )
    assert diag.status_code == 400
    _assert_leak(diag.findings)

    benign_payload = json.dumps(
        {"error": "bad request", "message": "missing session"}
    )
    benign_indicators = detect_leak_indicators(
        {"content-type": "application/json"}, benign_payload
    )
    assert "java-stacktrace" not in benign_indicators

    benign_srv = mock_server_factory(
        _behavior(
            400,
            {"Content-Type": "application/json"},
            benign_payload.encode("utf-8"),
        )
    )
    benign_diag = McpHttpClient().raw_request(
        benign_srv.url, method="POST", body=b"{}"
    )
    assert benign_diag.status_code == 400
    assert _stack_trace_findings(benign_diag.findings) == []
