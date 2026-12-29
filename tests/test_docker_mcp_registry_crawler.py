"""ATDD contract tests for the docker/mcp-registry crawler and YAML parser."""

from __future__ import annotations

import unittest
from collections.abc import Callable

from mcp_fingerprints.crawler.docker_mcp_registry import (
    fetch_docker_mcp_registry_servers,
    parse_docker_server_yaml,
)

GRAFANA_REPO_URL = "https://github.com/grafana/mcp-grafana"

SAMPLE_SERVER_YAML = """
name: grafana
image: mcp/grafana
source:
  project: "https://github.com/grafana/mcp-grafana"
  commit: "abc123def"
about:
  title: "Grafana"
  description: "Grafana MCP server"
meta:
  category: "monitoring"
config:
  env:
    - name: "GRAFANA_URL"
  secrets:
    - name: "GRAFANA_API_KEY"
"""


def _make_fetcher(requested_urls: list[str]) -> Callable[[str], object]:
    tree_payload = {
        "tree": [
            {"path": "README.md", "type": "blob"},
            {"path": "servers/grafana/server.yaml", "type": "blob"},
            {"path": "servers/grafana/tools.json", "type": "blob"},
            {"path": "servers/github/server.yaml", "type": "blob"},
        ]
    }

    def fetcher(url: str) -> object:
        requested_urls.append(url)
        if "git/trees/main" in url:
            return tree_payload
        if url.endswith("servers/grafana/server.yaml"):
            return SAMPLE_SERVER_YAML
        if url.endswith("servers/github/server.yaml"):
            return SAMPLE_SERVER_YAML.replace("grafana", "github")
        raise RuntimeError(f"unexpected url: {url}")

    return fetcher


class TestParseDockerServerYaml(unittest.TestCase):
    """Tests for parsing docker/mcp-registry server.yaml documents."""

    def test_parse_realistic_server_yaml(self) -> None:
        parsed = parse_docker_server_yaml(SAMPLE_SERVER_YAML, server_name="grafana")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["name"], "grafana")
        self.assertEqual(parsed["image"], "mcp/grafana")
        self.assertEqual(parsed["repository_url"], GRAFANA_REPO_URL)
        self.assertEqual(parsed["commit"], "abc123def")
        self.assertEqual(parsed["title"], "Grafana")
        self.assertEqual(parsed["description"], "Grafana MCP server")
        self.assertEqual(parsed["category"], "monitoring")
        env_vars = set(parsed["required_env_vars"])
        self.assertIn("GRAFANA_URL", env_vars)
        self.assertIn("GRAFANA_API_KEY", env_vars)

    def test_empty_yaml_returns_none(self) -> None:
        self.assertIsNone(parse_docker_server_yaml("", server_name="grafana"))

    def test_invalid_yaml_returns_none(self) -> None:
        self.assertIsNone(parse_docker_server_yaml(":::\n\t[", server_name="grafana"))

    def test_non_mapping_yaml_returns_none(self) -> None:
        self.assertIsNone(
            parse_docker_server_yaml("- just\n- a\n- list\n", server_name="grafana")
        )

    def test_null_sections_are_tolerated(self) -> None:
        yaml_text = """
name: grafana
image: mcp/grafana
source: null
about: null
meta: null
config: null
"""
        parsed = parse_docker_server_yaml(yaml_text, server_name="grafana")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["name"], "grafana")
        self.assertEqual(parsed["image"], "mcp/grafana")
        self.assertIsNone(parsed["repository_url"])
        self.assertEqual(parsed["required_env_vars"], [])


class TestFetchDockerMcpRegistryServers(unittest.TestCase):
    """Tests for enumerating docker/mcp-registry servers via GitHub tree API."""

    def test_filters_to_server_yaml_entries(self) -> None:
        requested: list[str] = []
        fetcher = _make_fetcher(requested)
        servers = fetch_docker_mcp_registry_servers(limit=10, fetcher=fetcher)
        self.assertIsInstance(servers, list)
        names = {server["name"] for server in servers}
        self.assertIn("grafana", names)
        self.assertIn("github", names)
        server_yaml_urls = [u for u in requested if u.endswith("server.yaml")]
        self.assertEqual(len(server_yaml_urls), len(servers))

    def test_limit_is_enforced(self) -> None:
        requested: list[str] = []
        fetcher = _make_fetcher(requested)
        servers = fetch_docker_mcp_registry_servers(limit=1, fetcher=fetcher)
        self.assertEqual(len(servers), 1)

    def test_network_failure_returns_empty_list(self) -> None:
        def failing_fetcher(_url: str) -> object:
            raise RuntimeError("network down")

        result = fetch_docker_mcp_registry_servers(limit=10, fetcher=failing_fetcher)
        self.assertEqual(result, [])

    def test_non_positive_limit_returns_empty(self) -> None:
        requested: list[str] = []
        fetcher = _make_fetcher(requested)
        self.assertEqual(
            fetch_docker_mcp_registry_servers(limit=0, fetcher=fetcher), []
        )
        self.assertEqual(
            fetch_docker_mcp_registry_servers(limit=-3, fetcher=fetcher), []
        )
        self.assertEqual(requested, [])


if __name__ == "__main__":
    unittest.main()
