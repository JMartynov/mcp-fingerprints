"""Live runtime MCP prober connecting via stdio JSON-RPC to inspect and audit servers."""

from __future__ import annotations

import json
import logging
import queue
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError

from packaging.version import parse as parse_version

from mcp_fingerprints.matcher import FingerprintMatcher
from mcp_fingerprints.models import FingerprintMatchResult
from mcp_fingerprints.protocol_validator import (
    INTERMEDIATE_PROTOCOL_VERSION,
    LATEST_PROTOCOL_VERSION,
    LEGACY_PROTOCOL_VERSION,
    build_discover_request,
    build_initialize_request,
    is_discover_unsupported_error,
)
from mcp_fingerprints.runtime_sandbox import sanitize_environment

logger = logging.getLogger("mcp_fingerprints.prober")


def _verify_sigstore_metadata(meta: Any) -> bool | None:
    if not meta or not isinstance(meta, dict):
        return None
    bundle = str(meta.get("bundle_sha256") or "")
    if not bundle.startswith("sha256:"):
        return False
    digest = bundle.split(":", 1)[1]
    if len(digest) != 64 or any(c not in "0123456789abcdefABCDEF" for c in digest):
        return False
    return bool(meta.get("rekor_log_id") or meta.get("rekor_log_index"))


def _find_sigstore_metadata(matcher: Any, match_result: Any) -> Any:
    pkg_name = getattr(match_result, "package_name", None)
    if not pkg_name:
        return None
    pkg_spec = None
    fast_index = getattr(matcher, "fast_index", None)
    if fast_index is not None:
        try:
            pkg_spec = fast_index.find_package_by_hint_or_alias(pkg_name)
        except Exception:  # noqa: BLE001
            pkg_spec = None
    if pkg_spec is None:
        return None
    matched_ver = getattr(match_result, "matched_version", None)
    for v in getattr(pkg_spec, "versions", ()) or ():
        if getattr(v, "version", None) == matched_ver:
            meta = getattr(v, "sigstore", None)
            if meta:
                return meta
    meta = getattr(pkg_spec, "sigstore", None)
    return meta or None


def _verify_connect_time_state(
    *,
    matcher: Any,
    tools: list[dict[str, Any]],
    match_result: Any,
    server_name_hint: str | None,
    lockfile_path: str | Path | None,
    server_key: str | None,
    cwd: str | Path | None,
    min_truncation: int,
    verify_sigstore: bool,
    max_description_length: int = 2048,
    allow_pure_moves: bool = False,
) -> dict[str, Any]:
    from mcp_fingerprints.canonicalizer import (
        CANONICALIZER_VERSION,
        compute_toolset_canonical_hash,
        compute_toolset_description_hash,
    )
    from mcp_fingerprints.lockfile import (
        LockfileDocument,
        check_description_bounds,
        resolve_lockfile_path,
        verify_tools_against_lockfile,
    )

    updates: dict[str, Any] = {
        "toolset_canonical_hash": None,
        "toolset_description_hash": None,
        "canonicalizer_version": CANONICALIZER_VERSION,
        "lockfile_status": None,
        "lockfile_trust_tier": None,
        "lockfile_drift_details": [],
        "truncation_warnings": list(
            check_description_bounds(tools, min_truncation=min_truncation)
        ),
        "rendered_fragments": {},
        "sigstore_verified": None,
    }

    if tools:
        try:
            updates["toolset_canonical_hash"] = compute_toolset_canonical_hash(
                tools, canonicalizer_version=CANONICALIZER_VERSION
            )
        except Exception:  # noqa: BLE001, S110
            pass
        try:
            updates["toolset_description_hash"] = compute_toolset_description_hash(
                tools
            )
        except Exception:  # noqa: BLE001, S110
            pass

    resolved_path, tier = resolve_lockfile_path(
        explicit_path=lockfile_path, workspace_dir=cwd
    )
    if lockfile_path is not None and resolved_path is None:
        updates["lockfile_status"] = "LOCKFILE_ERROR"
        updates["lockfile_trust_tier"] = "cli"
        updates["lockfile_drift_details"] = [f"Lockfile not found: {lockfile_path}"]
    elif resolved_path is not None:
        doc = None
        load_err: str | None = None
        try:
            doc = LockfileDocument.load(resolved_path)
        except Exception as exc:  # noqa: BLE001
            load_err = str(exc)
            doc = None
        if doc is None:
            updates["lockfile_status"] = "LOCKFILE_ERROR"
            updates["lockfile_trust_tier"] = tier
            updates["lockfile_drift_details"] = [
                f"Failed to load lockfile {resolved_path}: {load_err}"
            ]
        else:
            contract = None
            if server_key is not None:
                contract = doc.contracts.get(server_key)
            else:
                candidates: list[str] = []
                if match_result is not None:
                    purl = getattr(match_result, "purl", None)
                    pkg = getattr(match_result, "package_name", None)
                    ver = getattr(match_result, "matched_version", None)
                    if purl:
                        candidates.append(str(purl))
                    if pkg:
                        candidates.append(str(pkg))
                        if ver:
                            candidates.append(f"{pkg}@{ver}")
                if server_name_hint:
                    candidates.append(str(server_name_hint))
                for cand in candidates:
                    if cand in doc.contracts:
                        contract = doc.contracts[cand]
                        break
                if contract is None:
                    for cand in candidates:
                        for c in doc.contracts.values():
                            if (c.server_key and c.server_key == cand) or (
                                c.package_name and c.package_name == cand
                            ):
                                contract = c
                                break
                        if contract is not None:
                            break
                if contract is None and len(doc.contracts) == 1:
                    contract = next(iter(doc.contracts.values()))
            if contract is not None:
                res = verify_tools_against_lockfile(
                    contract,
                    tools,
                    min_truncation=min_truncation,
                    max_description_length=max_description_length,
                    allow_pure_moves=allow_pure_moves,
                )
                updates["lockfile_status"] = res.status
                updates["lockfile_trust_tier"] = tier
                updates["lockfile_drift_details"] = list(res.drift_details)
                updates["rendered_fragments"] = dict(res.rendered_fragments)
                existing_warnings = updates["truncation_warnings"]
                for w in res.truncation_warnings:
                    if w not in existing_warnings:
                        existing_warnings.append(w)
            else:
                updates["lockfile_status"] = "UNPINNED"
                updates["lockfile_trust_tier"] = tier

    if (
        verify_sigstore
        and match_result is not None
        and getattr(match_result, "matched", False)
    ):
        sig_meta = _find_sigstore_metadata(matcher, match_result)
        if sig_meta:
            updates["sigstore_verified"] = _verify_sigstore_metadata(sig_meta)

    return updates


@dataclass
class ProbeReport:
    """Consolidated probe and identification report."""

    server_command: list[str]
    connection_successful: bool
    tools_observed: list[dict[str, Any]] = field(default_factory=list)
    prompts_observed: list[dict[str, Any]] = field(default_factory=list)
    resources_observed: list[dict[str, Any]] = field(default_factory=list)
    match_result: FingerprintMatchResult | None = None
    error: str | None = None
    repository_url: str | None = None
    homepage_url: str | None = None
    install_command: str | None = None
    author: str | None = None
    latest_version: str | None = None
    is_outdated: bool = False
    protocol_version: str | None = None
    toolset_canonical_hash: str | None = None
    toolset_description_hash: str | None = None
    canonicalizer_version: str = "2.0.0"
    lockfile_status: str | None = None
    lockfile_trust_tier: str | None = None
    lockfile_drift_details: list[str] = field(default_factory=list)
    truncation_warnings: list[str] = field(default_factory=list)
    rendered_fragments: dict[str, str] = field(default_factory=dict)
    sigstore_verified: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "server_command": self.server_command,
            "connection_successful": self.connection_successful,
            "tools_observed": self.tools_observed,
            "tools_count": len(self.tools_observed),
            "prompts_count": len(self.prompts_observed),
            "resources_count": len(self.resources_observed),
            "match": self.match_result.to_dict() if self.match_result else None,
            "error": self.error,
            "repository_url": self.repository_url,
            "homepage_url": self.homepage_url,
            "install_command": self.install_command,
            "author": self.author,
            "latest_version": self.latest_version,
            "is_outdated": self.is_outdated,
            "protocol_version": self.protocol_version,
            "toolset_canonical_hash": self.toolset_canonical_hash,
            "toolset_description_hash": self.toolset_description_hash,
            "canonicalizer_version": self.canonicalizer_version,
            "lockfile_status": self.lockfile_status,
            "lockfile_trust_tier": self.lockfile_trust_tier,
            "lockfile_drift_details": self.lockfile_drift_details,
            "truncation_warnings": self.truncation_warnings,
            "rendered_fragments": self.rendered_fragments,
            "sigstore_verified": self.sigstore_verified,
        }


class McpStdioProber:
    """Probes a running or launchable MCP server over stdio JSON-RPC 2.0."""

    def __init__(self, matcher: FingerprintMatcher | None = None, **kwargs: Any) -> None:
        self.matcher = matcher or FingerprintMatcher()

    @staticmethod
    def _get_stdout_queue(process: Any, max_bytes: int) -> queue.Queue[bytes | None]:
        """Attach or return a non-blocking daemon reader queue for process.stdout."""
        existing = getattr(process, "_mcp_stdout_queue", None)
        if isinstance(existing, queue.Queue):
            return existing

        q: queue.Queue[bytes | None] = queue.Queue(maxsize=64)

        def _reader() -> None:
            try:
                while getattr(process, "_mcp_stop_reader", False) is not True:
                    line = process.stdout.readline(max_bytes)
                    if not line or not isinstance(line, (bytes, str)):
                        break
                    q.put(line, timeout=1.0)
                    if len(line) >= max_bytes:
                        break
            except Exception:  # noqa: BLE001, S110
                pass
            finally:
                try:
                    q.put_nowait(None)
                except Exception:  # noqa: BLE001, S110
                    pass

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        try:
            process._mcp_stdout_queue = q
        except Exception:  # noqa: BLE001, S110
            pass
        return q

    @staticmethod
    def _read_jsonrpc_response(process: subprocess.Popen, timeout: float = 5.0) -> dict[str, Any] | None:
        """Read a single newline-delimited JSON-RPC message from process stdout."""
        if not process.stdout:
            return None
        start = time.time()
        max_bytes = 10 * 1024 * 1024
        q = McpStdioProber._get_stdout_queue(process, max_bytes)

        while True:
            remaining = timeout - (time.time() - start)
            if remaining <= 0:
                break
            try:
                line = q.get(timeout=min(0.05, remaining))
            except queue.Empty:
                if process.poll() is not None and q.empty():
                    break
                continue

            if line is None:
                break
            if len(line) >= max_bytes:
                try:
                    process._mcp_stop_reader = True
                    process.kill()
                except Exception:  # noqa: BLE001, S110
                    pass
                return None
            line_str = line.decode("utf-8", errors="replace").strip() if isinstance(line, bytes) else str(line).strip()
            if not line_str:
                continue

            brace_idx = line_str.find('{')
            if brace_idx != -1:
                json_part = line_str[brace_idx:]
                try:
                    data = json.loads(json_part)
                    if isinstance(data, dict):
                        return data
                except json.JSONDecodeError:
                    pass
        return None

    @staticmethod
    def build_package_command(package_name: str, ecosystem: str = "npm") -> list[str]:
        """Construct standard stdio launch command for package across ecosystems (npm, PyPI)."""
        eco = ecosystem.lower()
        if eco in ("npm", "javascript", "typescript"):
            return ["npx", "-y", package_name]
        elif eco in ("pypi", "python"):
            if package_name.startswith("mcp-server-"):
                mod_name = package_name.replace("-", "_")
                return ["python", "-m", mod_name]
            return ["uvx", package_name]
        elif eco == "docker":
            return ["docker", "run", "-i", "--rm", package_name]
        return ["npx", "-y", package_name]

    def probe_package(
        self,
        package_name: str,
        ecosystem: str = "npm",
        cwd: str | Path | None = None,
        timeout: float = 10.0,
        min_confidence_threshold: float = 0.65,
    ) -> ProbeReport:
        """Construct runner command for package and conduct live stdio probe handshake."""
        cmd = self.build_package_command(package_name, ecosystem=ecosystem)
        return self.probe(
            command=cmd,
            cwd=cwd,
            timeout=timeout,
            server_name_hint=package_name,
            min_confidence_threshold=min_confidence_threshold,
        )

    def probe(
        self,
        command: list[str],
        cwd: str | Path | None = None,
        timeout: float = 10.0,
        server_name_hint: str | None = None,
        min_confidence_threshold: float = 0.65,
        env: dict[str, str] | None = None,
        lockfile_path: str | Path | None = None,
        server_key: str | None = None,
        min_truncation: int = 16,
        verify_sigstore: bool = True,
        max_description_length: int = 2048,
        allow_pure_moves: bool = False,
    ) -> ProbeReport:
        """Launch command, conduct MCP handshake, and query capabilities."""
        proc = None
        try:
            merged_env = sanitize_environment(env)
            proc = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(cwd) if cwd else None,
                env=merged_env,
            )

            # 1. Discover
            discover_req = build_discover_request(req_id=1, client_name="mcp-fingerprints-prober")
            proc.stdin.write(json.dumps(discover_req).encode("utf-8") + b"\n")
            proc.stdin.flush()

            handshake_resp = self._read_jsonrpc_response(proc, timeout=timeout)
            
            negotiated_version = None
            if handshake_resp and is_discover_unsupported_error(handshake_resp):
                init_req = build_initialize_request(req_id=2, protocol_version=INTERMEDIATE_PROTOCOL_VERSION, client_name="mcp-fingerprints-prober")
                proc.stdin.write(json.dumps(init_req).encode("utf-8") + b"\n")
                proc.stdin.flush()
                handshake_resp = self._read_jsonrpc_response(proc, timeout=timeout)
                if not handshake_resp or "result" not in handshake_resp:
                    return ProbeReport(
                        server_command=command,
                        connection_successful=False,
                        error=f"Failed to receive valid initialize response: {handshake_resp}",
                    )
                negotiated_version = handshake_resp["result"].get("protocolVersion", LEGACY_PROTOCOL_VERSION)
                # Initialized notification for legacy
                notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
                proc.stdin.write(notif.encode("utf-8"))
                proc.stdin.flush()
            elif handshake_resp and "result" in handshake_resp:
                negotiated_version = handshake_resp["result"].get("protocolVersion", LATEST_PROTOCOL_VERSION)
                # Send notifications/initialized anyway just in case for compatibility 
                notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
                proc.stdin.write(notif.encode("utf-8"))
                proc.stdin.flush()
            else:
                return ProbeReport(
                    server_command=command,
                    connection_successful=False,
                    error=f"Failed to receive valid handshake response: {handshake_resp}",
                )

            # 3. Query tools
            tools_req = json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}) + "\n"
            proc.stdin.write(tools_req.encode("utf-8"))
            proc.stdin.flush()
            tools_resp = self._read_jsonrpc_response(proc, timeout=timeout)
            tools = (tools_resp.get("result", {}).get("tools", [])) if tools_resp else []

            # 4. Query prompts
            prompts_req = json.dumps({"jsonrpc": "2.0", "id": 4, "method": "prompts/list", "params": {}}) + "\n"
            proc.stdin.write(prompts_req.encode("utf-8"))
            proc.stdin.flush()
            prompts_resp = self._read_jsonrpc_response(proc, timeout=timeout)
            prompts = (prompts_resp.get("result", {}).get("prompts", [])) if prompts_resp else []

            # 5. Query resources
            res_req = json.dumps({"jsonrpc": "2.0", "id": 5, "method": "resources/list", "params": {}}) + "\n"
            proc.stdin.write(res_req.encode("utf-8"))
            proc.stdin.flush()
            res_resp = self._read_jsonrpc_response(proc, timeout=timeout)
            resources = (res_resp.get("result", {}).get("resources", [])) if res_resp else []

        except Exception as exc:  # noqa: BLE001
            return ProbeReport(
                server_command=command,
                connection_successful=False,
                error=str(exc),
            )
        finally:
            if proc:
                try:
                    proc.terminate()
                    proc.wait(timeout=1.0)
                except Exception:  # noqa: BLE001
                    proc.kill()

        # Match against knowledge base
        match_result = self.matcher.match(
            tools=tools,
            prompts=prompts,
            resources=resources,
            server_name_hint=server_name_hint,
            min_confidence_threshold=min_confidence_threshold,
        )

        connect_state = _verify_connect_time_state(
            matcher=self.matcher,
            tools=tools,
            match_result=match_result,
            server_name_hint=server_name_hint,
            lockfile_path=lockfile_path,
            server_key=server_key,
            cwd=cwd,
            min_truncation=min_truncation,
            verify_sigstore=verify_sigstore,
            max_description_length=max_description_length,
            allow_pure_moves=allow_pure_moves,
        )

        report = ProbeReport(
            server_command=command,
            connection_successful=True,
            tools_observed=tools,
            prompts_observed=prompts,
            resources_observed=resources,
            match_result=match_result,
            protocol_version=negotiated_version,
            **connect_state,
        )
        if report.lockfile_status == "TRUNCATION_EXCEEDED":
            report.connection_successful = False
            if not report.error:
                report.error = "Lockfile truncation limit exceeded"

        if match_result.matched and match_result.package_name:
            pkg_spec = self.matcher.fast_index.find_package_by_hint_or_alias(match_result.package_name)
            if pkg_spec:
                report.repository_url = pkg_spec.repository_url
                report.homepage_url = pkg_spec.homepage_url
                report.author = pkg_spec.author
                report.install_command = " ".join(self.build_package_command(pkg_spec.package_name, pkg_spec.ecosystem))
                
                if pkg_spec.versions:
                    try:
                        latest_ver = max(pkg_spec.versions, key=lambda v: parse_version(v.version))
                        report.latest_version = latest_ver.version
                        if match_result.matched_version:
                            report.is_outdated = parse_version(match_result.matched_version) < parse_version(report.latest_version)
                    except Exception:  # noqa: BLE001, S110
                        pass
                        
        return report

    def probe_stdio(self, command: list[str], **kwargs: Any) -> ProbeReport:
        """Alias for probe(command=...) for compatibility with config_scanner."""
        return self.probe(command=command, **kwargs)


class McpHttpProber:
    """Probes a running or launchable MCP server over HTTP/HTTPS (SSE or Streamable POST)."""

    def __init__(self, matcher: FingerprintMatcher | None = None, **kwargs: Any) -> None:
        self.matcher = matcher or FingerprintMatcher()

    def probe(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
        server_name_hint: str | None = None,
        min_confidence_threshold: float = 0.65,
        lockfile_path: str | Path | None = None,
        server_key: str | None = None,
        min_truncation: int = 16,
        verify_sigstore: bool = True,
        max_description_length: int = 2048,
        allow_pure_moves: bool = False,
    ) -> ProbeReport:
        """Connect to HTTP endpoint, conduct MCP handshake, and query capabilities."""
        req_headers = {
            "Content-Type": "application/json", 
            "MCP-Protocol-Version": LATEST_PROTOCOL_VERSION
        }
        if headers:
            req_headers.update(headers)

        tools, prompts, resources = [], [], []
        
        # Determine if SSE or Streamable POST
        # We try a POST first. If it responds with JSON, it's streamable HTTP.
        # If it returns 404/405 or requires GET, we try SSE.
        
        is_sse = False
        post_url = url
        sse_response = None
        sse_queue = queue.Queue()
        stop_event = threading.Event()
        
        # Try SSE handshake
        try:
            req = urllib.request.Request(url, headers={"Accept": "text/event-stream", **(headers or {})})
            resp = urllib.request.urlopen(req, timeout=timeout)
            if "text/event-stream" in resp.getheader("Content-Type", ""):
                is_sse = True
                sse_response = resp
            else:
                resp.close()
        except (URLError, HTTPError):
            pass
            
        def sse_reader():
            try:
                for line in sse_response:
                    if stop_event.is_set():
                        break
                    line_str = line.decode("utf-8").strip()
                    if line_str.startswith("data: "):
                        data_str = line_str[6:]
                        # Might be an endpoint event or jsonrpc response
                        if data_str.startswith("{"):
                            try:
                                data = json.loads(data_str)
                                sse_queue.put(data)
                            except json.JSONDecodeError:
                                pass
                        else:
                            # Usually endpoint URI comes directly in data for endpoint event
                            sse_queue.put({"endpoint": data_str})
            except Exception:  # noqa: BLE001, S110
                pass
                
        def send_post(endpoint: str, payload: dict[str, Any]) -> dict[str, Any] | None:
            req_data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(endpoint, data=req_data, headers=req_headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=timeout) as response:
                    resp_data = response.read().decode("utf-8")
                    if not is_sse:
                        return json.loads(resp_data)
                    return None
            except (URLError, HTTPError, json.JSONDecodeError):
                return None
                
        def get_response(msg_id: int, wait_timeout: float = 5.0) -> dict[str, Any] | None:
            if not is_sse:
                return None # Should be handled synchronously
            start = time.time()
            while time.time() - start < wait_timeout:
                try:
                    msg = sse_queue.get(timeout=0.1)
                    if msg.get("id") == msg_id:
                        return msg
                    sse_queue.put(msg) # Put back if not matched
                except queue.Empty:
                    pass
            return None

        try:
            if is_sse:
                reader_thread = threading.Thread(target=sse_reader, daemon=True)
                reader_thread.start()
                # Wait for endpoint
                start_wait = time.time()
                while time.time() - start_wait < timeout:
                    try:
                        msg = sse_queue.get(timeout=0.1)
                        if "endpoint" in msg:
                            endpoint_path = msg["endpoint"]
                            if endpoint_path.startswith("http"):
                                post_url = endpoint_path
                            else:
                                parsed_url = urllib.parse.urlparse(url)
                                # resolve relative to base
                                if endpoint_path.startswith("/"):
                                    post_url = f"{parsed_url.scheme}://{parsed_url.netloc}{endpoint_path}"
                                else:
                                    post_url = f"{url.rstrip('/')}/{endpoint_path}"
                            break
                        sse_queue.put(msg)
                    except queue.Empty:
                        pass
                        
            # 1. Discover
            discover_req = build_discover_request(req_id=1, client_name="mcp-fingerprints-prober")
            
            handshake_resp = send_post(post_url, discover_req)
            if is_sse and not handshake_resp:
                 handshake_resp = get_response(1, wait_timeout=timeout)

            negotiated_version = None
            if handshake_resp and is_discover_unsupported_error(handshake_resp):
                init_req = build_initialize_request(req_id=2, protocol_version=INTERMEDIATE_PROTOCOL_VERSION, client_name="mcp-fingerprints-prober")
                handshake_resp = send_post(post_url, init_req)
                if is_sse and not handshake_resp:
                    handshake_resp = get_response(2, wait_timeout=timeout)
                if not handshake_resp or "result" not in handshake_resp:
                    return ProbeReport(
                        server_command=[url],
                        connection_successful=False,
                        error=f"Failed to receive valid initialize response via HTTP. Response: {handshake_resp}",
                    )
                negotiated_version = handshake_resp["result"].get("protocolVersion", LEGACY_PROTOCOL_VERSION)
                notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
                send_post(post_url, notif)
            elif handshake_resp and "result" in handshake_resp:
                negotiated_version = handshake_resp["result"].get("protocolVersion", LATEST_PROTOCOL_VERSION)
                notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
                send_post(post_url, notif)
            else:
                return ProbeReport(
                    server_command=[url],
                    connection_successful=False,
                    error=f"Failed to receive valid handshake response via HTTP. Response: {handshake_resp}",
                )

            # 2. Query tools
            tools_req = {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}
            tools_resp = send_post(post_url, tools_req)
            if is_sse:
                tools_resp = get_response(3, timeout)
            if tools_resp:
                tools = tools_resp.get("result", {}).get("tools", [])

            # 4. Query prompts
            prompts_req = {"jsonrpc": "2.0", "id": 4, "method": "prompts/list", "params": {}}
            prompts_resp = send_post(post_url, prompts_req)
            if is_sse:
                prompts_resp = get_response(4, timeout)
            if prompts_resp:
                prompts = prompts_resp.get("result", {}).get("prompts", [])

            # 5. Query resources
            res_req = {"jsonrpc": "2.0", "id": 5, "method": "resources/list", "params": {}}
            res_resp = send_post(post_url, res_req)
            if is_sse:
                 res_resp = get_response(5, timeout)
            if res_resp:
                resources = res_resp.get("result", {}).get("resources", [])

        except Exception as exc:  # noqa: BLE001
            return ProbeReport(
                server_command=[url],
                connection_successful=False,
                error=str(exc),
            )
        finally:
            stop_event.set()
            if sse_response:
                sse_response.close()

        match_result = self.matcher.match(
            tools=tools,
            prompts=prompts,
            resources=resources,
            server_name_hint=server_name_hint,
            min_confidence_threshold=min_confidence_threshold,
        )

        connect_state = _verify_connect_time_state(
            matcher=self.matcher,
            tools=tools,
            match_result=match_result,
            server_name_hint=server_name_hint,
            lockfile_path=lockfile_path,
            server_key=server_key,
            cwd=None,
            min_truncation=min_truncation,
            verify_sigstore=verify_sigstore,
            max_description_length=max_description_length,
            allow_pure_moves=allow_pure_moves,
        )

        report = ProbeReport(
            server_command=[url],
            connection_successful=True,
            tools_observed=tools,
            prompts_observed=prompts,
            resources_observed=resources,
            match_result=match_result,
            protocol_version=negotiated_version,
            **connect_state,
        )
        if report.lockfile_status == "TRUNCATION_EXCEEDED":
            report.connection_successful = False
            if not report.error:
                report.error = "Lockfile truncation limit exceeded"
        return report

    def probe_http(self, url: str, headers: dict[str, str] | None = None, timeout: float = 10.0, **kwargs: Any) -> ProbeReport:
        """Alias for probe(url=...) for compatibility with config_scanner."""
        return self.probe(url=url, headers=headers, timeout=timeout, **kwargs)

class McpProber:
    """Unified prober routing to either stdio or HTTP depending on target."""

    def __init__(self, matcher: FingerprintMatcher | None = None, **kwargs: Any) -> None:
        self.matcher = matcher or FingerprintMatcher()

    def probe(
        self,
        target: str | list[str],
        headers: dict[str, str] | None = None,
        cwd: str | Path | None = None,
        timeout: float = 10.0,
        server_name_hint: str | None = None,
        min_confidence_threshold: float = 0.65,
        lockfile_path: str | Path | None = None,
        server_key: str | None = None,
        min_truncation: int = 16,
        verify_sigstore: bool = True,
        max_description_length: int = 2048,
        allow_pure_moves: bool = False,
    ) -> ProbeReport:
        if isinstance(target, str) and target.startswith(("http://", "https://")):
            prober = McpHttpProber(self.matcher)
            return prober.probe(
                url=target,
                headers=headers,
                timeout=timeout,
                server_name_hint=server_name_hint,
                min_confidence_threshold=min_confidence_threshold,
                lockfile_path=lockfile_path,
                server_key=server_key,
                min_truncation=min_truncation,
                verify_sigstore=verify_sigstore,
                max_description_length=max_description_length,
                allow_pure_moves=allow_pure_moves,
            )
        else:
            cmd = [target] if isinstance(target, str) else target
            prober = McpStdioProber(self.matcher)
            return prober.probe(
                command=cmd,
                cwd=cwd,
                timeout=timeout,
                server_name_hint=server_name_hint,
                min_confidence_threshold=min_confidence_threshold,
                lockfile_path=lockfile_path,
                server_key=server_key,
                min_truncation=min_truncation,
                verify_sigstore=verify_sigstore,
                max_description_length=max_description_length,
                allow_pure_moves=allow_pure_moves,
            )
