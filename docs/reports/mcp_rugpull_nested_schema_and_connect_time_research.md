# Research Report: Nested `inputSchema` Instruction Surface & Connect-Time Drift Gaps

- **Date:** `2026-12-13`
- **Triggered By:** Reader feedback on Article #11 (*Anatomy of an MCP Rug Pull*, Dev.to)
- **Scope:** `src/mcp_fingerprints/{canonicalizer.py,models.py,snapshot_diff.py,drift_detector.py,matcher.py,prober.py,cli.py,hub.py}`

---

## 1. Executive Summary

A deep code audit of `mcp-fingerprints` confirmed two concrete gaps in rug-pull detection:
1. **Nested `inputSchema` & Metadata Blind Spots:** While direct top-level parameter descriptions (`inputSchema.properties.<k>.description`) are included in `canonical_payload`, nested object/array sub-schemas, `enum`, `default`, `format`, `examples`, `anyOf`/`oneOf`/`allOf`, and tool `annotations` are omitted from both `canonical_hash` and `description_hash`.
2. **Description-Only Drift & Connect-Time Gaps:** `description_hash` is computed (`canonicalizer.py:136`) and stored (`models.py:125`) but **never compared** across `drift_detector.py`, `snapshot_diff.py`, `matcher.py`, or `prober.py`. In addition, `InventoryDiffer._compare_server` (`snapshot_diff.py:175-178`) nests `t_old.description != t_new.description` inside `t_old.canonical_hash != t_new.canonical_hash`, causing top-level description-only mutations to be skipped.

---

## 2. Verified Code Findings

### 2.1 `canonicalizer.py` & `models.py`
- `extract_tool_signature` (`src/mcp_fingerprints/canonicalizer.py:40-151`) constructs `canonical_payload` at lines `117-133` with only: `name`, `inputSchema.type`, direct `properties[k].type` and `properties[k].description`, sorted `required`, and `outputSchema`.
- **Omitted from both `canonical_hash` and `description_hash`:** `enum` (`lines 88-89`), `default` (`line 87`), `format` (`line 90`), `examples`, nested `properties.*.properties` (`line 93`), `items` sub-schemas (`lines 91-92`), `anyOf`/`oneOf`/`allOf`, and `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`, `lines 109-114`).
- `compute_toolset_canonical_hash` (`lines 154-164`) aggregates only `sig.canonical_hash`, excluding `description_hash` and `annotations`.

### 2.2 Drift & Connect-Time Modules
- `InventoryDiffer._compare_server` (`src/mcp_fingerprints/snapshot_diff.py:163-212`): `if t_old.description != t_new.description:` (`lines 177-178`) is gated behind `if t_old.canonical_hash != t_new.canonical_hash:` (`line 175`). When only `tool.description` changes, `canonical_hash` is unchanged and drift is missed. Moreover, `cli.py:615-630` and `hub.py:185-218` build `DiscoveredServer` without `live_probe` tools.
- `compare_passports_for_drift` (`src/mcp_fingerprints/drift_detector.py:132-252`): compares `toolset_canonical_hash` and tool names only; ignores `description_hash`.
- `FingerprintMatcher.match` (`src/mcp_fingerprints/matcher.py:73-206`) & `McpStdioProber` / `McpHttpProber` (`src/mcp_fingerprints/prober.py:171-531`): send a single static `clientInfo` (`mcp-fingerprints-prober`) and do not compare live `description_hash` or full schema fields against the matched passport's stored `tool_signatures`.

---

## 3. Recommended Follow-Up
See [task_107_recursive_instruction_surface_hash_and_connect_time_drift.md](../tasks/task_107_recursive_instruction_surface_hash_and_connect_time_drift.md) (implemented in `v1.5.0`) and [task_108_canonicalizer_fuzzing_truncation_diff_acceptance_and_relocation.md](../tasks/task_108_canonicalizer_fuzzing_truncation_diff_acceptance_and_relocation.md) (next hardening pass).

---

## 4. Addendum (2026-12-15): Qingfeng (`#1814319`) Post-v1.5.0 Gap Analysis & Agreed Design

Following the `v1.5.0` release (`9022d3fc`, Task 107) and Dev.to comment `#1814319` (replied in `#1818819`), a code audit + 6-turn architectural review identified five remaining hardening items in `mcp-fingerprints`:

1. **Canonicalizer Fuzzing & Stealth-Unicode Integrity (`canonicalizer.py`, `tests/test_canonicalizer_v2.py`):**
   - *Gap:* `test_differential_fuzz_normalization_and_homoglyphs` uses fixed strings; `normalize_instruction_text` strips zero-width/bidi chars before hashing (masking tokenizer-visible tampering), omits Unicode Tags (`U+E0000–U+E007F`) and Variation Selectors (`U+FE00–U+FE0F`), and does not canonicalize equivalent CommonMark (`*a*` vs `_a_`, reference vs inline links).
   - *Decision:* Preserve stealth/format control characters in `description_hash` so invisible tampering always flips `description_hash`; canonicalize benign CommonMark equivalences; add a secondary `skeleton_hash` (stealth-stripped + NFKC + embedded UTS #39 confusable table) and `stealth_codepoints`; add `hypothesis` property-based fuzzing + dev-only `tiktoken` differential oracle.
2. **Client Truncation Upper-Bound Gate & Rendered-Fragment Receipt (`lockfile.py`, `prober.py`):**
   - *Gap:* `check_description_bounds` (`lockfile.py:367-396`) only warns on *short* descriptions (`len < 16`), never fails the connection, and `ProbeReport` records no rendered fragment.
   - *Decision:* Add fail-closed `max_description_length` (default `2048` per field / `4096` total instruction surface, or `CLIENT_TRUNCATION_LIMITS` min) producing `status="TRUNCATION_EXCEEDED"`, `connection_successful=False`, and `rendered_fragments` receipts.
3. **Human-Auditable Diffs & Diff-Anchored Acceptance (`lockfile.py`, `cli.py`):**
   - *Gap:* `LockedToolRecord` stores only hashes (`description_hash`, `description_length`), so drift errors cannot show what text changed, and `scan --compare-snapshot` omits `m.description_changes`.
   - *Decision:* Store bounded `instruction_surface` in `LockedToolRecord` (optional backward-compatible field) to emit deterministic `unified_diff` + `diff_digest`, and add `--accept-diff <sha256:...>` so approvals are anchored to the exact text diff.
4. **Import-Time Description Lint (`lockfile.py`, `cli.py`):**
   - *Gap:* `build_lockfile_from_servers` / `cli.py lock` do not lint tool prose for imperatives, generic absolute paths, credentials, or URLs.
   - *Decision:* Wire import-time description linting into lockfile creation (`--allow-lint-warnings` escape hatch).
5. **Pure Move Handling (`canonicalizer.py`, `snapshot_diff.py`, `lockfile.py`):**
   - *Gap:* Moving an unchanged sentence from `description` to `inputSchema.properties.<param>.description` triggers generic drift with no relocation note.
   - *Decision:* Keep `description_hash` path-aware to catch slot-rebinding attacks, add path-agnostic `instruction_content_hash`, detect `PURE_RELOCATION` (`src_path -> dst_path`), and support opt-in `--allow-pure-moves`.
