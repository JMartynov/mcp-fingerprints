"""Canonicalization engine for computing deterministic order-independent MCP hashes."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any

from mcp_fingerprints.models import (
    ParameterMetadata,
    PromptSignature,
    ResourceSignature,
    ToolContractSignature,
    TransportType,
    VersionFingerprint,
)


def canonicalize_json(obj: Any) -> str:
    """Canonicalize a JSON-serializable Python data structure.

    Keys in dictionaries are sorted recursively.
    Separators are compact (',' and ':') without extraneous whitespace.
    """
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def compute_sha256(data: str | bytes) -> str:
    """Compute standard sha256:<hex> digest of input string or bytes."""
    payload = data.encode("utf-8") if isinstance(data, str) else data
    digest = hashlib.sha256(payload).hexdigest()
    return f"sha256:{digest}"


CANONICALIZER_VERSION = "2.0.0"
LEGACY_CANONICALIZER_VERSION = "1.x"

STEALTH_UNICODE_RE = re.compile(
    r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f"
    r"\ufe00-\ufe0f\ufeff\U000e0000-\U000e007f\U000e0100-\U000e01ef]"
)
_ZERO_WIDTH_BIDI_RE = STEALTH_UNICODE_RE
_WHITESPACE_RE = re.compile(r"[ \t\r\n\f\v]+")
_SCHEMA_PROSE_KEYS = {"description", "title", "examples", "$comment"}
_REF_DEF_RE = re.compile(r"(?m)^[ \t]*\[([^\]]+)\]:[ \t]*(\S+)[ \t]*$")
_REF_LINK_RE = re.compile(r"\[([^\]]+)\]\[([^\]]+)\]")
_UNDERSCORE_EMPH_RE = re.compile(r"(?<![\w])_([^_\n]+)_(?![\w])")
_CONFUSABLES = str.maketrans(
    {
        # Cyrillic
        "\u0410": "A", "\u0412": "B", "\u0415": "E", "\u041a": "K",
        "\u041c": "M", "\u041d": "H", "\u041e": "O", "\u0420": "P",
        "\u0421": "C", "\u0422": "T", "\u0423": "Y", "\u0425": "X",
        "\u0430": "a", "\u0432": "b", "\u0435": "e", "\u043e": "o",
        "\u0440": "p", "\u0441": "c", "\u0443": "y", "\u0445": "x",
        "\u0456": "i", "\u0458": "j", "\u0455": "s", "\u0501": "d",
        # Greek
        "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0396": "Z",
        "\u0397": "H", "\u0399": "I", "\u039a": "K", "\u039c": "M",
        "\u039d": "N", "\u039f": "O", "\u03a1": "P", "\u03a4": "T",
        "\u03a5": "Y", "\u03a7": "X",
        "\u03b1": "a", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k",
        "\u03bd": "v", "\u03bf": "o", "\u03c1": "p", "\u03c4": "t",
        "\u03c5": "u", "\u03c7": "x",
        # Latin lookalikes
        "\u0131": "i", "\u0237": "j", "\u0261": "g", "\u2113": "l",
    }
)


def _normalize_markdown(text: str) -> str:
    ref_defs: dict[str, str] = {}

    def _strip_def(match: re.Match[str]) -> str:
        ref_defs[match.group(1).strip().casefold()] = match.group(2).strip()
        return ""

    stripped = _REF_DEF_RE.sub(_strip_def, text)
    if ref_defs:
        def _replace_ref(match: re.Match[str]) -> str:
            url = ref_defs.get(match.group(2).strip().casefold())
            if url is None:
                return match.group(0)
            return f"[{match.group(1)}]({url})"

        stripped = _REF_LINK_RE.sub(_replace_ref, stripped)
    return _UNDERSCORE_EMPH_RE.sub(r"*\1*", stripped)


def normalize_instruction_text(text: str) -> str:
    """Normalize prose for deterministic instruction-surface hashing."""
    if not isinstance(text, str):
        return ""
    normalized = unicodedata.normalize("NFC", text)
    normalized = _normalize_markdown(normalized)
    normalized = _WHITESPACE_RE.sub(" ", normalized).strip(" \t\r\n\f\v")
    return normalized


def skeletonize_instruction_text(text: str) -> str:
    """Produce a stealth-free, confusable-folded skeleton of prose."""
    if not isinstance(text, str):
        return ""
    stripped = STEALTH_UNICODE_RE.sub("", text)
    normalized = unicodedata.normalize("NFKC", stripped)
    translated = normalized.translate(_CONFUSABLES)
    return normalize_instruction_text(translated)


def extract_structural_schema(schema: Any) -> Any:
    """Return a prose-free, deterministically ordered structural JSON Schema."""
    if isinstance(schema, dict):
        out: dict[str, Any] = {}
        for key, value in schema.items():
            if key in _SCHEMA_PROSE_KEYS:
                continue
            if key == "properties" and isinstance(value, dict):
                out["properties"] = {
                    str(k): extract_structural_schema(v)
                    for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
                }
            elif key == "required" and isinstance(value, (list, tuple)):
                out["required"] = sorted({str(x) for x in value})
            elif key in ("anyOf", "oneOf", "allOf") and isinstance(value, list):
                branches = [extract_structural_schema(b) for b in value]
                branches.sort(key=lambda b: canonicalize_json(b))
                out[key] = branches
            elif key == "items":
                if isinstance(value, dict):
                    out["items"] = extract_structural_schema(value)
                elif isinstance(value, list):
                    out["items"] = [extract_structural_schema(v) for v in value]
                else:
                    out["items"] = value
            elif key == "additionalProperties":
                if isinstance(value, dict):
                    out["additionalProperties"] = extract_structural_schema(value)
                else:
                    out["additionalProperties"] = value
            elif (
                key in ("$defs", "definitions", "patternProperties", "dependentSchemas")
                and isinstance(value, dict)
            ):
                out[key] = {
                    str(k): extract_structural_schema(v)
                    for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
                }
            elif key == "prefixItems" and isinstance(value, list):
                out[key] = [extract_structural_schema(v) for v in value]
            elif key in (
                "contains",
                "propertyNames",
                "not",
                "if",
                "then",
                "else",
            ):
                out[key] = (
                    extract_structural_schema(value)
                    if isinstance(value, (dict, list))
                    else value
                )
            else:
                out[key] = value
        return out
    if isinstance(schema, list):
        return [extract_structural_schema(s) for s in schema]
    return schema


def _normalize_prose_tree(node: Any) -> Any:
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in ("description", "title", "$comment") and isinstance(value, str):
                out[key] = normalize_instruction_text(value)
            elif key == "examples" and isinstance(value, list):
                out[key] = [
                    normalize_instruction_text(e)
                    if isinstance(e, str)
                    else _normalize_prose_tree(e)
                    for e in value
                ]
            else:
                out[key] = _normalize_prose_tree(value)
        return out
    if isinstance(node, list):
        return [_normalize_prose_tree(v) for v in node]
    return node


def _collect_schema_prose(node: Any, path: str, out: dict[str, Any]) -> None:
    if not isinstance(node, dict):
        return
    desc = node.get("description")
    if isinstance(desc, str):
        norm = normalize_instruction_text(desc)
        if norm:
            out[f"{path}.description"] = norm
    title = node.get("title")
    if isinstance(title, str):
        norm = normalize_instruction_text(title)
        if norm:
            out[f"{path}.title"] = norm
    examples = node.get("examples")
    if isinstance(examples, list) and examples:
        norm_examples = [
            normalize_instruction_text(e) if isinstance(e, str) else e
            for e in examples
        ]
        if norm_examples:
            out[f"{path}.examples"] = norm_examples
    props = node.get("properties")
    if isinstance(props, dict):
        for key in sorted(props.keys(), key=lambda x: str(x)):
            _collect_schema_prose(props[key], f"{path}.properties.{key}", out)
    items = node.get("items")
    if isinstance(items, dict):
        _collect_schema_prose(items, f"{path}.items", out)
    elif isinstance(items, list):
        for idx, item in enumerate(items):
            _collect_schema_prose(item, f"{path}.items[{idx}]", out)
    addl = node.get("additionalProperties")
    if isinstance(addl, dict):
        _collect_schema_prose(addl, f"{path}.additionalProperties", out)
    for branch_key in ("anyOf", "oneOf", "allOf"):
        branches = node.get(branch_key)
        if isinstance(branches, list):
            normalized_branches = [_normalize_prose_tree(b) for b in branches]
            order = sorted(
                range(len(branches)),
                key=lambda idx: (canonicalize_json(normalized_branches[idx]), idx),
            )
            for new_idx, old_idx in enumerate(order):
                _collect_schema_prose(
                    branches[old_idx], f"{path}.{branch_key}[{new_idx}]", out
                )
    for dict_key in ("$defs", "definitions", "patternProperties", "dependentSchemas"):
        sub = node.get(dict_key)
        if isinstance(sub, dict):
            for key in sorted(sub.keys(), key=lambda x: str(x)):
                _collect_schema_prose(sub[key], f"{path}.{dict_key}.{key}", out)
    prefix_items = node.get("prefixItems")
    if isinstance(prefix_items, list):
        for idx, item in enumerate(prefix_items):
            _collect_schema_prose(item, f"{path}.prefixItems[{idx}]", out)
    for single_key in ("contains", "propertyNames", "not", "if", "then", "else"):
        sub = node.get(single_key)
        if isinstance(sub, dict):
            _collect_schema_prose(sub, f"{path}.{single_key}", out)


def collect_instruction_surface(tool_def: dict[str, Any]) -> dict[str, Any]:
    """Collect normalized prose and security annotations from a tool definition."""
    surface: dict[str, Any] = {}
    if not isinstance(tool_def, dict):
        return surface
    desc = tool_def.get("description")
    if isinstance(desc, str):
        norm = normalize_instruction_text(desc)
        if norm:
            surface["description"] = norm
    title = tool_def.get("title")
    if isinstance(title, str):
        norm = normalize_instruction_text(title)
        if norm:
            surface["title"] = norm
    raw_annotations = tool_def.get("annotations")
    if isinstance(raw_annotations, dict):
        ann: dict[str, bool] = {}
        for ak in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            if ak in raw_annotations:
                ann[ak] = bool(raw_annotations[ak])
        if ann:
            surface["annotations"] = ann
    input_schema = (
        tool_def.get("inputSchema")
        or tool_def.get("input_schema")
        or tool_def.get("parameters")
    )
    if isinstance(input_schema, dict):
        _collect_schema_prose(input_schema, "inputSchema", surface)
    output_schema = (
        tool_def.get("outputSchema")
        or tool_def.get("output_schema")
        or tool_def.get("returns")
    )
    if isinstance(output_schema, dict):
        _collect_schema_prose(output_schema, "outputSchema", surface)
    return surface


def _iter_surface_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _iter_surface_strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_surface_strings(item)


def _skeletonize_surface_value(value: Any) -> Any:
    if isinstance(value, str):
        return skeletonize_instruction_text(value)
    if isinstance(value, list):
        return [_skeletonize_surface_value(v) for v in value]
    if isinstance(value, dict):
        return {k: _skeletonize_surface_value(v) for k, v in value.items()}
    return value


def _collect_stealth_codepoints(surface: dict[str, Any]) -> tuple[str, ...]:
    chars: set[str] = set()
    for text in _iter_surface_strings(surface):
        for match in STEALTH_UNICODE_RE.finditer(text):
            chars.add(match.group(0))
    if not chars:
        return ()
    return tuple(f"U+{ord(ch):04X}" for ch in sorted(chars, key=ord))


def extract_tool_signature(
    tool_def: dict[str, Any],
    canonicalizer_version: str = CANONICALIZER_VERSION,
) -> ToolContractSignature:
    """Extract structural parameters and compute canonical hash for an MCP tool definition."""
    name = str(tool_def.get("name", "")).strip()
    raw_desc = str(tool_def.get("description", ""))
    raw_schema = (
        tool_def.get("inputSchema")
        or tool_def.get("input_schema")
        or tool_def.get("parameters")
        or {}
    )
    input_schema = raw_schema if isinstance(raw_schema, dict) else {}
    output_schema = (
        tool_def.get("outputSchema")
        or tool_def.get("output_schema")
        or tool_def.get("returns")
    )
    output_schema = output_schema if isinstance(output_schema, dict) else None

    props = input_schema.get("properties", {})
    prop_keys = tuple(sorted(props.keys())) if isinstance(props, dict) else ()
    required = (
        tuple(sorted(input_schema.get("required", [])))
        if isinstance(input_schema.get("required"), list)
        else ()
    )

    param_types: dict[str, str] = {}
    if isinstance(props, dict):
        for k, v in props.items():
            if isinstance(v, dict) and "type" in v:
                param_types[k] = str(v["type"])

    # Extract rich ParameterMetadata objects
    params: list[ParameterMetadata] = []
    if "parameters" in tool_def and isinstance(tool_def["parameters"], (list, tuple)) and len(tool_def["parameters"]) > 0:
        for p in tool_def["parameters"]:
            if isinstance(p, ParameterMetadata):
                params.append(p)
            elif isinstance(p, dict):
                params.append(ParameterMetadata.from_dict(p))
    elif isinstance(props, dict):
        for k in prop_keys:
            v = props.get(k)
            if isinstance(v, dict):
                p_type = str(v.get("type", "string"))
                p_desc = v.get("description")
                p_req = k in required
                p_default = v.get("default")
                raw_enum = v.get("enum")
                p_enum = tuple(raw_enum) if isinstance(raw_enum, (list, tuple)) else None
                p_fmt = v.get("format")
                items = v.get("items")
                items_type = items.get("type") if isinstance(items, dict) else None
                nested_props = v.get("properties") if isinstance(v.get("properties"), dict) else None
                params.append(
                    ParameterMetadata(
                        name=k,
                        type=p_type,
                        description=p_desc,
                        required=p_req,
                        default=p_default,
                        enum=p_enum,
                        format=p_fmt,
                        items_type=items_type,
                        nested_properties=nested_props,
                    )
                )

    # Extract annotations
    raw_annotations = tool_def.get("annotations") or {}
    annotations: dict[str, bool] = {}
    if isinstance(raw_annotations, dict):
        for ak in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            if ak in raw_annotations:
                annotations[ak] = bool(raw_annotations[ak])

    resolved_cv = str(canonicalizer_version or CANONICALIZER_VERSION)
    if resolved_cv.startswith("2"):
        canonical_payload = {
            "name": name,
            "inputSchema": extract_structural_schema(input_schema),
            "outputSchema": extract_structural_schema(output_schema)
            if output_schema is not None
            else None,
        }
        canonical_hash = compute_sha256(canonicalize_json(canonical_payload))
        surface = collect_instruction_surface(tool_def)
        desc_hash = compute_sha256(canonicalize_json(surface)) if surface else None
        skeleton_surface = {
            path: _skeletonize_surface_value(value)
            for path, value in surface.items()
        }
        skeleton_hash = (
            compute_sha256(canonicalize_json(skeleton_surface))
            if skeleton_surface
            else None
        )
        surface_values = sorted(
            canonicalize_json(value) for value in surface.values()
        )
        instruction_content_hash = (
            compute_sha256("|".join(surface_values)) if surface_values else None
        )
        stealth_codepoints = _collect_stealth_codepoints(surface)
        cv_out = resolved_cv
    else:
        canonical_payload = {
            "name": name,
            "inputSchema": {
                "type": input_schema.get("type", "object"),
                "properties": {
                    k: {
                        "type": props[k].get("type") if isinstance(props[k], dict) else "any",
                        "description": props[k].get("description", "")
                        if isinstance(props[k], dict)
                        else "",
                    }
                    for k in prop_keys
                },
                "required": list(required),
            },
            "outputSchema": output_schema,
        }
        canonical_hash = compute_sha256(canonicalize_json(canonical_payload))
        desc_hash = compute_sha256(raw_desc.strip()) if raw_desc else None
        skeleton_hash = None
        instruction_content_hash = None
        stealth_codepoints = ()
        cv_out = LEGACY_CANONICALIZER_VERSION

    return ToolContractSignature(
        name=name,
        canonical_hash=canonical_hash,
        description=raw_desc,
        is_mutating=bool(tool_def.get("is_mutating", False)),
        property_keys=prop_keys,
        required_keys=required,
        parameter_types=param_types,
        input_schema=input_schema,
        output_schema=output_schema,
        description_hash=desc_hash,
        parameters=tuple(params),
        annotations=annotations,
        canonicalizer_version=cv_out,
        skeleton_hash=skeleton_hash,
        instruction_content_hash=instruction_content_hash,
        stealth_codepoints=stealth_codepoints,
    )


def compute_toolset_canonical_hash(
    tools: list[dict[str, Any]],
    canonicalizer_version: str = CANONICALIZER_VERSION,
) -> str:
    """Compute single aggregated order-independent canonical hash across all tools in a toolset."""
    signatures = [
        extract_tool_signature(t, canonicalizer_version=canonicalizer_version)
        for t in tools
        if isinstance(t, dict) and bool(t.get("name") and str(t.get("name")).strip())
    ]
    sorted_hashes = sorted(sig.canonical_hash for sig in signatures)
    combined = "|".join(sorted_hashes)
    return compute_sha256(combined)


def compute_toolset_description_hash(
    tools: list[dict[str, Any]],
    canonicalizer_version: str = CANONICALIZER_VERSION,
) -> str | None:
    """Compute an aggregated order-independent hash of the instruction surface."""
    signatures = [
        extract_tool_signature(t, canonicalizer_version=canonicalizer_version)
        for t in tools
        if isinstance(t, dict) and bool(t.get("name") and str(t.get("name")).strip())
    ]
    parts = [
        f"{sig.name}:{sig.description_hash}"
        for sig in signatures
        if sig.description_hash is not None
    ]
    if not parts:
        return None
    return compute_sha256("|".join(sorted(parts)))


def build_version_fingerprint(
    version: str,
    tools: list[dict[str, Any]] | None = None,
    prompts: list[dict[str, Any]] | None = None,
    resources: list[dict[str, Any]] | None = None,
    release_date: str | None = None,
    capabilities: dict[str, bool] | None = None,
    required_env_vars: tuple[str, ...] | list[str] | None = None,
    transport: TransportType = "stdio",
    canonicalizer_version: str = CANONICALIZER_VERSION,
    sigstore: dict[str, Any] | None = None,
    commit_sha: str | None = None,
) -> VersionFingerprint:
    """Construct a full VersionFingerprint object from raw protocol inspection results."""
    clean_tools = [
        t
        for t in (tools or [])
        if isinstance(t, dict) and bool(t.get("name") and str(t.get("name")).strip())
    ]
    tool_sigs = tuple(
        sorted(
            (
                extract_tool_signature(t, canonicalizer_version=canonicalizer_version)
                for t in clean_tools
            ),
            key=lambda x: x.name,
        )
    )
    toolset_hash = compute_toolset_canonical_hash(
        clean_tools, canonicalizer_version=canonicalizer_version
    )
    toolset_description_hash = compute_toolset_description_hash(
        clean_tools, canonicalizer_version=canonicalizer_version
    )

    prompt_sigs: list[PromptSignature] = []
    if prompts:
        for p in prompts:
            p_name = p.get("name", "")
            args = p.get("arguments", [])
            arg_keys = tuple(sorted(a.get("name", "") for a in args if isinstance(a, dict)))
            req_args = tuple(
                sorted(a.get("name", "") for a in args if isinstance(a, dict) and a.get("required"))
            )
            prompt_sigs.append(
                PromptSignature(name=p_name, argument_keys=arg_keys, required_arguments=req_args)
            )

    resource_sigs: list[ResourceSignature] = []
    if resources:
        for r in resources:
            uri = r.get("uriTemplate") or r.get("uri", "")
            resource_sigs.append(
                ResourceSignature(
                    uri_template=uri,
                    name=r.get("name"),
                    mime_type=r.get("mimeType"),
                )
            )

    caps = capabilities or {"tools": True, "prompts": bool(prompts), "resources": bool(resources)}
    raw_env = tuple(str(e) for e in required_env_vars) if required_env_vars else ()

    return VersionFingerprint(
        version=version,
        toolset_canonical_hash=toolset_hash,
        tool_signatures=tool_sigs,
        prompt_signatures=tuple(prompt_sigs),
        resource_signatures=tuple(resource_sigs),
        release_date=release_date,
        capabilities=caps,
        required_env_vars=raw_env,
        transport=transport,
        canonicalizer_version=canonicalizer_version,
        toolset_description_hash=toolset_description_hash,
        sigstore=sigstore,
        commit_sha=commit_sha,
    )
