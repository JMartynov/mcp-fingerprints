# TASK_BOARD.md — `mcp-fingerprints`

> **Package Version:** `1.6.7` (aligned across `pyproject.toml`, `src/mcp_fingerprints/__init__.py`, `uv.lock`)  
> **Passport Corpus:** `6,784` JSON files in `data/fingerprints/` (excluding `index.json` and `sync_state.json`)  
> **Last Reconciled:** 2026-12-23  
> **Detailed Specs:** [`docs/tasks/roadmap_board_specifications.md`](docs/tasks/roadmap_board_specifications.md)

---

## Summary by Status

### Done (Verified in Code & Tests)

| Task | Title | Evidence |
| :--- | :--- | :--- |
| **1–20, 22** | Core catalog, Pages deployment, pre-commit, conflict resolver, semantic search, remote transports, TUI browser, TestPyPI workflow, clean architecture decoupling, continuous release | Shipped; specs in `docs/tasks/roadmap_board_specifications.md` |
| **24** | Resilient Network Ingestion (`tenacity` & HTTP 429 queues) | `tenacity>=8.2.0` in `pyproject.toml`, `tests/test_resilient_ingestion.py` |
| **25** | Automated Semantic Embeddings Cache CI Sync | `scripts/sync_embeddings.py`, `tests/test_sync_embeddings.py` |
| **26** | Interactive Terminal Setup Wizard (`init`) | `src/mcp_fingerprints/wizard.py`, `tests/test_wizard.py` |
| **27** | Zed, Cline & Windsurf Native Config Exporters | `src/mcp_fingerprints/config_exporter.py`, `tests/test_config_exporter_extended.py` |
| **28** | Web Catalog Offline PWA & Search Virtualization | `web/sw.js`, `tests/test_pwa_and_virtualization.py` |
| **29** | Isolated Container Runtime Sandbox | `src/mcp_fingerprints/runtime_sandbox.py`, `tests/test_runtime_sandbox.py` |
| **31** | MCP Server SBOM / CycloneDX Exporter | `src/mcp_fingerprints/sbom_exporter.py`, `tests/test_sbom_exporter.py` |
| **32** | Strict JSON-RPC 2.0 & MCP Protocol Validator | `src/mcp_fingerprints/protocol_validator.py`, `tests/test_protocol_validator.py` |
| **33–39** | Pure structural models, deep AST extraction, multi-file synchronizer, security module purge, enriched web catalog, dataset sanitization, delta tracker | Shipped; pure structural scope enforced |
| **43** | Local Machine MCP Config Discovery (`scan-configs`) | `src/mcp_fingerprints/config_scanner.py` |
| **44** | Stateful Inventory Snapshot & Differential Drift Tracker | `src/mcp_fingerprints/snapshot.py`, `src/mcp_fingerprints/snapshot_diff.py` |
| **45** | Dual-Transport Live Prober & Public Python SDK | `src/mcp_fingerprints/prober.py` |
| **46** | Attribution Enrichment & Multi-Format Reporting | `src/mcp_fingerprints/reporter.py` |
| **101** | Interactive Sandboxed `demo.sh` | `demo.sh`, `tests/test_demo_script.py` |
| **102** | Live Verification of CLI Commands & Exit Codes | `tests/test_live_cli_sandbox_invariants.py` |
| **103** | Complete CLI Reference in `README.md` | `README.md` (version `1.6.7` & count `6,784` refreshed) |
| **104–105** | Pages workflow `@v4` alignment & `web/catalog.json` slimming | Shipped & verified |
| **106** | Untrack `web/catalog.json` & Build Dynamically in CI | Untracked (`git ls-files` empty), `.gitignore:34`, dynamic generation in `daily_sync.yml`, `e2e.yml`, `deploy_pages.yml`, `bin/run-daily-card-audit.sh`, guarded in `scripts/resolve_hub_urls.py`, `tests/test_catalog_size_guard.py` |
| **107** | Recursive Instruction Surface Hash & Connect-Time Drift | `canonicalizer.py`, `lockfile.py`, `snapshot_diff.py`, `prober.py` |
| **108** | Canonicalizer Fuzzing, Truncation, Diff Acceptance & Relocation | `STEALTH_UNICODE_RE`, `skeleton_hash`, `instruction_content_hash`, `CLIENT_TRUNCATION_LIMITS`, `PURE_RELOCATION` |

| **109** | Fix shadowed `FastMcpAstVisitor.visit_Module` (`F811`) | `src/mcp_fingerprints/ast_parser/python.py` (`4265f572`), `tests/test_python_ast_visit_module.py` (`398fc7b7`) |
| **Lint Gate (`ruff check src tests`)** | Done | **0 errors** (`All checks passed!`, down from 663; enforced in CI `.github/workflows/e2e.yml`, `c1d1e659`) |

### Partially Done / Known Gaps

| Item | Status | Notes |
| :--- | :--- | :--- |
| **Task 21** | In Progress | Clean Architecture boundary docs/governance; re-check remaining checklist items in roadmap |
| **Lint Gate (`ruff check scripts`)** | Pending | **51 errors** remaining in `scripts/` (follow-up cleanup outside `src`/`tests` CI gate) |
| **`CHANGELOG.md`** | Current | Updated through `v1.6.7` |

### Archived / Superseded

| Task | Title | Reason |
| :--- | :--- | :--- |
| **30** | SARIF Export (`audit-config --format sarif`) | Superseded by Task 36 pure structural-only scope boundary (security/SARIF lives in `verityredteam-free` / `verityredteam`). No `sarif_exporter.py` in `src/`. |

### Backlog

- Dedicated `ruff` remediation pass for the remaining 51 errors in `scripts/`.
- Re-verify Task 21 governance checklist if any items remain open.
