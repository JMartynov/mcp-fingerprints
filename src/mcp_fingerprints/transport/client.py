"""Pure-stdlib MCP HTTP transport client with SSRF pinning."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import queue
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from mcp_fingerprints.protocol_validator import (
    INTERMEDIATE_PROTOCOL_VERSION,
    LATEST_PROTOCOL_VERSION,
    LEGACY_PROTOCOL_VERSION,
    build_discover_request,
    build_initialize_request,
)
from mcp_fingerprints.transport.contract import (
    DiscoveryResult,
    HttpExchangeDiagnostic,
    SsrfBlockedError,
    TransportError,
)
from mcp_fingerprints.transport.protocol import (
    detect_leak_indicators,
    extract_jsonrpc_from_body,
    is_jsonrpc_message,
)


def _resolve_endpoint(base_url: str, endpoint: str) -> str:
    if endpoint.startswith(("http://", "https://")):
        return endpoint
    parsed = urllib.parse.urlparse(base_url)
    if endpoint.startswith("/"):
        return f"{parsed.scheme}://{parsed.netloc}{endpoint}"
    base_path = parsed.path or "/"
    if base_path and not base_path.endswith("/"):
        base_path = base_path.rsplit("/", 1)[0] + "/"
    return f"{parsed.scheme}://{parsed.netloc}{base_path}{endpoint}"


def _content_type_from(resp: Any) -> str:
    headers = getattr(resp, "headers", None)
    if headers is None:
        return ""
    if isinstance(headers, dict):
        val = headers.get("Content-Type") or headers.get("content-type") or ""
        return val if isinstance(val, str) else ""
    getter = getattr(headers, "get", None)
    if callable(getter):
        val = getter("Content-Type", "")
        return val if isinstance(val, str) else ""
    return ""


def _headers_to_lower(resp_or_exc: Any) -> dict[str, str]:
    headers = getattr(resp_or_exc, "headers", None)
    if headers is None:
        return {}
    items = getattr(headers, "items", None)
    if not callable(items):
        return {}
    return {str(k).lower(): str(v) for k, v in items()}


class McpHttpClient:
    """Synchronous HTTP transport for MCP discovery + diagnostics."""

    def __init__(
        self,
        *,
        allow_private_ips: bool = False,
        insecure: bool = False,
        client_name: str = "mcp-fingerprints",
        default_headers: dict[str, str] | None = None,
    ) -> None:
        """Configure an HTTP client.

        ``allow_private_ips`` permits targets resolving to private or
        link-local addresses (loopback is always allowed). ``insecure`` is
        reserved for future TLS-policy overrides. ``default_headers`` are
        merged into every outgoing request.
        """
        self.allow_private_ips = allow_private_ips
        self.insecure = insecure
        self.client_name = client_name
        self.default_headers = dict(default_headers or {})

    # ------------------------------------------------------------------ SSRF
    def _resolve_and_check(self, url: str) -> str:
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname
        if not host:
            raise TransportError(f"URL has no hostname: {url}")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise TransportError(f"DNS resolution failed for {host}: {exc}") from exc
        if not infos:
            raise TransportError(f"Could not resolve {host}")
        chosen: str | None = None
        for _family, _socktype, _proto, _canon, sockaddr in infos:
            ip_str = sockaddr[0]
            if not self._is_ip_allowed(ip_str):
                raise SsrfBlockedError(f"Blocked target address: {ip_str}")
            if chosen is None:
                chosen = ip_str
        if chosen is None:
            raise SsrfBlockedError(f"No allowed addresses for {host}")
        return chosen

    def _is_ip_allowed(self, ip_str: str) -> bool:
        """Return True if ``ip_str`` may be contacted under the SSRF policy.

        IPv4-mapped IPv6 addresses (``::ffff:a.b.c.d``) are evaluated against
        the mapped IPv4 address so that ``::ffff:127.0.0.1`` is treated as
        loopback and ``::ffff:10.0.0.1`` as non-global.
        """
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            return False
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if ip.is_loopback:
            return True
        if self.allow_private_ips:
            return True
        return ip.is_global

    # ------------------------------------------------------------ raw_request
    def raw_request(
        self,
        url: str,
        method: str = "POST",
        *,
        headers: dict[str, str] | None = None,
        body: bytes | str | dict[str, Any] | None = None,
        timeout: float = 10.0,
    ) -> HttpExchangeDiagnostic:
        """Perform a single HTTP exchange and capture diagnostic metadata.

        HTTP 4xx/5xx responses are returned as diagnostics (status code, body
        preview, leak indicators) rather than raised. Raises
        :class:`SsrfBlockedError` when the URL resolves to a disallowed IP.
        """
        diag = HttpExchangeDiagnostic()
        try:
            diag.resolved_ip = self._resolve_and_check(url)
        except SsrfBlockedError:
            raise
        except Exception as exc:
            diag.error = str(exc)
            return diag

        if isinstance(body, dict):
            body_bytes: bytes | None = json.dumps(body).encode("utf-8")
        elif isinstance(body, str):
            body_bytes = body.encode("utf-8")
        elif isinstance(body, (bytes, bytearray)):
            body_bytes = bytes(body)
        else:
            body_bytes = None

        full_headers = dict(self.default_headers)
        if headers:
            full_headers.update(headers)

        req = urllib.request.Request(
            url, data=body_bytes, headers=full_headers, method=method
        )
        start = time.monotonic()
        resp_headers: dict[str, str] = {}
        body_bytes_out = b""
        status_code = 0

        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_status = getattr(resp, "status", None)
                if raw_status is None and hasattr(resp, "getcode"):
                    raw_status = resp.getcode()
                status_code = int(raw_status) if raw_status is not None else 0
                resp_headers = _headers_to_lower(resp)
                data = resp.read()
                if isinstance(data, (bytes, bytearray)):
                    body_bytes_out = bytes(data)
                elif isinstance(data, str):
                    body_bytes_out = data.encode("utf-8")
        except urllib.error.HTTPError as exc:
            status_code = int(exc.code) if exc.code is not None else 0
            resp_headers = _headers_to_lower(exc)
            try:
                data = exc.read()
                if isinstance(data, (bytes, bytearray)):
                    body_bytes_out = bytes(data)
            except Exception:
                pass
            try:
                exc.close()
            except Exception:
                pass
        except Exception as exc:
            diag.elapsed_ms = (time.monotonic() - start) * 1000.0
            diag.error = str(exc)
            return diag

        diag.status_code = status_code
        diag.headers = resp_headers
        diag.body_preview = body_bytes_out[:8192].decode("utf-8", errors="replace")
        diag.elapsed_ms = (time.monotonic() - start) * 1000.0
        diag.leak_indicators = detect_leak_indicators(resp_headers, diag.body_preview)
        return diag

    # ---------------------------------------------------------------- discover
    def discover(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
        probe_unadvertised: bool = False,
    ) -> DiscoveryResult:
        """Run the MCP discovery handshake against ``url``.

        Probes for legacy SSE first (GET with ``Accept: text/event-stream``),
        then falls back to Streamable HTTP: stateless ``server/discover`` for
        2026+ servers, or ``initialize`` + ``notifications/initialized`` for
        older servers. Capability-gated: ``prompts/list`` and
        ``resources/list`` are only queried when advertised in the negotiated
        capabilities, unless ``probe_unadvertised`` is True. Raises
        :class:`SsrfBlockedError` for disallowed targets.
        """
        try:
            self._resolve_and_check(url)
        except SsrfBlockedError:
            raise
        except Exception as exc:
            return DiscoveryResult(error=str(exc))

        sse_resp = self._probe_sse(url, headers, timeout)
        if sse_resp is not None:
            try:
                return self._discover_legacy_sse(
                    url, sse_resp, headers, timeout, probe_unadvertised
                )
            finally:
                try:
                    sse_resp.close()
                except Exception:
                    pass

        return self._discover_streamable(url, headers, timeout, probe_unadvertised)

    def _probe_sse(
        self,
        url: str,
        headers: dict[str, str] | None,
        timeout: float,
    ) -> Any:
        try:
            req = urllib.request.Request(
                url,
                method="GET",
                headers={"Accept": "text/event-stream", **(headers or {})},
            )
            resp = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            try:
                exc.close()
            except Exception:
                pass
            return None
        except Exception:
            return None
        try:
            ct = _content_type_from(resp)
            if "text/event-stream" in ct.lower():
                return resp
            try:
                resp.close()
            except Exception:
                pass
            return None
        except Exception:
            try:
                resp.close()
            except Exception:
                pass
            return None

    # ------------------------------------------------------- streamable flow
    def _base_headers(
        self, headers: dict[str, str] | None
    ) -> dict[str, str]:
        base = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": LATEST_PROTOCOL_VERSION,
        }
        if headers:
            base.update(headers)
        return base

    def _discover_streamable(
        self,
        url: str,
        headers: dict[str, str] | None,
        timeout: float,
        probe_unadvertised: bool,
    ) -> DiscoveryResult:
        result = DiscoveryResult(transport="http")
        base_headers = self._base_headers(headers)

        # 1. server/discover
        discover_req = build_discover_request(
            req_id=1, client_name=self.client_name
        )
        discover_headers = dict(base_headers)
        discover_headers["Mcp-Method"] = "server/discover"
        diag = self.raw_request(
            url,
            method="POST",
            headers=discover_headers,
            body=json.dumps(discover_req).encode("utf-8"),
            timeout=timeout,
        )
        result.diagnostics.append(diag)
        if diag.error:
            result.error = diag.error
            return result

        discover_msg = self._first_message(diag)
        if (
            discover_msg
            and "result" in discover_msg
            and isinstance(discover_msg["result"], dict)
            and "serverInfo" in discover_msg["result"]
        ):
            res = discover_msg["result"]
            result.protocol_version = res.get(
                "protocolVersion", LATEST_PROTOCOL_VERSION
            )
            result.server_info = res.get("serverInfo") or {}
            result.capabilities = res.get("capabilities") or {}
            self._collect_capabilities(
                url, base_headers, timeout, result, probe_unadvertised
            )
            return result

        # 2. Fallback to initialize
        init_req = build_initialize_request(
            req_id=2,
            protocol_version=INTERMEDIATE_PROTOCOL_VERSION,
            client_name=self.client_name,
        )
        init_headers = dict(base_headers)
        init_headers["Mcp-Method"] = "initialize"
        diag = self.raw_request(
            url,
            method="POST",
            headers=init_headers,
            body=json.dumps(init_req).encode("utf-8"),
            timeout=timeout,
        )
        result.diagnostics.append(diag)
        if diag.error:
            result.error = diag.error
            return result

        init_msg = self._first_message(diag)
        if not init_msg or "result" not in init_msg:
            result.error = f"Failed to initialize session: {init_msg}"
            return result

        init_result = init_msg["result"]
        result.protocol_version = init_result.get(
            "protocolVersion", LEGACY_PROTOCOL_VERSION
        )
        result.server_info = init_result.get("serverInfo") or {}
        result.capabilities = init_result.get("capabilities") or {}

        session_id = diag.headers.get("mcp-session-id")
        if session_id:
            result.session_id = session_id

        # 3. notifications/initialized
        notif_headers = dict(base_headers)
        notif_headers["Mcp-Method"] = "notifications/initialized"
        if session_id:
            notif_headers["Mcp-Session-Id"] = session_id
        notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        self.raw_request(
            url,
            method="POST",
            headers=notif_headers,
            body=json.dumps(notif).encode("utf-8"),
            timeout=timeout,
        )

        session_headers = dict(base_headers)
        if session_id:
            session_headers["Mcp-Session-Id"] = session_id
        self._collect_capabilities(
            url, session_headers, timeout, result, probe_unadvertised
        )
        return result

    def _first_message(self, diag: HttpExchangeDiagnostic) -> dict[str, Any] | None:
        ct = diag.headers.get("content-type", "")
        msgs = extract_jsonrpc_from_body(ct, diag.body_preview)
        for m in msgs:
            if is_jsonrpc_message(m):
                return m
        return msgs[0] if msgs else None

    def _collect_capabilities(
        self,
        url: str,
        headers: dict[str, str],
        timeout: float,
        result: DiscoveryResult,
        probe_unadvertised: bool,
    ) -> None:
        self._collect_method(
            url, headers, timeout, result, "tools/list", 3, "tools"
        )
        if probe_unadvertised or "prompts" in result.capabilities:
            self._collect_method(
                url, headers, timeout, result, "prompts/list", 4, "prompts"
            )
        if probe_unadvertised or "resources" in result.capabilities:
            self._collect_method(
                url, headers, timeout, result, "resources/list", 5, "resources"
            )

    def _collect_method(
        self,
        url: str,
        headers: dict[str, str],
        timeout: float,
        result: DiscoveryResult,
        method: str,
        req_id: int,
        field_name: str,
    ) -> None:
        h = dict(headers)
        h["Mcp-Method"] = method
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": {}}
        diag = self.raw_request(
            url,
            method="POST",
            headers=h,
            body=json.dumps(payload).encode("utf-8"),
            timeout=timeout,
        )
        result.diagnostics.append(diag)
        if diag.error:
            return
        ct = diag.headers.get("content-type", "")
        msgs = extract_jsonrpc_from_body(ct, diag.body_preview)
        for msg in msgs:
            if "id" in msg and msg.get("id") != req_id:
                continue
            if (
                "result" in msg
                and isinstance(msg["result"], dict)
                and field_name in msg["result"]
            ):
                setattr(result, field_name, msg["result"].get(field_name) or [])
                return

    # -------------------------------------------------------- legacy SSE flow
    def _discover_legacy_sse(
        self,
        url: str,
        sse_resp: Any,
        headers: dict[str, str] | None,
        timeout: float,
        probe_unadvertised: bool,
    ) -> DiscoveryResult:
        result = DiscoveryResult(transport="sse")
        sse_queue: queue.Queue[dict[str, Any]] = queue.Queue()
        endpoint_event = threading.Event()
        endpoint_holder: dict[str, str | None] = {"value": None}
        stop_flag = threading.Event()

        def _reader() -> None:
            cur_data: list[str] = []
            cur_event: str | None = None
            try:
                for raw_line in sse_resp:
                    if stop_flag.is_set():
                        break
                    if isinstance(raw_line, (bytes, bytearray)):
                        line = bytes(raw_line).decode(
                            "utf-8", errors="replace"
                        ).rstrip("\r\n")
                    else:
                        line = str(raw_line).rstrip("\r\n")
                    if line == "":
                        if cur_data or cur_event is not None:
                            data = "\n".join(cur_data)
                            ev = cur_event or "message"
                            if ev == "endpoint" and data.strip():
                                endpoint_holder["value"] = data.strip()
                                endpoint_event.set()
                            elif data.strip():
                                try:
                                    parsed = json.loads(data)
                                except json.JSONDecodeError:
                                    parsed = None
                                if isinstance(parsed, dict):
                                    sse_queue.put(parsed)
                        cur_data = []
                        cur_event = None
                        continue
                    if ":" not in line:
                        continue
                    field_name, _, value = line.partition(":")
                    value = value.removeprefix(" ")
                    if field_name == "data":
                        cur_data.append(value)
                    elif field_name == "event":
                        cur_event = value
            except Exception:
                pass

        threading.Thread(target=_reader, daemon=True).start()

        try:
            if not endpoint_event.wait(timeout=timeout):
                result.error = "Timed out waiting for SSE endpoint event"
                return result
            endpoint_path = endpoint_holder["value"]
            if not endpoint_path:
                result.error = "SSE endpoint event missing payload"
                return result

            post_url = _resolve_endpoint(url, endpoint_path)
            try:
                self._resolve_and_check(post_url)
            except SsrfBlockedError:
                raise
            except Exception as exc:
                result.error = str(exc)
                return result

            base_post_headers = {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": LATEST_PROTOCOL_VERSION,
            }
            if headers:
                base_post_headers.update(headers)

            def _post_and_wait(
                payload: dict[str, Any], msg_id: int
            ) -> dict[str, Any] | None:
                diag = self.raw_request(
                    post_url,
                    method="POST",
                    headers=base_post_headers,
                    body=json.dumps(payload).encode("utf-8"),
                    timeout=timeout,
                )
                result.diagnostics.append(diag)
                if diag.error:
                    return None
                if diag.status_code == 200:
                    ct = diag.headers.get("content-type", "")
                    for msg in extract_jsonrpc_from_body(ct, diag.body_preview):
                        if (
                            is_jsonrpc_message(msg)
                            and msg.get("id") == msg_id
                        ):
                            return msg
                if diag.status_code == 202:
                    deadline = time.monotonic() + timeout
                    while time.monotonic() < deadline:
                        try:
                            msg = sse_queue.get(timeout=0.1)
                        except queue.Empty:
                            continue
                        if msg.get("id") == msg_id:
                            return msg
                return None

            # 1. server/discover
            discover_req = build_discover_request(
                req_id=1, client_name=self.client_name
            )
            discover_msg = _post_and_wait(discover_req, 1)
            if (
                discover_msg
                and "result" in discover_msg
                and isinstance(discover_msg["result"], dict)
                and "serverInfo" in discover_msg["result"]
            ):
                res = discover_msg["result"]
                result.protocol_version = res.get(
                    "protocolVersion", LATEST_PROTOCOL_VERSION
                )
                result.server_info = res.get("serverInfo") or {}
                result.capabilities = res.get("capabilities") or {}
            else:
                init_req = build_initialize_request(
                    req_id=2,
                    protocol_version=INTERMEDIATE_PROTOCOL_VERSION,
                    client_name=self.client_name,
                )
                init_msg = _post_and_wait(init_req, 2)
                if not init_msg or "result" not in init_msg:
                    result.error = f"Failed to initialize over SSE: {init_msg}"
                    return result
                init_result = init_msg["result"]
                result.protocol_version = init_result.get(
                    "protocolVersion", LEGACY_PROTOCOL_VERSION
                )
                result.server_info = init_result.get("serverInfo") or {}
                result.capabilities = init_result.get("capabilities") or {}
                notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
                self.raw_request(
                    post_url,
                    method="POST",
                    headers=base_post_headers,
                    body=json.dumps(notif).encode("utf-8"),
                    timeout=timeout,
                )

            tools_msg = _post_and_wait(
                {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
                3,
            )
            if (
                tools_msg
                and "result" in tools_msg
                and isinstance(tools_msg["result"], dict)
            ):
                result.tools = tools_msg["result"].get("tools") or []

            if probe_unadvertised or "prompts" in result.capabilities:
                prompts_msg = _post_and_wait(
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "prompts/list",
                        "params": {},
                    },
                    4,
                )
                if (
                    prompts_msg
                    and "result" in prompts_msg
                    and isinstance(prompts_msg["result"], dict)
                ):
                    result.prompts = prompts_msg["result"].get("prompts") or []

            if probe_unadvertised or "resources" in result.capabilities:
                res_msg = _post_and_wait(
                    {
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "resources/list",
                        "params": {},
                    },
                    5,
                )
                if (
                    res_msg
                    and "result" in res_msg
                    and isinstance(res_msg["result"], dict)
                ):
                    result.resources = res_msg["result"].get("resources") or []

            return result
        finally:
            stop_flag.set()


class AsyncMcpHttpClient:
    """Async wrapper around :class:`McpHttpClient` (executor-backed)."""

    def __init__(self, **kwargs: Any) -> None:
        """Forward keyword arguments to :class:`McpHttpClient`."""
        self._sync = McpHttpClient(**kwargs)

    async def discover(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
        probe_unadvertised: bool = False,
    ) -> DiscoveryResult:
        """Async variant of :meth:`McpHttpClient.discover`."""
        return await asyncio.to_thread(
            self._sync.discover,
            url,
            headers=headers,
            timeout=timeout,
            probe_unadvertised=probe_unadvertised,
        )

    async def raw_request(
        self,
        url: str,
        method: str = "POST",
        *,
        headers: dict[str, str] | None = None,
        body: bytes | str | dict[str, Any] | None = None,
        timeout: float = 10.0,
    ) -> HttpExchangeDiagnostic:
        """Async variant of :meth:`McpHttpClient.raw_request`."""
        return await asyncio.to_thread(
            self._sync.raw_request,
            url,
            method,
            headers=headers,
            body=body,
            timeout=timeout,
        )
