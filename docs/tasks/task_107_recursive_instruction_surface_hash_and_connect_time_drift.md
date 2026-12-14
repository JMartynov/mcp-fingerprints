# Task 107: Recursive Instruction-Surface Hashing & Connect-Time Drift Detection

- **Status:** `Planned`
- **Priority:** `High`
- **Related Research:** [`docs/reports/mcp_rugpull_nested_schema_and_connect_time_research.md`](../reports/mcp_rugpull_nested_schema_and_connect_time_research.md)

---

## Objective
Close the two rug-pull detection gaps identified in the `2026-12-13` code audit:
1. Fold the complete recursive instruction surface into `description_hash` (or a dedicated `instruction_surface_hash`).
2. Wire `description_hash` and nested-schema drift checks into `snapshot_diff.py`, `drift_detector.py`, `matcher.py`, and `prober.py` for both CI-time and connect-time verification.

---

## Deliverables
1. **`src/mcp_fingerprints/canonicalizer.py` (Option C Structural vs. Instruction Split):**
   - **`canonical_hash`:** Recursively canonicalize the pure structural/validation contract (`name`, `outputSchema`, `inputSchema.type`, `required`, nested `properties`, `items`, `anyOf`/`oneOf`/`allOf`, `enum`, `default`, `format`) while stripping all `description` / `title` / `examples` prose.
   - **`description_hash`:** Recursively collect all LLM-visible instruction prose (`tool.description`, nested `properties.*.description`/`title`/`examples`) plus `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) into a deterministic instruction-surface digest.
2. **`src/mcp_fingerprints/snapshot_diff.py` & `drift_detector.py`:**
   - Un-nest `description` / `description_hash` comparison from `t_old.canonical_hash != t_new.canonical_hash` in `InventoryDiffer._compare_server` (`snapshot_diff.py:175-178`), surfacing human-auditable text diffs.
   - Flag `description_hash` mutations in `compare_passports_for_drift` and wire `live_probe` tools in `cli.py:615-630` and `hub.py:185-218`.
3. **`src/mcp_fingerprints/prober.py` & `matcher.py`:**
   - Add connect-time verification comparing observed per-tool `description_hash` and `canonical_hash` against a client/org lockfile (stored outside agent-writable trees) or Sigstore-verified publisher attestation (`models.py:sigstore`).
   - Add length/truncation bounds checking (`len(description) < min_truncation`) so truncated fragments cannot hide tail poisoning.
4. **Shared Cross-OS Two-Level Lockfile (`src/mcp_fingerprints/lockfile.py`):**
   - **Level 1 (Portable):** Store shareable `.mcp.lock.json` server contracts (`canonical_hash`, `description_hash`, `canonicalizer_version`, redacted `env` keys, zero local `$HOME` paths).
   - **Level 2 (Host Index):** Key client bindings by `(client_id, scope, project_id, server_name)` with cross-OS/WSL2 path normalization and graceful precedence (`--lockfile` → MDM `/etc/mcp-security/` | `/Library/Application Support/MCP-Security/` | `%ProgramData%\MCP-Security\` → user dir → `workspace_unprotected`). Consumed by both `snapshot_diff.py` and `mcp-vulnerabilities`.
5. **Tests (`tests/`):**
   - Add differential canonicalizer fuzzing tests (zero-width/bidi bytes, NFC vs. NFD, trailing whitespace, markdown formatting, homoglyphs) plus nested `properties`, `enum`, `default`, `anyOf`/`oneOf`, `annotations`, and connect-time drift tests.
