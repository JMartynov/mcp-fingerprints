"""Regression tests for Batch 2 registry mixin fixes (issue #1613)."""

from __future__ import annotations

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


def _tool(name: str) -> ToolContractSignature:
    return ToolContractSignature(
        name=name,
        description=name,
        canonical_hash=EMPTY_TOOLSET_HASH,
    )


def _generic_spec(
    package_name: str,
    versions: tuple[VersionFingerprint, ...],
) -> ServerPackageSpec:
    return ServerPackageSpec(
        package_name=package_name,
        purl=f"pkg:generic/{package_name.replace('/', '%2F')}",
        ecosystem="generic",
        repository_url=f"https://github.com/{package_name}",
        sources_merged=("official_registry",),
        versions=versions,
    )


class TestOfficialRegistryVersionPreservation(unittest.TestCase):
    def _merge(
        self,
        out_dir: Path,
        existing: ServerPackageSpec,
        official: dict[str, object],
    ) -> ServerPackageSpec | None:
        sync = PassportSynchronizer(output_dir=out_dir)
        with patch(
            "mcp_fingerprints.sync.registry_mixin."
            "McpServerValidator.is_valid_mcp_server",
            return_value=(True, "ok"),
        ):
            return sync.merge_and_enrich_passport(
                package_name=existing.package_name,
                ecosystem=existing.ecosystem,
                official_registry_data=official,
                existing_spec=existing,
                auto_cross_resolve=False,
            )

    def test_preserves_historical_versions_and_appends_new(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            old_v = VersionFingerprint(
                version="0.9.0",
                toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                tool_signatures=(_tool("old_tool"),),
            )
            prior_v = VersionFingerprint(
                version="1.0.0",
                toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                tool_signatures=(_tool("prior_tool"),),
            )
            existing = _generic_spec("acme/repo", (old_v, prior_v))
            official = {
                "name": "acme/repo",
                "server": {"version": "2.0.0", "description": "desc"},
            }
            merged = self._merge(Path(tmpdir), existing, official)

            self.assertIsNotNone(merged)
            assert merged is not None
            version_map = {v.version: v for v in merged.versions}
            self.assertEqual(set(version_map), {"0.9.0", "1.0.0", "2.0.0"})
            self.assertIn(
                "old_tool",
                {t.name for t in version_map["0.9.0"].tool_signatures},
            )
            self.assertIn(
                "prior_tool",
                {t.name for t in version_map["1.0.0"].tool_signatures},
            )

    def test_replaces_matching_registry_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            old_v = VersionFingerprint(
                version="1.0.0",
                toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                tool_signatures=(_tool("old_tool"),),
            )
            stale_v = VersionFingerprint(
                version="2.0.0",
                toolset_canonical_hash=EMPTY_TOOLSET_HASH,
                tool_signatures=(_tool("prior_2"),),
                capabilities={"legacy_marker": True},
            )
            existing = _generic_spec("acme/repo", (old_v, stale_v))
            official = {
                "name": "acme/repo",
                "server": {
                    "version": "2.0.0",
                    "description": "desc",
                    "remotes": [
                        {
                            "type": "streamable-http",
                            "url": "https://example.com/mcp",
                        }
                    ],
                },
            }
            merged = self._merge(Path(tmpdir), existing, official)

            self.assertIsNotNone(merged)
            assert merged is not None
            self.assertEqual(len(merged.versions), 2)
            self.assertEqual(merged.versions[0].version, "1.0.0")
            self.assertIn(
                "old_tool",
                {t.name for t in merged.versions[0].tool_signatures},
            )
            latest = merged.versions[1]
            self.assertEqual(latest.version, "2.0.0")
            self.assertNotIn("legacy_marker", latest.capabilities)
            self.assertTrue(
                any(
                    c.get("deploymentUrl") == "https://example.com/mcp"
                    for c in latest.connections
                )
            )


class _BadEnterpriseIndexer:
    def discover_maven(self) -> list[dict[str, object]]:
        return [
            {
                "name": "..",
                "ecosystem": "maven",
                "purl": "pkg:maven/dots",
                "version": "1.0.0",
                "description": "desc",
            }
        ]

    def discover_nuget(self) -> list[dict[str, object]]:
        return [
            {
                "name": "___",
                "ecosystem": "nuget",
                "purl": "pkg:nuget/underscores",
                "version": "1.0.0",
                "description": "desc",
                "repository_url": None,
            }
        ]


class TestEnterpriseSafePkgStrip(unittest.TestCase):
    def test_skips_empty_safe_pkg_after_strip(self) -> None:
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
                        return_value=_BadEnterpriseIndexer(),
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

            self.assertEqual(result, 0)
            self.assertEqual(list(out_dir.rglob("*maven*")), [])
            self.assertEqual(list(out_dir.rglob("*nuget*")), [])


class TestNpmBugsGuard(unittest.TestCase):
    def _merge(
        self, out_dir: Path, bugs: object
    ) -> ServerPackageSpec | None:
        sync = PassportSynchronizer(output_dir=out_dir)
        npm_data = {
            "dist-tags": {"latest": "1.0.0"},
            "versions": {"1.0.0": {"dependencies": {}}},
            "description": "MCP server",
            "keywords": ["mcp"],
            "bugs": bugs,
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

    def test_bugs_none_does_not_raise(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            spec = self._merge(Path(tmpdir), None)
            self.assertIsNotNone(spec)

    def test_bugs_string_does_not_raise(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            spec = self._merge(
                Path(tmpdir), "https://example.com/issues"
            )
            self.assertIsNotNone(spec)


if __name__ == "__main__":
    unittest.main()
