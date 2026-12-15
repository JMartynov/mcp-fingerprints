# Task 108: Canonicalizer Fuzzing, Truncation Bounds, Diff-Anchored Acceptance & Pure-Move Relocation

**Status:** Done  
**Priority:** High  
**Context:** Post-`v1.5.0` (Task 107) hardening derived from Dev.to Article #11 reviewer feedback (Qingfeng `#1814319`, reply `#1818819`) and 6-turn architectural review.  
**Related Report:** [`docs/reports/mcp_rugpull_nested_schema_and_connect_time_research.md`](../reports/mcp_rugpull_nested_schema_and_connect_time_research.md)

---

## 1. Objectives

1. **Stealth-Preserving `description_hash` + `skeleton_hash` + Property-Based Fuzzing (`canonicalizer.py`, `tests/test_canonicalizer_v2.py`)**
   - Expand `STEALTH_UNICODE_RE` to cover `U+00AD`, `U+200B..U+200F`, `U+202A..U+202E`, `U+2060..U+206F`, `U+FE00..U+FE0F`, `U+FEFF`, `U+E0000..U+E007F`, and `U+E0100..U+E01EF`.
   - Preserve stealth/format control characters in `normalize_instruction_text` so invisible tampering always flips `description_hash`, while canonicalizing benign CommonMark equivalences (`*a*` / `_a_`, `**a**` / `__a__`, inline vs. reference links).
   - Emit `skeleton_hash` (stealth-stripped + NFKC + embedded UTS #39 confusable table), `instruction_content_hash` (path-agnostic multiset), and `stealth_codepoints` in `extract_tool_signature`.
   - Add `hypothesis` property-based differential fuzzing (invariance vs. distinguishability) and a dev-only `tiktoken` differential oracle in `tests/test_canonicalizer_v2.py` (with `hypothesis` and `tiktoken` in `[project.optional-dependencies] dev`).

2. **Fail-Closed Client Truncation Guard & Rendered-Fragment Receipt (`lockfile.py`, `prober.py`, `cli.py`)**
   - Add `CLIENT_TRUNCATION_LIMITS` and dual upper-bound enforcement (`max_description_length=2048` per field, `total_max_chars=4096` across serialized instruction surface) in `check_description_bounds` and `verify_tools_against_lockfile`.
   - Return `status="TRUNCATION_EXCEEDED"`, set `ProbeReport.connection_successful = False`, and record `rendered_fragments` in `LockfileVerificationResult` and `ProbeReport`.
   - Expose `--max-description-length` in `cli.py`.

3. **Human-Auditable Diffs & `--accept-diff` Approval (`lockfile.py`, `cli.py`)**
   - Extend `LockedToolRecord` with optional backward-compatible `skeleton_hash`, `instruction_content_hash`, and bounded `instruction_surface: dict[str, str]`.
   - Compute deterministic `unified_diff` + `diff_digest` on `description_hash` drift; implement `accept_instruction_diff(..., diff_digest=...)` and `--accept-diff <sha256:...>` in `cli.py`.
   - Update `cli.py` `scan --compare-snapshot` to print `m.description_changes`.

4. **Import-Time Description Lint Hook (`lockfile.py`, `cli.py`)**
   - Wire description lint checks into `build_lockfile_from_servers` and `cli.py lock` (rejecting `HIGH`/`CRITICAL` imperatives, generic paths, credential-like tokens, and URLs unless `--allow-lint-warnings` is passed).

5. **Pure Move Detection & `--allow-pure-moves` (`snapshot_diff.py`, `lockfile.py`, `cli.py`)**
   - Keep `description_hash` path-aware to catch slot-rebinding attacks.
   - Compare `instruction_content_hash` + `instruction_surface` in `InventoryDiffer._compare_server` and `verify_tools_against_lockfile` to emit `PURE_RELOCATION` (`src_path -> dst_path`).
   - Fail closed by default (`allow_pure_moves=False`) and permit pure relocations when `--allow-pure-moves` is explicitly enabled.

---

## 2. Acceptance Criteria

- [x] `hypothesis` property tests verify invariance (JSON key order, `anyOf`/`required` order, NFC/NFD, `*a*` vs `_a_`, inline vs reference links) and distinguishability (zero-width, bidi, Unicode Tags `U+E0001..U+E007E`, homoglyphs).
- [x] `tiktoken` differential oracle verifies any stealth-char injection altering token IDs flips `description_hash`.
- [x] Descriptions exceeding `max_description_length` / `total_max_chars` fail closed (`TRUNCATION_EXCEEDED`, `connection_successful=False`) and include `rendered_fragments`.
- [x] `--accept-diff` succeeds only when `<sha256:...>` matches the current deterministic `unified_diff` digest.
- [x] Pure sentence moves emit `PURE_RELOCATION` with source/destination paths and pass only when `--allow-pure-moves` is enabled.
- [x] Legacy v1/v2 lockfiles without `instruction_surface` load cleanly without breaking backward compatibility.

---

## 3. Implementation & Verification Summary (`v1.6.0`)

- **Canonicalizer & Fuzzing (`src/mcp_fingerprints/canonicalizer.py`, `src/mcp_fingerprints/models.py`, `tests/test_canonicalizer_v2.py`)**: Expanded `STEALTH_UNICODE_RE`, preserved stealth characters in `normalize_instruction_text`, canonicalized benign CommonMark equivalences, added `skeleton_hash`, `instruction_content_hash`, and `stealth_codepoints` to `extract_tool_signature`, and added Hypothesis differential fuzzing + `tiktoken` oracle tests.
- **Truncation, Diff Acceptance, Lint & Pure Relocation (`src/mcp_fingerprints/lockfile.py`, `src/mcp_fingerprints/prober.py`, `src/mcp_fingerprints/snapshot_diff.py`, `src/mcp_fingerprints/cli.py`)**: Added `CLIENT_TRUNCATION_LIMITS`, `TRUNCATION_EXCEEDED` fail-closed handling with `rendered_fragments`, deterministic `unified_diff` + `diff_digest` + `accept_instruction_diff`, import-time description lint in `build_lockfile_from_servers` / `cli.py lock`, and `PURE_RELOCATION` detection (`--allow-pure-moves`).
- **Collection Isolation (`tests/test_semantic_search.py`, `tests/test_semantic_index_builder.py`)**: Scoped `MockNumpy` `sys.modules["numpy"]` injection to module-level autouse fixtures with `ndarray` defined so Hypothesis runs cleanly across full-suite execution.
