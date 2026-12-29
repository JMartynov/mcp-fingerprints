"""ATDD contract tests for registry mixin gaps in PassportSynchronizer."""

from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from mcp_fingerprints.models import ServerPackageSpec, VersionFingerprint
from mcp_fingerprints.synchronizer import PassportSynchronizer

EMPTY_TOOLSET_HASH = (
    "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
)
ACME_REPO_URL = "https://github.com/acme/mcp-foo"
GRAFANA_REPO_URL = "https://github.com/grafana/mcp-grafana"

_SYNC_FETCH_JSON = "mcp_fingerprints.synchronizer.fetch_json"
_SYNC_FETCH_TEXT = "mcp_fingerprints.synchronizer.fetch_text"
_MIXIN_FETCH_JSON = "mcp_fingerprints.sync.registry_mixin.fetch_json"
_MIXIN_FETCH_TEXT = "mcp_fingerprints.sync.registry_mixin.fetch_text"
_MIXIN_CRATES_SEARCH = (
    "mcp_fingerprints.sync.registry_mixin.search_crates_io_mcp"
)
_MIXIN_AWESOME_FETCH = (
    "mcp_fingerprints.sync.registry_mixin.fetch_awesome_mcp_servers"
)
_MIXIN_GO_DISCOVER = (
    "mcp_fingerprints.sync.registry_mixin.discover_go_mcp_servers"
)
_MIXIN_DOCKER_HUB_SEARCH = (
    "mcp_fingerprints.sync.registry_mixin.search_docker_hub_mcp_servers"
)
_DOCKER_REGISTRY_FN = (
    "mcp_fingerprints.sync.registry_mixin.fetch_docker_mcp_registry_servers"
)
_DOCKER_HUB_CRAWLER_FN = (
    "mcp_fingerprints.crawler.docker_hub.fetch_docker_hub_mcp_servers"
)

_NETWORK_STUBS: tuple[tuple[str, object], ...] = (
    (_SYNC_FETCH_JSON, (None, None)),
    (_SYNC_FETCH_TEXT, (None, None)),
    (_MIXIN_FETCH_JSON, (None, None)),
    (_MIXIN_FETCH_TEXT, (None, None)),
    (_MIXIN_CRATES_SEARCH, []),
    (_MIXIN_AWESOME_FETCH, []),
    (_MIXIN_GO_DISCOVER, []),
    (_MIXIN_DOCKER_HUB_SEARCH, []),
)


class TestRegistryMixinGaps(unittest.TestCase):
    """ATDD contracts covering discovery and enrichment edge cases."""

    def test_npm_zero_tool_passport_falls_back_to_github_ast(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            passport_path = out_dir / "npm_acme_mcp-foo.json"
            spec = ServerPackageSpec(
                package_name="@acme/mcp-foo",
                purl="pkg:npm/%40acme%2Fmcp-foo",
                ecosystem="npm",
                sources_merged=("npm",),
                versions=(
                    VersionFingerprint(
                        version="1.0.0",
                        toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                    ),
                ),
            )
            passport_path.write_text(json.dumps(spec.to_dict()), encoding="utf-8")
            sync = PassportSynchronizer(output_dir=out_dir)
            npm_metadata = {
                "repository": {"url": "git+https://github.com/acme/mcp-foo.git"}
            }
            extracted_tools = [
                {
                    "name": "foo_tool",
                    "description": "Foo",
                    "inputSchema": {"type": "object"},
                }
            ]

            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_tools_from_npm_tarball",
                        return_value=[],
                        create=True,
                    )
                )
                mock_github = stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_ast_tools_from_github",
                        return_value=extracted_tools,
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync,
                        "_detect_remote_gateway_from_npm_tarball",
                        return_value=([], {}),
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        _SYNC_FETCH_JSON,
                        return_value=(npm_metadata, None),
                        create=True,
                    )
                )
                sync.enrich_zero_tool_passports(limit=5)

            mock_github.assert_called_once()
            call = mock_github.call_args
            passed_values = list(call.args) + list(call.kwargs.values())
            self.assertIn(ACME_REPO_URL, passed_values)

            updated = json.loads(passport_path.read_text(encoding="utf-8"))
            updated_spec = ServerPackageSpec.from_dict(updated)
            tool_names = {
                sig.name
                for version in updated_spec.versions
                for sig in version.tool_signatures
            }
            self.assertIn("foo_tool", tool_names)

    def test_npm_git_and_shorthand_urls_normalized_to_github(self) -> None:
        cases = [
            ("git@github.com:acme/mcp-foo.git", "https://github.com/acme/mcp-foo"),
            ("github:acme/mcp-foo", "https://github.com/acme/mcp-foo"),
        ]
        for raw_url, expected_url in cases:
            with tempfile.TemporaryDirectory() as tmpdir, self.subTest(
                raw_url=raw_url
            ):
                out_dir = Path(tmpdir)
                passport_path = out_dir / "npm_acme_mcp-foo.json"
                spec = ServerPackageSpec(
                    package_name="@acme/mcp-foo",
                    purl="pkg:npm/%40acme%2Fmcp-foo",
                    ecosystem="npm",
                    sources_merged=("npm",),
                    versions=(
                        VersionFingerprint(
                            version="1.0.0",
                            toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                        ),
                    ),
                )
                passport_path.write_text(
                    json.dumps(spec.to_dict()), encoding="utf-8"
                )
                sync = PassportSynchronizer(output_dir=out_dir)
                npm_metadata = {"repository": {"url": raw_url}}
                extracted_tools = [
                    {
                        "name": "foo_tool",
                        "description": "Foo",
                        "inputSchema": {"type": "object"},
                    }
                ]

                with ExitStack() as stack:
                    stack.enter_context(
                        patch.object(
                            sync,
                            "_extract_tools_from_npm_tarball",
                            return_value=[],
                            create=True,
                        )
                    )
                    mock_github = stack.enter_context(
                        patch.object(
                            sync,
                            "_extract_ast_tools_from_github",
                            return_value=extracted_tools,
                            create=True,
                        )
                    )
                    stack.enter_context(
                        patch.object(
                            sync,
                            "_detect_remote_gateway_from_npm_tarball",
                            return_value=([], {}),
                            create=True,
                        )
                    )
                    stack.enter_context(
                        patch(
                            _SYNC_FETCH_JSON,
                            return_value=(npm_metadata, None),
                            create=True,
                        )
                    )
                    sync.enrich_zero_tool_passports(limit=5)

                mock_github.assert_called_once()
                call = mock_github.call_args
                passed_values = list(call.args) + list(call.kwargs.values())
                self.assertIn(expected_url, passed_values)

                updated = json.loads(passport_path.read_text(encoding="utf-8"))
                self.assertEqual(updated["repository_url"], expected_url)

    def test_npm_non_github_homepage_skips_github_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            passport_path = out_dir / "npm_acme_mcp-foo.json"
            spec = ServerPackageSpec(
                package_name="@acme/mcp-foo",
                purl="pkg:npm/%40acme%2Fmcp-foo",
                ecosystem="npm",
                sources_merged=("npm",),
                versions=(
                    VersionFingerprint(
                        version="1.0.0",
                        toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                    ),
                ),
            )
            passport_path.write_text(
                json.dumps(spec.to_dict()), encoding="utf-8"
            )
            sync = PassportSynchronizer(output_dir=out_dir)
            npm_metadata = {"homepage": "https://example.com/acme/mcp-foo"}

            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_tools_from_npm_tarball",
                        return_value=[],
                        create=True,
                    )
                )
                mock_github = stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_ast_tools_from_github",
                        return_value=[],
                        create=True,
                    )
                )
                mock_readme = stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_tools_from_github_readme",
                        return_value=[],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync,
                        "_detect_remote_gateway_from_npm_tarball",
                        return_value=([], {}),
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        _SYNC_FETCH_JSON,
                        return_value=(npm_metadata, None),
                        create=True,
                    )
                )
                sync.enrich_zero_tool_passports(limit=5)

            mock_github.assert_not_called()
            mock_readme.assert_not_called()

    def test_substage_resume_skips_earlier_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            sync = PassportSynchronizer(output_dir=out_dir)
            sync.checkpoint_data = {
                "current_stage": "stage_discover_new",
                "substage": "polyglot",
            }
            original_check_budget = sync._check_budget

            with ExitStack() as stack:
                mock_check_budget = stack.enter_context(
                    patch.object(
                        sync,
                        "_check_budget",
                        wraps=original_check_budget,
                    )
                )
                for target, result in _NETWORK_STUBS:
                    stack.enter_context(
                        patch(target, return_value=result, create=True)
                    )

                def current_substages() -> set[str]:
                    found: set[str] = set()
                    for call_args in mock_check_budget.call_args_list:
                        substage = call_args.kwargs.get("substage")
                        if substage is None and len(call_args.args) >= 2:
                            substage = call_args.args[1]
                        if isinstance(substage, str):
                            found.add(substage)
                    return found

                sync.discover_new_mcps(limit=10, polyglot=True)
                substages = current_substages()
                self.assertNotIn("enterprise", substages)
                self.assertNotIn("awesome_mcp", substages)
                self.assertNotIn("go_modules", substages)

                mock_check_budget.reset_mock()
                sync.checkpoint_data = {
                    "current_stage": "stage_discover_new",
                    "substage": "enterprise",
                }
                sync.discover_new_mcps(limit=10)
                substages = current_substages()
                self.assertIn("awesome_mcp", substages)
                self.assertIn("crates", substages)

    def test_official_registry_resumes_with_encoded_cursor(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            sync = PassportSynchronizer(output_dir=out_dir)
            sync.checkpoint_data = {
                "current_stage": "stage_discover_new",
                "substage": "official_registry",
                "cursor": "abc:1.0.0",
            }
            requested_urls: list[str] = []

            def fake_fetch_json(
                url: str,
                *_args: object,
                **_kwargs: object,
            ) -> tuple[object, object]:
                requested_urls.append(url)
                return ({"servers": [], "metadata": {}}, None)

            with patch(
                _SYNC_FETCH_JSON,
                side_effect=fake_fetch_json,
            ):
                sync.discover_new_mcps(limit=10)

            registry_urls = [
                url
                for url in requested_urls
                if "registry.modelcontextprotocol.io" in url
            ]
            self.assertTrue(registry_urls)
            self.assertIn("cursor=abc%3A1.0.0", registry_urls[0])

    def test_docker_discovery_prefers_mcp_registry_repository(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            sync = PassportSynchronizer(output_dir=out_dir)
            sync.checkpoint_data = {
                "current_stage": "stage_discover_new",
                "substage": "docker_hub",
            }
            registry_server = {
                "name": "grafana",
                "image": "mcp/grafana",
                "repository_url": GRAFANA_REPO_URL,
                "commit": "abc123def",
                "title": "Grafana",
                "description": "Grafana MCP server",
                "category": "monitoring",
                "required_env_vars": ["GRAFANA_URL", "GRAFANA_API_KEY"],
            }
            with ExitStack() as stack:
                mock_registry = stack.enter_context(
                    patch(
                        _DOCKER_REGISTRY_FN,
                        return_value=[registry_server],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        _DOCKER_HUB_CRAWLER_FN,
                        return_value=[],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        _SYNC_FETCH_JSON,
                        return_value=(None, None),
                        create=True,
                    )
                )
                sync.discover_new_mcps(limit=10, docker=True)

            mock_registry.assert_called_once()
            passport_path = out_dir / "docker_mcp_grafana.json"
            self.assertTrue(passport_path.exists())
            saved = json.loads(passport_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["repository_url"], GRAFANA_REPO_URL)

    def test_docker_discovery_upgrades_existing_hub_docker_repository(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            passport_path = out_dir / "docker_mcp_grafana.json"
            existing_spec = ServerPackageSpec(
                package_name="docker_mcp_grafana",
                purl="pkg:docker/mcp/grafana",
                ecosystem="docker",
                sources_merged=("docker",),
                repository_url="https://hub.docker.com/r/mcp/grafana",
                versions=(
                    VersionFingerprint(
                        version="latest",
                        toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                    ),
                ),
            )
            passport_path.write_text(
                json.dumps(existing_spec.to_dict()), encoding="utf-8"
            )
            sync = PassportSynchronizer(output_dir=out_dir)
            sync.checkpoint_data = {
                "current_stage": "stage_discover_new",
                "substage": "docker_hub",
            }
            registry_server = {
                "name": "grafana",
                "image": "mcp/grafana",
                "repository_url": GRAFANA_REPO_URL,
                "commit": "abc123def",
                "title": "Grafana",
                "description": "Grafana MCP server",
                "category": "monitoring",
                "required_env_vars": ["GRAFANA_URL", "GRAFANA_API_KEY"],
            }
            with ExitStack() as stack:
                stack.enter_context(
                    patch(
                        _DOCKER_REGISTRY_FN,
                        return_value=[registry_server],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        _DOCKER_HUB_CRAWLER_FN,
                        return_value=[],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_ast_tools_from_github",
                        return_value=[],
                        create=True,
                    )
                )
                stack.enter_context(
                    patch(
                        _SYNC_FETCH_JSON,
                        return_value=(None, None),
                        create=True,
                    )
                )
                sync.discover_new_mcps(limit=10, docker=True)

            saved = json.loads(passport_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["repository_url"], GRAFANA_REPO_URL)


if __name__ == "__main__":
    unittest.main()
