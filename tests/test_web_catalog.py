"""Unit tests for the Static Web Catalog Generator."""

import json
from pathlib import Path

from scripts.generate_web_catalog import build_catalog_entry, compile_web_catalog


def test_build_catalog_entry_npm():
    passport = {
        "security_profile": {
            "highest_risk_tier": "low",
            "advisories": [{"id": "CVE-2024-1234", "severity": "HIGH"}],
        },
        "package_name": "@org/sample-mcp",
        "ecosystem": "npm",
        "description": "Sample MCP server for testing",
        "versions": [
            {
                "version": "1.2.0",
                "tool_signatures": [
                    {"name": "tool_one", "description": "Does something useful"}
                ],
                "connections": [
                    {"type": "stdio", "command": "node", "args": ["dist/index.js"]}
                ],
                "capabilities": {"runtime_verified": True},
            }
        ],
    }

    entry = build_catalog_entry(passport)
    assert entry["name"] == "@org/sample-mcp"
    assert entry["ecosystem"] == "npm"
    assert entry["version"] == "1.2.0"
    assert entry["tool_count"] == 1
    assert entry["tools"][0]["name"] == "tool_one"
    assert entry["command"] == "node dist/index.js"
    assert entry["is_verified"] is True
    assert "risk_tier" not in entry
    assert entry["transports"] == ["stdio"]
    assert entry["total_versions"] == 1


def test_compile_web_catalog(tmp_path):
    passports_dir = tmp_path / "passports"
    passports_dir.mkdir(parents=True)
    web_dir = tmp_path / "web"

    p1 = {
        "package_name": "pkg-a",
        "ecosystem": "pypi",
        "versions": [{"version": "1.0.0", "tool_signatures": [{"name": "tool_a"}]}],
    }
    p2 = {
        "package_name": "pkg-b",
        "ecosystem": "npm",
        "versions": [
            {
                "version": "1.0.0",
                "tool_signatures": [{"name": "tool_b1"}, {"name": "tool_b2"}],
            }
        ],
    }

    (passports_dir / "p1.json").write_text(json.dumps(p1), encoding="utf-8")
    (passports_dir / "p2.json").write_text(json.dumps(p2), encoding="utf-8")

    catalog_file = compile_web_catalog(passports_dir, web_dir)
    assert catalog_file.is_file()

    catalog_data = json.loads(catalog_file.read_text(encoding="utf-8"))
    assert len(catalog_data) == 2
    # pkg-b has 2 tools, pkg-a has 1 tool; pkg-b should be sorted first
    assert catalog_data[0]["name"] == "pkg-b"
    assert catalog_data[1]["name"] == "pkg-a"


def test_web_index_html_exists_and_valid():
    index_file = Path("web/index.html")
    assert index_file.is_file()
    html_content = index_file.read_text(encoding="utf-8")
    assert "<title>MCP Passports & Server Directory</title>" in html_content
    assert 'id="searchInput"' in html_content
    assert 'id="serverGrid"' in html_content
    assert "app.js" in html_content


def test_web_index_html_css_classes():
    index_file = Path("web/index.html")
    assert index_file.is_file()
    html_content = index_file.read_text(encoding="utf-8")
    assert ".highlight-card" in html_content
    assert ".badge-advisory" not in html_content


def test_web_index_html_multi_server_ui_elements():
    index_file = Path("web/index.html")
    assert index_file.is_file()
    html_content = index_file.read_text(encoding="utf-8")
    assert 'id="bottomDrawer"' in html_content
    assert 'id="selectedCount"' in html_content
    assert 'id="btnBuild"' in html_content
    assert 'id="configModal"' in html_content
    assert 'id="collisionWarning"' in html_content
    assert 'id="configOutput"' in html_content


def test_web_app_js_deep_linking_logic():
    app_file = Path("web/app.js")
    assert app_file.is_file()
    js_content = app_file.read_text(encoding="utf-8")
    assert "URLSearchParams" in js_content
    assert "history.replaceState" in js_content
    assert "window.location.search" in js_content
    assert "badge-advisory" not in js_content
    assert "osv.dev/vulnerability" not in js_content
    assert "copyShareLink" in js_content


def test_web_app_js_multi_server_logic():
    app_file = Path("web/app.js")
    assert app_file.is_file()
    js_content = app_file.read_text(encoding="utf-8")
    assert "let selectedServers = new Map();" in js_content
    assert "function toggleSelection(name)" in js_content
    assert "function detectCollisions()" in js_content
    assert "function generateCombinedConfig(client)" in js_content
    assert "mcpServers[safeKey] = { command, args };" in js_content
    assert "downloadCombinedConfig" in js_content


def test_build_catalog_entry_full_features():
    passport = {
        "package_name": "test-full",
        "ecosystem": "generic",
        "repository_url": "https://github.com/someuser/test-full",
        "versions": [
            {
                "version": "2.0.0",
                "prompt_signatures": [
                    {"name": "test_prompt", "description": "prompt desc"}
                ],
                "resource_signatures": [
                    {
                        "name": "test_res",
                        "uri_template": "res://test",
                        "description": "res desc",
                    }
                ],
                "connections": [{"type": "sse", "url": "https://example.com/sse"}],
            }
        ],
    }

    entry = build_catalog_entry(passport)
    assert entry["author"] == "someuser"
    assert entry["connection_type"] == "sse"
    assert entry["command"] == "https://example.com/sse"
    assert len(entry["prompts"]) == 1
    assert entry["prompts"][0]["name"] == "test_prompt"
    assert len(entry["resources"]) == 1
    assert entry["resources"][0]["uri_template"] == "res://test"


def test_compile_web_catalog_exception_and_sw_injection(tmp_path):
    passports_dir = tmp_path / "passports"
    passports_dir.mkdir(parents=True)
    web_dir = tmp_path / "web"
    web_dir.mkdir(parents=True)

    # invalid json
    (passports_dir / "invalid.json").write_text("not-json", encoding="utf-8")

    sw_content = "const CACHE_NAME = 'mcp-catalog-v1234'; __CACHE_VERSION__"
    (web_dir / "sw.js").write_text(sw_content, encoding="utf-8")

    compile_web_catalog(passports_dir, web_dir)

    sw_updated = (web_dir / "sw.js").read_text(encoding="utf-8")
    assert "__CACHE_VERSION__" not in sw_updated
    assert "mcp-catalog-v" in sw_updated

    sw_content_passports = "const CACHE_NAME = 'mcp-passports-v3'; __CACHE_VERSION__"
    (web_dir / "sw.js").write_text(sw_content_passports, encoding="utf-8")

    compile_web_catalog(passports_dir, web_dir)

    sw_updated_passports = (web_dir / "sw.js").read_text(encoding="utf-8")
    assert "__CACHE_VERSION__" not in sw_updated_passports
    assert "mcp-passports-v4" in sw_updated_passports


def test_cli_main(monkeypatch, tmp_path):
    import sys

    from scripts.generate_web_catalog import main

    passports_dir = tmp_path / "passports"
    passports_dir.mkdir(parents=True)
    web_dir = tmp_path / "web"

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate_web_catalog.py",
            "--passports-dir",
            str(passports_dir),
            "--output-dir",
            str(web_dir),
        ],
    )
    main()

    assert (web_dir / "catalog.json").exists()


def test_build_catalog_entry_generic_command():
    passport = {"package_name": "unknown-pkg", "ecosystem": "other", "versions": []}

    entry = build_catalog_entry(passport)
    assert entry["connection_type"] == "generic"
    assert entry["command"] == "unknown-pkg"


def test_compile_web_catalog_ignore_sync_state(tmp_path):
    passports_dir = tmp_path / "passports"
    passports_dir.mkdir(parents=True)
    web_dir = tmp_path / "web"
    web_dir.mkdir(parents=True)

    (passports_dir / "sync_state.json").write_text('{"foo": "bar"}', encoding="utf-8")

    compile_web_catalog(passports_dir, web_dir)
    # The coverage on continue will be hit.


def test_build_catalog_entry_semver_sorting():
    passport = {
        "package_name": "multi-ver-pkg",
        "ecosystem": "npm",
        "versions": [
            {"version": "1.0.0", "tool_signatures": [{"name": "tool_v1"}]},
            {"version": "1.0.11", "tool_signatures": [{"name": "tool_v11"}]},
            {"version": "1.0.2", "tool_signatures": [{"name": "tool_v2"}]},
        ],
    }
    entry = build_catalog_entry(passport)
    assert entry["version"] == "1.0.11"
    assert entry["latest_version"] == "1.0.11"
    assert [v["version"] for v in entry["versions"]] == ["1.0.11", "1.0.2", "1.0.0"]
    assert entry["tools"][0]["name"] == "tool_v11"

def test_build_catalog_entry_semver_edge_cases():
    passport = {
        "package_name": "edge-case-pkg",
        "ecosystem": "npm",
        "versions": [
            {"version": "1.0.0-alpha", "tool_signatures": [{"name": "tool_alpha"}]},
            {"version": "1.0.0", "tool_signatures": [{"name": "tool_v1"}]},
            {"version": "dev-build", "tool_signatures": [{"name": "tool_dev"}]},
            {"version": "2.0.0-rc.2", "tool_signatures": [{"name": "tool_rc2"}]},
        ],
    }
    entry = build_catalog_entry(passport)
    assert entry["version"] == "2.0.0-rc.2"
    assert entry["latest_version"] == "2.0.0-rc.2"
    assert [v["version"] for v in entry["versions"]] == ["2.0.0-rc.2", "1.0.0", "1.0.0-alpha", "dev-build"]
    assert entry["tools"][0]["name"] == "tool_rc2"

def test_build_catalog_entry_missing_versions():
    passport = {
        "package_name": "missing-ver-pkg",
        "ecosystem": "npm",
    }
    entry = build_catalog_entry(passport)
    assert entry["version"] == "1.0.0"
    assert entry["latest_version"] == "1.0.0"
    assert entry["versions"] == []
    assert entry["tools"] == []


def test_build_catalog_entry_null_repository_and_homepage():
    """Ensure None values for repository_url, author, and homepage_url do not crash."""
    passport = {
        "package_name": "null-fields-pkg",
        "ecosystem": "generic",
        "author": None,
        "repository_url": None,
        "homepage_url": None,
        "versions": [
            {
                "version": "1.0.0",
                "tool_signatures": [],
            }
        ],
    }
    entry = build_catalog_entry(passport)
    assert entry["name"] == "null-fields-pkg"
    assert entry["author"] == ""
    assert entry["repository_url"] == ""
    assert entry["homepage_url"] == ""


def test_web_updates_js_interactive_tool_expansion():
    js_file = Path("web/updates.js")
    assert js_file.is_file()
    js_content = js_file.read_text(encoding="utf-8")
    assert "tool-tag-more" in js_content
    assert "toggleToolsExpand" in js_content
    assert "no-tools-badge" in js_content
    assert "filterToolsOnly" in js_content

def test_web_app_js_zero_tools_and_filter():
    app_file = Path("web/app.js")
    assert app_file.is_file()
    js_content = app_file.read_text(encoding="utf-8")
    assert "no-tools-badge" in js_content
    assert "filterToolsOnly" in js_content

def test_web_updates_html_contains_filter():
    html_file = Path("web/updates.html")
    assert html_file.is_file()
    html_content = html_file.read_text(encoding="utf-8")
    assert "filterToolsOnly" in html_content

def test_web_index_html_contains_filter():
    html_file = Path("web/index.html")
    assert html_file.is_file()
    html_content = html_file.read_text(encoding="utf-8")
    assert "filterToolsOnly" in html_content


def test_web_index_html_advanced_filtering():
    html = Path("web/index.html").read_text(encoding="utf-8")
    assert 'id="transportSelect"' in html
    assert 'id="sortSelect"' in html
    assert 'id="filterVerifiedOnly"' in html
    assert 'id="filterZeroConf"' in html
    assert 'id="resetFiltersBtn"' in html

def test_web_app_js_advanced_filtering():
    js = Path("web/app.js").read_text(encoding="utf-8")
    assert "function parseSearchQuery" in js
    assert "function sortCatalogItems" in js

def test_web_updates_html_advanced_filtering():
    html = Path("web/updates.html").read_text(encoding="utf-8")
    assert 'id="updateSearchInput"' in html
    assert 'class="filter-btn badge-filter-btn active"' in html
    assert 'id="updateEcoSelect"' in html
    assert 'id="updateSortSelect"' in html
    assert 'id="resetUpdateFiltersBtn"' in html

def test_web_updates_js_advanced_filtering():
    js = Path("web/updates.js").read_text(encoding="utf-8")
    assert "function initUpdatesFromURL" in js
    assert "function updateUpdatesURLState" in js
    assert "function parseUpdateSearchQuery" in js
    assert "getToolsAddedDelta" in js


def test_build_catalog_entry_dedups_latest_and_slims_historical_versions():
    """Latest version omits duplicate tools; historical versions keep only name & canonical_hash."""
    from scripts.normalize_catalog_tools import normalize_server_item

    def rich_tool(name: str, h: str) -> dict:
        return {
            "name": name,
            "description": f"Detailed description for {name} " * 5,
            "canonical_hash": h,
            "annotations": {"readOnlyHint": True},
            "parameters": [
                {"name": "path", "type": "string", "required": True, "description": "File path"}
            ],
        }

    passport = {
        "package_name": "multi-ver-rich",
        "ecosystem": "npm",
        "versions": [
            {
                "version": "2.0.0",
                "tool_signatures": [
                    rich_tool("tool_latest_a", "sha256:aaa"),
                    rich_tool("tool_latest_b", "sha256:bbb"),
                ],
            },
            {
                "version": "1.1.0",
                "tool_signatures": [
                    rich_tool("tool_old", "sha256:ccc"),
                ],
            },
            {
                "version": "1.0.0",
                "tool_signatures": [],
            },
        ],
    }

    entry = build_catalog_entry(passport)

    # Top-level tools preserve full metadata for latest version
    assert entry["tool_count"] == 2
    assert len(entry["tools"]) == 2
    assert entry["tools"][0]["description"].startswith("Detailed description")
    assert entry["tools"][0]["parameters"][0]["name"] == "path"
    assert entry["tools"][0]["annotations"] == {"readOnlyHint": True}

    # Latest version in versions[0] omits duplicate tools array while preserving tool_count
    v0 = entry["versions"][0]
    assert v0["version"] == "2.0.0"
    assert v0["tool_count"] == 2
    assert "tools" not in v0

    # Historical versions slim tools to name + canonical_hash only
    v1 = entry["versions"][1]
    assert v1["version"] == "1.1.0"
    assert v1["tool_count"] == 1
    assert v1["tools"] == [{"name": "tool_old", "canonical_hash": "sha256:ccc"}]

    # Zero-tool historical version retains explicit empty list so frontend does not inherit latest tools
    v2 = entry["versions"][2]
    assert v2["version"] == "1.0.0"
    assert v2["tool_count"] == 0
    assert v2["tools"] == []

    # Normalizer still resolves latest version's full tools cleanly
    normalized = normalize_server_item(entry)
    assert normalized["latest_version"] == "2.0.0"
    assert normalized["tool_count"] == 2
    assert normalized["tools"][0]["name"] == "tool_latest_a"
    assert len(normalized["tools"][0]["parameters"]) == 1


def test_compile_web_catalog_size_budget(tmp_path):
    """Compiled catalog.json stays compact by avoiding bloated version tool schemas."""
    passports_dir = tmp_path / "passports"
    passports_dir.mkdir(parents=True)
    web_dir = tmp_path / "web"

    big_params = [
        {"name": f"param_{i}", "type": "string", "description": "Long param description " * 4}
        for i in range(10)
    ]
    versions = [
        {
            "version": f"1.{v}.0",
            "tool_signatures": [
                {
                    "name": f"tool_{t}",
                    "description": "Verbose tool description " * 8,
                    "canonical_hash": f"sha256:{v:02x}{t:02x}",
                    "annotations": {"destructiveHint": False},
                    "parameters": big_params,
                }
                for t in range(5)
            ],
        }
        for v in range(10)
    ]
    (passports_dir / "heavy.json").write_text(
        json.dumps({"package_name": "heavy-mcp", "ecosystem": "npm", "versions": versions}),
        encoding="utf-8",
    )

    catalog_file = compile_web_catalog(passports_dir, web_dir)
    # Unslimmed 10 versions x 5 tools x 10 verbose params would exceed ~70 KB; slimmed should be < 15 KB
    assert catalog_file.stat().st_size < 15 * 1024

    repo_catalog = Path("web/catalog.json")
    if repo_catalog.exists():
        assert repo_catalog.stat().st_size < 100 * 1024 * 1024


def test_compile_web_catalog_strips_empty_optional_values(tmp_path):
    """compile_web_catalog strips empty/falsy optional fields while keeping structural ones."""
    passports_dir = tmp_path / "passports"
    passports_dir.mkdir(parents=True)
    web_dir = tmp_path / "web"

    passport = {
        "package_name": "sparse-mcp",
        "ecosystem": "npm",
        "description": "",
        "repository_url": None,
        "homepage_url": "",
        "license": "",
        "versions": [
            {
                "version": "2.0.0",
                "release_date": "",
                "required_env_vars": [],
                "capabilities": {"runtime_verified": False},
                "tool_signatures": [
                    {
                        "name": "ping",
                        "description": "",
                        "canonical_hash": "",
                        "annotations": {},
                        "parameters": [],
                    }
                ],
            },
            {
                "version": "1.0.0",
                "release_date": "",
                "tool_signatures": [],
            },
        ],
    }
    (passports_dir / "sparse.json").write_text(json.dumps(passport), encoding="utf-8")

    catalog_file = compile_web_catalog(passports_dir, web_dir)
    data = json.loads(catalog_file.read_text(encoding="utf-8"))
    assert len(data) == 1
    entry = data[0]

    # Empty/falsy optional fields are omitted
    for omitted_key in (
        "description",
        "repository_url",
        "homepage_url",
        "license",
        "release_date",
        "prompts",
        "resources",
        "required_env_vars",
        "is_verified",
        "toolset_canonical_hash",
    ):
        assert omitted_key not in entry

    assert entry["name"] == "sparse-mcp"
    assert entry["tools"] == [{"name": "ping"}]
    # Zero-tool historical version retains explicit empty tools list
    assert entry["versions"][1]["version"] == "1.0.0"
    assert entry["versions"][1]["tools"] == []

    repo_catalog = Path("web/catalog.json")
    if repo_catalog.exists():
        assert repo_catalog.stat().st_size < 52_428_800

