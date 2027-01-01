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
  - **Scout (Researcher) → ATDD Author Signature Manifest**: Verify target repo ownership (confirm the repo root and that the task belongs to it) before `aider_bridge.py scope`, and run `aider_bridge.py scope --json --message "<task>"` synchronously *first* (do not read files in parallel while `scope` runs; never use `rg`, which is not on `PATH`). `Scout` subagents MUST write a structured `<scratch>/<milestone>_manifest.md` containing `files`, `line_ranges`, `signatures` (including exact CLI flags/signatures), and `test_cmd` — and hand off the *file path* (never truncated inline prose) to `ATDD` / `Coder` / `Docs` workers to eliminate duplicate-path `read_file` loops.
  - **Manifest-Only Worker Scoping & ATDD Delegation**: `ATDD` / `Coder` / `Docs` workers MUST NOT re-explore files outside the manifest before calling `aider_bridge.py`; cap each Worker's `read_file` to `<= 3` targeted slices. Delegate ATDD test authoring to DeepSeek (`aider_bridge.py dispatch --mode medium`) rather than writing tests directly on Antigravity.
  - **Main-Thread Delegation & Scripted Docs/Releases**: Main thread delegates strictly — no direct multi-file edits, no `aider_bridge.py` invocations, and no manual `<scratch>` manifest/prompt writes (`Researcher` writes manifests; `ATDD Author`/workers write prompts). Docs/Release Finalizer subagents MUST use deterministic scripts (e.g., `scripts/release_bump.py`, `scripts/build_docs_portal.py`) for version bumps, releases, `TASK_BOARD.md`, and index updates instead of LLM search/replace across many files. Limit DeepSeek `aider_bridge.py dispatch --mode medium` (≤3 files, with `--test-cmd` / `--lint-cmd`) to bounded `README.md`/release copy and parity edits.
  - **Worker Step Cap, Turn-12 Handoff & Per-Repo Splitting**: Cap workers at `<= 15` steps and Coordinator / Docs / Release at `<= 10` steps; split multi-repo or multi-milestone board/doc updates into stateless per-repo batches to prevent quadratic Gemini cache-read growth, and split long root sessions per repo/milestone (target `~60–80` root steps). If a worker reaches turn `12` without completing, write remaining state to `<scratch>/<task>_handoff.md` and return via `send_message` so the caller spawns a fresh worker.
  - **No Polling (`schedule` / `manage_task`)**: Never poll CI, PyPI, or `pytest` with `schedule` or `manage_task("status")`. Run one blocking command (`gh run watch --exit-status`, `timeout ... pytest` with `NotificationTimeoutSeconds`) and wait reactively (0 tool calls if backgrounded).
  - **Model Selection (`Model: "inherit"` vs `flash_lite`) & `429` Quota Guardrails**: Multi-step engineering subagents and research subagents MUST use `Model: "inherit"` (on Medium/Low). Explicitly require `Model="flash_lite"` for single-command checks/finalizers (`merge-worktree`, `git commit/push`, `PyPI`, `wait_ci.sh`, simple `pytest` verification) with an explicit `--cwd` pre-check. Never use `Model="flash"` (it silently routes to `gemini-4-hydrogen-tiered-high`). On `429 RESOURCE_EXHAUSTED`, perform a single `180s` backoff then relaunch with `Model: "inherit"` (no immediate retry).
  - **Browser File Uploads**: Stage upload files into `<Artifact Directory Path>/browser_sandbox/uploads/<filename>` and delegate via the built-in `browser` subagent.
  - **GitHub CLI Token**: Set `GH_TOKEN="$(gh auth token --user JMartynov)"` before any `gh project` / `gh run` / `gh release` call.
- **No Read-Only `--plan-align` Audits**: Never invoke `aider_bridge.py --plan-align` for read-only repo audits (use `research` workers with `Model: "inherit"` on Medium/Low or `aider_bridge.py scope --json --message "<task>"`). Use `--plan-align` only when true architectural ambiguity exists.
- **Preserve Deterministic Hashing & Zero-Mock Data**: Keep canonical SHA-256 hashing (`canonical_hash`, `toolset_canonical_hash`) deterministic; never fabricate passport data or commit `.env` secrets.
- **Hard DeepSeek Gate**: Any task with `> 2` file edits or lint/doc cleanup MUST use `aider_bridge.py dispatch` (never Antigravity `edit_file` loops).
- **Interactive Alignment Rule**: Never dump numbered questions as prose — always invoke `ask_question` 1-by-1, and only for genuine ambiguity (auto-proceed on unambiguous `(Recommended)` mechanical sub-items).

### Specialized Agent Roles & Typed Loop-Back

- **Roles**: `Scout` (manifest), `ATDD` (test authoring via DeepSeek), `Coder`, `Verifier`, `Reviewer`, `CI`, `Docs`, `Release`, coordinated by `Coordinator` / human.
- **Read-Only `Verifier` / `Merger`**: `Verifier` / `Merger` roles are strictly read-only and must loop back (`TEST_OR_LINT_FAIL` / `ATDD_DEFECT`) instead of patching tests directly.
- **Bounded retry edges** (escalate to `Coordinator` / human on exhaustion):
  - `MANIFEST_GAP` (`Coder` -> `Scout`, max 1)
  - `TEST_SPEC_MISMATCH` (`Coder` -> `ATDD`, max 2)
  - `TEST_OR_LINT_FAIL` (`Verifier` -> `Coder`, max 3)
  - `ATDD_DEFECT` (`Verifier` -> `ATDD`, max 2)
  - `REVIEW_FINDING` (`Reviewer` -> `Coder`, max 2)
  - `CI_FAILURE` (`CI` -> `Coder`, max 2)

---

## 3. Shared `.env` & DeepSeek Worktree Workflow (`aider_bridge.py`)

Run `aider_bridge.py` from the target repo root and ensure `.env` `DEEPSEEK_API_KEY` is present (bridge falls back to parent repo `.env`, or source `/Users/ivan/Project/3t.tools.intellij/verityredteam/.env`):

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
     - Never pass out-of-repo paths (such as `<scratch>/*.md`) in `--read-files` — use in-repo copies.
     - Always pass `--test-cmd` with `dispatch --mode medium` (auto-enables `--no-questions`). Never pipe `aider_bridge.py` through `| tail` without checking exit status (use `set -o pipefail` or `--tail`).
     - Always pass `--message-file <path>` for multi-line prompts (avoid inline `MSG=$(cat <<'EOF'...)` heredocs).
     - Pass `--allow-large-context` upfront when large specs/files (`>100` KB) are in `--read-files` (`aider_bridge.py` also automatically shields `data/`, `*.json`, `uv.lock`, and unrequested files `>100` KB, and trips `--max-context-kb` before calling DeepSeek).
     - Never pass non-`.py` files (`.json`, `.md`) to `ruff check --lint-cmd`.
     - **Interactive Questions & Session Recovery**: On exit `10`, run `aider_bridge.py inspect --task-id "<task_id>" --json`, then `aider_bridge.py reply --task-id "<task_id>" --answer "..."`. Never delete `.aider-sessions/<id>` on `reply` errors; use `inspect --json` + `turn --restore --allow-large-context` to preserve prefix cache.
     - **TTL-gated reuse & wave-packing**: Reuse a subagent via `send_message` ONLY in a tight burst (`<3 min` since last turn AND `<60k-80k` context); otherwise spawn fresh from a `<=800`-token handoff. Launch Specify (Scout+ATDD) -> Coder within `<3 min` on the same model to hit the shared `~24k` system-prefix cache; collapse Scout+ATDD and Verifier+Merger where safe. Cap subagent replies at `<=800` tokens (no raw diffs/logs in root). Start a fresh root session after `>30-60 min` idle breaks or `>120k` context.
     - **Deterministic CI wait & clean merge (no watcher LLMs)**: Never spawn an LLM agent to poll `gh run view` or PyPI. Run `scripts/wait_ci.sh` (or a compact non-interactive `while ...; sleep 30; done` shell wait) in one blocking command and escalate to an LLM ONLY on failure. Keep Watchers separate from Verifiers (never cap Verifier `run_command` calls during failure investigation). Run clean `merge-worktree`, `cleanup`, and `sweep-worktrees --apply` deterministically; invoke a Merger LLM only on conflict.
     - **DeepSeek `--restore` & preflight**: Cap `--restore` at max 2 turns per `task-id` (abort and re-scope a fresh `dispatch` if not converging); use `aider_bridge.py dispatch --dry-run` for preflight checks.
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
   python3 ~/.gemini/config/skills/aider-deepseek/scripts/aider_bridge.py sweep-worktrees --apply
   ```

   Run `sweep-worktrees --apply` after each wave to prune merged clean worktrees; never force-delete dirty or unmerged worktrees.

---

## 4. Verification Gates

```bash
uv run pytest -v -m "not integration"   # Fast unit & invariant suite
uv run ruff check src tests             # Lint check
```

- **Release Gate**: Resolve all known in-scope gaps *before* running `release_bump.py`, tagging, or pushing; always explicitly state `git push` branch and tag status in the final summary.
- **Release Version Bump**: Run `uv run python scripts/release_bump.py <new_version>` (`--dry-run` / `--check`) to deterministically update and verify all release version locations.
- **Blocking CI/PyPI Wait**: Run `scripts/wait_ci.sh [--pypi <pkg> <version>] [--run-id ID]` as a single blocking command for HEAD CI runs and PyPI publish verification.
