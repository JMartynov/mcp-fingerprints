# Changelog

All notable changes to the `mcp-fingerprints` project will be documented in this file.

## [1.7.1] - 2026-12-31

### Added
- **Transport `call_rpc` & HTTP Stack Trace Leak Detection (`TASK-127`)**:
  - Added `call_rpc` JSON-RPC helper to the transport layer with `strip_headers` and `override_host` support for header/host security probing.
  - Added `MCP-HTTP-STACK-TRACE-LEAK` detection for unhandled stack traces exposed in HTTP transport responses.

## [1.6.13] - 2026-12-29

### Fixed
- **`registry_mixin.py` Hardening & Version Preservation**:
  - Preserved existing version metadata when merging `official_registry_data` with `existing_spec`.
  - Added Maven/NuGet `safe_pkg.strip("._")` path traversal guard.
  - Added `npm_data` `bugs` non-dict guard to prevent attribute errors on malformed registry payloads.

# Release Notes - v1.6.11

> **Release Version**: `v1.6.11`  
> **Release Date**: 2026-12-29  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.11` is a hardening release delivering thread-safety, security, and metadata parity fixes from deep code review:
1. **Thread-Safety & Checkpointing**: Guarded `_save_state()` with `state_lock` and added in-loop budget checkpointing in `enrich_zero_tool_passports`.
2. **Registry & Crawler Hardening**:
   - Upgraded `"unknown"` placeholders for `docker_mcp_*` passports.
   - Hardened `_normalize_github_repo_url` with strict host/query/`.git/` validation.
   - Added traversal and URL-encoding guards in `docker_mcp_registry`.
   - Added `isLatest`/`limit` page-boundary handling and `nextCursor` loop guards in `mcp_registry`.
3. **Metadata Preservation & Audit Parity**:
   - Preserved all `ServerPackageSpec` metadata in `FingerprintGenerator.add_version_to_spec` and `probe_runtime_passports`.
   - Aligned unstripped schema hashes in `audit_200_deep_verification` and capped tool inspection at 15 files.
   - Added `SSL_CERT_FILE` validation with `certifi.where()` fallback in `http_client`.
4. **Quality**: `787` passing unit tests.

---

# Release Notes - v1.6.10

> **Release Version**: `v1.6.10`  
> **Release Date**: 2026-12-29  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.10` adds the `docker/mcp-registry` crawler, `npm` → GitHub AST fallback, and continues 200-MCP audit enrichment:
1. **Task 114 (`docker/mcp-registry` & Audit Enrichment)**: Added `docker/mcp-registry` (`servers/*/server.yaml`) crawler in `src/mcp_fingerprints/crawler/docker_mcp_registry.py`, `npm` → GitHub AST fallback, `start_substage` ordering fixes in `registry_mixin.py`, and `http_client` `certifi` SSL fallback.
2. **Catalog & Snapshot**: Enriched 22 `docker_mcp_*` passports, reducing 200-MCP `UNREACHABLE` count from `85` to `64`, and rebuilt `passports.json.gz` (`6,749` passports).
3. **Docs & Release**: Updated `README.md`, `docs/README.md`, `docs/SPECIFICATION.md`, `CHANGELOG.md`, and `TASK_BOARD.md` for `1.6.10` (`6,554` passport files / `6,784` validated entries, `760+` tests).

---

# Release Notes - v1.6.9

> **Release Version**: `v1.6.9`  
> **Release Date**: 2026-12-29  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.9` delivers the Official MCP Registry v0.1 crawler and the 200-MCP deep source-truth verification audit:
1. **Task 112 (Official MCP Registry v0.1 Upgrade)**: Added `src/mcp_fingerprints/crawler/mcp_registry.py` and `src/mcp_fingerprints/sync/registry_mixin.py` integration with cursor checkpointing, plus `docs/research/mcp_fingerprint_sources_proposal_2026_12.md`.
2. **Task 113 (200-MCP Deep Source-Truth Verification Audit)**: Added `scripts/audit_200_deep_verification.py`, `tests/test_audit_200_deep_verification.py`, and `docs/reports/audit_200_deep_verification_2026_12.md` (`44 PASS`, `51 DRIFT`, `20 NO_TOOLS_UPSTREAM`, `85 UNREACHABLE`), plus `certifi` SSL fallback and deterministic hash fixes.

---

# Release Notes - v1.6.8

> **Release Version**: `v1.6.8`  
> **Release Date**: 2026-12-24  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.8` adds Sigstore keyless SBOM attestation, hosted URL exports, and a `crapkit` passport refresh:
1. **Hosted URL Export (#125)**: Exported hosted URLs for `streamable-http` passports (`b70fd796`).
2. **Task 110 (Sigstore Keyless SBOM Attestation)**: Added `verify_sigstore_bundle_crypto()` in `src/mcp_fingerprints/sbom_exporter.py`, optional `sigstore>=4.0.0` extra, and `.github/workflows/release.yml` keyless signing.
3. **Task 111 & Quality**: Refreshed `JeanFrancoisGagne/crapkit` `0.9.0` passport, cleared `scripts/` `ruff` lint errors (`51 -> 0`) and expanded CI ruff gate, persisted `ToolContractSignature.title`, and hardened `demo.sh` cleanup.

---

# Release Notes - v1.6.7

> **Release Version**: `v1.6.7`  
> **Release Date**: 2026-12-23  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.7` fixes a shadowed Python AST visitor method and zeros out `ruff` lint errors across `src` and `tests` with CI enforcement:
1. **Python AST Bugfix (`398fc7b7`, `4265f572`)**: Fixed the shadowed duplicate `FastMcpAstVisitor.visit_Module` (`F811`) in `src/mcp_fingerprints/ast_parser/python.py` and added regression tests in `tests/test_python_ast_visit_module.py`.
2. **Ruff Lint Zero-Out (`cdf691bf`, `c1d1e659`)**: Reduced `ruff check src tests` from **663 → 0 errors** (`All checks passed!`), added explicit `__all__` re-export shims (`synchronizer.py`, `ast_parser/__init__.py`, `crawler/__init__.py`), configured `[tool.ruff.lint]` in `pyproject.toml` (ignoring intentional defensive resilience rules `BLE001`, `S110`, `S112`), and expanded the CI gate in `.github/workflows/e2e.yml` to `uvx ruff check src tests`.
3. **Note**: `scripts/` still has **51** remaining `ruff` errors tracked as a follow-up task.

---

# Release Notes - v1.6.6

> **Release Version**: `v1.6.6`  
> **Release Date**: 2026-12-22  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.6` synchronizes the MCP passport catalog (PR #127) and hardens TestPyPI publishing retries:
1. **Catalog Sync (`web/updates/v1.6.6.md`)**: **6,784** total passports (**+3** added servers, **41** updated servers). Snapshot SHA-256: `2cbc0928537a4bc353d9d48a6c4f302189c92dbd4b43655efe88e401b493c256`.
2. **Release Workflow Hardening (`96e0c72a`)**: Added retry handling for TestPyPI uploads in `.github/workflows/test_release.yml`.

---

# Release Notes - v1.6.5

> **Release Version**: `v1.6.5`  
> **Release Date**: 2026-12-21  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.5` synchronizes the MCP passport catalog (PR #126):
1. **Catalog Sync (`web/updates/v1.6.5.md`)**: **6,781** total passports (**+14** added servers, **35** updated servers). Snapshot SHA-256: `a4a8e6f8725f9b480a38a1387fdb2d6a8bdad537c5db7a59c018af4428ebab96`.

---

# Release Notes - v1.6.4

> **Release Version**: `v1.6.4`  
> **Release Date**: 2026-12-20  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.4` synchronizes the MCP passport catalog (PR #124):
1. **Catalog Sync (`web/updates/v1.6.4.md`)**: **6,767** total passports (**+2** added servers, **35** updated servers). Snapshot SHA-256: `2056fb0b5ed10535796d371da61eb0d89b9b626b152d4c7e1fe7a9a9a00e498f`.

---

# Release Notes - v1.6.3

> **Release Version**: `v1.6.3`  
> **Release Date**: 2026-12-19  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.3` synchronizes the MCP passport catalog (PR #122) and includes CI/workflow maintenance:
1. **Catalog Sync (`web/updates/v1.6.3.md`)**: **6,765** total passports (**+14** added servers, **74** updated servers). Snapshot SHA-256: `0d8569c270d15796e9e805f19b69ca19d7a9474944108a253d4d925d91b8638c`.
2. **CI & Workflow Maintenance (`4a732c7e`, `7aa16817`)**: Fixed Smithery marker handling in `tests/test_passport_invariants.py`, updated `AGENTS.md`, and refined `scripts/wait_ci.sh`.

---

# Release Notes - v1.6.2

> **Release Version**: `v1.6.2`  
> **Release Date**: 2026-12-16  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.2` synchronizes the MCP passport catalog (PR #121):
1. **Catalog Sync (`web/updates/v1.6.2.md`)**: **6,751** total passports (**+3** added servers, **23** updated servers). Snapshot SHA-256: `e08ca59b7a0edb08c816772261519b2556634176734fa93aa1f1608dc6a4b111`.

---

# Release Notes - v1.6.1

> **Release Version**: `v1.6.1`  
> **Release Date**: 2026-12-16  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.1` synchronizes the MCP passport catalog (PR #120):
1. **Catalog Sync (`web/updates/v1.6.1.md`)**: **6,748** total passports (**+10** added servers, **48** updated servers). Snapshot SHA-256: `f4ad6b3468c5efa626efd588ff55fdfa5caab9063b6479c0cc074308a9ca4740`.

---

# Release Notes - v1.6.0

> **Release Version**: `v1.6.0`  
> **Release Date**: 2026-12-15  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.6.0` hardens Canonicalizer v2, connect-time truncation bounds, human-auditable diff acceptance, and pure-move relocation detection (Task 108):
1. **Stealth-Preserving Canonicalization & Fuzzing (`canonicalizer.py`, `models.py`)**:
   - Expanded `STEALTH_UNICODE_RE` (`U+00AD`, `U+200B..U+200F`, `U+202A..U+202E`, `U+2060..U+206F`, `U+FE00..U+FE0F`, `U+FEFF`, `U+E0000..U+E007F`, `U+E0100..U+E01EF`), preserving stealth codepoints in `description_hash` while canonicalizing benign CommonMark equivalences.
   - Emitted `skeleton_hash` (stealth-stripped + NFKC + embedded UTS #39 confusable table), `instruction_content_hash` (path-agnostic multiset), and `stealth_codepoints` in `extract_tool_signature`.
   - Added Hypothesis property-based differential fuzzing and a `tiktoken` differential oracle in `tests/test_canonicalizer_v2.py`.
2. **Fail-Closed Client Truncation Bounds & Rendered Fragments (`lockfile.py`, `prober.py`, `cli.py`)**:
   - Added `CLIENT_TRUNCATION_LIMITS` and dual upper-bound enforcement (`max_description_length=2048` per field, `total_max_chars=4096`) returning `status="TRUNCATION_EXCEEDED"`, `ProbeReport.connection_successful=False`, and `rendered_fragments`.
   - Exposed `--max-description-length` across `probe`, `lock`, and `scan-configs`.
3. **Human-Auditable Diffs, `--accept-diff`, Import-Time Lint & Pure Relocations (`lockfile.py`, `snapshot_diff.py`, `cli.py`)**:
   - Added `mcp-fingerprints lock` with `--accept-diff <sha256:...>`, `--allow-lint-warnings`, `--allow-pure-moves`, and `--max-description-length`.
   - Extended `LockedToolRecord` with optional backward-compatible `skeleton_hash`, `instruction_content_hash`, and bounded `instruction_surface`.
   - Added `PURE_RELOCATION` (`src_path -> dst_path`) detection in `snapshot_diff.py` and `lockfile.py` (fail-closed unless `--allow-pure-moves` is set).

---

# Release Notes - v1.5.0

> **Release Version**: `v1.5.0`  
> **Release Date**: 2026-12-14  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.5.0` delivers Canonicalizer v2.0.0 structural/instruction hash separation, cross-OS two-level lockfile pinning, and fail-closed connect-time drift verification (Task 107):
1. **Canonicalizer v2.0.0 Hash Split (`canonicalizer.py`, `models.py`)**:
   - Split pure structural contract hashing (`canonical_hash`, `toolset_canonical_hash`, stripping prose keys while normalizing `properties`, `required`, and `anyOf`/`oneOf`/`allOf`) from recursive instruction-surface hashing (`description_hash`, `toolset_description_hash`, covering top-level prose, nested schema descriptions/titles/examples, and protocol `annotations`).
   - Added `canonicalizer_version` tracking (`"2.0.0"` vs. legacy `"1.x"` fallback compatibility) across `ToolContractSignature`, `VersionFingerprint`, `FingerprintMatcher`, `snapshot_diff.py`, and `drift_detector.py`.
2. **Cross-OS Two-Level Lockfile (`lockfile.py`)**:
   - Introduced `LockfileDocument` (schema `1.0.0`) with Level 1 portable `LockedServerContract` entries (redacted `env_keys`, zero local `$HOME` paths) and Level 2 `HostBinding` entries keyed by `(client_id, scope, project_id, server_name)` with Windows/WSL2 path normalization.
   - Enforced lockfile resolution precedence (`cli` > `mdm` > `user` > `workspace_unprotected` > `none`), workspace symlink boundary checks, and fail-closed hash/description-surface verification (`verify_tools_against_lockfile`, `check_description_bounds`).
3. **Connect-Time Verification & CLI Flags (`prober.py`, `cli.py`, `hub.py`)**:
   - Wired connect-time lockfile verification, truncation bounds (`--min-truncation`), and Sigstore attestation metadata checks into `McpStdioProber`, `McpHttpProber`, and `McpProber`.
   - Added `probe --lockfile`, `--fail-on-drift`, and `--min-truncation` (fail-closed exit code `2` on drift or missing/unreadable explicit lockfiles) and `scan-configs --write-lockfile` / `--lockfile` / `--fail-on-drift`.

---

# Release Notes - v1.4.10

> **Release Version**: `v1.4.10`  
> **Release Date**: 2026-11-14  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.4.10` expands the passport catalog and hardens reliability, security, modular architecture, and packaging across the library:
1. **Catalog & Audit Expansion**: Consolidated 6,033 passports in `passports.json.gz` (5,862 individual files in `data/fingerprints/`) and reconciled master audit summaries.
2. **Runtime & Security Hardening**:
   - Fixed `.json.gz` dictionary iteration in `reporter.py` (`iter_passports()`).
   - Fixed `by_purl` lookup normalization in `index.py` (`find_package_by_hint_or_alias()`).
   - Fixed `db_engine.py` (`find_by_hash()`) to query canonical `"versions"` alongside legacy `"version_fingerprints"`.
   - Restored verified TLS SSL context and removed module-level `logging.basicConfig()` pollution in `synchronizer.py`.
   - Unified `McpStdioProber` onto `sanitize_environment()` and non-blocking threaded queue I/O to prevent pipe deadlocks and host secret leakage.
   - Replaced lexicographical version sorting with `packaging.version.parse` in `sbom_exporter.py` and `crawler/__init__.py`.
   - Guarded `config_scanner.py` scoped npm/npx directory traversal with `is_dir()`.
3. **Packaging & Exports**:
   - Fixed `from src.mcp_fingerprints...` wheel import errors across reindexers and tests.
   - Moved `playwright` / `pytest-playwright` to `[project.optional-dependencies] dev` and added `numpy` to `semantic`.
   - Exported `McpProber` and `ProbeReport` in `mcp_fingerprints.__all__` and cleaned up `crawler/__init__.py` exports.

---

# Release Notes - v1.3.0

> **Release Version**: `v1.3.0`  
> **Release Date**: 2026-11-01  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.3.0` delivers full web catalog tool signature integration, automated Playwright headless browser CI workflows, PyPI packaging verification, and extensive tool extraction across 6 parallel Google Jules waves:
1. **Web App Tool Signature Bridge & Catalog Normalizer**: Bridged 74,793 tool signatures into `web/app.js` across 3,998 servers, enabled deep tool search, and added `scripts/normalize_catalog_tools.py`.
2. **Automated Playwright Headless Browser CI**: Created `.github/workflows/e2e.yml` and authored `tests/test_web_pwa_e2e.py` validating offline PWA caching, windowed DOM virtualization, and search responsiveness.
3. **Packaging & Daily Sync CI Verification**: Added `MANIFEST.in` and authored `tests/test_packaging_and_sync_ci.py`.
4. **Scaled Tool Extraction (Waves 1-6)**: Extracted AST tool schemas and recomputed canonical SHA-256 hashes across 80+ top MCP servers, updating `passports.json.gz` and `web/catalog.json`.
5. **Full Offline Test Suite**: 517 passed, 5 skipped (100% green).

---

# Release Notes - v1.2.0

> **Release Version**: `v1.2.0`  
> **Release Date**: 2026-10-31  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.2.0` delivers system-wide hardening, enterprise resilience, and deep architectural alignment across all 5 core pillars:
1. **Data Pipeline & Registry Link Enrichment**: Upstream repository links populated for 82 passports via PyPI/NPM APIs; 51 dead repositories tagged `status: "unreachable_or_private"`.
2. **Web App PWA & Virtualization**: On-demand stale-while-revalidate caching in `web/sw.js`; windowed DOM recycling in `web/app.js` with capped memory footprints; mobile horizontal scroll guards.
3. **Core Toolset Hardening**: `max_depth=15` cyclic `$ref` guard in `openapi_parser.py`; line-by-line plaintext stdout log filtering in `prober.py`; 10MB subprocess buffer caps.
4. **Fault Injection Testing**: New test suite in `tests/test_fault_injection.py` testing mid-stream network drops and malformed JSON-RPC payloads.
5. **Documentation & Specification Parity**: All 7 CLI commands, SDK exports, and extended passport schema fields documented in `docs/SPECIFICATION.md` and `README.md`.
6. **Verified via Google Jules Mode 2 Review**: Complete audit and verification in Session `8394579379504931713` (Issue #92) with 505 tests passing offline.

---

# Release Notes - v1.1.7

> **Release Version**: `v1.1.7`  
> **Release Date**: 2026-10-31  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.1.7` delivers complete tool re-indexing and canonical hash recalculation across **18 priority candidate servers** whose passports previously recorded 0 tools despite confirmed upstream definitions. It also includes an exhaustive Google Jules deep review (Task 108), verifying 100% data integrity, schema compliance, and offline test isolation.

---

## 🚀 Key Enhancements & Re-Indexed Passports

### 1. Re-Indexed Priority Passports (Task 107)
Successfully extracted and populated tool signatures and recomputed canonical SHA-256 hashes (`toolset_canonical_hash`) for 18 servers:
- **`SonAIengine_graph-tool-call.json`**: 7 tools (`sha256:af8fa7dd...`)
- **`domdomegg_airtable-mcp-server.json`**: 5 tools (`sha256:d1cffe1f...`)
- **`0xshellming_mcp-summarizer.json`**: 1 tool (`sha256:aac274b4...`)
- **`maxfain_basedagents.json`**: 60 tools (`sha256:df42174a...`)
- **`merterbak_Grok-MCP.json`**: 8 tools (`sha256:77d0b262...`)
- **`runekaagaard_mcp-alchemy.json`**: 4 tools (`sha256:7e0c77fd...`)
- **`orieg_gws-connector.json`**: 49 tools (`sha256:934cf9b5...`)
- **`Autario_autario-mcp.json`**: 58 tools (`sha256:9dd2fcd4...`)
- **`tatsuju_opdstar-nhi-mcp.json`**: 27 tools (`sha256:8b58cafa...`)
- **`@verygoodplugins_mcp-automem.json`**: 13 tools (`sha256:a6518faf...`)
- **`nimbus-agent_Nimbus.json`**: 3 tools (`sha256:dd01141f...`)
- **`github.json`**: 86 tools (`sha256:72dfefb3...`)
- **`slack.json`**: 11 tools (`sha256:5ba5dddf...`)
- **`mobile-next_mobile-mcp.json`**: 34 tools (`sha256:b1000415...`)
- **`sharozdawa_ai-visibility.json`**: 8 tools (`sha256:6d4229ed...`)
- **`engine-dj-mcp.json`**: 14 tools (`sha256:6c9f0bad...`)
- **`serkan-ozal_driflyte-mcp-server.json`**: 38 tools (`sha256:6b246f7b...`)
- **`dannote_figma-use.json`**: 1 tool (`sha256:0af7faff...`)

### 2. Deep Mode 2 Review & Verification (Task 108)
- Audited implementation in [`docs/reviews/review_task107_reindexed_passports.md`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/docs/reviews/review_task107_reindexed_passports.md).
- Verified valid JSON syntax, canonical hash alignment, and zero security domain pollution across all 18 updated passports.
- Confirmed `data/.passport_cache.json` synchronization.

### 3. Corpus Quality Metric Milestones
- **Passports with verified tool signatures (`> 0`)**: Rose from 2,983 to **3,001**.
- **Confirmed GitHub Upstreams**: **4,344** repositories.
- **Third-Party Hub Dependencies**: Dropped to **178**.

---

## 📦 Verification & Test Results

- **Unit Test Suite**: 499 passed, 5 skipped (100% green in 84.58s).
- **Harness Isolation**: Complete offline reliability with zero unmocked external socket leaks.


---

# Release Notes - v1.1.6

> **Release Version**: `v1.1.6`  
> **Release Date**: 2026-10-31  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.1.6` expands our re-indexing architecture with full polyglot AST and documentation fallback extraction in [`reindex_sdk_passports.py`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/src/mcp_fingerprints/reindex_sdk_passports.py), enabling multi-language tool extraction across TypeScript, JavaScript, Python, Go, and Markdown. It includes a complete deep review (Task 106) and 6 new offline unit tests.

---

## 🚀 Key Enhancements & Features

### 1. Polyglot AST & Documentation Tool Extractor Engine
- Enhanced [`src/mcp_fingerprints/reindex_sdk_passports.py`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/src/mcp_fingerprints/reindex_sdk_passports.py):
  - Added multi-language AST extraction (`parse_mcp_source_code`) across `.ts`, `.js`, `.mjs`, `.py`, and `.go` source files.
  - Added primary documentation table extraction (`parse_markdown_tool_docs`) via `doc_parser.py` when source code AST discovers 0 tools.
  - Implemented GitHub file tree prioritization to inspect entry points (`server`, `mcp`, `tool`, `index`, `main`) before secondary directories.
  - Recalculates canonical SHA-256 hashes (`toolset_canonical_hash`) and updates passport version records cleanly.

### 2. Deep Mode 2 Review & Edge Case Hardening (Task 106)
- Audited implementation in [`docs/reviews/review_reindex_sdk_passports_and_ast_patterns.md`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/docs/reviews/review_reindex_sdk_passports_and_ast_patterns.md).
- Hardened extraction against edge cases:
  - Repositories with missing default branches or empty file trees (`test_extract_tools_from_repo_empty_tree`).
  - Extracted tools missing `inputSchema` or description properties (`test_extract_tools_from_repo_missing_fields`, `test_update_passport_tools_missing_schema`).
- Added internal method documentation and docstrings.

### 3. Offline Test Isolation & Harness Verification
- Added 6 new unit tests in [`tests/test_reindex_sdk_passports.py`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/tests/test_reindex_sdk_passports.py).
- 100% offline isolation: all network requests are mocked with `@patch`, strictly adhering to the socket block in `tests/conftest.py`.

---

## 📦 Verification & Test Results

- **Unit Test Suite**: 499 passed, 5 skipped (100% green in 87.31s).
- **Harness Isolation**: Complete offline reliability with zero unmocked external socket leaks.


---

# Release Notes - v1.1.5

> **Release Version**: `v1.1.5`  
> **Release Date**: 2026-10-31  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.1.5` introduces automated third-party registry and hub repository resolution (`hub_resolver.py`), converting 120+ passports that previously pointed to aggregator hubs (`smithery.ai`, `glama.ai`) or lacked source links to genuine upstream GitHub repositories. It also features a full deep review of catalog reconciliation, offline test suites, and passport data integrity.

---

## 🚀 Key Enhancements & Features

### 1. Hub Link & Upstream Repository Resolution (`hub_resolver.py`)
- **Automated Registry Resolution**:
  - Added [`src/mcp_fingerprints/hub_resolver.py`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/src/mcp_fingerprints/hub_resolver.py) supporting automated package metadata inspection against PyPI and npm.
  - Queries PyPI `project_urls` (`Source`, `Repository`, `Code`, `Homepage`) and npm `repository.url` / `homepage`.
  - Supports npm shorthand syntax (`github:user/repo`).
- **URL Normalization**:
  - Strips transport prefixes (`git+`, `ssh://`, `git@`), removes trailing `.git`, and extracts standard GitHub HTTPS repository links.
- **Resilience & SSL Fallbacks**:
  - Implements bounded timeouts (5s) and unverified SSL context fallbacks (`ssl.CERT_NONE`) for corporate/proxy networks while suppressing errors cleanly.

### 2. Deep Review & Refinements (Task 103)
- Conducted deep code, data, and test review via Google Jules: [`docs/reviews/review_hub_resolver_and_repository_resolution.md`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/docs/reviews/review_hub_resolver_and_repository_resolution.md).
- Added support for shorthand string definitions in npm package metadata.
- Ensured 100% offline unit tests with `monkeypatch` on `urllib.request.urlopen`.

### 3. Passport & Catalog Data Quality
- Resolved and updated **120+ passports** under `data/fingerprints/`:
  - Increased confirmed GitHub upstreams from 4,221 to **4,344**.
  - Reduced third-party hub dependencies (`smithery.ai`/`glama.ai`) from 251 down to **178**.
- Synchronized compact single-line `web/catalog.json` with the newly resolved repository URLs.

---

## 📦 Verification & Test Suite

- **Unit Test Suite**: 493 passed, 5 skipped (100% green in 86.87s).
- **Network Isolation**: Complete offline reliability adhering strictly to the `tests/conftest.py` socket block.


---

# Release Notes - v1.1.3

> **Release Version**: `v1.1.3`  
> **Release Date**: 2026-10-31  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.1.3` is a patch release focusing on catalog quality, zero-tool remote gateway enforcement, and enhanced tool discovery mechanisms identified during the daily web catalog audit protocols (Tasks 94–97 / PR #68 & PR #71).

---

## 🚀 Key Enhancements & Bug Fixes

### 1. Remote Gateway & SDK Zero-Tool Classification & Enforcement
- Explicitly classifies and enforces zero tool counts for servers acting purely as remote gateways, proxy relays, or SDK client wrappers (e.g., `api-auto-mcp-server`, `@fruggr/zendesk-mcp-server`, `pydantic-ai`, `davinci-resolve-mcp`, `ssh-mcp`, `mnemostack`, `@covalenthq/goldrush-mcp-server`).
- Prevents false-positive tool inflation where catalog metadata previously claimed non-zero tool counts on client SDKs without local MCP tools.

### 2. Registry Fallback Resolution for Third-Party Hubs
- Added automatic resolution in [`src/mcp_fingerprints/deep_zero_tool_auditor.py`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/src/mcp_fingerprints/deep_zero_tool_auditor.py) for package cards hosted on third-party registries and hubs (`smithery.ai`, `glama.ai`).
- Extracts package names and queries PyPI / npm registry APIs to reliably resolve genuine upstream GitHub repositories.

### 3. Documentation & Markdown Table Tool Extraction
- Filtered secondary documentation files (`CHANGELOG.md`, `MIGRATION.md`, `ROADMAP.md`, `.cursor/skills/`) to eliminate false-positive tool inflation from historical or release tables.
- Integrated primary documentation (`README.md`) Markdown table tool extraction into the auditor pipeline via `doc_parser.py` when source code lacks AST definitions.

### 4. Passport Re-indexing & Synchronization
- Re-indexed 11 affected server passports under `data/fingerprints/` to accurately reflect zero tools for confirmed remote gateways.

### 5. Test Suite & Network Guard Compliance
- Added new offline unit tests in [`tests/test_deep_zero_tool_auditor.py`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/tests/test_deep_zero_tool_auditor.py) covering hub URL fallback resolution, remote gateway zero-tool enforcement, and Markdown table extraction.
- Fully mocked network calls in strict compliance with the test isolation socket guard in `tests/conftest.py`.

---

## 📦 Verification

- **Unit Test Suite**: 483 passed, 5 skipped (100% green).
- **Harness Isolation**: Complete offline reliability with zero unmocked external socket leaks.


---

# Release Notes - v1.1.0

> **Release Version**: `v1.1.0`  
> **Release Date**: 2026-10-28  
> **Status**: Production Release  
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

`v1.1.0` is a major minor-version release delivering substantial improvements to static AST extraction, zero-tool auditing, test harness isolation, and automated daily quality workflows. It also incorporates full re-indexing of passports affected by modern TypeScript and Python MCP SDK registration patterns.

---

## 🚀 What's New & Key Enhancements

### 1. Modern MCP SDK AST Extraction Patterns (TypeScript & Python)
- **TypeScript `@modelcontextprotocol/sdk` Support**:
  - Added extraction pattern matching for `server.registerTool(...)` and `server.tool(...)`.
  - Added recursive inspection of nested subdirectories (e.g. `src/tools/`, `Tools/`, `lib/tools/`).
- **Python Official SDK Support**:
  - Added pattern matching for low-level SDK `Tool(name=...)` instantiations.
  - Preserved decorators (`@mcp.tool()`, `@action`, `@command`).

### 2. Autonomous Daily Web Audit & Quality Protocol (Task 88)
- Published the formal workflow specification: [`docs/tasks/task_88_daily_audit_ai_workflow_and_resolution_protocol.md`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/docs/tasks/task_88_daily_audit_ai_workflow_and_resolution_protocol.md).
- Strict 5-phase triage lifecycle:
  1. Ingestion & Triage
  2. Independent Item-by-Item Verification
  3. Action Plan Authoring
  4. Gated Implementation & Algorithmic Passport Re-indexing
  5. Post-Fix Verification & Delta Reporting
- Directory architecture separation: `runs/`, `reviews/`, `plans/`, and `fixes/`.

### 3. Re-Indexed SDK Passports (Task 93)
- Created dedicated re-indexing tool [`src/mcp_fingerprints/reindex_sdk_passports.py`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/src/mcp_fingerprints/reindex_sdk_passports.py).
- Successfully re-indexed candidate servers in `data/fingerprints/` that previously recorded 0 tools:
  - `soil-dev_capsulemcp.json`
  - `@zvid_mcp.json`
  - `giorgio44_gateonai-mcp-server.json`
  - `awkoy_notion-mcp-server.json`
  - `audionaut-mcp.json`
  - `PhilipAD_health-export-mcp.json`
  - `@fruggr_zendesk-mcp-server.json`
  - `AutomateLab-tech_content-distribution-mcp.json`
  - `eslint-plugin-mcp-sdk-security.json`
  - `bvisible_mcp-ssh-manager.json`
  - `1mcp-app_agent.json`
  - `@fodx_codelens.json`
  - `tufantunc_ssh-mcp.json`
- Synchronized `data/.passport_cache.json` with updated tool counts and canonical hashes.

### 4. Test Harness Hardening & Network Isolation Guard (Task 89)
- Intercepts external outbound socket connections during unit test execution in `tests/conftest.py`.
- Allows local IPC / loopback (`127.0.0.1`, `::1`, `localhost`, `AF_UNIX`) while blocking unexpected external HTTP requests.
- Provides `@pytest.mark.network` for tests requiring explicitly flagged live network calls.

### 5. Scratch & Temporary File Sanitizer (Task 90)
- Automated pre-commit sanitizer script [`bin/sanitize-scratch-files.sh`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/bin/sanitize-scratch-files.sh).
- Hardened `.gitignore` to prevent committing root scratch scripts (`/test_*.py`, `/scratch_*.py`, `/tmp_*.py`) and temporary data.

### 6. SSL & Registry Fallbacks for Python 3.14
- Added unverified SSL context fallback in `DeepZeroToolAuditor` for local environments and container runs encountering missing root certificate bundles.
- Automatic fallback to PyPI / npm registry metadata when package cards lack upstream GitHub links, classifying them cleanly as `UNRESOLVED_SOURCE`.

---

## 📊 Quality & Verification Metrics
- **Unit & Integration Test Suite**: 478 passed, 5 skipped (100% passing).
- **Network Isolation**: Verified offline-reliable.
- **Auditor Match Rate**: False positive mismatches reduced from 18 to 0 in daily runs.

---

## 📦 Migration & Upgrade Notes
- No breaking changes to existing public APIs (`FingerprintMatcher`, `ConfigScanner`, `FingerprintGenerator`).
- Upgrading to `v1.1.0` enables static discovery of `@modelcontextprotocol/sdk` TypeScript and low-level Python tool contracts without requiring runtime execution.


---

# Release Notes - v1.0.0

> **Release Version**: `v1.0.0`
> **Release Date**: 2026-10-15
> **Status**: Production Release
> **Package**: [`mcp-fingerprints`](https://pypi.org/project/mcp-fingerprints/)

---

## 🌟 Overview & Highlights

Initial production release of the `mcp-fingerprints` structural cataloging and fingerprinting system. Establishes the core automated database and knowledge base of Model Context Protocol (MCP) server passports, version signatures, and tool contract fingerprints.

---

## 🚀 Key Features

*   **Core Architecture**: Introduced pure structural AST extraction for Python, TypeScript/JavaScript, Go, and Rust.
*   **Cryptographic Fingerprinting**: Implemented deterministic, order-invariant `canonical_hash` and `toolset_canonical_hash` generation for strict verification.
*   **Interactive TUI**: Added `mcp-fingerprints interactive` command hub.
*   **Layered Matching Engine**: Built Tri-Layer matching system (Exact Cryptographic Match, Topological & Signature Similarity, Name/PURL Disambiguation).
*   **Initial Discovery Support**: Added workstation configuration discovery for common AI agents (Claude, Cursor, Zed).
*   **Test Suite**: Released the automated invariant verification test suite verifying 5 core pillars.

