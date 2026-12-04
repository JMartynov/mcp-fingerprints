# AGENTS.md — MCP Fingerprints (`mcp-fingerprints`)

> **Scope**: Operational guide for [`mcp-fingerprints`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints) (MIT, Python `>=3.10`). Strictly a structural MCP server classification, AST extraction, canonical SHA-256 hashing, and passport knowledge base — **not** a security firewall, fuzzer, or runtime proxy.

---

## 1. Repository Layout & Specs

- **Package**: `mcp-fingerprints` (`src/mcp_fingerprints/cli.py`, `pyproject.toml`)
- **Dataset & Snapshot**: `data/fingerprints/`, `passports.json.gz`, `scripts/validate_passports.py`
- **Specs & Tasks**: [`docs/SPECIFICATION.md`](file:///Users/ivan/Project/3t.tools.intellij/mcp-fingerprints/docs/SPECIFICATION.md) | `docs/tasks/`

---

## 2. Hard Guardrails

- **Research & Doc Finalizer Rules**:
  - **Researcher → ATDD Author Signature Manifest**: Run `aider_bridge.py scope --json` synchronously *first* (do not read files in parallel while `scope` runs; never use `rg`, which is not on `PATH`). Researcher subagents MUST write a structured `<scratch>/<milestone>_manifest.md` (file paths, exact line ranges, function/class signatures, and schema/catalog scope) and hand off the *file path* — never truncated inline prose — to `ATDD Author` (or DeepSeek `--mode medium`) to eliminate duplicate-path `read_file` loops.
  - **Mandatory DeepSeek Delegation in Docs/Release Finalizers**: Docs/Release Finalizer subagents MUST NOT use LLM search/replace (`edit_file` or Aider) on large `TASK_BOARD.md` files; apply deterministic Python/portal scripts for board and index updates, and limit DeepSeek `aider_bridge.py dispatch --mode medium` (≤3 files) to `README.md`/release copy plus parity and version bumps (with `--test-cmd` / `--lint-cmd`).
  - **Subagent Turn Cap & Per-Repo Splitting**: Cap any single subagent at ≤25 turns; split multi-repo or multi-milestone board/doc updates into stateless per-repo batches to prevent quadratic Gemini cache-read growth.
  - **`flash_lite` Guardrails**: Restrict `flash_lite` to single-command mechanical tasks (`merge-worktree`, `pytest` verification) with an explicit `--cwd` pre-check; use `flash` for multi-step DeepSeek engineering or multi-repo work.
- **No Read-Only `--plan-align` Audits**: Never invoke `aider_bridge.py --plan-align` for read-only repo audits (use Antigravity `research` `flash` subagents or `aider_bridge.py scope`). Use `--plan-align` only when true architectural ambiguity exists.
- **Preserve Deterministic Hashing & Zero-Mock Data**: Keep canonical SHA-256 hashing (`canonical_hash`, `toolset_canonical_hash`) deterministic; never fabricate passport data or commit `.env` secrets.

---

## 3. Shared `.env` & DeepSeek Worktree Workflow (`aider_bridge.py`)

`DEEPSEEK_API_KEY` lives in `/Users/ivan/Project/3t.tools.intellij/verityredteam/.env`. Source it before invoking `aider_bridge.py`:

```bash
set -a && source /Users/ivan/Project/3t.tools.intellij/verityredteam/.env && set +a
```

- **Delegation Modes (`--mode`)**:
  - `--mode detailed`: Short, surgical edits (1–3 known files, release copy, parity, and version-bump updates, or tasks backed by a Researcher Signature Manifest). Requires explicit `--files`; pair with `--test-cmd` / `--lint-cmd`.
  - `--mode medium`: **Default whenever Researcher has identified target files** — pass them as explicit `--files`; automatically enables `--no-questions` when `--test-cmd` is set.
  - `--mode max-delegate`: **Only** for unresearched/greenfield tasks (omit `--files` to auto-scope).
  - `--mode research`: Read-only analysis or web/codebase search.

1. **Commit Test Contracts First**: Commit failing unit/invariant tests before `--worktree` so `--read-files` passes preflight (avoids exit `14`).
2. **Pass 1 — Dispatch in Isolated Worktree**:
   ```bash
   python3 ~/.gemini/config/skills/aider-deepseek/scripts/aider_bridge.py dispatch \
     --task-id "<task_id>" --worktree --no-auto-merge --mode medium \
     --files <explicit_editable_files> \
     --read-files <locked_tests_or_specs> \
     --message-file <contract_file> \
     --lint-cmd "UV_PROJECT_ENVIRONMENT=<main-repo>/.venv uv run --no-sync ruff check src tests" \
     --test-cmd "UV_PROJECT_ENVIRONMENT=<main-repo>/.venv uv run --no-sync pytest -m 'not integration' <test_file>"
   ```
   - **Contract & Context Hygiene**:
     - Always pass `--message-file <path>` for multi-line prompts (avoid inline `MSG=$(cat <<'EOF'...)` heredocs).
     - Pass `--allow-large-context` upfront when large specs/files (`>100` KB) are in `--read-files` (`aider_bridge.py` also automatically shields `data/`, `*.json`, `uv.lock`, and unrequested files `>100` KB, and trips `--max-context-kb` before calling DeepSeek).
     - **Interactive Questions & Session Recovery**: On exit `10`, run `aider_bridge.py inspect --task-id "<task_id>" --json`, then `aider_bridge.py reply --task-id "<task_id>" --answer "..."`. Never delete `.aider-sessions/<id>` on `reply` errors; use `inspect --json` + `turn --restore --allow-large-context` to preserve prefix cache.
   - **Worktree Verification & Test/Lint Commands**:
     - Always pass `--test-cmd` and `--lint-cmd` on `dispatch` using `UV_PROJECT_ENVIRONMENT=<main-repo>/.venv uv run --no-sync ...` to avoid broken `.worktrees/*/.venv` environments.
3. **Pass 2 — Risk-Gated Self-Review (`--restore`)**: Run Pass 2 **only** for high-risk changes (AST/parsers, canonical hashing, concurrency/locks, breaking API changes, or `>150` LOC); skip on small fixes, scaffolds, and docs when `ruff` + `pytest` pass:
   ```bash
   python3 ~/.gemini/config/skills/aider-deepseek/scripts/aider_bridge.py turn \
     --task-id "<task_id>" --restore --worktree --no-auto-merge \
     --files <explicit_editable_files> \
     --read-files <locked_tests_or_specs> \
     --message "PASS 2 CODE REVIEW: Verify scope adherence, deterministic hashing/AST edge cases, type hints, and zero unrelated edits."
   ```
4. **Locked Merge THEN Cleanup**: Only after all verification gates pass, run:
   ```bash
   python3 ~/.gemini/config/skills/aider-deepseek/scripts/aider_bridge.py merge-worktree --task-id "<task_id>"
   python3 ~/.gemini/config/skills/aider-deepseek/scripts/aider_bridge.py cleanup --task-id "<task_id>"
   ```

---

## 4. Verification Gates

```bash
uv run pytest -v -m "not integration"   # Fast unit & invariant suite
uv run ruff check src tests             # Lint check
```
