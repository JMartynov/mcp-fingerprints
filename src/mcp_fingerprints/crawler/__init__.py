"""Ecosystem crawler and signature generator for extracting fingerprints from MCP toolsets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion
from packaging.version import parse as parse_version

from mcp_fingerprints.canonicalizer import (
    build_version_fingerprint,
)
from mcp_fingerprints.models import (
    ServerPackageSpec,
    VersionFingerprint,
)


class FingerprintGenerator:
    """Utilities for generating, building, and persisting structural MCP fingerprints."""

    @classmethod
    def generate_server_spec(
        cls,
        package_name: str,
        ecosystem: str,
        purl: str,
        version: str,
        tools: list[dict[str, Any]],
        prompts: list[dict[str, Any]] | None = None,
        resources: list[dict[str, Any]] | None = None,
        repository_url: str | None = None,
        description: str | None = None,
        release_date: str | None = None,
    ) -> ServerPackageSpec:
        """Create a ServerPackageSpec with an initial version fingerprint."""
        ver_fp = build_version_fingerprint(
            version=version,
            tools=tools,
            prompts=prompts,
            resources=resources,
            release_date=release_date,
        )
        return ServerPackageSpec(
            package_name=package_name,
            purl=purl,
            ecosystem=ecosystem,
            repository_url=repository_url,
            description=description,
            versions=(ver_fp,),
        )

    @classmethod
    def add_version_to_spec(
        cls,
        existing_spec: ServerPackageSpec,
        version: str,
        tools: list[dict[str, Any]],
        prompts: list[dict[str, Any]] | None = None,
        resources: list[dict[str, Any]] | None = None,
        release_date: str | None = None,
    ) -> ServerPackageSpec:
        """Append or update a version fingerprint within an existing package specification."""
        ver_fp = build_version_fingerprint(
            version=version,
            tools=tools,
            prompts=prompts,
            resources=resources,
            release_date=release_date,
        )
        # Filter out existing version if present
        updated_versions: list[VersionFingerprint] = [
            v for v in existing_spec.versions if v.version != version
        ]
        updated_versions.append(ver_fp)
        # Sort versions using semver with lexical fallback for non-PEP440 tags
        def _ver_key(v: VersionFingerprint) -> tuple[int, Any]:
            try:
                return (1, parse_version(v.version))
            except InvalidVersion:
                return (0, v.version)

        return ServerPackageSpec(
            package_name=existing_spec.package_name,
            purl=existing_spec.purl,
            ecosystem=existing_spec.ecosystem,
            display_name=existing_spec.display_name,
            description=existing_spec.description,
            author=existing_spec.author,
            repository_url=existing_spec.repository_url,
            homepage_url=existing_spec.homepage_url,
            license=existing_spec.license,
            keywords=existing_spec.keywords,
            aliases=existing_spec.aliases,
            sources_merged=existing_spec.sources_merged,
            dist_tags=existing_spec.dist_tags,
            versions=tuple(sorted(updated_versions, key=_ver_key)),
            transport=existing_spec.transport,
            remote_endpoint=existing_spec.remote_endpoint,
            auth_type=existing_spec.auth_type,
            headers_schema=existing_spec.headers_schema,
            commit_sha=existing_spec.commit_sha,
            sigstore=existing_spec.sigstore,
        )

    @classmethod
    def save_spec_to_file(cls, spec: ServerPackageSpec, output_path: str | Path) -> None:
        """Serialize and write a ServerPackageSpec to formatted JSON file."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        data = spec.to_dict()
        target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
from .crates_io import get_mcp_crates, query_crates_io
from .docker_hub import extract_docker_stdio_args
from .docker_mcp_registry import (
    fetch_docker_mcp_registry_servers,
    parse_docker_server_yaml,
)
from .maven_central import EnterpriseIndexer
from .mcp_registry import fetch_official_registry_servers, parse_official_registry_entry
from .pkg_go_dev import search_pkg_go_dev

__all__ = [
    "EnterpriseIndexer",
    "FingerprintGenerator",
    "extract_docker_stdio_args",
    "fetch_docker_mcp_registry_servers",
    "fetch_official_registry_servers",
    "get_mcp_crates",
    "parse_docker_server_yaml",
    "parse_official_registry_entry",
    "query_crates_io",
    "search_pkg_go_dev",
]

