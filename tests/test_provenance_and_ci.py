import re
import sys
from pathlib import Path

import yaml

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from mention_guard import (
    find_cross_repo_close_refs,
    find_usernames,
)

DAILY_SYNC = Path(".github/workflows/daily_sync.yml")
RELEASE = Path(".github/workflows/release.yml")
VALIDATE_PROVENANCE = Path(".github/workflows/validate-provenance.yml")
CHECK_CROSS_REFS = Path(".github/workflows/check-cross-refs.yml")
PR_TEMPLATE = Path(".github/pull_request_template.md")


def _load(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _on(workflow: dict) -> dict:
    return workflow.get("on") or workflow.get(True, {})


def _needs(job: dict) -> list[str]:
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else needs


def test_daily_sync_is_valid_yaml_with_permissions():
    workflow = _load(DAILY_SYNC)
    assert isinstance(workflow, dict)
    perms = workflow.get("permissions", {})
    assert perms.get("contents") == "write"
    assert perms.get("pull-requests") == "write"
    assert perms.get("actions") == "write"
    assert perms.get("id-token") == "write"


def test_daily_sync_exports_release_outputs():
    workflow = _load(DAILY_SYNC)
    outputs = workflow["jobs"]["sync-mcp-passports"].get("outputs", {})
    assert "release_created" in outputs
    assert "new_version" in outputs
    assert "passports_count" in outputs


def test_daily_sync_never_pushes_directly_to_main():
    text = DAILY_SYNC.read_text(encoding="utf-8")
    assert "git push origin main" not in text


def test_daily_sync_uses_pr_automation():
    text = DAILY_SYNC.read_text(encoding="utf-8")
    assert "automation/daily-sync" in text
    assert "gh pr create" in text
    assert "gh pr checks" in text
    assert "gh pr merge --auto --squash" in text
    assert "Package-PURL:" in text
    assert "Upstream-Sources:" in text


def test_daily_sync_templates_have_zero_user_mentions():
    text = DAILY_SYNC.read_text(encoding="utf-8")
    mention = re.compile(r"@(?![\$%])[A-Za-z0-9_-]")

    for line in text.splitlines():
        if "TRAILERS=" in line:
            assert "Package-PURL:" in line
            assert "Upstream-Sources:" in line
            assert not mention.search(line), line

    assert 'cat > "$PR_BODY_FILE"' not in text
    assert "<<" not in text

    lines = text.splitlines()
    mktemp_idx = next(
        i for i, line in enumerate(lines) if "PR_BODY_FILE=$(mktemp)" in line
    )
    start_idx = next(
        i for i in range(mktemp_idx, len(lines)) if lines[i].strip() == "{"
    )
    end_idx = next(
        i
        for i in range(start_idx + 1, len(lines))
        if '} > "$PR_BODY_FILE"' in lines[i]
    )
    body = "\n".join(lines[start_idx:end_idx])
    assert not mention.search(body), body
    assert "Package-PURL:" in body
    assert "Upstream-Sources:" in body


def test_pypi_release_calls_reusable_release_workflow():
    workflow = _load(DAILY_SYNC)
    job = workflow["jobs"]["pypi-release"]
    assert job.get("uses") == "./.github/workflows/release.yml"
    assert "ref" in job.get("with", {})


def test_dispatch_downstream_depends_on_pypi_release():
    workflow = _load(DAILY_SYNC)
    needs = _needs(workflow["jobs"]["dispatch-downstream"])
    assert "sync-mcp-passports" in needs
    assert "pypi-release" in needs

    text = DAILY_SYNC.read_text(encoding="utf-8")
    assert "upstream_fingerprints_updated" in text
    assert "curl -fsSL" in text
    for repo in (
        "JMartynov/mcp-vulnerabilities",
        "JMartynov/verityredteam-free",
        "JMartynov/verityredteam",
    ):
        assert repo in text


def test_release_workflow_is_reusable_and_notifies_downstream():
    workflow = _load(RELEASE)
    on = _on(workflow)
    assert "workflow_call" in on
    assert "ref" in on["workflow_call"].get("inputs", {})

    jobs = workflow.get("jobs", {})
    assert "notify-downstream" in jobs
    assert "publish" in _needs(jobs["notify-downstream"])


def test_validate_provenance_workflow_triggers_and_permissions():
    workflow = _load(VALIDATE_PROVENANCE)
    assert isinstance(workflow, dict)
    on = _on(workflow)
    assert "pull_request" in on
    assert set(on["pull_request"]["types"]) == {
        "opened",
        "synchronize",
        "reopened",
        "edited",
    }
    assert on["push"]["branches"] == ["main"]
    assert workflow["permissions"] == {"contents": "read"}


def test_validate_provenance_uses_mention_guard():
    text = VALIDATE_PROVENANCE.read_text(encoding="utf-8")
    assert "actions/checkout@v4" in text
    assert "fetch-depth: 0" in text
    assert "actions/setup-python@v5" in text
    assert "3.12" in text
    assert "mention_guard" in text
    assert "find_usernames" in text
    assert "origin/${GITHUB_BASE_REF}..HEAD" in text
    assert "HEAD~1..HEAD" in text


def test_check_cross_refs_workflow_triggers_and_permissions():
    workflow = _load(CHECK_CROSS_REFS)
    assert isinstance(workflow, dict)
    on = _on(workflow)
    assert "pull_request" in on
    assert set(on["pull_request"]["types"]) == {
        "opened",
        "synchronize",
        "reopened",
        "edited",
        "labeled",
        "unlabeled",
    }
    assert workflow["permissions"] == {
        "contents": "read",
        "pull-requests": "read",
    }


def test_check_cross_refs_uses_guard_and_label_gate():
    text = CHECK_CROSS_REFS.read_text(encoding="utf-8")
    assert "actions/checkout@v4" in text
    assert "actions/setup-python@v5" in text
    assert "GITHUB_EVENT_PATH" in text
    assert "find_cross_repo_close_refs" in text
    assert "find_usernames" in text
    assert "approved-upstream-ping" in text
    assert "Upstream reference: owner/repo#123" in text


def test_pull_request_template_has_upstream_reference_guidance():
    content = PR_TEMPLATE.read_text(encoding="utf-8")
    lowered = content.lower()

    assert "Upstream reference: owner/repo#123" in content
    assert "approved-upstream-ping" in content
    assert "fixes" in lowered
    assert "closes" in lowered
    assert "resolves" in lowered

    assert "tests pass locally" in lowered
    assert "documentation updated" in lowered
    assert "pre-commit hooks run cleanly" in lowered


def test_find_usernames_detects_mentions():
    assert find_usernames("@alice") == ["@alice"]
    assert find_usernames("cc @JMartynov") == ["@JMartynov"]


def test_find_usernames_allows_packages_and_emails():
    allowed = [
        "pkg:npm/@modelcontextprotocol/server-postgres",
        "pkg:npm/@scope%2Fserver@1.0.0",
        "@scope/pkg",
        "user@example.com",
        "github-actions[bot]@users.noreply.github.com",
    ]
    for text in allowed:
        assert find_usernames(text) == [], text


def test_find_cross_repo_close_refs_rejects_cross_repo_keywords():
    assert find_cross_repo_close_refs("Fixes owner/repo#123")
    assert find_cross_repo_close_refs(
        "Closes https://github.com/owner/repo/issues/42"
    )
    assert find_cross_repo_close_refs("Resolves org/pkg#7")


def test_find_cross_repo_close_refs_allows_same_repo_and_neutral_refs():
    assert find_cross_repo_close_refs("Fixes #123") == []
    assert find_cross_repo_close_refs("Upstream reference: owner/repo#123") == []
