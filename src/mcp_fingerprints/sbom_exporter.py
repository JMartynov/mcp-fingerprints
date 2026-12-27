import hashlib
import json
import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion
from packaging.version import parse as parse_version

from mcp_fingerprints.canonicalizer import canonicalize_json
from mcp_fingerprints.models import ServerPackageSpec, VersionFingerprint

logger = logging.getLogger(__name__)

SIGSTORE_BUNDLE_MEDIA_TYPE_PREFIX = "application/vnd.dev.sigstore.bundle"


def build_sigstore_attestation_metadata(
    sbom_or_digest: dict[str, Any] | str,
    *,
    sigstore_bundle: str | None = None,
    sigstore_identity: str | None = None,
    sigstore_issuer: str | None = None,
) -> dict[str, Any]:
    """Build a detached Sigstore attestation metadata reference.

    Field names (``sigstore_bundle``, ``sigstore_identity``,
    ``sigstore_issuer``) follow ``mcp_fingerprints.lockfile`` conventions.
    Pure-stdlib; performs no network or cryptographic verification.
    """
    if isinstance(sbom_or_digest, dict):
        canonical = canonicalize_json(sbom_or_digest)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    elif isinstance(sbom_or_digest, str) and sbom_or_digest.strip():
        digest = sbom_or_digest.strip()
    else:
        raise ValueError("sbom_or_digest must be a non-empty digest string or SBOM dict")

    return {
        "subject_sha256": digest,
        "sigstore_bundle": sigstore_bundle,
        "sigstore_identity": sigstore_identity,
        "sigstore_issuer": sigstore_issuer,
    }


def validate_sigstore_bundle(bundle: dict[str, Any] | str | Path) -> tuple[bool, list[str]]:
    """Validate the structural shape of a Sigstore bundle JSON envelope.

    Checks for required top-level fields: ``mediaType``,
    ``verificationMaterial``, and either ``dsseEnvelope`` or
    ``messageSignature``. Pure-stdlib; does not perform cryptographic
    signature verification.
    """
    errors: list[str] = []
    data: Any
    if isinstance(bundle, dict):
        data = bundle
    elif isinstance(bundle, Path):
        try:
            data = json.loads(bundle.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return False, [f"failed to read sigstore bundle file: {exc}"]
    elif isinstance(bundle, str):
        try:
            data = json.loads(bundle)
        except json.JSONDecodeError as exc:
            return False, [f"invalid sigstore bundle JSON: {exc}"]
    else:
        return False, ["sigstore bundle must be a dict, JSON string, or Path"]

    if not isinstance(data, dict):
        return False, ["sigstore bundle root must be a JSON object"]

    media_type = data.get("mediaType")
    if not isinstance(media_type, str) or not media_type.startswith(
        SIGSTORE_BUNDLE_MEDIA_TYPE_PREFIX
    ):
        errors.append(
            f"mediaType must be a string starting with '{SIGSTORE_BUNDLE_MEDIA_TYPE_PREFIX}'"
        )

    verification_material = data.get("verificationMaterial")
    if not isinstance(verification_material, dict) or not verification_material:
        errors.append("verificationMaterial must be a non-empty object")

    has_dsse = "dsseEnvelope" in data
    has_msg_sig = "messageSignature" in data
    if not has_dsse and not has_msg_sig:
        errors.append("bundle must include either 'dsseEnvelope' or 'messageSignature'")
    elif has_dsse and has_msg_sig:
        errors.append("bundle must not include both 'dsseEnvelope' and 'messageSignature'")
    else:
        if has_dsse and (
            not isinstance(data.get("dsseEnvelope"), dict) or not data.get("dsseEnvelope")
        ):
            errors.append("dsseEnvelope must be a non-empty object")
        if has_msg_sig and (
            not isinstance(data.get("messageSignature"), dict)
            or not data.get("messageSignature")
        ):
            errors.append("messageSignature must be a non-empty object")

    return len(errors) == 0, errors


class SBOMFormat(str, Enum):
    CYCLONEDX = "cyclonedx"
    SPDX = "spdx"

@dataclass
class CycloneDXExporter:
    """Exports MCP tool specifications to CycloneDX 1.6 or SPDX 2.3 SBOM formats."""

    @staticmethod
    def _generate_uuid(spec_or_specs: ServerPackageSpec | Iterable[ServerPackageSpec]) -> str:
        """Generates a deterministic UUIDv5 based on canonical hashing of the input specs."""
        specs = [spec_or_specs] if isinstance(spec_or_specs, ServerPackageSpec) else list(spec_or_specs)
        combined_hash_content = ""
        for spec in specs:
            latest_version = CycloneDXExporter._get_latest_version(spec)
            hash_val = latest_version.toolset_canonical_hash if latest_version else spec.package_name
            combined_hash_content += f"{spec.package_name}:{hash_val}|"
        
        namespace_uuid = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
        generated_uuid = uuid.uuid5(namespace_uuid, combined_hash_content)
        return f"urn:uuid:{generated_uuid}"

    @staticmethod
    def _get_latest_version(spec: ServerPackageSpec) -> VersionFingerprint | None:
        if not spec.versions:
            return None

        def _ver_key(v: VersionFingerprint) -> tuple[int, Any]:
            try:
                return (1, parse_version(v.version))
            except InvalidVersion:
                return (0, v.version)

        return max(spec.versions, key=_ver_key)

    @staticmethod
    def _derive_purl(spec: ServerPackageSpec) -> str:
        if spec.purl:
            return spec.purl
        # Fallback heuristic
        eco = spec.ecosystem.lower()
        if eco == "npm":
            return f"pkg:npm/{spec.package_name}"
        elif eco == "pypi":
            return f"pkg:pypi/{spec.package_name}"
        elif eco == "cargo":
            return f"pkg:cargo/{spec.package_name}"
        elif eco == "golang" or eco == "go":
            return f"pkg:golang/{spec.package_name}"
        return f"pkg:generic/{spec.package_name}"

    @staticmethod
    def _build_cyclonedx(specs: list[ServerPackageSpec]) -> dict[str, Any]:
        components = []
        for spec in specs:
            latest = CycloneDXExporter._get_latest_version(spec)
            version_str = latest.version if latest else "0.0.0"
            
            purl = CycloneDXExporter._derive_purl(spec)
            
            comp: dict[str, Any] = {
                "type": "application",
                "name": spec.package_name,
                "version": version_str,
                "purl": purl,
            }
            if spec.description:
                comp["description"] = spec.description
            
            hashes = []
            if latest and latest.toolset_canonical_hash:
                hashes.append({"alg": "SHA-256", "content": latest.toolset_canonical_hash})
            if hashes:
                comp["hashes"] = hashes
                
            if spec.repository_url:
                comp["externalReferences"] = [{"type": "vcs", "url": spec.repository_url}]
                
            if latest and latest.tool_signatures:
                sub_components = []
                for tool in latest.tool_signatures:
                    tool_hash = getattr(tool, "schema_hash", None)
                    if not tool_hash:
                        # Fallback compute if schema_hash missing
                        # In the real model, we might compute based on tool to_dict
                        canonical = canonicalize_json(tool.to_dict())
                        tool_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                    
                    sub = {
                        "type": "library",
                        "bom-ref": f"{spec.package_name}#tool:{tool.name}",
                        "name": f"mcp-tool:{tool.name}",
                        "hashes": [{"alg": "SHA-256", "content": tool_hash}],
                        "properties": [
                            {"name": "mcp:tool:name", "value": tool.name},
                            {"name": "mcp:tool:parameter_count", "value": str(len(tool.input_schema.get("properties", {})) if tool.input_schema else 0)},
                        ]
                    }
                    if tool.description:
                        sub["description"] = tool.description
                    sub_components.append(sub)
                if sub_components:
                    comp["components"] = sub_components
            
            components.append(comp)
            
        doc = {
            "bomFormat": "CycloneDX",
            "specVersion": "1.6",
            "serialNumber": CycloneDXExporter._generate_uuid(specs),
            "version": 1,
            "metadata": {
                "tools": {
                    "components": [
                        {
                            "type": "application",
                            "name": "mcp-fingerprints",
                            "version": "latest"
                        }
                    ]
                }
            },
            "components": components
        }
        
        # When single package, it can be the primary component
        if len(specs) == 1:
            doc["metadata"]["component"] = {
                "type": "application",
                "name": specs[0].package_name,
                "version": CycloneDXExporter._get_latest_version(specs[0]).version if CycloneDXExporter._get_latest_version(specs[0]) else "0.0.0"
            }
            
        return doc

    @staticmethod
    def _build_spdx(specs: list[ServerPackageSpec]) -> dict[str, Any]:
        packages = []
        relationships = []
        doc_spdx_id = "SPDXRef-DOCUMENT"
        
        for spec in specs:
            latest = CycloneDXExporter._get_latest_version(spec)
            version_str = latest.version if latest else "0.0.0"
            spdx_id = f"SPDXRef-Package-{spec.package_name.replace('/', '-').replace('@', '')}"
            
            pkg: dict[str, Any] = {
                "SPDXID": spdx_id,
                "name": spec.package_name,
                "versionInfo": version_str,
                "downloadLocation": spec.repository_url or "NOASSERTION",
                "licenseConcluded": spec.license or "NOASSERTION",
                "licenseDeclared": spec.license or "NOASSERTION",
                "copyrightText": "NOASSERTION"
            }
            purl = CycloneDXExporter._derive_purl(spec)
            pkg["externalRefs"] = [
                {
                    "referenceCategory": "PACKAGE-MANAGER",
                    "referenceType": "purl",
                    "referenceLocator": purl
                }
            ]
            if latest and latest.toolset_canonical_hash:
                pkg["checksums"] = [{"algorithm": "SHA256", "checksumValue": latest.toolset_canonical_hash}]
                
            packages.append(pkg)
            relationships.append({
                "spdxElementId": doc_spdx_id,
                "relatedSpdxElement": spdx_id,
                "relationshipType": "DESCRIBES"
            })
            
        return {
            "spdxVersion": "SPDX-2.3",
            "dataLicense": "CC0-1.0",
            "SPDXID": doc_spdx_id,
            "name": "MCP Tool Catalog SBOM",
            "documentNamespace": "http://spdx.org/spdxdocs/mcp-catalog",
            "creationInfo": {
                "creators": ["Tool: mcp-fingerprints"],
            },
            "packages": packages,
            "relationships": relationships
        }

    @staticmethod
    def export(spec_or_specs: ServerPackageSpec | Iterable[ServerPackageSpec], format: str | SBOMFormat = SBOMFormat.CYCLONEDX) -> dict[str, Any]:
        if isinstance(spec_or_specs, ServerPackageSpec):
            specs = [spec_or_specs]
        elif isinstance(spec_or_specs, dict):
            specs = list(spec_or_specs.values())
        else:
            specs = list(spec_or_specs)
        fmt = SBOMFormat(format)
        if fmt == SBOMFormat.SPDX:
            return CycloneDXExporter._build_spdx(specs)
        return CycloneDXExporter._build_cyclonedx(specs)

