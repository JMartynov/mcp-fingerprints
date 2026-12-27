import json

import pytest

from mcp_fingerprints.models import (
    ServerPackageSpec,
    ToolContractSignature,
    VersionFingerprint,
)
from mcp_fingerprints.sbom_exporter import (
    CycloneDXExporter,
    SBOMFormat,
    build_sigstore_attestation_metadata,
    validate_sigstore_bundle,
)


@pytest.fixture
def sample_spec():
    tool = ToolContractSignature(
        name="test_tool",
        description="A test tool",
        input_schema={"type": "object", "properties": {"arg1": {"type": "string"}}}, canonical_hash="1234"
    )
    
    version = VersionFingerprint(
        version="1.0.0",
        toolset_canonical_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        tool_signatures=(tool,)
    )
    
    spec = ServerPackageSpec(
        package_name="test-server",
        purl="pkg:npm/test-server",
        ecosystem="npm",
        description="A test server",
        repository_url="https://github.com/test/test-server",
        versions=(version,)
    )
    return spec

def test_cyclonedx_export_format(sample_spec):
    sbom = CycloneDXExporter.export(sample_spec, format=SBOMFormat.CYCLONEDX)
    
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.6"
    assert "serialNumber" in sbom
    assert sbom["serialNumber"].startswith("urn:uuid:")
    
    assert len(sbom["components"]) == 1
    comp = sbom["components"][0]
    
    assert comp["name"] == "test-server"
    assert comp["version"] == "1.0.0"
    assert comp["purl"] == "pkg:npm/test-server"
    
    assert len(comp["hashes"]) == 1
    assert comp["hashes"][0]["content"] == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    
    assert "components" in comp
    assert len(comp["components"]) == 1
    sub = comp["components"][0]
    
    assert sub["name"] == "mcp-tool:test_tool"
    assert sub["type"] == "library"

def test_spdx_export_format(sample_spec):
    sbom = CycloneDXExporter.export(sample_spec, format=SBOMFormat.SPDX)
    
    assert sbom["spdxVersion"] == "SPDX-2.3"
    assert len(sbom["packages"]) == 1
    
    pkg = sbom["packages"][0]
    assert pkg["name"] == "test-server"
    assert pkg["versionInfo"] == "1.0.0"

def test_cyclonedx_determinism(sample_spec):
    sbom1 = CycloneDXExporter.export(sample_spec)
    sbom2 = CycloneDXExporter.export(sample_spec)
    assert sbom1["serialNumber"] == sbom2["serialNumber"]

def test_purl_generation():
    spec = ServerPackageSpec(
        package_name="test-server",
        purl="",
        ecosystem="cargo",
        versions=()
    )
    sbom = CycloneDXExporter.export(spec)
    assert sbom["components"][0]["purl"] == "pkg:cargo/test-server"


def test_build_sigstore_attestation_metadata_from_sbom(sample_spec):
    sbom = CycloneDXExporter.export(sample_spec, format=SBOMFormat.CYCLONEDX)
    meta1 = build_sigstore_attestation_metadata(
        sbom,
        sigstore_bundle="passports.json.gz.sigstore.json",
        sigstore_identity="https://github.com/test/repo/.github/workflows/release.yml@refs/tags/v1.0.0",
        sigstore_issuer="https://token.actions.githubusercontent.com",
    )
    meta2 = build_sigstore_attestation_metadata(
        sbom,
        sigstore_bundle="passports.json.gz.sigstore.json",
        sigstore_identity="https://github.com/test/repo/.github/workflows/release.yml@refs/tags/v1.0.0",
        sigstore_issuer="https://token.actions.githubusercontent.com",
    )
    assert meta1 == meta2
    assert len(meta1["subject_sha256"]) == 64
    assert meta1["sigstore_bundle"] == "passports.json.gz.sigstore.json"
    assert meta1["sigstore_identity"].startswith("https://github.com/")
    assert meta1["sigstore_issuer"] == "https://token.actions.githubusercontent.com"


def test_build_sigstore_attestation_metadata_from_digest_and_invalid():
    digest = "a" * 64
    meta = build_sigstore_attestation_metadata(digest)
    assert meta == {
        "subject_sha256": digest,
        "sigstore_bundle": None,
        "sigstore_identity": None,
        "sigstore_issuer": None,
    }
    with pytest.raises(ValueError):
        build_sigstore_attestation_metadata("   ")


def test_validate_sigstore_bundle_valid(tmp_path):
    dsse_bundle = {
        "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
        "verificationMaterial": {"x509CertificateChain": {"certificates": []}},
        "dsseEnvelope": {"payload": "e30=", "payloadType": "application/vnd.in-toto+json"},
    }
    ok, errors = validate_sigstore_bundle(dsse_bundle)
    assert ok is True
    assert errors == []

    msg_bundle = {
        "mediaType": "application/vnd.dev.sigstore.bundle+json;version=0.2",
        "verificationMaterial": {"content": {"$case": "x509CertificateChain"}},
        "messageSignature": {"signature": "YWJj"},
    }
    ok_str, errors_str = validate_sigstore_bundle(json.dumps(msg_bundle))
    assert ok_str is True
    assert errors_str == []

    bundle_path = tmp_path / "sbom.sigstore.json"
    bundle_path.write_text(json.dumps(dsse_bundle), encoding="utf-8")
    ok_path, errors_path = validate_sigstore_bundle(bundle_path)
    assert ok_path is True
    assert errors_path == []


@pytest.mark.parametrize(
    "bad_bundle",
    [
        "{not valid json",
        "[]",
        {},
        {
            "mediaType": "application/json",
            "verificationMaterial": {"k": "v"},
            "dsseEnvelope": {"payload": "e30="},
        },
        {
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {},
            "dsseEnvelope": {"payload": "e30="},
        },
        {
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {"k": "v"},
        },
        {
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {"k": "v"},
            "dsseEnvelope": {},
        },
        {
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {"k": "v"},
            "messageSignature": "not-an-object",
        },
        {
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {"k": "v"},
            "dsseEnvelope": {"payload": "abc"},
            "messageSignature": {"signature": "xyz"},
        },
    ],
)
def test_validate_sigstore_bundle_malformed(bad_bundle):
    ok, errors = validate_sigstore_bundle(bad_bundle)
    assert ok is False
    assert errors


def test_validate_sigstore_bundle_missing_file(tmp_path):
    ok, errors = validate_sigstore_bundle(tmp_path / "missing.sigstore.json")
    assert ok is False
    assert errors


def test_validate_sigstore_bundle_binary_file(tmp_path):
    bad = tmp_path / "binary.sigstore.json"
    bad.write_bytes(b"\xff\xfe\x00\x01")
    ok, errors = validate_sigstore_bundle(bad)
    assert ok is False
    assert errors

