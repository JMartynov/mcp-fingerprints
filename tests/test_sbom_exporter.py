import json
import sys
import types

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
    verify_sigstore_bundle_crypto,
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


def _write_artifact_and_bundle(tmp_path):
    artifact = tmp_path / "sbom.cdx.json"
    artifact.write_bytes(b'{"bomFormat":"CycloneDX","specVersion":"1.6"}')
    bundle_dict = {
        "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
        "verificationMaterial": {"x509CertificateChain": {"certificates": []}},
        "messageSignature": {"signature": "YWJj"},
    }
    bundle = tmp_path / "sbom.cdx.json.sigstore.json"
    bundle.write_text(json.dumps(bundle_dict), encoding="utf-8")
    return artifact, bundle


def _install_fake_sigstore(
    monkeypatch,
    *,
    verify_side_effect=None,
    from_json_side_effect=None,
):
    recorded = {}

    class FakeBundle:
        @classmethod
        def from_json(cls, raw):
            recorded["bundle_raw"] = raw
            if from_json_side_effect is not None:
                raise from_json_side_effect
            return {"parsed": raw}

    class FakeIdentity:
        def __init__(self, *, identity, issuer):
            self.identity = identity
            self.issuer = issuer
            recorded["identity"] = identity
            recorded["issuer"] = issuer

    class FakeVerifier:
        def __init__(self, offline):
            self.offline = offline
            recorded["offline"] = offline

        @classmethod
        def production(cls, *, offline=False):
            return cls(offline=offline)

        def verify_artifact(self, *, input_, bundle, policy):
            recorded["input_"] = input_
            recorded["bundle"] = bundle
            recorded["policy"] = policy
            if verify_side_effect is not None:
                raise verify_side_effect

    sigstore_mod = types.ModuleType("sigstore")
    models_mod = types.ModuleType("sigstore.models")
    verify_mod = types.ModuleType("sigstore.verify")
    policy_mod = types.ModuleType("sigstore.verify.policy")

    models_mod.Bundle = FakeBundle
    verify_mod.Verifier = FakeVerifier
    policy_mod.Identity = FakeIdentity

    monkeypatch.setitem(sys.modules, "sigstore", sigstore_mod)
    monkeypatch.setitem(sys.modules, "sigstore.models", models_mod)
    monkeypatch.setitem(sys.modules, "sigstore.verify", verify_mod)
    monkeypatch.setitem(sys.modules, "sigstore.verify.policy", policy_mod)
    return recorded


def test_verify_sigstore_bundle_crypto_missing_sigstore(tmp_path, monkeypatch):
    artifact, bundle = _write_artifact_and_bundle(tmp_path)
    monkeypatch.setitem(sys.modules, "sigstore", None)
    ok, errors = verify_sigstore_bundle_crypto(
        artifact,
        bundle,
        expected_identity="https://github.com/JMartynov/mcp-fingerprints/.github/workflows/release.yml@refs/tags/v1.6.7",
        expected_oidc_issuer="https://token.actions.githubusercontent.com",
    )
    assert ok is False
    assert errors == [
        "sigstore library is not installed; install mcp-fingerprints[sigstore]"
    ]


def test_verify_sigstore_bundle_crypto_missing_artifact_and_bundle(tmp_path, monkeypatch):
    _install_fake_sigstore(monkeypatch)
    artifact, bundle = _write_artifact_and_bundle(tmp_path)

    ok_art, err_art = verify_sigstore_bundle_crypto(
        tmp_path / "missing.cdx.json",
        bundle,
        expected_identity="id",
        expected_oidc_issuer="https://token.actions.githubusercontent.com",
    )
    assert ok_art is False
    assert any("artifact file not found" in e for e in err_art)

    ok_bun, err_bun = verify_sigstore_bundle_crypto(
        artifact,
        tmp_path / "missing.sigstore.json",
        expected_identity="id",
        expected_oidc_issuer="https://token.actions.githubusercontent.com",
    )
    assert ok_bun is False
    assert err_bun


def test_verify_sigstore_bundle_crypto_malformed_bundle_and_missing_constraints(
    tmp_path, monkeypatch
):
    _install_fake_sigstore(monkeypatch)
    artifact, bundle = _write_artifact_and_bundle(tmp_path)

    malformed = tmp_path / "bad.sigstore.json"
    malformed.write_text("{not-json", encoding="utf-8")
    ok_bad, err_bad = verify_sigstore_bundle_crypto(
        artifact,
        malformed,
        expected_identity="id",
        expected_oidc_issuer="https://token.actions.githubusercontent.com",
    )
    assert ok_bad is False
    assert err_bad

    ok_id, err_id = verify_sigstore_bundle_crypto(
        artifact,
        bundle,
        expected_identity="   ",
        expected_oidc_issuer=None,
    )
    assert ok_id is False
    assert any("expected_identity" in e for e in err_id)
    assert any("expected_oidc_issuer" in e for e in err_id)


def test_verify_sigstore_bundle_crypto_success_mocked(tmp_path, monkeypatch):
    recorded = _install_fake_sigstore(monkeypatch)
    artifact, bundle = _write_artifact_and_bundle(tmp_path)
    identity = "https://github.com/JMartynov/mcp-fingerprints/.github/workflows/release.yml@refs/tags/v1.6.7"
    issuer = "https://token.actions.githubusercontent.com"

    ok, errors = verify_sigstore_bundle_crypto(
        str(artifact),
        str(bundle),
        expected_identity=identity,
        expected_oidc_issuer=issuer,
        offline=True,
    )
    assert ok is True
    assert errors == []
    assert recorded["bundle_raw"] == bundle.read_text(encoding="utf-8")
    assert isinstance(recorded["bundle_raw"], str)
    assert recorded["input_"] == artifact.read_bytes()
    assert recorded["identity"] == identity
    assert recorded["issuer"] == issuer
    assert recorded["offline"] is True


@pytest.mark.parametrize(
    "kwargs,expected_fragment",
    [
        ({"verify_side_effect": RuntimeError("digest mismatch")}, "digest mismatch"),
        ({"verify_side_effect": RuntimeError("untrusted issuer")}, "untrusted issuer"),
        ({"verify_side_effect": RuntimeError("identity mismatch")}, "identity mismatch"),
        ({"from_json_side_effect": ValueError("corrupt bundle")}, "corrupt bundle"),
    ],
)
def test_verify_sigstore_bundle_crypto_failure_mocked(
    tmp_path, monkeypatch, kwargs, expected_fragment
):
    _install_fake_sigstore(monkeypatch, **kwargs)
    artifact, bundle = _write_artifact_and_bundle(tmp_path)

    ok, errors = verify_sigstore_bundle_crypto(
        artifact,
        bundle,
        expected_identity="https://github.com/JMartynov/mcp-fingerprints/.github/workflows/release.yml@refs/tags/v1.6.7",
        expected_oidc_issuer="https://token.actions.githubusercontent.com",
    )
    assert ok is False
    assert any(expected_fragment in e for e in errors)


def test_verify_sigstore_bundle_crypto_empty_artifact_and_default_offline(
    tmp_path, monkeypatch
):
    recorded = _install_fake_sigstore(monkeypatch)
    artifact, bundle = _write_artifact_and_bundle(tmp_path)
    artifact.write_bytes(b"")

    ok, errors = verify_sigstore_bundle_crypto(
        artifact,
        bundle,
        expected_identity="https://github.com/JMartynov/mcp-fingerprints/.github/workflows/release.yml@refs/tags/v1.6.7",
        expected_oidc_issuer="https://token.actions.githubusercontent.com",
    )
    assert ok is True
    assert errors == []
    assert recorded["input_"] == b""
    assert recorded["offline"] is False


def test_verify_sigstore_bundle_crypto_rejects_symlinks_and_directories(
    tmp_path, monkeypatch
):
    _install_fake_sigstore(monkeypatch)
    artifact, bundle = _write_artifact_and_bundle(tmp_path)
    identity = "https://github.com/JMartynov/mcp-fingerprints/.github/workflows/release.yml@refs/tags/v1.6.7"
    issuer = "https://token.actions.githubusercontent.com"

    bundle_link = tmp_path / "bundle_link.sigstore.json"
    bundle_link.symlink_to(bundle)
    ok_bl, err_bl = verify_sigstore_bundle_crypto(
        artifact,
        bundle_link,
        expected_identity=identity,
        expected_oidc_issuer=issuer,
    )
    assert ok_bl is False
    assert any("symlink" in e for e in err_bl)

    artifact_link = tmp_path / "artifact_link.cdx.json"
    artifact_link.symlink_to(artifact)
    ok_al, err_al = verify_sigstore_bundle_crypto(
        artifact_link,
        bundle,
        expected_identity=identity,
        expected_oidc_issuer=issuer,
    )
    assert ok_al is False
    assert any("symlink" in e for e in err_al)

    bundle_dir = tmp_path / "bundle_dir"
    bundle_dir.mkdir()
    ok_bd, err_bd = verify_sigstore_bundle_crypto(
        artifact,
        bundle_dir,
        expected_identity=identity,
        expected_oidc_issuer=issuer,
    )
    assert ok_bd is False
    assert any("regular file" in e for e in err_bd)

    artifact_dir = tmp_path / "artifact_dir"
    artifact_dir.mkdir()
    ok_ad, err_ad = verify_sigstore_bundle_crypto(
        artifact_dir,
        bundle,
        expected_identity=identity,
        expected_oidc_issuer=issuer,
    )
    assert ok_ad is False
    assert any("regular file" in e for e in err_ad)


def test_verify_sigstore_bundle_crypto_trims_and_rejects_empty_issuer(
    tmp_path, monkeypatch
):
    recorded = _install_fake_sigstore(monkeypatch)
    artifact, bundle = _write_artifact_and_bundle(tmp_path)
    identity = "https://github.com/JMartynov/mcp-fingerprints/.github/workflows/release.yml@refs/tags/v1.6.7"
    issuer = "https://token.actions.githubusercontent.com"

    ok, errors = verify_sigstore_bundle_crypto(
        artifact,
        bundle,
        expected_identity=f"  {identity} \t ",
        expected_oidc_issuer=f" {issuer}\n",
    )
    assert ok is True
    assert errors == []
    assert recorded["identity"] == identity
    assert recorded["issuer"] == issuer

    ok_empty, err_empty = verify_sigstore_bundle_crypto(
        artifact,
        bundle,
        expected_identity=identity,
        expected_oidc_issuer="",
    )
    assert ok_empty is False
    assert any("expected_oidc_issuer" in e for e in err_empty)


def test_verify_sigstore_bundle_crypto_incompatible_sigstore_import_error(
    tmp_path, monkeypatch
):
    artifact, bundle = _write_artifact_and_bundle(tmp_path)
    sigstore_mod = types.ModuleType("sigstore")
    models_mod = types.ModuleType("sigstore.models")  # missing Bundle
    verify_mod = types.ModuleType("sigstore.verify")
    policy_mod = types.ModuleType("sigstore.verify.policy")

    monkeypatch.setitem(sys.modules, "sigstore", sigstore_mod)
    monkeypatch.setitem(sys.modules, "sigstore.models", models_mod)
    monkeypatch.setitem(sys.modules, "sigstore.verify", verify_mod)
    monkeypatch.setitem(sys.modules, "sigstore.verify.policy", policy_mod)

    ok, errors = verify_sigstore_bundle_crypto(
        artifact,
        bundle,
        expected_identity="https://github.com/JMartynov/mcp-fingerprints/.github/workflows/release.yml@refs/tags/v1.6.7",
        expected_oidc_issuer="https://token.actions.githubusercontent.com",
    )
    assert ok is False
    assert any("incompatible" in e for e in errors)
    assert all("not installed" not in e for e in errors)


def test_verify_sigstore_bundle_crypto_incompatible_sigstore_missing_submodule(
    tmp_path, monkeypatch
):
    artifact, bundle = _write_artifact_and_bundle(tmp_path)
    sigstore_mod = types.ModuleType("sigstore")
    monkeypatch.setitem(sys.modules, "sigstore", sigstore_mod)
    monkeypatch.setitem(sys.modules, "sigstore.models", None)

    ok, errors = verify_sigstore_bundle_crypto(
        artifact,
        bundle,
        expected_identity="https://github.com/JMartynov/mcp-fingerprints/.github/workflows/release.yml@refs/tags/v1.6.7",
        expected_oidc_issuer="https://token.actions.githubusercontent.com",
    )
    assert ok is False
    assert any("incompatible" in e for e in errors)
    assert any("sigstore.models" in e for e in errors)
