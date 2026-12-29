# TASK_BOARD.md — `mcp-fingerprints`

> **Package Version:** `1.6.13` (aligned across `pyproject.toml`, `src/mcp_fingerprints/__init__.py`, `uv.lock`)  
> **Passport Corpus:** `6,554` JSON files in `data/fingerprints/` (excluding `index.json` and `sync_state.json`; `6,784` total entries validated by `validate_passports.py`)  
> **Last Reconciled:** 2026-12-29  
> **Detailed Specs:** [`docs/tasks/roadmap_board_specifications.md`](docs/tasks/roadmap_board_specifications.md)

---

## Summary by Status

### Todo

*(None)*

### Done (Verified in Code & Tests)

| Task | Title | Evidence |
| :--- | :--- | :--- |
| **1–20, 22** | Core catalog, Pages deployment, pre-commit, conflict resolver, semantic search, remote transports, TUI browser, TestPyPI workflow, clean architecture decoupling, continuous release | Shipped; specs in `docs/tasks/roadmap_board_specifications.md`. *Note (Task 2):* `action.yml` was deleted in commit `7f3ebbce` (Task 36 structural purge; GitHub Action now lives in `verity-scan-action`). `.pre-commit-config.yaml` remains. |
| **24** | Resilient Network Ingestion (`tenacity` & HTTP 429 queues) | `tenacity>=8.2.0` in `pyproject.toml`, `tests/test_resilient_ingestion.py` |
| **25** | Automated Semantic Embeddings Cache CI Sync | `scripts/sync_embeddings.py`, `tests/test_sync_embeddings.py` |
| **26** | Interactive Terminal Setup Wizard (`init`) | `src/mcp_fingerprints/wizard.py`, `tests/test_wizard.py` |
| **27** | Zed, Cline & Windsurf Native Config Exporters | `src/mcp_fingerprints/config_exporter.py`, `tests/test_config_exporter_extended.py` |
| **28** | Web Catalog Offline PWA & Search Virtualization | `web/sw.js`, `tests/test_pwa_and_virtualization.py` |
| **31 / 65** | MCP Server SBOM / CycloneDX Exporter (`export-sbom`) | `src/mcp_fingerprints/sbom_exporter.py` (CycloneDX 1.6 / SPDX), `tests/test_sbom_exporter.py`; structural Sigstore helpers added in `b444d150` / hardened in `78461360` *(keyless SBOM signing & cryptographic verification completed in **Task 110**)* |
| **32** | Strict JSON-RPC 2.0 & MCP Protocol Validator | `src/mcp_fingerprints/protocol_validator.py`, `tests/test_protocol_validator.py` |
| **33–39** | Pure structural models, deep AST extraction, multi-file synchronizer, security module purge, enriched web catalog, dataset sanitization, delta tracker | Shipped; pure structural scope enforced |
| **43** | Local Machine MCP Config Discovery (`scan-configs`) | `src/mcp_fingerprints/config_scanner.py` |
| **44** | Stateful Inventory Snapshot & Differential Drift Tracker | `src/mcp_fingerprints/snapshot.py`, `src/mcp_fingerprints/snapshot_diff.py` |
| **45** | Dual-Transport Live Prober & Public Python SDK | `src/mcp_fingerprints/prober.py` |
| **46** | Attribution Enrichment & Multi-Format Reporting | `src/mcp_fingerprints/reporter.py` |
| **101** | Interactive Sandboxed `demo.sh` | `demo.sh`, `tests/test_demo_script.py` *(includes `lock` subcommand example in `demo_13`)* |
| **102** | Live Verification of CLI Commands & Exit Codes | `tests/test_live_cli_sandbox_invariants.py` |
| **103** | Complete CLI Reference in `README.md` | `README.md` (version `1.6.7` & count `6,784` refreshed) |
| **104–105** | Pages workflow `@v4` alignment & `web/catalog.json` slimming | Shipped & verified |
| **106** | Untrack `web/catalog.json` & Build Dynamically in CI | Untracked (`git ls-files` empty), `.gitignore:34`, dynamic generation in `daily_sync.yml`, `e2e.yml`, `deploy_pages.yml`, `bin/run-daily-card-audit.sh`, guarded in `scripts/resolve_hub_urls.py`, `tests/test_catalog_size_guard.py` |
| **107** | Recursive Instruction Surface Hash & Connect-Time Drift | `canonicalizer.py`, `lockfile.py`, `snapshot_diff.py`, `prober.py` |
| **108** | Canonicalizer Fuzzing, Truncation, Diff Acceptance & Relocation | `STEALTH_UNICODE_RE`, `skeleton_hash`, `instruction_content_hash`, `CLIENT_TRUNCATION_LIMITS`, `PURE_RELOCATION` |

| **109** | Fix shadowed `FastMcpAstVisitor.visit_Module` (`F811`) | `src/mcp_fingerprints/ast_parser/python.py` (`4265f572`), `tests/test_python_ast_visit_module.py` (`398fc7b7`); `self._current_module_node: ast.Module \| None = None` initialized in `__init__` *(ID collision: `docs/tasks/master_plan_360_system_audit_and_verification.md` also uses Task ID `109` for Pillar 1 sampling)* |
| **110** | Sigstore Keyless SBOM Attestation & Cryptographic Verification | [`docs/tasks/task_110_sigstore_sbom_keyless_attestation.md`](docs/tasks/task_110_sigstore_sbom_keyless_attestation.md); `verify_sigstore_bundle_crypto()` in `src/mcp_fingerprints/sbom_exporter.py`, optional `sigstore>=4.0.0` extra in `pyproject.toml`, offline unit tests in `tests/test_sbom_exporter.py`, `.github/workflows/release.yml` keyless signing (`cosign-release: "v3.0.2"`, `passports.json.gz`, `sbom.cdx.json` + `.sigstore.json` bundles in `ASSETS`; live signing runs on next GitHub Release) |
| **111** | Refresh Passport for `JeanFrancoisGagne/crapkit` `0.9.0` | [`docs/tasks/task_111_refresh_crapkit_0_9_0_passport.md`](docs/tasks/task_111_refresh_crapkit_0_9_0_passport.md) · [Issue #114](https://github.com/JMartynov/mcp-fingerprints/issues/114); `data/fingerprints/JeanFrancoisGagne_crapkit.json` updated with `0.9.0` (12 tools, `capabilities.tools: true`, `toolset_canonical_hash: sha256:f010d152d...`, historical `0.7.5` preserved) and `passports.json.gz` rebuilt |
| **112** | New MCP Fingerprint Sources Research & Official MCP Registry v0.1 Upgrade | [`docs/research/mcp_fingerprint_sources_proposal_2026_12.md`](docs/research/mcp_fingerprint_sources_proposal_2026_12.md), `src/mcp_fingerprints/crawler/mcp_registry.py`, `src/mcp_fingerprints/crawler/__init__.py`, `src/mcp_fingerprints/sync/registry_mixin.py`, `tests/test_official_registry_crawler.py` |
| **113** | 200-MCP Deep Source-Truth Verification Audit | [`docs/reports/audit_200_deep_verification_2026_12.md`](docs/reports/audit_200_deep_verification_2026_12.md), `scripts/audit_200_deep_verification.py`, `tests/test_audit_200_deep_verification.py` (`44 PASS`, `51 DRIFT`, `20 NO_TOOLS_UPSTREAM`, `85 UNREACHABLE`) |
| **114** | `docker/mcp-registry` Crawler & Audit Enrichment | `src/mcp_fingerprints/crawler/docker_mcp_registry.py`, `npm` → GitHub AST fallback, `start_substage` ordering fixes in `registry_mixin.py`, `http_client` `certifi` SSL fallback, and 22 `docker_mcp_*` passports enriched reducing 200-MCP `UNREACHABLE` from `85` to `64` |
| **115** | Deep Code Review Hardening & Thread-Safety / Security / Metadata Parity Fixes (v1.6.11) | `tests/test_crawler_fixes_1611.py`, `tests/test_registry_mixin_fixes_1611.py`, `tests/test_audit_200_fixes_1611.py` (`787 passed`) |
| **117** | Minor `registry_mixin.py` Hardening & Version Preservation Fixes (v1.6.13) | `src/mcp_fingerprints/sync/registry_mixin.py`: `official_registry_data` + `existing_spec` version preservation, Maven/NuGet `safe_pkg.strip("._")` traversal guard, and `npm_data` `bugs` non-dict guard |
| **21** | Clean Architecture: Ecosystem Boundary Documentation & Governance | All 5 roadmap ACs checked; `tests/test_community_health.py` (`6 passed`) |
| **Lint Gate (`ruff check src tests scripts`)** | Done | **0 errors** (`src`/`tests` `hub_resolver.py` `SIM102` fixed, `scripts/` `51 → 0`; enforced in CI `.github/workflows/e2e.yml`) |

### Status Notes

| Item | Status | Notes |
| :--- | :--- | :--- |
| **`CHANGELOG.md`** | Current | Updated through `v1.6.13` |

### Archived / Superseded / Descoped (Pure-Structural Scope Boundary)

| Task | Title | Reason |
| :--- | :--- | :--- |
| **29** | Isolated Container Runtime Sandbox (`--sandbox=[auto\|docker\|incus\|incus-vm\|host]`) | **Descoped** — env-sanitized host `stdio` only in `src/mcp_fingerprints/runtime_sandbox.py`. `src/mcp_fingerprints/sandbox_drivers.py` and `tests/test_sandbox_containers.py` were intentionally purged in commit `7f3ebbce` (Task 36 pure-structural scope boundary). |
| **30** | SARIF Export (`audit-config --format sarif`) | Superseded by Task 36 pure structural-only scope boundary (security/SARIF lives in `verityredteam-free` / `verityredteam`). No `sarif_exporter.py` in `src/`. |
| **63** | Sidecar Policy Generator (`export-policy`) | **Descoped** — out of scope for pure-structural `mcp-fingerprints` (no `policy_exporter.py` in `src/`; policy compilation belongs in `verityredteam-free`). |
| **64** | Schema-Driven Active Protocol Fuzzer (`fuzz`) | **Descoped** — out of scope for pure-structural `mcp-fingerprints` (no `fuzzer.py` in `src/`; active fuzzing belongs in `verityredteam-free` / `verityredteam`). |
| **66** | Turnkey Docker-Sandboxed Server Installer (`install`) | **Descoped** — out of scope for pure-structural `mcp-fingerprints` (no `installer.py` in `src/`; server installation belongs in `verityredteam-free` `M60`). |

### Backlog

- **200-MCP Audit Re-Enrichment (DRIFT Cohort)**: Re-run `mcp-fingerprints sync --enrich-ast` on the remaining `51 DRIFT` cohort (zero-tool/under-extracted passports with 2–20 upstream AST tools).
- No standalone wrapper AST re-index script exists in `scripts/`, though module-level re-indexers exist in `src/mcp_fingerprints/reindex_sdk_passports.py` and `src/mcp_fingerprints/reindex_golang_passports.py` (`daily_sync.yml` handles `add_tool` docstrings in future syncs).
