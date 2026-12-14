"""Data models for the Full-Fidelity MCP Structural Fingerprint & Passport Knowledge Base."""

from __future__ import annotations

import re as _re
from dataclasses import dataclass, field, replace
from typing import Any, Literal

TransportType = Literal["stdio", "sse", "streamable-http", "websocket"]

SIGSTORE_PROVENANCE_KEYS = (
    "rekor_log_index",
    "rekor_log_id",
    "integrated_time",
    "certificate_san",
    "certificate_issuer",
    "bundle_sha256",
)


def normalize_purl(purl: str) -> str:
    """Normalize a package URL (purl) deterministically and idempotently."""
    if not isinstance(purl, str):
        return purl
    p = purl.strip()
    if not p.lower().startswith("pkg:"):
        return p
    rest = p[4:]
    if "/" not in rest:
        return "pkg:" + rest.lower() if rest else p
    ptype, remainder = rest.split("/", 1)
    ptype = ptype.lower()

    subpath = ""
    if "#" in remainder:
        remainder, subpath = remainder.split("#", 1)
        subpath = "#" + subpath

    qualifiers = ""
    if "?" in remainder:
        remainder, qualifiers = remainder.split("?", 1)
        qualifiers = "?" + qualifiers

    if remainder.startswith("@"):
        idx = remainder.find("@", 1)
    else:
        idx = remainder.find("@")
    if idx != -1:
        path = remainder[:idx]
        version = remainder[idx:]
    else:
        path = remainder
        version = ""

    if ptype == "npm":
        path = path.replace("%40", "@").replace("%2F", "/").replace("%2f", "/")
        path = path.lower()
    elif ptype == "pypi":
        path = path.replace("%40", "@").replace("%2F", "/").replace("%2f", "/")
        path = path.lower()
        path = _re.sub(r"[-_.]+", "-", path)
    else:
        path = _re.sub(r"/{2,}", "/", path).strip("/")

    return f"pkg:{ptype}/{path}{version}{qualifiers}{subpath}"


@dataclass(frozen=True)
class ParameterMetadata:
    """Rich parameter metadata for a tool argument."""

    name: str
    type: str
    description: str | None = None
    required: bool = False
    default: Any = None
    enum: tuple[Any, ...] | None = None
    format: str | None = None
    items_type: str | None = None
    nested_properties: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "description": self.description,
            "required": self.required,
            "default": self.default,
            "enum": list(self.enum) if self.enum is not None else None,
            "format": self.format,
            "items_type": self.items_type,
            "nested_properties": self.nested_properties,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ParameterMetadata:
        raw_enum = data.get("enum")
        enum_val = tuple(raw_enum) if isinstance(raw_enum, (list, tuple)) else None
        return cls(
            name=str(data.get("name", "")),
            type=str(data.get("type", "string")),
            description=data.get("description"),
            required=bool(data.get("required", False)),
            default=data.get("default"),
            enum=enum_val,
            format=data.get("format"),
            items_type=data.get("items_type"),
            nested_properties=data.get("nested_properties"),
        )


@dataclass(frozen=True)
class ToolContractSignature:
    """Structural signature of a single MCP tool contract with full JSON Schema fidelity."""

    name: str
    canonical_hash: str
    description: str = ""
    is_mutating: bool = False
    property_keys: tuple[str, ...] = ()
    required_keys: tuple[str, ...] = ()
    parameter_types: dict[str, str] = field(default_factory=dict)
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] | None = None
    description_hash: str | None = None
    parameters: tuple[ParameterMetadata, ...] = ()
    annotations: dict[str, bool] = field(default_factory=dict)
    canonicalizer_version: str = "1.x"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "canonical_hash": self.canonical_hash,
            "description": self.description,
            "is_mutating": self.is_mutating,
            "property_keys": list(self.property_keys),
            "required_keys": list(self.required_keys),
            "parameter_types": self.parameter_types,
            "inputSchema": self.input_schema,
            "outputSchema": self.output_schema,
            "description_hash": self.description_hash,
            "parameters": [p.to_dict() for p in self.parameters],
            "annotations": self.annotations,
            "canonicalizer_version": self.canonicalizer_version,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ToolContractSignature:
        if not isinstance(data, dict):
            data = {}
        property_keys = data.get("property_keys")
        if not isinstance(property_keys, (list, tuple)):
            property_keys = ()
        else:
            property_keys = tuple(str(k) for k in property_keys)

        required_keys = data.get("required_keys")
        if not isinstance(required_keys, (list, tuple)):
            required_keys = ()
        else:
            required_keys = tuple(str(k) for k in required_keys)

        parameter_types = data.get("parameter_types")
        if not isinstance(parameter_types, dict):
            parameter_types = {}

        input_schema = data.get("inputSchema")
        if not isinstance(input_schema, dict):
            input_schema = {}

        output_schema = data.get("outputSchema")
        if not isinstance(output_schema, dict):
            output_schema = None

        raw_params = data.get("parameters")
        parameters: list[ParameterMetadata] = []
        if isinstance(raw_params, (list, tuple)) and len(raw_params) > 0:
            for p in raw_params:
                if isinstance(p, ParameterMetadata):
                    parameters.append(p)
                elif isinstance(p, dict):
                    parameters.append(ParameterMetadata.from_dict(p))
        elif isinstance(input_schema.get("properties"), dict):
            props = input_schema["properties"]
            for k in sorted(props.keys()):
                v = props[k]
                if isinstance(v, dict):
                    raw_enum = v.get("enum")
                    enum_tuple = tuple(raw_enum) if isinstance(raw_enum, (list, tuple)) else None
                    items_type = v.get("items", {}).get("type") if isinstance(v.get("items"), dict) else None
                    nested_properties = v.get("properties") if isinstance(v.get("properties"), dict) else None
                    parameters.append(
                        ParameterMetadata(
                            name=str(k),
                            type=str(v.get("type", "string")),
                            description=v.get("description"),
                            required=k in required_keys,
                            default=v.get("default"),
                            enum=enum_tuple,
                            format=v.get("format"),
                            items_type=items_type,
                            nested_properties=nested_properties,
                        )
                    )

        raw_annotations = data.get("annotations")
        annotations: dict[str, bool] = {}
        if isinstance(raw_annotations, dict):
            for ak, av in raw_annotations.items():
                annotations[str(ak)] = bool(av)

        return cls(
            name=str(data.get("name", "")),
            canonical_hash=str(data.get("canonical_hash", "")),
            description=str(data.get("description", "") or ""),
            is_mutating=bool(data.get("is_mutating", False)),
            property_keys=property_keys,
            required_keys=required_keys,
            parameter_types=parameter_types,
            input_schema=input_schema,
            output_schema=output_schema,
            description_hash=data.get("description_hash"),
            parameters=tuple(parameters),
            annotations=annotations,
            canonicalizer_version=str(data.get("canonicalizer_version") or "1.x"),
        )



_TOOL_SIG_KEY_ALIASES = (
    "tool_signatures",
    "toolSignatures",
    "tool_contracts",
    "toolContracts",
    "tool_sigs",
    "toolSigs",
    "tool_definitions",
    "toolDefinitions",
    "tools",
    "signatures",
    "contracts",
    "functions",
)

_TOOL_SIG_EXCLUDED_KEYS = frozenset(
    {
        "prompt_signatures",
        "promptSignatures",
        "resource_signatures",
        "resourceSignatures",
        "capabilities",
        "dependencies",
        "connections",
        "headers_schema",
        "headersSchema",
        "versions",
        "keywords",
        "aliases",
        "sources_merged",
        "dist_tags",
    }
)


def _looks_like_tool_signature(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    if not any(k in item for k in ("name", "tool_name", "toolName")):
        return False
    return any(
        k in item
        for k in (
            "canonical_hash",
            "canonicalHash",
            "description_hash",
            "descriptionHash",
            "inputSchema",
            "input_schema",
            "description",
            "parameters",
            "property_keys",
        )
    )


def _deep_find_tool_signatures(node: Any) -> Any:
    """Breadth-first search a nested structure for a container that holds tool signatures."""
    from collections import deque

    queue: deque[tuple[Any, int]] = deque([(node, 0)])
    seen: set[int] = set()
    loose: Any = None
    while queue:
        cur, depth = queue.popleft()
        if depth > 8 or id(cur) in seen:
            continue
        seen.add(id(cur))
        if isinstance(cur, (list, tuple)) and len(cur) > 0:
            dicts = [x for x in cur if isinstance(x, dict)]
            if dicts:
                if all(_looks_like_tool_signature(x) for x in dicts):
                    return cur
                if loose is None and all(
                    isinstance(x, dict)
                    and any(k in x for k in ("name", "tool_name", "toolName"))
                    for x in dicts
                ):
                    loose = cur
        if isinstance(cur, dict):
            for key in _TOOL_SIG_KEY_ALIASES:
                val = cur.get(key)
                if isinstance(val, (list, tuple)) and len(val) > 0:
                    dicts = [x for x in val if isinstance(x, dict)]
                    if dicts and all(_looks_like_tool_signature(x) for x in dicts):
                        return val
                elif isinstance(val, dict) and len(val) > 0:
                    vals = list(val.values())
                    if all(_looks_like_tool_signature(v) for v in vals):
                        return val
            for k, v in cur.items():
                if str(k) in _TOOL_SIG_EXCLUDED_KEYS:
                    continue
                if isinstance(v, (dict, list, tuple)):
                    queue.append((v, depth + 1))
        elif isinstance(cur, (list, tuple)):
            for item in cur:
                if isinstance(item, (dict, list, tuple)):
                    queue.append((item, depth + 1))
    return loose


def _extract_raw_tool_signatures(data: dict[str, Any]) -> Any:
    """Locate the raw tool-signature payload on a version dict (supports legacy key aliases)."""
    for key in _TOOL_SIG_KEY_ALIASES:
        candidate = data.get(key)
        if isinstance(candidate, (list, tuple, dict)) and len(candidate) > 0:
            return candidate
    for wrapper_key in ("signature", "fingerprint", "meta", "metadata"):
        nested = data.get(wrapper_key)
        if isinstance(nested, dict):
            for key in _TOOL_SIG_KEY_ALIASES:
                candidate = nested.get(key)
                if isinstance(candidate, (list, tuple, dict)) and len(candidate) > 0:
                    return candidate
    deep = _deep_find_tool_signatures(data)
    if deep is not None:
        return deep
    raw = data.get("tool_signatures")
    return raw if raw is not None else ()


def _coerce_tool_signatures(raw: Any) -> tuple[ToolContractSignature, ...]:
    """Convert raw signature entries (dicts, ToolContractSignature, or raw tool defs) to signatures."""
    if isinstance(raw, dict):
        raw = [
            {"name": str(k), **(v if isinstance(v, dict) else {})}
            for k, v in raw.items()
        ]
    if not isinstance(raw, (list, tuple)):
        return ()
    sigs: list[ToolContractSignature] = []
    for item in raw:
        if isinstance(item, ToolContractSignature):
            sigs.append(item)
        elif isinstance(item, dict):
            has_raw_schema = any(
                key in item for key in ("inputSchema", "input_schema", "parameters")
            )
            if "canonical_hash" in item or not has_raw_schema:
                sigs.append(ToolContractSignature.from_dict(item))
            else:
                try:
                    from mcp_fingerprints.canonicalizer import (
                        LEGACY_CANONICALIZER_VERSION,
                        extract_tool_signature,
                    )

                    sigs.append(
                        extract_tool_signature(
                            item,
                            canonicalizer_version=LEGACY_CANONICALIZER_VERSION,
                        )
                    )
                except (KeyError, TypeError, ValueError):
                    sigs.append(ToolContractSignature.from_dict(item))
        elif isinstance(item, str) and item.strip():
            sigs.append(ToolContractSignature(name=item.strip(), canonical_hash=""))
    return tuple(sigs)


@dataclass(frozen=True)
class PromptSignature:
    """Structural signature of an MCP prompt template."""

    name: str
    description: str = ""
    argument_keys: tuple[str, ...] = ()
    required_arguments: tuple[str, ...] = ()
    arguments_schema: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "argument_keys": list(self.argument_keys),
            "required_arguments": list(self.required_arguments),
            "arguments": self.arguments_schema,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PromptSignature:
        args_schema = data.get("arguments") or data.get("parameters") or data.get("args") or []
        arg_keys = list(data.get("argument_keys", ()))
        req_args = list(data.get("required_arguments", ()))
        if not arg_keys and isinstance(args_schema, list):
            for a in args_schema:
                if isinstance(a, dict) and "name" in a:
                    arg_keys.append(str(a["name"]))
                    if a.get("required"):
                        req_args.append(str(a["name"]))
                elif isinstance(a, str):
                    arg_keys.append(a)
        return cls(
            name=str(data.get("name", "")),
            description=data.get("description", ""),
            argument_keys=tuple(arg_keys),
            required_arguments=tuple(req_args),
            arguments_schema=args_schema if isinstance(args_schema, list) else [],
        )


@dataclass(frozen=True)
class ResourceSignature:
    """Structural signature of an exposed MCP resource."""

    uri_template: str
    name: str | None = None
    description: str = ""
    mime_type: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "uri_template": self.uri_template,
            "name": self.name,
            "description": self.description,
            "mime_type": self.mime_type,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ResourceSignature:
        return cls(
            uri_template=data.get("uri_template")
            or data.get("uriTemplate")
            or data.get("uri")
            or "",
            name=data.get("name"),
            description=data.get("description", ""),
            mime_type=data.get("mime_type") or data.get("mimeType"),
        )


@dataclass(frozen=True)
class VersionFingerprint:
    """Fingerprint signature for a specific version release of an MCP server."""

    version: str
    toolset_canonical_hash: str
    tool_signatures: tuple[ToolContractSignature, ...] = ()
    prompt_signatures: tuple[PromptSignature, ...] = ()
    resource_signatures: tuple[ResourceSignature, ...] = ()
    release_date: str | None = None
    dependencies: dict[str, str] = field(default_factory=dict)
    connections: list[dict[str, Any]] = field(default_factory=list)
    capabilities: dict[str, bool] = field(default_factory=dict)
    transport: TransportType = "stdio"
    remote_endpoint: str | None = None
    auth_type: Literal["none", "bearer", "api-key", "oauth2"] = "none"
    headers_schema: dict[str, str] = field(default_factory=dict)
    required_env_vars: tuple[str, ...] = ()
    commit_sha: str | None = None
    sigstore: dict[str, Any] | None = None
    canonicalizer_version: str = "1.x"
    toolset_description_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "toolset_canonical_hash": self.toolset_canonical_hash,
            "release_date": self.release_date,
            "dependencies": self.dependencies,
            "connections": self.connections,
            "capabilities": self.capabilities,
            "transport": self.transport,
            "remote_endpoint": self.remote_endpoint,
            "auth_type": self.auth_type,
            "headers_schema": self.headers_schema,
            "required_env_vars": list(self.required_env_vars),
            "commit_sha": self.commit_sha,
            "sigstore": self.sigstore,
            "canonicalizer_version": self.canonicalizer_version,
            "toolset_description_hash": self.toolset_description_hash,
            "tool_signatures": [t.to_dict() for t in self.tool_signatures],
            "prompt_signatures": [p.to_dict() for p in self.prompt_signatures],
            "resource_signatures": [r.to_dict() for r in self.resource_signatures],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> VersionFingerprint:
        raw_env = data.get("required_env_vars", ())
        if isinstance(raw_env, (list, tuple)):
            env_vars = tuple(str(e) for e in raw_env)
        else:
            env_vars = ()
        raw_commit = data.get("commit_sha")
        commit_sha = str(raw_commit) if raw_commit is not None else None
        raw_sigstore = data.get("sigstore")
        sigstore = dict(raw_sigstore) if isinstance(raw_sigstore, dict) else None
        return cls(
            version=data["version"],
            toolset_canonical_hash=data["toolset_canonical_hash"],
            release_date=data.get("release_date"),
            dependencies=data.get("dependencies", {}),
            connections=data.get("connections", []),
            capabilities=data.get("capabilities", {}),
            transport=data.get("transport", "stdio"),
            remote_endpoint=data.get("remote_endpoint"),
            auth_type=data.get("auth_type", "none"),
            headers_schema=data.get("headers_schema", {}),
            required_env_vars=env_vars,
            commit_sha=commit_sha,
            sigstore=sigstore,
            canonicalizer_version=str(data.get("canonicalizer_version") or "1.x"),
            toolset_description_hash=data.get("toolset_description_hash"),
            tool_signatures=_coerce_tool_signatures(
                _extract_raw_tool_signatures(data)
            ),
            prompt_signatures=tuple(
                PromptSignature.from_dict(p) for p in data.get("prompt_signatures", ())
            ),
            resource_signatures=tuple(
                ResourceSignature.from_dict(r) for r in data.get("resource_signatures", ())
            ),
        )


@dataclass(frozen=True)
class ServerPackageSpec:
    """Catalog specification of an MCP server package and all its known version fingerprints.

    Note: Pure structural model without mutable external issue metadata.
    """

    package_name: str
    purl: str
    ecosystem: str
    display_name: str | None = None
    description: str | None = None
    author: str | None = None
    repository_url: str | None = None
    homepage_url: str | None = None
    license: str | None = None
    keywords: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    sources_merged: tuple[str, ...] = ()
    dist_tags: dict[str, str] = field(default_factory=dict)
    versions: tuple[VersionFingerprint, ...] = ()
    transport: TransportType = "stdio"
    remote_endpoint: str | None = None
    auth_type: Literal["none", "bearer", "api-key", "oauth2"] = "none"
    headers_schema: dict[str, str] = field(default_factory=dict)
    commit_sha: str | None = None
    sigstore: dict[str, Any] | None = None

    @property
    def normalized_purl(self) -> str:
        return normalize_purl(self.purl)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passport_schema_version": "1.1.0",
            "package_name": self.package_name,
            "purl": self.purl,
            "ecosystem": self.ecosystem,
            "display_name": self.display_name,
            "description": self.description,
            "author": self.author,
            "repository_url": self.repository_url,
            "homepage_url": self.homepage_url,
            "license": self.license,
            "keywords": list(self.keywords),
            "aliases": list(self.aliases),
            "sources_merged": list(self.sources_merged),
            "dist_tags": self.dist_tags,
            "versions": [v.to_dict() for v in self.versions],
            "transport": self.transport,
            "remote_endpoint": self.remote_endpoint,
            "auth_type": self.auth_type,
            "headers_schema": self.headers_schema,
            "commit_sha": self.commit_sha,
            "sigstore": self.sigstore,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ServerPackageSpec:
        raw_commit = data.get("commit_sha")
        commit_sha = str(raw_commit) if raw_commit is not None else None
        raw_sigstore = data.get("sigstore")
        sigstore = dict(raw_sigstore) if isinstance(raw_sigstore, dict) else None

        raw_versions = tuple(
            VersionFingerprint.from_dict(v) for v in data.get("versions", ())
        )
        package_level_tool_sigs = _coerce_tool_signatures(
            _extract_raw_tool_signatures(
                {k: v for k, v in data.items() if k != "versions"}
            )
        )
        if package_level_tool_sigs:
            raw_versions = tuple(
                v
                if v.tool_signatures
                else replace(v, tool_signatures=package_level_tool_sigs)
                for v in raw_versions
            )
        return cls(
            package_name=data["package_name"],
            purl=data["purl"],
            ecosystem=data["ecosystem"],
            display_name=data.get("display_name"),
            description=data.get("description"),
            author=data.get("author"),
            repository_url=data.get("repository_url"),
            homepage_url=data.get("homepage_url"),
            license=data.get("license"),
            keywords=tuple(data.get("keywords", ())),
            aliases=tuple(data.get("aliases", ())),
            sources_merged=tuple(data.get("sources_merged", ())),
            dist_tags=data.get("dist_tags", {}),
            versions=raw_versions,
            transport=data.get("transport", "stdio"),
            remote_endpoint=data.get("remote_endpoint"),
            auth_type=data.get("auth_type", "none"),
            headers_schema=data.get("headers_schema", {}),
            commit_sha=commit_sha,
            sigstore=sigstore,
        )


VersionEntry = VersionFingerprint


@dataclass
class FingerprintMatchResult:
    """Outcome of evaluating observed tools against the fingerprint knowledge base."""

    matched: bool
    package_name: str | None = None
    purl: str | None = None
    matched_version: str | None = None
    confidence_score: float = 0.0
    match_layer: str = "NONE"  # LAYER_1_EXACT, LAYER_2_TOPOLOGY, LAYER_3_CAPABILITY, NONE
    layer1_exact_match: bool = False
    layer2_topology_score: float = 0.0
    layer3_capability_score: float = 0.0
    matched_tool_count: int = 0
    total_observed_tools: int = 0
    unmatched_observed_tools: list[str] = field(default_factory=list)
    missing_expected_tools: list[str] = field(default_factory=list)
    matched_canonicalizer_version: str = "1.x"
    description_drift_tools: list[str] = field(default_factory=list)
    schema_drift_tools: list[str] = field(default_factory=list)
    trust_source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "matched": self.matched,
            "package_name": self.package_name,
            "purl": self.purl,
            "matched_version": self.matched_version,
            "confidence_score": round(self.confidence_score, 4),
            "match_layer": self.match_layer,
            "layer1_exact_match": self.layer1_exact_match,
            "layer2_topology_score": round(self.layer2_topology_score, 4),
            "layer3_capability_score": round(self.layer3_capability_score, 4),
            "matched_tool_count": self.matched_tool_count,
            "total_observed_tools": self.total_observed_tools,
            "unmatched_observed_tools": self.unmatched_observed_tools,
            "missing_expected_tools": self.missing_expected_tools,
            "matched_canonicalizer_version": self.matched_canonicalizer_version,
            "description_drift_tools": self.description_drift_tools,
            "schema_drift_tools": self.schema_drift_tools,
            "trust_source": self.trust_source,
        }
