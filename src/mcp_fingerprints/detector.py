import json
import queue
import subprocess
import threading
import time
from typing import Any

from mcp_fingerprints.protocol_validator import (
    INTERMEDIATE_PROTOCOL_VERSION,
    LATEST_PROTOCOL_VERSION,
    LEGACY_PROTOCOL_VERSION,
    build_discover_request,
    build_initialize_request,
    is_discover_unsupported_error,
)
from mcp_fingerprints.runtime_sandbox import enqueue_output, sanitize_environment


def detect_mcp_stdio(command: list[str], timeout: float = 3.0) -> dict[str, Any]:
    """Detect if a local stdio command is an MCP server."""
    result = {
        "is_mcp": False,
        "transport": "stdio",
        "server_info": {},
        "capabilities": {},
        "protocol_version": None,
        "error": None,
    }
    try:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=sanitize_environment(),
            text=True,
            bufsize=1,
        )

        q: queue.Queue[str] = queue.Queue()
        t = threading.Thread(target=enqueue_output, args=(proc.stdout, q), daemon=True)
        t.start()

        discover_req = build_discover_request(req_id=1, client_name="detector")
        proc.stdin.write(json.dumps(discover_req) + "\n")
        proc.stdin.flush()

        start_time = time.time()
        while time.time() - start_time < timeout:
            try:
                line = q.get(timeout=0.1)
                data = json.loads(line)
                
                if data.get("id") == 1 and "result" in data:
                    res = data["result"]
                    if "serverInfo" in res and "capabilities" in res:
                        result["is_mcp"] = True
                        result["server_info"] = res["serverInfo"]
                        result["capabilities"] = res["capabilities"]
                        result["protocol_version"] = res.get("protocolVersion", LATEST_PROTOCOL_VERSION)
                        break
                elif data.get("id") == 1 and is_discover_unsupported_error(data):
                    init_req = build_initialize_request(
                        req_id=2, protocol_version=INTERMEDIATE_PROTOCOL_VERSION, client_name="detector"
                    )
                    proc.stdin.write(json.dumps(init_req) + "\n")
                    proc.stdin.flush()
                elif data.get("id") == 2 and "result" in data:
                    res = data["result"]
                    if "serverInfo" in res and "capabilities" in res:
                        result["is_mcp"] = True
                        result["server_info"] = res["serverInfo"]
                        result["capabilities"] = res["capabilities"]
                        result["protocol_version"] = res.get("protocolVersion", INTERMEDIATE_PROTOCOL_VERSION)
                        break
                elif data.get("id") == 2 and "error" in data:
                    # Retry with LEGACY_PROTOCOL_VERSION
                    init_req = build_initialize_request(req_id=3, protocol_version=LEGACY_PROTOCOL_VERSION, client_name="detector")
                    proc.stdin.write(json.dumps(init_req) + "\n")
                    proc.stdin.flush()
                elif data.get("id") == 3 and "result" in data:
                    res = data["result"]
                    if "serverInfo" in res and "capabilities" in res:
                        result["is_mcp"] = True
                        result["server_info"] = res["serverInfo"]
                        result["capabilities"] = res["capabilities"]
                        result["protocol_version"] = res.get("protocolVersion", LEGACY_PROTOCOL_VERSION)
                        break

            except queue.Empty:
                continue
            except json.JSONDecodeError:
                continue

        proc.kill()
        
    except Exception as e:
        result["error"] = str(e)
        
    return result

def detect_mcp_http(url: str, timeout: float = 3.0) -> dict[str, Any]:
    """Detect if a URL points to an MCP server (HTTP/SSE)."""
    result = {
        "is_mcp": False,
        "transport": "http",
        "server_info": {},
        "capabilities": {},
        "protocol_version": None,
        "error": None,
    }
    try:
        from mcp_fingerprints.transport import McpHttpClient

        client = McpHttpClient()
        discovery = client.discover(url, timeout=timeout)
        if discovery.error is None and discovery.server_info:
            result["is_mcp"] = True
            result["server_info"] = discovery.server_info
            result["capabilities"] = discovery.capabilities
            result["protocol_version"] = discovery.protocol_version
            if discovery.transport == "sse":
                result["transport"] = "sse"
        elif discovery.error is not None:
            result["error"] = discovery.error
    except Exception as exc:
        result["error"] = str(exc)
    return result

def detect_mcp(target: str | list[str], transport: str | None = None, timeout: float = 3.0) -> dict[str, Any]:
    """Generic detection interface."""
    if isinstance(target, list) or (transport == "stdio"):
         return detect_mcp_stdio(target if isinstance(target, list) else [target], timeout=timeout)
    else:
         if str(target).startswith("http"):
              return detect_mcp_http(str(target), timeout=timeout)
         else:
              return detect_mcp_stdio([str(target)], timeout=timeout)
