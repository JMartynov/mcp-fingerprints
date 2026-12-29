# MCP Fingerprint Sources Proposal (December 2026)

## 1. Current Sources Inventory

Verified against [`src/mcp_fingerprints/sync/registry_mixin.py`](../../src/mcp_fingerprints/sync/registry_mixin.py) and [`src/mcp_fingerprints/crawler/`](../../src/mcp_fingerprints/crawler/):

| Source | Endpoint / Mechanism | Current Implementation & Limitations |
| --- | --- | --- |
| **npm** | `https://registry.npmjs.org/-/v1/search?text=keywords:modelcontextprotocol,mcp-server&size={limit}` and `https://registry.npmjs.org/{pkg_name}` | Mature integration in `RegistrySyncMixin`; extracts `dist-tags`, `versions`, `dependencies`, and repository URLs. |
| **PyPI** | `https://pypi.org/pypi/{pkg}/json` | Mature integration in `RegistrySyncMixin`; enriches Python MCP server metadata and version history. |
| **Smithery** | `https://api.smithery.ai/servers?page={page}&pageSize=50` and `https://api.smithery.ai/servers/{s_name}` | Used for runtime tool contracts and cross-resolution (`auto_cross_resolve`). Note: Smithery deprecated managed proxy hosting, reducing its coverage as a live runtime proxy source. |
| **Official MCP Registry** | `https://registry.modelcontextprotocol.io/v0.1/servers` | Currently **capped at 15 pages** (`for _ in range(15):`) in `discover_new_mcps()` and hardcodes `ecosystem="generic"`, ignoring `packages[].registryType`, `remotes[]`, `isLatest`, and `updated_since`. |
| **Docker Hub** | `https://hub.docker.com/v2/search/repositories?query=mcp&page_size=20` | Implemented in `registry_mixin.py` (behind `docker=True`) and `src/mcp_fingerprints/crawler/docker_hub.py`; limited to top 20 search results. |
| **Crates.io** | `https://crates.io/api/v1/crates` (`q=mcp`, `keyword=mcp`, `keyword=model-context-protocol`) | Implemented in `src/mcp_fingerprints/crawler/crates_io.py`; single-page (`per_page=50`) queries. |
| **Maven Central & NuGet** | `EnterpriseIndexer` in `src/mcp_fingerprints/crawler/maven_central.py` | Queries Maven Central and NuGet search APIs for enterprise JVM / .NET MCP packages. |
| **pkg.go.dev** | `search_pkg_go_dev` in `src/mcp_fingerprints/crawler/pkg_go_dev.py` | Searches Go module index for MCP packages. |
| **GitHub Search & Awesome Lists** | GitHub search API + curated `awesome-mcp` markdown lists | Used for supplemental repository discovery and markdown tool doc extraction. |

---

## 2. New & Underutilized Public MCP Sources (2026 Landscape)

### 2.1 Official MCP Registry (`registry.modelcontextprotocol.io/v0.1/servers`)
- **Schema**: `server.schema.json` (`2025-12-11` revision).
- **Full Cursor Pagination**: Responses return `metadata.nextCursor`; removing the hardcoded 15-page cap unlocks the full registry catalog.
- **Typed `packages[]` & `remotes[]`**:
  - `packages[]` specifies `registryType` (`npm`, `pypi`, `oci`, `nuget`, `mcpb`), allowing accurate ecosystem classification instead of `ecosystem="generic"`.
  - `remotes[]` captures hosted endpoints (`streamable-http`, `sse`) with transport type and URL.
- **Latest Version & Incremental Sync**:
  - `_meta["io.modelcontextprotocol.registry/official"].isLatest` identifies the canonical latest version per server.
  - `updated_since` query parameter enables efficient incremental delta syncs without re-crawling unchanged entries.

### 2.2 Docker MCP Registry (`github.com/docker/mcp-registry`)
- Git-backed catalog of containerized MCP servers using structured `servers/<name>/server.yaml` manifests.
- Provides `image`, `source.project`, pinned `commit` SHA, `meta.category`, and `config.env` / `secrets` declarations—ideal for deterministic source-truth verification and container security fingerprinting.

### 2.3 Glama (`glama.ai/mcp`)
- Large MCP directory featuring quality grades, security/inspection metadata, and owner-claimed server profiles.
- Note: The Glama Directory API requires a Bearer API key for read endpoints, making it suitable for authenticated enrichment passes.

### 2.4 GitHub MCP Registry (`github.com/mcp`) & Curated Lists
- **GitHub MCP Registry (`github.com/mcp`)**: Official GitHub-curated index of first-party and partner MCP servers.
- **Curated Lists**: `punkpeye/awesome-mcp-servers` and `wong2/awesome-mcp-servers` remain high-signal discovery feeds for newly published repositories before they appear in package registries.

### 2.5 Community Directories & Remote Endpoints
- **PulseMCP**, **mcp.so**, **mcpservers.org**, and **MCP Market** aggregate community-submitted servers and hosted remote MCP endpoints (`streamable-http` / `sse`), useful for discovering `remote`-only servers absent from npm/PyPI.

### 2.6 Polyglot Package Registries
- **RubyGems (`rubygems.org`)**, **Packagist (`packagist.org`)**, **Hex.pm**, and **Pub.dev**.
- `mcp-fingerprints` already ships AST parsers in `src/mcp_fingerprints/ast_parser/` (including `ruby.py`, `php.py`, `jvm.py`, `dotnet.py`, `golang.py`, `rust.py`, `swift.py`, `typescript.py`, and `python.py`), so adding RubyGems and Packagist crawlers immediately pairs discovery with existing AST extraction.

---

## 3. Recommended Integration Roadmap

### Phase 1 (Target: `1.6.9`) — Official MCP Registry v0.1 Full Crawler
- Implement a dedicated crawler module `src/mcp_fingerprints/crawler/mcp_registry.py` (`fetch_official_registry_servers`, `parse_official_registry_entry`).
- Upgrade `RegistrySyncMixin.discover_new_mcps()` in `src/mcp_fingerprints/sync/registry_mixin.py` to:
  - Follow `metadata.nextCursor` without the 15-page cap (configurable `max_pages` / `limit`).
  - Infer `ecosystem` from `packages[0].registryType` (`npm`, `pypi`, `oci`, `nuget`, `mcpb`) or `remote` when only `remotes[]` is present.
  - Record `remotes` (`type`, `url`), `packages`, and `is_latest` from `_meta["io.modelcontextprotocol.registry/official"]["isLatest"]`.
  - Support `updated_since` for incremental syncs.

### Phase 2 — Docker MCP Registry & Polyglot Registries
- Add a YAML-based crawler for `github.com/docker/mcp-registry` (`servers/<name>/server.yaml`) to ingest pinned `commit`, `image`, and `config.env`/`secrets` metadata.
- Add RubyGems (`rubygems.org/api/v1/search.json`) and Packagist (`packagist.org/search.json`) crawlers, wired into `ast_parser/ruby.py` and `ast_parser/php.py`.

### Phase 3 — Glama Directory API & GitHub MCP Registry
- Add optional Bearer-authenticated Glama Directory API enrichment for owner-claimed profiles and quality grades.
- Add `github.com/mcp` registry ingestion and deduplication against Official MCP Registry entries.
