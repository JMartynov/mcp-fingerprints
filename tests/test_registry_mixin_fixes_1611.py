"""Regression tests for Batch B sync & mixin fixes (issue #1611)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import types
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from mcp_fingerprints.models import (
    ServerPackageSpec,
    ToolContractSignature,
    VersionFingerprint,
)
from mcp_fingerprints.sync.http_client import (
    ArchiveNotFoundError,
    _create_ssl_context,
)
from mcp_fingerprints.sync.registry_mixin import _normalize_github_repo_url
from mcp_fingerprints.synchronizer import PassportSynchronizer

EMPTY_TOOLSET_HASH = (
    "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
)
GRAFANA_REPO_URL = "https://github.com/grafana/mcp-grafana"


def _write_spec(path: Path, spec: ServerPackageSpec) -> None:
    path.write_text(json.dumps(spec.to_dict()), encoding="utf-8")


def _repo_spec(pkg: str, repo: str) -> ServerPackageSpec:
    return ServerPackageSpec(
        package_name=pkg,
        purl=f"pkg:generic/{pkg.replace('/', '%2F')}",
        ecosystem="generic",
        repository_url=repo,
        sources_merged=("official_registry",),
        versions=(
            VersionFingerprint(
                version="1.0.0",
                toolset_canonical_hash=EMPTY_TOOLSET_HASH,
            ),
        ),
    )


class TestSslContextFallback(unittest.TestCase):
    def test_missing_ssl_cert_file_falls_back_to_certifi(self) -> None:
        fake_certifi = types.ModuleType("certifi")
        fake_certifi.where = lambda: "/fake/certifi/cacert.pem"
        captured: dict[str, object] = {}

        def fake_create_ctx(cafile=None):
            captured["cafile"] = cafile
            return "CTX"

        with (
            patch.dict(
                os.environ,
                {"SSL_CERT_FILE": "/does/not/exist/ca.pem"},
                clear=False,
            ),
            patch.dict(sys.modules, {"certifi": fake_certifi}),
            patch("ssl.create_default_context", side_effect=fake_create_ctx),
        ):
            ctx = _create_ssl_context()
        self.assertEqual(ctx, "CTX")
        self.assertEqual(captured["cafile"], "/fake/certifi/cacert.pem")


class TestNormalizeGithubRepoUrl(unittest.TestCase):
    def test_rejects_spoofed_hosts(self) -> None:
        self.assertIsNone(
            _normalize_github_repo_url("https://evil.com/github.com/a/b")
        )
        self.assertIsNone(
            _normalize_github_repo_url("https://github.com.evil.com/a/b")
        )

    def test_strips_query_and_git_trailing_slash(self) -> None:
        self.assertEqual(
            _normalize_github_repo_url(
                "https://github.com/acme/mcp-foo/tree?tab=readme"
            ),
            "https://github.com/acme/mcp-foo",
        )
        self.assertEqual(
            _normalize_github_repo_url("https://github.com/acme/mcp-foo.git/"),
            "https://github.com/acme/mcp-foo",
        )

    def test_normalizes_ssh_scp_and_prefix_forms(self) -> None:
        self.assertEqual(
            _normalize_github_repo_url("ssh://git@github.com:acme/mcp-foo.git"),
            "https://github.com/acme/mcp-foo",
        )
        self.assertEqual(
            _normalize_github_repo_url("ssh://git@github.com/acme/mcp-foo.git"),
            "https://github.com/acme/mcp-foo",
        )
        self.assertEqual(
            _normalize_github_repo_url("git@github.com:acme/mcp-foo.git"),
            "https://github.com/acme/mcp-foo",
        )
        self.assertEqual(
            _normalize_github_repo_url("github:acme/mcp-foo"),
            "https://github.com/acme/mcp-foo",
        )


class TestDockerPlaceholderUpgrade(unittest.TestCase):
    def test_placeholder_unknown_triggers_ast_upgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            passport_path = out_dir / "docker_mcp_grafana.json"
            existing = ServerPackageSpec(
                package_name="docker_mcp_grafana",
                purl="pkg:docker/mcp/grafana",
                ecosystem="docker",
                sources_merged=("docker",),
                repository_url="https://hub.docker.com/r/mcp/grafana",
                versions=(
                    VersionFingerprint(
                        version="latest",
                        toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                        tool_signatures=(
                            ToolContractSignature(
                                name="unknown",
                                description="placeholder",
                                canonical_hash=EMPTY_TOOLSET_HASH,
                            ),
                        ),
                    ),
                ),
            )
            _write_spec(passport_path, existing)
            sync = PassportSynchronizer(output_dir=out_dir)
            sync.checkpoint_data = {
                "current_stage": "stage_discover_new",
                "substage": "docker_hub",
            }
            registry_server = {
                "name": "grafana",
                "image": "mcp/grafana",
                "repository_url": GRAFANA_REPO_URL,
                "commit": "abc123",
                "title": "Grafana",
                "description": "Grafana MCP",
                "category": "monitoring",
                "required_env_vars": [],
            }
            real_tools = [
                {
                    "name": "grafana_query",
                    "description": "Query",
                    "inputSchema": {"type": "object"},
                }
            ]
            with ExitStack() as stack:
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.sync.registry_mixin."
                        "fetch_docker_mcp_registry_servers",
                        return_value=[registry_server],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.crawler.docker_hub."
                        "fetch_docker_hub_mcp_servers",
                        return_value=[],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_ast_tools_from_github",
                        return_value=real_tools,
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.synchronizer.fetch_json",
                        return_value=(None, None),
                        create=True,
                    )
                )
                sync.discover_new_mcps(limit=10, docker=True)

            saved = json.loads(passport_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["repository_url"], GRAFANA_REPO_URL)
            names = {
                t["name"]
                for v in saved.get("versions", [])
                for t in v.get("tool_signatures", [])
            }
            self.assertIn("grafana_query", names)


class TestEnrichZeroToolBehavior(unittest.TestCase):
    def test_budget_checked_inside_completion_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            _write_spec(
                out_dir / "a_first.json",
                _repo_spec("acme/first", "https://github.com/acme/first"),
            )
            _write_spec(
                out_dir / "b_second.json",
                _repo_spec("acme/second", "https://github.com/acme/second"),
            )
            sync = PassportSynchronizer(output_dir=out_dir)
            events: list[str] = []

            def fake_ast(pkg, repo_url=None):
                events.append("proc")
                return []

            def fake_budget(*args, **kwargs):
                events.append("check")
                return False

            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_ast_tools_from_github",
                        side_effect=fake_ast,
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_tools_from_github_readme",
                        return_value=[],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(sync, "_check_budget", side_effect=fake_budget)
                )
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.synchronizer.fetch_json",
                        return_value=(None, None),
                        create=True,
                    )
                )
                sync.enrich_zero_tool_passports(limit=5, max_workers=1)

            self.assertTrue(events)
            self.assertEqual(events[0], "proc")

    def test_limit_does_not_drop_remaining_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            _write_spec(
                out_dir / "a_first.json",
                _repo_spec("acme/first", "https://github.com/acme/first"),
            )
            _write_spec(
                out_dir / "b_second.json",
                _repo_spec("acme/second", "https://github.com/acme/second"),
            )
            sync = PassportSynchronizer(output_dir=out_dir)
            real_tools = [
                {
                    "name": "real_tool",
                    "description": "Real",
                    "inputSchema": {"type": "object"},
                }
            ]

            def fake_ast(pkg, repo_url=None):
                if repo_url and "second" in repo_url:
                    return real_tools
                return []

            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_ast_tools_from_github",
                        side_effect=fake_ast,
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_tools_from_github_readme",
                        return_value=[],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.synchronizer.fetch_json",
                        return_value=(None, None),
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.sync.registry_mixin.fetch_json",
                        return_value=(None, None),
                        create=True,
                    )
                )
                enriched = sync.enrich_zero_tool_passports(
                    limit=1, max_workers=1
                )

            self.assertEqual(enriched, 1)
            saved = json.loads(
                (out_dir / "b_second.json").read_text(encoding="utf-8")
            )
            names = {
                t["name"]
                for v in saved.get("versions", [])
                for t in v.get("tool_signatures", [])
            }
            self.assertIn("real_tool", names)

    def test_state_persisted_after_worker_probe(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            _write_spec(
                out_dir / "repo.json",
                _repo_spec("acme/repo", "https://github.com/acme/repo"),
            )
            sync = PassportSynchronizer(output_dir=out_dir)
            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_ast_tools_from_github",
                        return_value=[],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_tools_from_github_readme",
                        return_value=[],
                        create=True,
                    )
                )
                sync.enrich_zero_tool_passports(limit=5, max_workers=1)

            data = json.loads(sync.state_file.read_text(encoding="utf-8"))
            self.assertIn(
                "https://github.com/acme/repo",
                data.get("ast_probed_repos", []),
            )

    def test_periodic_and_final_state_saved(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            for i in range(50):
                repo = f"https://github.com/acme/repo{i}"
                _write_spec(
                    out_dir / f"repo_{i:02d}.json",
                    _repo_spec(f"acme/repo{i}", repo),
                )
            sync = PassportSynchronizer(output_dir=out_dir)
            original_save = sync._save_state
            calls: list[int] = []

            def counting_save():
                calls.append(1)
                original_save()

            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_ast_tools_from_github",
                        return_value=[],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_tools_from_github_readme",
                        return_value=[],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync, "_save_state", side_effect=counting_save
                    )
                )
                sync.enrich_zero_tool_passports(limit=100, max_workers=4)

            self.assertGreaterEqual(len(calls), 2)

    def test_pypi_archive_not_found_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            spec = ServerPackageSpec(
                package_name="acme-pypi",
                purl="pkg:pypi/acme-pypi",
                ecosystem="pypi",
                repository_url="https://github.com/acme/acme-pypi",
                sources_merged=("pypi",),
                versions=(
                    VersionFingerprint(
                        version="1.0.0",
                        toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                    ),
                ),
            )
            _write_spec(out_dir / "pypi_acme.json", spec)
            sync = PassportSynchronizer(output_dir=out_dir)
            ast_called: list[object] = []

            def fake_pypi(pkg):
                raise ArchiveNotFoundError("404")

            def fake_ast(pkg, repo_url=None):
                ast_called.append(repo_url)
                raise ArchiveNotFoundError("404")

            def fake_readme(pkg, repo_url=None):
                raise ArchiveNotFoundError("404")

            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_tools_from_pypi_package",
                        side_effect=fake_pypi,
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_ast_tools_from_github",
                        side_effect=fake_ast,
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_tools_from_github_readme",
                        side_effect=fake_readme,
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.synchronizer.fetch_json",
                        return_value=(None, None),
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.sync.registry_mixin.fetch_json",
                        return_value=(None, None),
                        create=True,
                    )
                )
                result = sync.enrich_zero_tool_passports(
                    limit=5, max_workers=1
                )

            self.assertIsInstance(result, int)
            self.assertTrue(ast_called)


class TestProbeRuntimePreservesMetadata(unittest.TestCase):
    def test_probe_preserves_spec_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            passport_path = out_dir / "npm_acme_runtime.json"
            v = VersionFingerprint(
                version="1.0.0",
                toolset_canonical_hash=EMPTY_TOOLSET_HASH,
            )
            v_dict = v.to_dict()
            v_dict["connections"] = [
                {
                    "type": "stdio",
                    "command": "npx",
                    "args": ["-y", "acme-runtime"],
                }
            ]
            v = VersionFingerprint.from_dict(v_dict)
            spec = ServerPackageSpec(
                package_name="acme-runtime",
                purl="pkg:npm/acme-runtime",
                ecosystem="npm",
                display_name="acme-runtime",
                description="desc",
                repository_url="https://github.com/acme/runtime",
                homepage_url=None,
                author="acme",
                license="MIT",
                keywords=("mcp",),
                aliases=("acme-runtime",),
                dist_tags={"latest": "1.0.0"},
                versions=(v,),
                sources_merged=("npm",),
                transport="stdio",
                remote_endpoint="https://example.com/mcp",
                auth_type="bearer",
                headers_schema={"Authorization": "string"},
                commit_sha="deadbeef",
                sigstore={"bundle": "abc"},
            )
            _write_spec(passport_path, spec)
            sync = PassportSynchronizer(output_dir=out_dir)
            probed_tools = [
                {
                    "name": "runtime_tool",
                    "description": "Runtime",
                    "inputSchema": {"type": "object"},
                }
            ]
            with ExitStack() as stack:
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.synchronizer.probe_mcp_server_stdio",
                        return_value=probed_tools,
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.sync.registry_mixin."
                        "probe_mcp_server_stdio",
                        return_value=probed_tools,
                        create=True,
                    )
                )
                verified = sync.probe_runtime_passports(
                    limit=5, timeout=1.0
                )

            self.assertEqual(verified, 1)
            saved = ServerPackageSpec.from_dict(
                json.loads(passport_path.read_text(encoding="utf-8"))
            )
            self.assertEqual(saved.dist_tags, {"latest": "1.0.0"})
            self.assertEqual(saved.transport, "stdio")
            self.assertEqual(saved.remote_endpoint, "https://example.com/mcp")
            self.assertEqual(saved.auth_type, "bearer")
            self.assertEqual(
                saved.headers_schema, {"Authorization": "string"}
            )
            self.assertEqual(saved.commit_sha, "deadbeef")
            self.assertEqual(saved.sigstore, {"bundle": "abc"})


if __name__ == "__main__":
    unittest.main()
