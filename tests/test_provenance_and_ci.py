import re
from pathlib import Path

import yaml

DAILY_SYNC = Path(".github/workflows/daily_sync.yml")
RELEASE = Path(".github/workflows/release.yml")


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
