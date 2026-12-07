import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import format_sync_delta as fsd
from mention_guard import find_usernames


def _write_passport(dir_path: Path, name: str, ecosystem: str, versions, **extra) -> None:
    data = {"package_name": name, "ecosystem": ecosystem, "versions": versions}
    data.update(extra)
    slug = name.replace("/", "_").replace("@", "")
    (dir_path / f"{slug}.json").write_text(json.dumps(data), encoding="utf-8")


def test_collect_entries_added_and_updated(tmp_path):
    fingerprints = tmp_path / "fingerprints"
    fingerprints.mkdir()
    _write_passport(
        fingerprints,
        "existing-server",
        "npm",
        [
            {"version": "1.0.0", "tool_signatures": [{"name": "tool1"}]},
            {
                "version": "1.1.0",
                "tool_signatures": [{"name": "tool1"}, {"name": "tool2"}],
                "commit_sha": "abcdef1234",
            },
        ],
        repository_url="https://github.com/example/existing-server",
    )
    _write_passport(
        fingerprints,
        "@scope/pkg",
        "npm",
        [
            {
                "version": "0.1.0",
                "tool_signatures": [{"name": "new_tool"}],
                "commit_sha": "deadbeef",
            }
        ],
        repository_url="https://github.com/example/scoped",
    )

    updates = [
        {"name": "@scope/pkg", "version": "0.1.0", "badges": ["NEW SERVER"]},
        {
            "name": "existing-server",
            "version": "1.1.0",
            "badges": ["NEW VERSION", "+1 TOOLS ADDED"],
        },
    ]

    index = fsd.load_passports(str(fingerprints))
    added, updated = fsd.collect_entries(updates, index)

    assert len(added) == 1
    assert added[0]["name"] == "@scope/pkg"
    assert added[0]["purl"] == "pkg:npm/@scope%2Fpkg"
    assert added[0]["commit_sha"] == "deadbeef"

    assert len(updated) == 1
    assert updated[0]["name"] == "existing-server"
    assert updated[0]["old_version"] == "1.0.0"
    assert updated[0]["version"] == "1.1.0"
    assert "tools" in updated[0]["toolset_change"]

    markdown = fsd.render_markdown(
        "1.2.3", 10, "abc123", "mcp-registry, npm", added, updated
    )
    assert "|" not in markdown
    assert "`@scope/pkg`" in markdown
    assert "`pkg:npm/@scope%2Fpkg`" in markdown
    assert "1.0.0 → 1.1.0" in markdown
    assert find_usernames(markdown) == []


def test_render_markdown_has_no_tables_and_neutralizes_mentions(tmp_path):
    fingerprints = tmp_path / "fingerprints"
    fingerprints.mkdir()
    updates = [
        {
            "name": "chatty-server",
            "version": "2.0.0",
            "badges": ["NEW SERVER"],
            "repository_url": "ping @alice about this repo",
        }
    ]

    added, updated = fsd.collect_entries(updates, fsd.load_passports(str(fingerprints)))
    markdown = fsd.render_markdown(
        "2.0.0", 1, "sha", "mcp-registry", added, updated
    )

    assert "| ---" not in markdown
    assert "| :---" not in markdown
    assert "|" not in markdown
    assert find_usernames(markdown) == []


def test_load_updates_tolerates_empty_and_dict(tmp_path):
    assert fsd.load_updates("") == []
    assert fsd.load_updates(str(tmp_path / "missing.json")) == []

    empty = tmp_path / "empty.json"
    empty.write_text("", encoding="utf-8")
    assert fsd.load_updates(str(empty)) == []

    wrapped = tmp_path / "wrapped.json"
    wrapped.write_text(json.dumps({"servers": [{"name": "x"}]}), encoding="utf-8")
    assert fsd.load_updates(str(wrapped)) == [{"name": "x"}]

    malformed = tmp_path / "malformed.json"
    malformed.write_text("{not json", encoding="utf-8")
    assert fsd.load_updates(str(malformed)) == []


def test_truncation_limits_and_trailers():
    big_markdown = "# Delta\n\n" + "\n".join(
        f"- server-{i} " + ("x" * 60) for i in range(1500)
    )

    pr_body = fsd.truncate_pr_body(big_markdown, "9.9.9")
    assert len(pr_body) <= fsd.MAX_CHARS
    assert "Truncated at 50,000 characters" in pr_body
    assert "web/updates/v9.9.9.md" in pr_body

    commit = fsd.build_commit_message(
        "chore(release): bump version to v9.9.9 and sync MCP fingerprints",
        big_markdown,
        "9.9.9",
        "mcp-registry, npm, pypi, github, docker",
    )
    assert len(commit) <= fsd.MAX_CHARS
    assert "Truncated" in commit
    assert "web/updates/v9.9.9.md" in commit
    assert "Package-PURL: pkg:pypi/mcp-fingerprints@9.9.9" in commit
    assert commit.rstrip().endswith(
        "Upstream-Sources: mcp-registry, npm, pypi, github, docker"
    )


def test_main_writes_delta_web_and_commit_files(tmp_path):
    fingerprints = tmp_path / "fingerprints"
    fingerprints.mkdir()
    _write_passport(
        fingerprints,
        "new-server",
        "pypi",
        [{"version": "0.1.0", "tool_signatures": []}],
    )

    updates_dir = tmp_path / "web" / "updates"
    updates_dir.mkdir(parents=True)
    updates_json = updates_dir / "v1.0.0.json"
    updates_json.write_text(
        json.dumps(
            [{"name": "new-server", "version": "0.1.0", "badges": ["NEW SERVER"]}]
        ),
        encoding="utf-8",
    )

    delta = tmp_path / "RELEASE_DELTA.md"
    commit_out = tmp_path / "commit.txt"
    pr_out = tmp_path / "pr.txt"

    rc = fsd.main(
        [
            "--updates-json",
            str(updates_json),
            "--fingerprints-dir",
            str(fingerprints),
            "--version",
            "v1.0.0",
            "--passports-count",
            "1",
            "--sha256",
            "abc",
            "--delta-out",
            str(delta),
            "--commit-out",
            str(commit_out),
            "--pr-body-out",
            str(pr_out),
        ]
    )

    assert rc == 0
    assert delta.exists()
    assert (updates_dir / "v1.0.0.md").exists()

    commit = commit_out.read_text(encoding="utf-8")
    assert "Package-PURL: pkg:pypi/mcp-fingerprints@1.0.0" in commit
    assert commit.rstrip().endswith(
        "Upstream-Sources: mcp-registry, npm, pypi, github, docker"
    )
    assert find_usernames(commit) == []
    assert find_usernames(delta.read_text(encoding="utf-8")) == []


def test_main_handles_missing_updates_json(tmp_path):
    fingerprints = tmp_path / "fingerprints"
    fingerprints.mkdir()
    delta = tmp_path / "RELEASE_DELTA.md"

    rc = fsd.main(
        [
            "--updates-json",
            str(tmp_path / "missing.json"),
            "--fingerprints-dir",
            str(fingerprints),
            "--version",
            "2.0.0",
            "--delta-out",
            str(delta),
        ]
    )

    assert rc == 0
    content = delta.read_text(encoding="utf-8")
    assert "Added Servers (0)" in content
    assert "- None" in content
    assert find_usernames(content) == []


def test_workflows_reference_delta_tooling():
    daily = (ROOT / ".github" / "workflows" / "daily_sync.yml").read_text(
        encoding="utf-8"
    )
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )

    assert "scripts/format_sync_delta.py" in daily
    assert 'git commit -F "$COMMIT_MSG_FILE"' in daily
    assert "RELEASE_DELTA.md" in daily
    assert "RELEASE_DELTA.md" in release
