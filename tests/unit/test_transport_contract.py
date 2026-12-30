import asyncio
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

HandlerFn = Callable[[dict[str, Any]], tuple[int, dict[str, str], bytes]]

SERVER_INFO = {"name": "mock-jetty", "version": "1.0"}


class _NoNetworkError(RuntimeError):
    pass


class _MockJettyServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True

    def __init__(self, handler_cls: type[BaseHTTPRequestHandler]) -> None:
        super().__init__(("127.0.0.1", 0), handler_cls)
        self.requests: list[dict[str, Any]] = []
        self.handler_fn: HandlerFn | None = None


class _JettyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def send_response(self, code: int, message: str | None = None) -> None:
        self.send_response_only(code, message)
        self.send_header("Date", self.date_time_string())

    def _read_body(self) -> bytes:
        raw_len = self.headers.get("Content-Length", "0")
        length = int(raw_len or "0")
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
        handler_fn = self.server.handler_fn
        if handler_fn is None:
            status, headers, resp_body = 500, {}, b"no handler"
        else:
            status, headers, resp_body = handler_fn(request)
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


class _MockJetty:
    def __init__(self, handler_fn: HandlerFn) -> None:
        self.server = _MockJettyServer(_JettyHandler)
        self.server.handler_fn = handler_fn
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.thread.start()

    @property
    def url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"

    def endpoint(self, path: str = "/mcp") -> str:
        return f"{self.url}{path}"

    @property
    def requests(self) -> list[dict[str, Any]]:
        return self.server.requests

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)


@pytest.fixture()
def mock_jetty_factory() -> Iterator[Callable[[HandlerFn], _MockJetty]]:
    servers: list[_MockJetty] = []

    def _make(handler_fn: HandlerFn) -> _MockJetty:
        jetty = _MockJetty(handler_fn)
        servers.append(jetty)
        return jetty

    yield _make

    for jetty in servers:
        jetty.close()


def _request_json(request: dict[str, Any]) -> dict[str, Any]:
    try:
        data = json.loads(request["body"].decode("utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _jsonrpc_methods(jetty: _MockJetty) -> list[str]:
    methods: list[str] = []
    for request in jetty.requests:
        if request["method"] != "POST":
            continue
        payload = _request_json(request)
        method = payload.get("method")
        if isinstance(method, str):
            methods.append(method)
    return methods


def _json_response(
    status: int,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    return status, hdrs, json.dumps(payload).encode("utf-8")


def _jsonrpc_response(
    request: dict[str, Any],
    result: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    payload = {"jsonrpc": "2.0", "id": request.get("id"), "result": result}
    return _json_response(200, payload, headers)


def _jsonrpc_error(
    request: dict[str, Any],
    code: int,
    message: str,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    payload = {
        "jsonrpc": "2.0",
        "id": request.get("id"),
        "error": {"code": code, "message": message},
    }
    return _json_response(status, payload, headers)


def _sse_message_response(
    request: dict[str, Any],
    result: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    payload = {"jsonrpc": "2.0", "id": request.get("id"), "result": result}
    body = f"event: message\ndata: {json.dumps(payload)}\n\n".encode()
    hdrs = {"Content-Type": "text/event-stream"}
    if headers:
        hdrs.update(headers)
    return 200, hdrs, body


def _accepted() -> tuple[int, dict[str, str], bytes]:
    return 202, {"Content-Type": "application/json"}, b""


def _streamable_handler(version: str, session_id: str = "sess-123") -> HandlerFn:
    def handler(request: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
        if request["method"] != "POST":
            return 405, {"Content-Type": "text/plain"}, b"method not allowed"
        payload = _request_json(request)
        method = payload.get("method")
        if method == "server/discover":
            return _jsonrpc_error(payload, -32601, "Method not found")
        if method == "initialize":
            result = {
                "protocolVersion": version,
                "capabilities": {"tools": {}, "prompts": {}, "resources": {}},
                "serverInfo": SERVER_INFO,
            }
            return _jsonrpc_response(
                payload, result, headers={"Mcp-Session-Id": session_id}
            )
        if method == "notifications/initialized":
            return _accepted()
        if method == "tools/list":
            if request["headers"].get("mcp-session-id") != session_id:
                return _jsonrpc_error(payload, -32600, "missing session")
            result = {"tools": [{"name": "echo", "description": "Echo"}]}
            return _sse_message_response(payload, result)
        if method == "prompts/list":
            return _jsonrpc_response(payload, {"prompts": [{"name": "prompt-1"}]})
        if method == "resources/list":
            return _jsonrpc_response(
                payload,
                {"resources": [{"uri": "file:///tmp/x", "name": "res-1"}]},
            )
        return _jsonrpc_error(payload, -32601, "Method not found")

    return handler


def _discover_2026_handler(version: str = "2026-07-28") -> HandlerFn:
    def handler(request: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
        if request["method"] != "POST":
            return 405, {"Content-Type": "text/plain"}, b"method not allowed"
        payload = _request_json(request)
        method = payload.get("method")
        if method == "server/discover":
            result = {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            }
            return _jsonrpc_response(payload, result)
        if method == "tools/list":
            return _jsonrpc_response(payload, {"tools": [{"name": "ping"}]})
        if method == "notifications/initialized":
            return _accepted()
        if method in ("prompts/list", "resources/list"):
            key = "prompts" if method == "prompts/list" else "resources"
            return _jsonrpc_response(payload, {key: []})
        return _jsonrpc_error(payload, -32601, "Method not found")

    return handler


def _legacy_sse_handler() -> HandlerFn:
    def handler(request: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
        if request["method"] == "GET":
            body = (
                b"event: endpoint\n"
                b"data: /messages?sessionId=legacy-1\n\n"
            )
            return 200, {"Content-Type": "text/event-stream"}, body

        if request["method"] != "POST":
            return 405, {"Content-Type": "text/plain"}, b"method not allowed"

        path = request["path"]
        if not path.startswith("/messages") or "sessionId=legacy-1" not in path:
            return 405, {"Content-Type": "text/plain"}, b"wrong endpoint"

        payload = _request_json(request)
        method = payload.get("method")
        if method == "server/discover":
            return _jsonrpc_error(payload, -32601, "Method not found")
        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            }
            return _jsonrpc_response(payload, result)
        if method == "notifications/initialized":
            return _accepted()
        if method == "tools/list":
            return _jsonrpc_response(
                payload, {"tools": [{"name": "legacy-tool"}]}
            )
        return _jsonrpc_error(payload, -32601, "Method not found")

    return handler


def _benign_initialize_handler(version: str = "2025-06-18") -> HandlerFn:
    def handler(request: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
        if request["method"] != "POST":
            return 405, {"Content-Type": "text/plain"}, b"method not allowed"
        payload = _request_json(request)
        method = payload.get("method")
        if method == "server/discover":
            return _jsonrpc_error(payload, -32601, "Method not found")
        if method == "initialize":
            result = {
                "protocolVersion": version,
                "capabilities": {
                    "tools": {},
                    "prompts": {},
                    "resources": {},
                },
                "serverInfo": SERVER_INFO,
            }
            return _jsonrpc_response(payload, result)
        if method == "notifications/initialized":
            return _accepted()
        if method == "tools/list":
            return _jsonrpc_response(
                payload, {"tools": [{"name": "benign-tool"}]}
            )
        if method == "prompts/list":
            return _jsonrpc_response(
                payload, {"prompts": [{"name": "prompt-1"}]}
            )
        if method == "resources/list":
            return _jsonrpc_response(
                payload,
                {"resources": [{"uri": "file:///tmp/r", "name": "res-1"}]},
            )
        return _jsonrpc_error(payload, -32601, "Method not found")

    return handler


def _gated_handler(
    capabilities: dict[str, Any],
    slow_forbidden: bool = True,
) -> HandlerFn:
    def handler(request: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
        if request["method"] != "POST":
            return 405, {"Content-Type": "text/plain"}, b"method not allowed"
        payload = _request_json(request)
        method = payload.get("method")
        if method == "server/discover":
            return _jsonrpc_error(payload, -32601, "Method not found")
        if method == "initialize":
            result = {
                "protocolVersion": "2025-11-25",
                "capabilities": capabilities,
                "serverInfo": SERVER_INFO,
            }
            return _jsonrpc_response(payload, result)
        if method == "notifications/initialized":
            return _accepted()
        if method == "tools/list":
            return _jsonrpc_response(
                payload, {"tools": [{"name": "gated-tool"}]}
            )
        if method == "prompts/list":
            if "prompts" not in capabilities and slow_forbidden:
                time.sleep(2.5)
            return _jsonrpc_response(
                payload, {"prompts": [{"name": "prompt-1"}]}
            )
        if method == "resources/list":
            if "resources" not in capabilities and slow_forbidden:
                time.sleep(2.5)
            return _jsonrpc_response(
                payload,
                {"resources": [{"uri": "file:///tmp/g", "name": "res-1"}]},
            )
        return _jsonrpc_error(payload, -32601, "Method not found")

    return handler


def test_protocol_versions_and_sse_over_post(
    mock_jetty_factory: Any,
) -> None:
    from mcp_fingerprints.transport import DiscoveryResult, McpHttpClient

    for version in ("2025-03-26", "2025-11-25"):
        session_id = f"sess-{version}"
        jetty = mock_jetty_factory(_streamable_handler(version, session_id))
        url = jetty.endpoint("/mcp")

        result = McpHttpClient().discover(url, timeout=2.0)

        assert isinstance(result, DiscoveryResult)
        assert result.error is None
        assert result.protocol_version == version
        assert result.server_info == SERVER_INFO
        assert [t["name"] for t in result.tools] == ["echo"]

        post_requests = [
            r for r in jetty.requests if r["method"] == "POST"
        ]
        assert post_requests
        for request in post_requests:
            accept = request["headers"].get("accept", "")
            assert "application/json" in accept
            assert "text/event-stream" in accept

        methods = _jsonrpc_methods(jetty)
        assert "initialize" in methods
        assert "notifications/initialized" in methods
        assert "tools/list" in methods

        for method_name in ("notifications/initialized", "tools/list"):
            matches = [
                r
                for r in post_requests
                if _request_json(r).get("method") == method_name
            ]
            assert matches, f"missing {method_name}"
            assert matches[0]["headers"].get("mcp-session-id") == session_id

    stateless_jetty = mock_jetty_factory(_discover_2026_handler())
    stateless_url = stateless_jetty.endpoint("/mcp")
    stateless_result = McpHttpClient().discover(
        stateless_url, timeout=2.0
    )

    assert isinstance(stateless_result, DiscoveryResult)
    assert stateless_result.error is None
    assert stateless_result.protocol_version == "2026-07-28"
    assert stateless_result.server_info == SERVER_INFO
    assert [t["name"] for t in stateless_result.tools] == ["ping"]

    stateless_methods = _jsonrpc_methods(stateless_jetty)
    assert "server/discover" in stateless_methods
    for request in stateless_jetty.requests:
        if request["method"] != "POST":
            continue
        payload = _request_json(request)
        mcp_method = request["headers"].get("mcp-method")
        if mcp_method is not None:
            assert mcp_method == payload.get("method")
        mcp_name = request["headers"].get("mcp-name")
        if mcp_name is not None:
            assert mcp_name

    legacy_jetty = mock_jetty_factory(_legacy_sse_handler())
    legacy_url = legacy_jetty.endpoint("/mcp")
    legacy_result = McpHttpClient().discover(legacy_url, timeout=2.0)

    assert isinstance(legacy_result, DiscoveryResult)
    assert legacy_result.error is None
    assert legacy_result.protocol_version == "2024-11-05"
    assert legacy_result.server_info == SERVER_INFO
    assert [t["name"] for t in legacy_result.tools] == ["legacy-tool"]

    assert any(r["method"] == "GET" for r in legacy_jetty.requests)
    legacy_methods = _jsonrpc_methods(legacy_jetty)
    assert "initialize" in legacy_methods
    assert "tools/list" in legacy_methods
    post_paths = [
        r["path"] for r in legacy_jetty.requests if r["method"] == "POST"
    ]
    assert post_paths
    assert all(p.startswith("/messages") for p in post_paths)
    assert all("sessionId=legacy-1" in p for p in post_paths)

    benign_jetty = mock_jetty_factory(
        _benign_initialize_handler("2025-06-18")
    )
    benign_url = benign_jetty.endpoint("/mcp")
    benign_result = McpHttpClient().discover(benign_url, timeout=2.0)

    assert isinstance(benign_result, DiscoveryResult)
    assert benign_result.error is None
    assert benign_result.protocol_version == "2025-06-18"
    assert benign_result.server_info == SERVER_INFO
    assert [t["name"] for t in benign_result.tools] == ["benign-tool"]


def test_capabilities_gated_discover(mock_jetty_factory: Any) -> None:
    from mcp_fingerprints.transport import DiscoveryResult, McpHttpClient

    from mcp_fingerprints.detector import detect_mcp_http
    from mcp_fingerprints.prober import McpHttpProber

    gated_jetty = mock_jetty_factory(
        _gated_handler({"tools": {}}, slow_forbidden=True)
    )
    gated_url = gated_jetty.endpoint("/mcp")

    started = time.monotonic()
    result = McpHttpClient().discover(gated_url, timeout=2.0)
    elapsed = time.monotonic() - started

    assert isinstance(result, DiscoveryResult)
    assert result.error is None
    assert elapsed < 2.0
    methods = _jsonrpc_methods(gated_jetty)
    assert "tools/list" in methods
    assert "prompts/list" not in methods
    assert "resources/list" not in methods
    assert result.prompts == []
    assert result.resources == []
    assert [t["name"] for t in result.tools] == ["gated-tool"]

    unadvertised_jetty = mock_jetty_factory(
        _gated_handler({"tools": {}}, slow_forbidden=False)
    )
    unadvertised_url = unadvertised_jetty.endpoint("/mcp")
    unadvertised_result = McpHttpClient().discover(
        unadvertised_url, timeout=2.0, probe_unadvertised=True
    )

    assert isinstance(unadvertised_result, DiscoveryResult)
    assert unadvertised_result.error is None
    unadvertised_methods = _jsonrpc_methods(unadvertised_jetty)
    assert "prompts/list" in unadvertised_methods
    assert "resources/list" in unadvertised_methods
    assert [p["name"] for p in unadvertised_result.prompts] == ["prompt-1"]
    assert [r["uri"] for r in unadvertised_result.resources] == [
        "file:///tmp/g"
    ]
    assert [t["name"] for t in unadvertised_result.tools] == ["gated-tool"]

    full_caps = {"tools": {}, "prompts": {}, "resources": {}}
    control_jetty = mock_jetty_factory(
        _gated_handler(full_caps, slow_forbidden=False)
    )
    control_url = control_jetty.endpoint("/mcp")
    control_result = McpHttpClient().discover(control_url, timeout=2.0)

    assert isinstance(control_result, DiscoveryResult)
    assert control_result.error is None
    control_methods = _jsonrpc_methods(control_jetty)
    assert "prompts/list" in control_methods
    assert "resources/list" in control_methods
    assert [p["name"] for p in control_result.prompts] == ["prompt-1"]
    assert [r["uri"] for r in control_result.resources] == [
        "file:///tmp/g"
    ]
    assert [t["name"] for t in control_result.tools] == ["gated-tool"]

    detect_jetty = mock_jetty_factory(
        _gated_handler({"tools": {}}, slow_forbidden=True)
    )
    detect_url = detect_jetty.endpoint("/mcp")
    detect_result = detect_mcp_http(detect_url, timeout=2.0)

    assert detect_result["is_mcp"] is True
    assert detect_result["protocol_version"] == "2025-11-25"
    assert detect_result["server_info"] == SERVER_INFO

    prober_jetty = mock_jetty_factory(
        _gated_handler({"tools": {}}, slow_forbidden=True)
    )
    prober_url = prober_jetty.endpoint("/mcp")
    report = McpHttpProber().probe(prober_url, timeout=2.0)

    assert report.connection_successful is True
    assert report.error is None
    assert [t["name"] for t in report.tools_observed] == ["gated-tool"]
    prober_methods = _jsonrpc_methods(prober_jetty)
    assert "prompts/list" not in prober_methods
    assert "resources/list" not in prober_methods


def test_http_diagnostic_and_ssrf_pinning(
    mock_jetty_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mcp_fingerprints.transport import (
        HttpExchangeDiagnostic,
        McpHttpClient,
        SsrfBlockedError,
    )

    stack = (
        "java.lang.NullPointerException\n"
        "\tat org.eclipse.jetty.server.HttpChannel.handle"
        "(HttpChannel.java:1)\n"
    )

    def jetty_error_handler(
        _request: dict[str, Any],
    ) -> tuple[int, dict[str, str], bytes]:
        return (
            400,
            {"Content-Type": "text/plain", "Server": "Jetty(12.0.1)"},
            stack.encode("utf-8"),
        )

    jetty_error = mock_jetty_factory(jetty_error_handler)
    diag = McpHttpClient().raw_request(
        jetty_error.endpoint("/mcp"), method="POST", body=b"{bad"
    )

    assert isinstance(diag, HttpExchangeDiagnostic)
    assert diag.status_code == 400
    assert "java.lang.NullPointerException" in diag.body_preview
    assert diag.elapsed_ms >= 0
    assert diag.leak_indicators

    def clean_error_handler(
        _request: dict[str, Any],
    ) -> tuple[int, dict[str, str], bytes]:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": -32600, "message": "Invalid Request"},
        }
        return _json_response(400, payload)

    clean_jetty = mock_jetty_factory(clean_error_handler)
    clean_diag = McpHttpClient().raw_request(
        clean_jetty.endpoint("/mcp"), method="POST", body=b"{bad"
    )

    assert isinstance(clean_diag, HttpExchangeDiagnostic)
    assert clean_diag.status_code == 400
    assert clean_diag.leak_indicators == []

    loopback_jetty = mock_jetty_factory(
        _benign_initialize_handler("2025-06-18")
    )
    loopback_result = McpHttpClient().discover(
        loopback_jetty.endpoint("/mcp"), timeout=2.0
    )
    assert loopback_result.error is None
    assert loopback_result.protocol_version == "2025-06-18"

    def _raise_no_network(self: Any, address: Any) -> None:
        raise _NoNetworkError(f"blocked network call to {address}")

    with monkeypatch.context() as m:
        m.setattr(socket.socket, "connect", _raise_no_network)
        for blocked in (
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/mcp",
        ):
            with pytest.raises(SsrfBlockedError):
                McpHttpClient().discover(blocked, timeout=0.5)

    def fake_getaddrinfo(
        host: str,
        port: Any,
        *args: Any,
        **kwargs: Any,
    ) -> list[tuple[Any, ...]]:
        ip = "169.254.169.254" if "metadata" in host else "10.0.0.1"
        return [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                (ip, int(port or 80)),
            )
        ]

    with monkeypatch.context() as m:
        m.setattr(socket, "getaddrinfo", fake_getaddrinfo)
        m.setattr(socket.socket, "connect", _raise_no_network)
        for hostname in (
            "rebind.example.invalid",
            "metadata.example.invalid",
        ):
            with pytest.raises(SsrfBlockedError):
                McpHttpClient().discover(
                    f"http://{hostname}/mcp", timeout=0.5
                )

    with monkeypatch.context() as m:
        m.setattr(socket.socket, "connect", _raise_no_network)
        allowed_client = McpHttpClient(allow_private_ips=True)
        try:
            allowed_result = allowed_client.discover(
                "http://10.0.0.1:9/mcp", timeout=0.2
            )
        except SsrfBlockedError as exc:
            pytest.fail(f"private IP should be allowed: {exc}")
        except _NoNetworkError:
            pass
        else:
            assert allowed_result.error is not None
            assert "ssrf" not in allowed_result.error.lower()


def test_async_client_smoke(mock_jetty_factory: Any) -> None:
    from mcp_fingerprints.transport import (
        AsyncMcpHttpClient,
        DiscoveryResult,
    )

    jetty = mock_jetty_factory(_benign_initialize_handler("2025-06-18"))
    url = jetty.endpoint("/mcp")

    async def _run():
        client = AsyncMcpHttpClient()
        return await client.discover(url, timeout=2.0)

    result = asyncio.run(_run())

    assert isinstance(result, DiscoveryResult)
    assert result.error is None
    assert result.protocol_version == "2025-06-18"
    assert result.server_info == SERVER_INFO
    assert [t["name"] for t in result.tools] == ["benign-tool"]
