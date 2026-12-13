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
1. **`src/mcp_fingerprints/canonicalizer.py`:**
   - Recursively extract all LLM-visible text & constraint fields from `inputSchema` / `outputSchema` (`description`, `enum`, `default`, `examples`, nested `properties`, `items`, `anyOf`/`oneOf`/`allOf`) plus `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) into a deterministic instruction-surface digest.
2. **`src/mcp_fingerprints/snapshot_diff.py` & `drift_detector.py`:**
   - Un-nest `description` / `description_hash` comparison from `t_old.canonical_hash != t_new.canonical_hash` in `InventoryDiffer._compare_server` (`snapshot_diff.py:175-178`).
   - Flag `description_hash` and `instruction_surface_hash` mutations in `compare_passports_for_drift` and wire `live_probe` tools in `cli.py:615-630` and `hub.py:185-218`.
3. **`src/mcp_fingerprints/prober.py` & `matcher.py`:**
   - Add connect-time verification comparing observed per-tool `description_hash` and instruction-surface digests against the signed passport's `tool_signatures`.
4. **Tests (`tests/`):**
   - Add unit tests for nested `properties`, `enum`, `default`, `anyOf`/`oneOf`, `annotations`, description-only drift (`canonical_hash` unchanged), and connect-time drift detection.
