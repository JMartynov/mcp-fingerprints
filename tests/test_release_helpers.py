"""Tests for deterministic release/CI helper scripts."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RELEASE_BUMP = REPO_ROOT / "scripts" / "release_bump.py"
WAIT_CI = REPO_ROOT / "scripts" / "wait_ci.sh"

PYPROJECT = "pyproject.toml"
INIT_FILE = "src/mcp_fingerprints/__init__.py"
UV_LOCK = "uv.lock"

PASSING_GH = (
    "#!/usr/bin/env bash\n"
    'if [[ "$1" == "run" && "$2" == "watch" ]]; then\n'
    "  exit 0\n"
    "fi\n"
    "exit 0\n"
)


def run(cmd, env=None):
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        check=False,
    )


def _write_release_files(root: Path, version: str = "1.0.0") -> None:
    (root / PYPROJECT).write_text(
        f'[project]\nname = "mcp-fingerprints"\nversion = "{version}"\n',
        encoding="utf-8",
    )
    init_path = root / INIT_FILE
    init_path.parent.mkdir(parents=True, exist_ok=True)
    init_path.write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (root / UV_LOCK).write_text(
        f'[[package]]\nname = "mcp-fingerprints"\nversion = "{version}"\n',
        encoding="utf-8",
    )


def _release_snapshot(root: Path) -> dict:
    return {
        rel: (root / rel).read_text(encoding="utf-8")
        for rel in (PYPROJECT, INIT_FILE, UV_LOCK)
    }


def test_release_bump_updates_all_files(tmp_path):
    _write_release_files(tmp_path, "1.0.0")

    result = run([sys.executable, str(RELEASE_BUMP), "1.0.1", "--root", str(tmp_path)])

    assert result.returncode == 0, result.stderr
    assert 'version = "1.0.1"' in (tmp_path / PYPROJECT).read_text(encoding="utf-8")
    assert '__version__ = "1.0.1"' in (tmp_path / INIT_FILE).read_text(encoding="utf-8")
    lock = (tmp_path / UV_LOCK).read_text(encoding="utf-8")
    assert 'name = "mcp-fingerprints"\nversion = "1.0.1"' in lock


def test_release_bump_dry_run_does_not_modify(tmp_path):
    _write_release_files(tmp_path, "1.0.0")
    before = _release_snapshot(tmp_path)

    result = run(
        [
            sys.executable,
            str(RELEASE_BUMP),
            "2.0.0",
            "--dry-run",
            "--root",
            str(tmp_path),
        ]
    )

    assert result.returncode == 0, result.stderr
    assert "2.0.0" in result.stdout
    assert "---" in result.stdout
    assert "+++" in result.stdout
    assert _release_snapshot(tmp_path) == before


def test_release_bump_is_idempotent(tmp_path):
    _write_release_files(tmp_path, "1.0.0")

    first = run([sys.executable, str(RELEASE_BUMP), "1.0.1", "--root", str(tmp_path)])
    assert first.returncode == 0, first.stderr
    after_first = _release_snapshot(tmp_path)

    second = run([sys.executable, str(RELEASE_BUMP), "1.0.1", "--root", str(tmp_path)])
    assert second.returncode == 0, second.stderr
    assert _release_snapshot(tmp_path) == after_first


def test_release_bump_check_consistent(tmp_path):
    _write_release_files(tmp_path, "2.0.0")

    result = run([sys.executable, str(RELEASE_BUMP), "--check", "--root", str(tmp_path)])

    assert result.returncode == 0, result.stdout + result.stderr


def test_release_bump_check_mismatch(tmp_path):
    _write_release_files(tmp_path, "2.0.0")
    (tmp_path / UV_LOCK).write_text(
        '[[package]]\nname = "mcp-fingerprints"\nversion = "1.9.9"\n',
        encoding="utf-8",
    )

    result = run([sys.executable, str(RELEASE_BUMP), "--check", "--root", str(tmp_path)])

    assert result.returncode == 1


def test_release_bump_normalizes_v_prefix(tmp_path):
    _write_release_files(tmp_path, "1.0.0")

    result = run([sys.executable, str(RELEASE_BUMP), "v1.0.2", "--root", str(tmp_path)])

    assert result.returncode == 0, result.stderr
    assert 'version = "1.0.2"' in (tmp_path / PYPROJECT).read_text(encoding="utf-8")
    assert '__version__ = "1.0.2"' in (tmp_path / INIT_FILE).read_text(encoding="utf-8")
    assert 'version = "1.0.2"' in (tmp_path / UV_LOCK).read_text(encoding="utf-8")


def test_release_bump_invalid_version(tmp_path):
    _write_release_files(tmp_path, "1.0.0")

    result = run(
        [sys.executable, str(RELEASE_BUMP), "not-a-version", "--root", str(tmp_path)]
    )

    assert result.returncode == 1


def test_release_bump_requires_version_without_check(tmp_path):
    _write_release_files(tmp_path, "1.0.0")

    result = run([sys.executable, str(RELEASE_BUMP), "--root", str(tmp_path)])

    assert result.returncode == 1


def _make_bin(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    return bin_dir


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def _env_with(bin_dir: Path) -> dict:
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    return env


def test_wait_ci_run_id_success(tmp_path):
    bin_dir = _make_bin(tmp_path)
    _write_executable(bin_dir / "gh", PASSING_GH)

    result = run(
        [
            "bash",
            str(WAIT_CI),
            "--run-id",
            "123",
            "--timeout",
            "10",
            "--interval",
            "1",
        ],
        env=_env_with(bin_dir),
    )

    assert result.returncode == 0, result.stderr


def test_wait_ci_discovers_run_id_from_head(tmp_path):
    bin_dir = _make_bin(tmp_path)
    state = tmp_path / "list_state"

    _write_executable(bin_dir / "git", "#!/usr/bin/env bash\necho deadbeef\n")
    _write_executable(
        bin_dir / "gh",
        (
            "#!/usr/bin/env bash\n"
            'if [[ "$1" == "run" && "$2" == "list" ]]; then\n'
            f'  state="{state}"\n'
            "  n=0\n"
            '  [[ -f "$state" ]] && n=$(cat "$state")\n'
            "  if (( n == 0 )); then\n"
            '    echo 1 > "$state"\n'
            "    exit 0\n"
            "  fi\n"
            '  echo "424242"\n'
            "  exit 0\n"
            "fi\n"
            'if [[ "$1" == "run" && "$2" == "watch" ]]; then\n'
            "  exit 0\n"
            "fi\n"
            "exit 0\n"
        ),
    )

    result = run(
        ["bash", str(WAIT_CI), "--timeout", "10", "--interval", "1"],
        env=_env_with(bin_dir),
    )

    assert result.returncode == 0, result.stderr


def test_wait_ci_watch_failure_returns_1_and_skips_pypi(tmp_path):
    bin_dir = _make_bin(tmp_path)
    marker = tmp_path / "curl_called"

    _write_executable(
        bin_dir / "gh",
        (
            "#!/usr/bin/env bash\n"
            'if [[ "$1" == "run" && "$2" == "watch" ]]; then\n'
            "  exit 1\n"
            "fi\n"
            "exit 0\n"
        ),
    )
    _write_executable(
        bin_dir / "curl",
        (
            "#!/usr/bin/env bash\n"
            f'touch "{marker}"\n'
            "echo 200\n"
        ),
    )

    result = run(
        [
            "bash",
            str(WAIT_CI),
            "--run-id",
            "1",
            "--timeout",
            "10",
            "--interval",
            "1",
            "--pypi",
            "demo",
            "1.2.3",
        ],
        env=_env_with(bin_dir),
    )

    assert result.returncode == 1
    assert not marker.exists()


def test_wait_ci_times_out_waiting_for_run(tmp_path):
    bin_dir = _make_bin(tmp_path)
    _write_executable(bin_dir / "gh", "#!/usr/bin/env bash\nexit 0\n")

    result = run(
        [
            "bash",
            str(WAIT_CI),
            "--sha",
            "deadbeef",
            "--timeout",
            "1",
            "--interval",
            "1",
        ],
        env=_env_with(bin_dir),
    )

    assert result.returncode == 2


def test_wait_ci_times_out_during_watch(tmp_path):
    bin_dir = _make_bin(tmp_path)
    _write_executable(
        bin_dir / "gh",
        (
            "#!/usr/bin/env bash\n"
            'if [[ "$1" == "run" && "$2" == "watch" ]]; then\n'
            "  exec sleep 3\n"
            "fi\n"
            "exit 0\n"
        ),
    )

    result = run(
        [
            "bash",
            str(WAIT_CI),
            "--run-id",
            "1",
            "--timeout",
            "1",
            "--interval",
            "1",
        ],
        env=_env_with(bin_dir),
    )

    assert result.returncode == 2


def test_wait_ci_pypi_retries_until_200(tmp_path):
    bin_dir = _make_bin(tmp_path)
    counter = tmp_path / "curl_count"

    _write_executable(bin_dir / "gh", PASSING_GH)
    _write_executable(
        bin_dir / "curl",
        (
            "#!/usr/bin/env bash\n"
            f'counter="{counter}"\n'
            "n=0\n"
            '[[ -f "$counter" ]] && n=$(cat "$counter")\n'
            "n=$((n + 1))\n"
            'echo "$n" > "$counter"\n'
            "if (( n >= 2 )); then\n"
            "  echo 200\n"
            "else\n"
            "  echo 404\n"
            "fi\n"
        ),
    )

    result = run(
        [
            "bash",
            str(WAIT_CI),
            "--run-id",
            "1",
            "--timeout",
            "10",
            "--interval",
            "1",
            "--pypi",
            "demo-pkg",
            "1.2.3",
        ],
        env=_env_with(bin_dir),
    )

    assert result.returncode == 0, result.stderr
    assert int(counter.read_text(encoding="utf-8").strip()) >= 2


def test_wait_ci_times_out_during_pypi_poll(tmp_path):
    bin_dir = _make_bin(tmp_path)

    _write_executable(bin_dir / "gh", PASSING_GH)
    _write_executable(bin_dir / "curl", "#!/usr/bin/env bash\necho 404\n")

    result = run(
        [
            "bash",
            str(WAIT_CI),
            "--run-id",
            "1",
            "--timeout",
            "1",
            "--interval",
            "1",
            "--pypi",
            "demo-pkg",
            "1.2.3",
        ],
        env=_env_with(bin_dir),
    )

    assert result.returncode == 2
