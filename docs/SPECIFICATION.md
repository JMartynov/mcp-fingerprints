# MCP Server Passport & Fingerprint Specification

Version: `1.0.0`  
Standard: Open MCP Server Passport & Signature Specification  
Maintainer: [@JMartynov](https://github.com/JMartynov)

---

## 1. Executive Summary & Purpose

The **Model Context Protocol (MCP)** enables Large Language Model (LLM) agents to access external data sources, execute commands, and invoke tools across diverse ecosystems (npm, PyPI, Go, Rust, Docker). However, the decentralized and dynamic nature of MCP introduces critical structural and cataloging challenges:

1. **Tool Poisoning & Description Manipulation**: Malicious or hijacked servers can silently alter tool input schemas or inject hidden instructions into tool descriptions to manipulate agent reasoning.
2. **Server Impersonation & Typosquatting**: Malicious actors publish counterfeit MCP servers mimicking legitimate database connectors or cloud utilities.
3. **Version Drift & Silent Capabilities**: Between package releases, developers may introduce high-privilege tools without schema validation or operator awareness.
4. **Anonymous Runtime Discovery**: When an agent connects to an unauthenticated or third-party MCP endpoint, there is no standardized cryptographic mechanism to identify what package and version the server actually is.

The **MCP Fingerprint & Passport Knowledge Base** solves these challenges by computing deterministic, order-invariant cryptographic hashes over MCP tool contracts, resource templates, and prompt interfaces, packaging them into canonical **MCP Server Passports**.

---

## 2. Ecosystem Architecture & Scope

**`mcp-fingerprints` is strictly a structural classification, cataloging, and tool signature knowledge base — NOT a security tool.**

`mcp-fingerprints` serves as the authoritative open standard for structural Model Context Protocol server passports. Its responsibilities are strictly focused on:
- Static AST extraction across Python, TypeScript/JavaScript, Go, and Rust.
- Deterministic cryptographic hashing (`canonical_hash`, `toolset_canonical_hash`).
- Deep tool contract, prompt, resource, and parameter schema extraction.
- Supply chain verification, package metadata indexing, and historical schema drift tracking.
- Upstream registry ingestion: Official MCP Registry `v0.1` paginated API (`crawler/mcp_registry.py`) with cursor checkpointing and `docker_mcp_*` / OCI / GitHub metadata extraction, plus `docker/mcp-registry` (`crawler/docker_mcp_registry.py`) `servers/*/server.yaml` enrichment of `docker_mcp_*` passports.

By maintaining strict domain isolation, `mcp-fingerprints` provides a fast, pure, and memory-safe structural knowledge base.

---

## 3. Core Architecture & Concepts

### 2.1 The MCP Server Passport (`ServerPackageSpec`)
An **MCP Passport** is a standardized, high-fidelity JSON document representing the catalog identity, metadata, and complete historical evolution of an MCP server across all published versions.

### 2.2 Canonical Toolset Hash (`toolset_canonical_hash`)
A deterministic SHA-256 digest computed across all tools exposed by an MCP server version. The hashing algorithm is strictly **order-independent** and **whitespace-invariant**, ensuring that two servers exposing identical JSON Schema tool contracts produce the exact same hash regardless of the order tools were declared in JSON or runtime registration.

### 2.3 Layered Matching Engine
- **Layer 1 (Exact Cryptographic Match)**: $O(1)$ lookup matching the client's observed runtime toolset hash directly against known passports.
- **Layer 2 (Topological & Signature Similarity)**: Jaccard and structural similarity metrics identifying renamed servers or version-drift mutations ($0.0 \le S \le 1.0$).
- **Layer 3 (Name/PURL/Alias Disambiguation)**: Fast token and prefix resolution across npm scopes, PyPI distribution names, and Smithery qualified identifiers.
- **Layer 3 Ambiguity & Coverage Gate**: Partial/ambiguous overlaps below the confidence gate (`matched_tool_count >= 2`; overlap ratio `>= 0.4` or Jaccard `>= 0.35`) yield `AMBIGUOUS_PARTIAL`; zero overlap yields `NONE`. The `Studio3T` (`studio3t-mcp`) passport matches its 10 tools.

---

## 4. Data Format & Schema Specification

Every passport document in `data/fingerprints/<package_name>.json` conforms to the following schema hierarchy.

```
ServerPackageSpec
 ├── package_name: string (Required)
 ├── purl: string (Required, Package URL RFC)
 ├── ecosystem: "npm" | "pypi" | "generic" | "github" | "golang" | "docker" | "cargo" | "go"
 ├── display_name: string | null
 ├── description: string | null
 ├── repository_url: string | null
 ├── homepage_url: string | null
 ├── license: string | null
 ├── verified: boolean
 ├── download_count: integer
 ├── stars: integer
 ├── dist_tags: { "latest": string, ... }
 ├── categories: [ string, ... ]
 ├── keywords: [ string, ... ]
 ├── aliases: [ string, ... ]
 └── versions: [ VersionFingerprint, ... ]
      ├── version: string (SemVer)
      ├── canonicalizer_version: string ("2.0.0" | "1.x")
      ├── toolset_canonical_hash: string (SHA-256 hex)
      ├── toolset_description_hash: string | null (SHA-256 hex)
      ├── release_date: string (ISO 8601 UTC) | null
      ├── dependencies: { string: string }
      ├── connections: [ object, ... ]
      ├── capabilities: { "tools": bool, "prompts": bool, "resources": bool, "logging": bool }
      ├── remote_endpoint: string | null
      ├── auth_type: "none" | "bearer" | "api-key" | "oauth2"
      ├── headers_schema: { string: string }
      ├── required_env_vars: [ string, ... ]
      ├── tool_signatures: [ ToolContractSignature, ... ]
      │    ├── name: string
      │    ├── canonical_hash: string (SHA-256 hex)
      │    ├── canonicalizer_version: string ("2.0.0" | "1.x")
      │    ├── description: string
      │    ├── description_hash: string (SHA-256 hex)
      │    ├── is_mutating: boolean
      │    ├── property_keys: [ string, ... ]
      │    ├── required_keys: [ string, ... ]
      │    ├── parameter_types: { key: type_string }
      │    ├── inputSchema: object (JSON Schema)
      │    ├── annotations: [ string, ... ]
      │    └── outputSchema: object | null
      ├── prompt_signatures: [ PromptSignature, ... ]
      │    ├── name: string
      │    ├── description: string
      │    └── argument_keys: [ string, ... ]
      └── resource_signatures: [ ResourceSignature, ... ]
           ├── uri: string (or URI template)
           ├── name: string
           ├── description: string
           └── mimeType: string | null
```

---

## 5. Comprehensive Schema Sub-Variants & Detailed JSON Examples

### 5.1 Variant A: Complete Multi-Version Passport (npm Ecosystem)

This example shows a full passport for `@modelcontextprotocol/server-postgres` containing multiple versions, schema drift tracking, and rich tool contracts.

```json
{
  "package_name": "@modelcontextprotocol/server-postgres",
  "purl": "pkg:npm/%40modelcontextprotocol/server-postgres",
  "ecosystem": "npm",
  "display_name": "PostgreSQL MCP Server",
  "description": "Model Context Protocol server providing read and write capabilities to PostgreSQL databases with parameterized query validation.",
  "repository_url": "https://github.com/modelcontextprotocol/servers",
  "homepage_url": "https://modelcontextprotocol.io",
  "license": "MIT",
  "verified": true,
  "download_count": 128500,
  "stars": 4200,
  "dist_tags": {
    "latest": "0.6.2",
    "next": "0.7.0-beta.1"
  },
  "categories": [
    "database",
    "sql",
    "infrastructure"
  ],
  "keywords": [
    "mcp",
    "postgres",
    "postgresql",
    "database",
    "sql"
  ],
  "aliases": [
    "@modelcontextprotocol/server-postgres",
    "server-postgres",
    "postgres",
    "postgresql-mcp"
  ],
  "versions": [
    {
      "version": "0.6.2",
      "toolset_canonical_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "release_date": "2026-02-15T14:22:00Z",
      "dependencies": {
        "@modelcontextprotocol/sdk": "^1.0.1",
        "pg": "^8.11.3",
        "zod": "^3.22.4"
      },
      "connections": [
        {
          "type": "stdio",
          "command": "npx",
          "args": ["-y", "@modelcontextprotocol/server-postgres", "postgresql://localhost/mydb"]
        }
      ],
      "capabilities": {
        "tools": true,
        "prompts": false,
        "resources": true,
        "logging": true
      },
      "tool_signatures": [
        {
          "name": "query",
          "canonical_hash": "a591a6d40bf420404a011733cfb7b190d62c65bf0bcda32b57b277d9ad9f146e",
          "description": "Execute a read-only SQL query against the connected PostgreSQL database.",
          "description_hash": "2c26b46b68ffc68ff99b453c1d30413413422d706483bfa0f98a5e886266e7ae",
          "is_mutating": false,
          "property_keys": [
            "query",
            "params"
          ],
          "required_keys": [
            "query"
          ],
          "parameter_types": {
            "query": "string",
            "params": "array"
          },
          "inputSchema": {
            "type": "object",
            "properties": {
              "query": {
                "type": "string",
                "description": "SQL query text (e.g. SELECT * FROM users WHERE id = $1)"
              },
              "params": {
                "type": "array",
                "items": {
                  "type": "string"
                },
                "description": "Parameterized values replacing placeholders in the query text"
              }
            },
            "required": [
              "query"
            ],
            "additionalProperties": false
          },
          "outputSchema": {
            "type": "object",
            "properties": {
              "rows": {
                "type": "array",
                "items": {
                  "type": "object"
                }
              },
              "rowCount": {
                "type": "integer"
              }
            }
          }
        },
        {
          "name": "list_tables",
          "canonical_hash": "d2a0e5b7b9f3452148b598b9e67890123456789abcdef0123456789abcdef012",
          "description": "List all schemas and tables present in the current database catalog.",
          "description_hash": "8f434346648f6b96df89dda901c5176b10a6d83961dd3c1ac88b59b2dc327aa4",
          "is_mutating": false,
          "property_keys": [
            "schema_filter"
          ],
          "required_keys": [],
          "parameter_types": {
            "schema_filter": "string"
          },
          "inputSchema": {
            "type": "object",
            "properties": {
              "schema_filter": {
                "type": "string",
                "description": "Optional PostgreSQL schema name filter (defaults to 'public')"
              }
            }
          },
          "outputSchema": null
        }
      ],
      "prompt_signatures": [],
      "resource_signatures": [
        {
          "uri": "postgres://localhost/{schema}/{table}/schema",
          "name": "Table Schema Definition",
          "description": "DDL and column metadata for the target table.",
          "mimeType": "application/json"
        }
      ]
    }
  ]
}
```

---

### 5.2 Variant B: PyPI / Python-Native MCP Passport

```json
{
  "package_name": "mcp-server-sqlite",
  "purl": "pkg:pypi/mcp-server-sqlite",
  "ecosystem": "pypi",
  "display_name": "SQLite MCP Server",
  "description": "Official Python SQLite Model Context Protocol connector.",
  "repository_url": "https://github.com/modelcontextprotocol/python-sdk",
  "homepage_url": "https://pypi.org/project/mcp-server-sqlite/",
  "license": "Apache-2.0",
  "verified": true,
  "download_count": 89000,
  "stars": 1900,
  "dist_tags": {
    "latest": "1.2.0"
  },
  "categories": [
    "database",
    "sqlite"
  ],
  "keywords": [
    "mcp",
    "sqlite"
  ],
  "aliases": [
    "mcp-server-sqlite",
    "sqlite-mcp"
  ],
  "versions": [
    {
      "version": "1.2.0",
      "toolset_canonical_hash": "4a5e2f7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f",
      "release_date": "2026-01-20T10:00:00Z",
      "dependencies": {
        "mcp": ">=1.0.0",
        "aiosqlite": ">=0.19.0"
      },
      "connections": [
        {
          "type": "stdio",
          "command": "python",
          "args": ["-m", "mcp_server_sqlite", "--db-path", "app.db"]
        }
      ],
      "capabilities": {
        "tools": true,
        "prompts": true,
        "resources": true,
        "logging": false
      },
      "tool_signatures": [
        {
          "name": "read_query",
          "canonical_hash": "f1e2d3c4b5a697887766554433221100ffeeddccbbaa99887766554433221100",
          "description": "Execute SELECT SQL queries against SQLite database.",
          "description_hash": "112233445566778899aabbccddeeff00112233445566778899aabbccddeeff00",
          "is_mutating": false,
          "property_keys": ["query"],
          "required_keys": ["query"],
          "parameter_types": {
            "query": "string"
          },
          "inputSchema": {
            "type": "object",
            "properties": {
              "query": {
                "type": "string"
              }
            },
            "required": ["query"]
          },
          "outputSchema": null
        }
      ],
      "prompt_signatures": [
        {
          "name": "analyze_table",
          "description": "Generates exploratory queries for analyzing a database table.",
          "argument_keys": ["table_name"]
        }
      ],
      "resource_signatures": [
        {
          "uri": "memo://insights",
          "name": "Database Memo Insights",
          "description": "Schema structure and usage memo.",
          "mimeType": "text/plain"
        }
      ]
    }
  ]
}
```

---

## 6. Canonical Hashing Algorithms

### 6.1 Tool Signature Canonicalization Formula
For any tool contract $T$:
1. Extract property keys and sort alphabetically: $K = \text{sort}(\text{keys}(T.\text{inputSchema}.\text{properties}))$.
2. Extract required property keys and sort alphabetically: $R = \text{sort}(T.\text{inputSchema}.\text{required})$.
3. Extract type signatures into a sorted dictionary: $P = \{k: T.\text{inputSchema}.\text{properties}[k].\text{type} \mid k \in K\}$.
4. Build canonical JSON string with zero whitespace:
   $$\text{canonical\_repr} = \text{JSON}(\{ \text{"name"}: T.\text{name}, \text{"parameter\_types"}: P, \text{"property\_keys"}: K, \text{"required\_keys"}: R \})$$
5. Compute canonical hash:
   $$\text{canonical\_hash}(T) = \text{SHA256}(\text{canonical\_repr})$$

### 6.2 Toolset Canonicalization Formula
For a collection of tools $\{T_1, T_2, \dots, T_n\}$:
1. Compute $\text{canonical\_hash}(T_i)$ for each tool.
2. Sort all hashes lexicographically: $H = \text{sort}([\text{canonical\_hash}(T_1), \dots, \text{canonical\_hash}(T_n)])$.
3. Concatenate with pipe delimiter: $\text{joined} = \text{join}(H, \text{"|"})$.
4. Compute toolset hash:
   $$\text{toolset\_canonical\_hash} = \text{SHA256}(\text{joined})$$

This mathematical structure guarantees that:
- Tool declaration order does **not** change the hash.
- Schema parameter dictionary key order does **not** change the hash.
- Any change in tool names, parameter names, parameter types, or required keys strictly produces a distinct hash.

---

## 7. What Can This Knowledge Base Serve?

1. **Deterministic Protocol Discovery & Runtime Verification**:
   - Inspects `tools/list` responses during the MCP initialization handshake.
   - Instantly looks up the passport to verify if tool schemas match certified repository builds.
   - Blocks unauthorized runtime tool additions or hidden prompts.
2. **Deterministic Version Resolution**:
   - Resolves arbitrary runtime toolset fingerprints directly to canonical package releases and source repositories.
3. **Supply-Chain Verification & Schema Auditing**:
   - Generates deterministic structural manifests and tracks schema evolution across releases.
4. **Tool Integrity & Prompt Drift Detection (Canonicalizer v2.0.0 & Two-Level Lockfile)**:
   - **Canonicalizer v2 (`2.0.0`) Hash Split**: `canonical_hash` hashes the pure structural/validation schema (stripping `description`, `title`, `examples`, `$comment`, and sorting `properties`, `required`, `anyOf`/`oneOf`/`allOf`), while `description_hash` / `toolset_description_hash` recursively hash the complete normalized instruction surface (top-level `description`/`title`, nested schema prose, and protocol `annotations`). Legacy `1.x` passports remain supported with version-guarded drift comparisons.
   - **Cross-OS Two-Level Lockfile (`schema_version 1.0.0`)**: Level 1 stores portable `LockedServerContract` entries (`canonical_hash`, `description_hash`, `canonicalizer_version`, redacted `env_keys`, zero `$HOME` paths). Level 2 stores `HostBinding` entries keyed by `(client_id, scope, project_id, server_name)` with POSIX/Windows/WSL2 path normalization.
   - **Lockfile Precedence & Connect-Time Verification**: `resolve_lockfile_path()` enforces `cli` (`--lockfile`) > `mdm` (`/etc/mcp-security/mcp.lock.json`, `/Library/Application Support/MCP-Security/mcp.lock.json`, `%ProgramData%\MCP-Security\mcp.lock.json`) > `user` (`$XDG_CONFIG_HOME/mcp-security/mcp.lock.json` / `~/.mcp-security/mcp.lock.json`) > `workspace_unprotected` (`./.mcp.lock.json`) > `none`. `probe` (`--lockfile`, `--fail-on-drift`, `--min-truncation`) and `scan-configs` (`--write-lockfile`, `--lockfile`, `--fail-on-drift`) verify contracts and detect truncated descriptions at connect time.

---

## 8. Invariant Verification & Ecosystem Audit

The formal invariants of this specification are validated across the automated test suite and documented in the technical reports:
* [**Cumulative Master Report: Workflow Invariants, Architecture & Code Audit**](reports/WORKFLOW_INVARIANTS_AND_CODE_AUDIT_REPORT.md): 760+ test cases verifying canonical hash determinism, pure structural domain isolation, cache coherency, and protocol containment.
* [**200-MCP Deep Verification Audit (2026-12)**](reports/audit_200_deep_verification_2026_12.md): Source-truth verification harness (`scripts/audit_200_deep_verification.py`) comparing catalog passports against upstream GitHub/npm/PyPI ASTs.
* [**Cumulative Master Report: Ecosystem Benchmark & Strategic Gap Analysis**](reports/ECOSYSTEM_BENCHMARK_AND_GAP_ANALYSIS_REPORT.md): Comparative benchmark against 14+ industry ecosystems and 4 architectural blueprints.
* [**Documentation Hub & Technical Reports Index**](README.md): Comprehensive navigation hub for all specifications, task reports, and empirical research audits.
* [**Automated Invariant Verification Suites**](../tests/): Live test fixtures enforcing the 5 core invariant pillars (`tests/test_live_*.py`).

## 9. CLI Tools

The codebase provides several CLI commands for managing and testing passports:

* **`init`**: Run interactive setup wizard to bootstrap configuration.
* **`sync`**: Synchronize MCP server passports from registries (including the Official MCP Registry `v0.1` API and `docker/mcp-registry`).
* **`match`**: Match observed runtime tools against the fingerprint knowledge base.
* **`probe`**: Probe a live MCP server over stdio, extract signatures, and match against passport knowledge base.
* **`validate`**: Validate passport directory invariants.
* **`snapshot`**: Compile all passports into consolidated .json.gz.
* **`build-index`**: Build semantic embeddings index.
* **`search`**: Fuzzy search MCP servers by keyword or capability.
* **`browse`**: Interactive TUI browser for the MCP catalog.
* **`export-config`**: Export client configuration (Claude/Cursor/Cline/Zed/Windsurf/Docker).
* **`export-sbom`**: Export structural catalog metadata in CycloneDX 1.6 or SPDX 2.3 format.
* **`validate-protocol`**: Validate server JSON-RPC 2.0 and MCP Protocol conformance.
* **`detect`**: Generic MCP Server Detection.
* **`detect-drift`**: Detect supply-chain tampering and hash drift between passport states.
* **`scan-configs`** (alias **`scan`**): Scan local configuration files, build inventory, and detect schema drift.


## 10. Python SDK

The `mcp-fingerprints` package exports several functions for integrating the knowledge base programmatically:

* **`McpIdentifier(passports_dir=None)`**: Top-level unified MCP identifier that wraps `FingerprintMatcher` and `McpProber` for stdio and HTTP.
* **`identify_stdio(command, timeout=10.0, passports_dir=None, **kwargs)`**: Identifies a local subprocess over stdio.
* **`identify_http(url, headers=None, timeout=10.0, passports_dir=None, **kwargs)`**: Identifies a remote server over HTTP/SSE.
* **`scan_local_configs(probe_live=True, scan_global=True, custom_clients_path=None)`**: Scans all standard system paths for known MCP client configurations (Claude Desktop, Cursor, Zed, Cline, etc.).
* **`scan_config_file(path, probe_live=True)`**: Scans a specific configuration file for MCP server definitions.

```python
from mcp_fingerprints import McpIdentifier, scan_local_configs

identifier = McpIdentifier()
probe_report = identifier.prober.probe(target=["uvx", "mcp-server-git"])

inventory = scan_local_configs()
```

### 10.1 MCP Streamable HTTP Transport (`mcp_fingerprints.transport`)

The `mcp_fingerprints.transport` module provides synchronous and asynchronous MCP Streamable HTTP clients with SSRF IP pinning, supporting modern streamable HTTP (`2025-03-26`, `2025-11-25`), stateless `server/discover` (`2026-07-28`), and legacy SSE transports.

* **Public API**:
  * `McpHttpClient(allow_private_ips=False, ...)` – synchronous client with `.discover(url, timeout=..., probe_unadvertised=False)` and `.raw_request(url, method=..., body=...)`.
  * `AsyncMcpHttpClient(...)` – async wrapper with `async def discover(url, ...)` and `async def raw_request(url, ...)`.
  * `DiscoveryResult` – `protocol_version`, `server_info`, `capabilities`, `tools`, `prompts`, `resources`, `transport`, `session_id`, `diagnostics`, `error`.
  * `HttpExchangeDiagnostic` – `status_code`, `headers`, `body_preview`, `elapsed_ms`, `leak_indicators`, `error`, `resolved_ip`.
  * `TransportConfig`, `TransportError`, `SsrfBlockedError`.
* **SSRF IP Pinning**: DNS is resolved before connection; private, loopback, link-local, and reserved IPs are rejected by default with `SsrfBlockedError`. The validated IP is pinned on the underlying TCP/TLS socket connection (TLS SNI preserved) to prevent DNS-rebinding TOCTOU.
* **Private Targets**: Set `allow_private_ips=True` on `McpHttpClient`, `AsyncMcpHttpClient`, or `TransportConfig` to explicitly allow private/loopback targets (e.g., local development servers).
