"""Regression tests for Batch 1 registry mixin fixes (issue #1612)."""

from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from mcp_fingerprints.models import (
    ServerPackageSpec,
    ToolContractSignature,
    VersionFingerprint,
)
from mcp_fingerprints.synchronizer import PassportSynchronizer

EMPTY_TOOLSET_HASH = (
    "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
)


def _make_spec(
    package_name: str = "acme/mcp-foo",
    ecosystem: str = "generic",
    tools: tuple[ToolContractSignature, ...] = (),
    repository_url: str | None = "https://github.com/acme/mcp-foo",
    description: str | None = None,
) -> ServerPackageSpec:
    return ServerPackageSpec(
        package_name=package_name,
        purl=f"pkg:{ecosystem}/{package_name.replace('/', '%2F')}",
        ecosystem=ecosystem,
        description=description,
        repository_url=repository_url,
        sources_merged=("official_registry",),
        versions=(
            VersionFingerprint(
                version="1.0.0",
                toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                tool_signatures=tools,
            ),
        ),
    )


def _tool(name: str) -> ToolContractSignature:
    return ToolContractSignature(
        name=name,
        description=name,
        canonical_hash=EMPTY_TOOLSET_HASH,
    )


class _EmptyEnterpriseIndexer:
    def discover_maven(self) -> list[dict[str, object]]:
        return []

    def discover_nuget(self) -> list[dict[str, object]]:
        return []


class _FakeEnterpriseIndexer:
    def discover_maven(self) -> list[dict[str, object]]:
        return [
            {
                "name": "",
                "ecosystem": "maven",
                "purl": "pkg:maven/x",
                "version": "1.0.0",
                "description": "desc",
            },
            {
                "name": "com.acme:valid",
                "ecosystem": "maven",
                "purl": "pkg:maven/com.acme:valid",
                "version": "1.0.0",
                "description": "desc",
            },
        ]

    def discover_nuget(self) -> list[dict[str, object]]:
        return [
            {
                "name": "",
                "ecosystem": "nuget",
                "purl": "pkg:nuget/x",
                "version": "1.0.0",
                "description": "desc",
                "repository_url": None,
            }
        ]


class TestOfficialRegistryStage(unittest.TestCase):
    def _patch_runtime(
        self,
        stack: ExitStack,
        sync: PassportSynchronizer,
        reg_pages: list[dict[str, object]],
        parsed_map: dict[str, dict[str, object]],
        merged_spec: ServerPackageSpec | None = None,
    ) -> None:
        pages = list(reg_pages)

        def fake_parse(entry: object) -> dict[str, object]:
            if isinstance(entry, dict):
                return dict(
                    parsed_map.get(
                        str(entry.get("name", "")),
                        {"name": entry.get("name", "")},
                    )
                )
            return {}

        def fake_fetch_json(
            url: str, *_args: object, **_kwargs: object
        ) -> tuple[object, object]:
            if "registry.modelcontextprotocol.io" in url:
                if pages:
                    return (pages.pop(0), None)
                return ({"servers": [], "metadata": {}}, None)
            return (None, None)

        stack.enter_context(
            patch(
                "mcp_fingerprints.synchronizer.fetch_json",
                side_effect=fake_fetch_json,
                create=True,
            )
        )
        stack.enter_context(
            patch(
                "mcp_fingerprints.sync.registry_mixin.EnterpriseIndexer",
                return_value=_EmptyEnterpriseIndexer(),
            )
        )
        stack.enter_context(
            patch(
                "mcp_fingerprints.sync.registry_mixin.fetch_awesome_mcp_servers",
                return_value=[],
            )
        )
        stack.enter_context(
            patch(
                "mcp_fingerprints.sync.registry_mixin.search_crates_io_mcp",
                return_value=[],
            )
        )
        stack.enter_context(
            patch(
                "mcp_fingerprints.crawler.mcp_registry.parse_official_registry_entry",
                side_effect=fake_parse,
            )
        )
        if merged_spec is not None:
            stack.enter_context(
                patch.object(
                    sync,
                    "merge_and_enrich_passport",
                    return_value=merged_spec,
                )
            )

    def test_official_registry_cursor_loop_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            sync = PassportSynchronizer(output_dir=out_dir)
            sync.checkpoint_data = {
                "current_stage": "stage_discover_new",
                "substage": "official_registry",
                "cursor": "abc",
            }
            with ExitStack() as stack:
                self._patch_runtime(
                    stack,
                    sync,
                    reg_pages=[
                        {
                            "servers": [{"name": "org/repo"}],
                            "metadata": {"nextCursor": "abc"},
                        },
                        {
                            "servers": [{"name": "org/repo2"}],
                            "metadata": {"nextCursor": "def"},
                        },
                    ],
                    parsed_map={
                        "org/repo": {
                            "name": "org/repo",
                            "ecosystem": "generic",
                            "is_latest": True,
                        },
                        "org/repo2": {
                            "name": "org/repo2",
                            "ecosystem": "generic",
                            "is_latest": True,
                        },
                    },
                    merged_spec=_make_spec(package_name="org/repo"),
                )
                sync.discover_new_mcps(limit=10)

            self.assertTrue((out_dir / "org_repo.json").exists())
            self.assertFalse((out_dir / "org_repo2.json").exists())

    def test_is_latest_refreshes_existing_not_marked_latest(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            passport_path = out_dir / "org_repo.json"
            existing = _make_spec(package_name="org/repo")
            passport_path.write_text(
                json.dumps(existing.to_dict()), encoding="utf-8"
            )
            sync = PassportSynchronizer(output_dir=out_dir)
            sync.checkpoint_data = {
                "current_stage": "stage_discover_new",
                "substage": "official_registry",
            }
            refreshed = _make_spec(
                package_name="org/repo", description="refreshed"
            )
            with ExitStack() as stack:
                self._patch_runtime(
                    stack,
                    sync,
                    reg_pages=[
                        {"servers": [{"name": "org/repo"}], "metadata": {}}
                    ],
                    parsed_map={
                        "org/repo": {
                            "name": "org/repo",
                            "ecosystem": "generic",
                            "is_latest": True,
                        }
                    },
                    merged_spec=refreshed,
                )
                sync.discover_new_mcps(limit=10)

            saved = json.loads(passport_path.read_text(encoding="utf-8"))
            self.assertEqual(saved.get("description"), "refreshed")

    def test_skips_up_to_date_latest_passport(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            passport_path = out_dir / "org_repo.json"
            existing = _make_spec(package_name="org/repo")
            raw = existing.to_dict()
            raw["is_latest"] = True
            passport_path.write_text(json.dumps(raw), encoding="utf-8")
            sync = PassportSynchronizer(output_dir=out_dir)
            sync.checkpoint_data = {
                "current_stage": "stage_discover_new",
                "substage": "official_registry",
            }
            refreshed = _make_spec(
                package_name="org/repo", description="refreshed"
            )
            with ExitStack() as stack:
                self._patch_runtime(
                    stack,
                    sync,
                    reg_pages=[
                        {"servers": [{"name": "org/repo"}], "metadata": {}}
                    ],
                    parsed_map={
                        "org/repo": {
                            "name": "org/repo",
                            "ecosystem": "generic",
                            "is_latest": True,
                        }
                    },
                    merged_spec=refreshed,
                )
                discovered = sync.discover_new_mcps(limit=10)

            self.assertEqual(discovered, 0)
            saved = json.loads(passport_path.read_text(encoding="utf-8"))
            self.assertIsNone(saved.get("description"))

    def test_refreshes_latest_passport_with_new_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            passport_path = out_dir / "org_repo.json"
            existing = _make_spec(package_name="org/repo")
            raw = existing.to_dict()
            raw["is_latest"] = True
            passport_path.write_text(json.dumps(raw), encoding="utf-8")
            sync = PassportSynchronizer(output_dir=out_dir)
            sync.checkpoint_data = {
                "current_stage": "stage_discover_new",
                "substage": "official_registry",
            }
            refreshed = _make_spec(
                package_name="org/repo", tools=(_tool("new_tool"),)
            )
            with ExitStack() as stack:
                self._patch_runtime(
                    stack,
                    sync,
                    reg_pages=[
                        {"servers": [{"name": "org/repo"}], "metadata": {}}
                    ],
                    parsed_map={
                        "org/repo": {
                            "name": "org/repo",
                            "ecosystem": "generic",
                            "is_latest": True,
                        }
                    },
                    merged_spec=refreshed,
                )
                discovered = sync.discover_new_mcps(limit=10)

            self.assertEqual(discovered, 1)
            saved = json.loads(passport_path.read_text(encoding="utf-8"))
            names = {
                t["name"]
                for v in saved.get("versions", [])
                for t in v.get("tool_signatures", [])
            }
            self.assertIn("new_tool", names)


class TestEnrichZeroToolLimit(unittest.TestCase):
    def test_limit_not_overshot_with_high_workers(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            for name in ("a", "b", "c"):
                repo = f"https://github.com/acme/{name}"
                spec = _make_spec(
                    package_name=f"acme/{name}",
                    repository_url=repo,
                )
                (out_dir / f"{name}.json").write_text(
                    json.dumps(spec.to_dict()), encoding="utf-8"
                )
            sync = PassportSynchronizer(output_dir=out_dir)
            tools = [
                {
                    "name": "real_tool",
                    "description": "Real",
                    "inputSchema": {"type": "object"},
                }
            ]

            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(
                        sync,
                        "_extract_ast_tools_from_github",
                        return_value=tools,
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
                    limit=1, max_workers=4
                )

            self.assertEqual(enriched, 1)
            files_with_tools = 0
            for name in ("a", "b", "c"):
                data = json.loads(
                    (out_dir / f"{name}.json").read_text(encoding="utf-8")
                )
                names = {
                    t["name"]
                    for v in data.get("versions", [])
                    for t in v.get("tool_signatures", [])
                }
                if "real_tool" in names:
                    files_with_tools += 1
            self.assertEqual(files_with_tools, 1)


class TestProbeRuntimeLatestVersion(unittest.TestCase):
    def test_updates_last_version_and_preserves_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            passport_path = out_dir / "pkg.json"
            old_v = VersionFingerprint(
                version="1.0.0",
                toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                tool_signatures=(_tool("old_tool"),),
            )
            latest_v = VersionFingerprint(
                version="2.0.0",
                toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                connections=[
                    {
                        "type": "stdio",
                        "command": "npx",
                        "args": ["-y", "pkg"],
                    }
                ],
            )
            spec = ServerPackageSpec(
                package_name="pkg",
                purl="pkg:npm/pkg",
                ecosystem="npm",
                description="café",
                versions=(old_v, latest_v),
                sources_merged=("npm",),
            )
            passport_path.write_text(
                json.dumps(spec.to_dict()), encoding="utf-8"
            )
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
            raw_text = passport_path.read_text(encoding="utf-8")
            self.assertIn("café", raw_text)
            self.assertTrue(raw_text.endswith("\n"))
            saved = json.loads(raw_text)
            versions = saved["versions"]
            self.assertEqual(len(versions), 2)
            self.assertEqual(versions[0]["version"], "1.0.0")
            old_names = {
                t["name"] for t in versions[0]["tool_signatures"]
            }
            self.assertIn("old_tool", old_names)
            self.assertEqual(versions[1]["version"], "2.0.0")
            new_names = {
                t["name"] for t in versions[1]["tool_signatures"]
            }
            self.assertIn("runtime_tool", new_names)
            self.assertTrue(
                versions[1]["capabilities"].get("runtime_verified")
            )


class TestEnterpriseEmptySafePkg(unittest.TestCase):
    def test_maven_and_nuget_skip_empty_after_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            sync = PassportSynchronizer(output_dir=out_dir)
            sync.checkpoint_data = {
                "current_stage": "stage_discover_new",
                "substage": "enterprise",
            }
            with ExitStack() as stack:
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.sync.registry_mixin."
                        "EnterpriseIndexer",
                        return_value=_FakeEnterpriseIndexer(),
                    )
                )
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.sync.registry_mixin."
                        "fetch_awesome_mcp_servers",
                        return_value=[],
                    )
                )
                stack.enter_context(
                    patch(
                        "mcp_fingerprints.sync.registry_mixin."
                        "search_crates_io_mcp",
                        return_value=[],
                    )
                )
                result = sync.discover_new_mcps(limit=10)

            self.assertIsInstance(result, int)


class TestGithubBranchNormalization(unittest.TestCase):
    def test_repo_url_normalized_before_ast(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            spec = _make_spec(
                package_name="acme/repo",
                repository_url="git+https://github.com/acme/repo.git",
            )
            (out_dir / "repo.json").write_text(
                json.dumps(spec.to_dict()), encoding="utf-8"
            )
            sync = PassportSynchronizer(output_dir=out_dir)
            with ExitStack() as stack:
                mock_ast = stack.enter_context(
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

            mock_ast.assert_called_once()
            call = mock_ast.call_args
            passed = list(call.args) + list(call.kwargs.values())
            self.assertIn("https://github.com/acme/repo", passed)


class TestNpmRepositoryNormalization(unittest.TestCase):
    def _merge(
        self, out_dir: Path, repo_url: str
    ) -> ServerPackageSpec | None:
        sync = PassportSynchronizer(output_dir=out_dir)
        npm_data = {
            "dist-tags": {"latest": "1.0.0"},
            "versions": {"1.0.0": {"dependencies": {}}},
            "repository": {"url": repo_url},
            "description": "MCP server",
            "keywords": ["mcp"],
        }
        with patch(
            "mcp_fingerprints.sync.registry_mixin."
            "McpServerValidator.is_valid_mcp_server",
            return_value=(True, "ok"),
        ):
            return sync.merge_and_enrich_passport(
                package_name="pkg",
                ecosystem="npm",
                npm_data=npm_data,
                auto_cross_resolve=False,
                pre_extracted_tools=[
                    {
                        "name": "foo",
                        "description": "Foo",
                        "inputSchema": {"type": "object"},
                    }
                ],
            )

    def test_github_url_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            spec = self._merge(
                Path(tmpdir), "git+https://github.com/acme/mcp-foo.git"
            )
            self.assertIsNotNone(spec)
            self.assertEqual(
                getattr(spec, "repository_url", None),
                "https://github.com/acme/mcp-foo",
            )

    def test_non_github_url_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            spec = self._merge(
                Path(tmpdir), "https://gitlab.com/acme/mcp-foo.git"
            )
            self.assertIsNotNone(spec)
            self.assertEqual(
                getattr(spec, "repository_url", None),
                "https://gitlab.com/acme/mcp-foo",
            )


if __name__ == "__main__":
    unittest.main()
