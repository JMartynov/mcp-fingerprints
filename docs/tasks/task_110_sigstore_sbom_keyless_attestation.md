# Task 110: Sigstore Keyless SBOM Attestation & Cryptographic Verification

**Status:** Done  
**Priority:** Medium  
**Follow-Up To:** Task 65 (`docs/tasks/task_65_cyclonedx_sbom_export_and_sigstore_attestation.md`)  
**Historical Commits:** `43cd3cc7` (Task 63–66 blueprint contract), `b444d150` (structural Sigstore attestation helpers), `78461360` (`UnicodeDecodeError` catch and oneof envelope/signature enforcement in `validate_sigstore_bundle`)

---

## 1. Purpose

Complete the remaining keyless signing and cryptographic verification work from Task 65 so exported SBOM artifacts are signed in release CI and cryptographically verified rather than relying only on structural bundle checks and best-effort passport signing:

1. **Release Workflow SBOM Signing (`.github/workflows/release.yml`)**:
   - Currently line 102 only runs a best-effort `cosign sign-blob --yes --bundle passports.json.gz.sigstore.json passports.json.gz || true` against `passports.json.gz`.
   - Export and keyless-sign the release SBOM artifact via Sigstore/cosign (e.g., `passports.cdx.json` / `passports.sbom.json` -> `*.sigstore.json`) and attach the SBOM and its Sigstore bundle to the GitHub Release without silently swallowing signing failures.
   - Ensure `id-token: write` permission and pinned cosign/sigstore installer action are present where needed for Fulcio/Rekor keyless signing.
2. **Cryptographic Verification Alongside Structural Validation (`src/mcp_fingerprints/sbom_exporter.py`)**:
   - Retain `build_sigstore_attestation_metadata()` and `validate_sigstore_bundle()` (added in `b444d150` and hardened in `78461360`) for fast offline structural validation of Sigstore bundle JSON envelopes.
   - Add a dedicated cryptographic verification helper (e.g., `verify_sigstore_bundle_crypto()` or CLI flag `--verify-bundle`) using `sigstore` Python library or `cosign verify-blob` to verify certificate identity, OIDC issuer, Rekor inclusion proof, and artifact SHA-256 digest match.
   - Fail closed on missing/invalid signatures, mismatched digests, or unverified issuer/identity claims; keep unit tests fully offline using mocked/fixture verifier boundaries while clearly separating any live/networked test marker.

---

## 2. Target Files

- `src/mcp_fingerprints/sbom_exporter.py` — add cryptographic Sigstore verification helper alongside `build_sigstore_attestation_metadata` and `validate_sigstore_bundle`.
- `.github/workflows/release.yml` — sign exported SBOM artifact with keyless Sigstore/cosign and remove silent `|| true` failure masking for the release signing step.
- `tests/test_sbom_exporter.py` — unit tests covering structural + cryptographic verification outcomes (valid, digest mismatch, wrong issuer/identity, missing bundle, malformed envelope).
- Optional: `src/mcp_fingerprints/cli.py` — expose SBOM attestation/verification flag if wired into `export-sbom`.

---

## 3. Acceptance Criteria (ATDD Checklist)

- [x] `release.yml` generates the release SBOM artifact and keyless-signs it with Sigstore (`cosign sign-blob --yes --bundle ...`) without silently masking signing failures via `|| true`. *(Uses `sigstore/cosign-installer@v4.1.4` pinned to `cosign-release: "v3.0.2"`; live `release.yml` signing executes on the next GitHub Release.)*
- [x] Both the SBOM artifact and its `.sigstore.json` bundle are uploaded as GitHub Release assets alongside `passports.json.gz` (and its bundle). *(All included in `ASSETS` alongside `SHA256SUMS.txt` and optional `RELEASE_DELTA.md`.)*
- [x] `src/mcp_fingerprints/sbom_exporter.py` preserves existing `build_sigstore_attestation_metadata` and `validate_sigstore_bundle` behavior (including `UnicodeDecodeError` and oneof envelope/signature enforcement from `78461360`).
- [x] A new cryptographic verification function verifies the Sigstore bundle signature, artifact digest, OIDC issuer, and certificate identity, returning structured `(ok, errors)` results and failing closed on any mismatch or verification error. *(`verify_sigstore_bundle_crypto` backed by optional `sigstore>=4.0.0` extra.)*
- [x] Offline unit tests in `tests/test_sbom_exporter.py` cover valid, tampered digest, untrusted issuer/identity, missing/corrupt bundle, and verifier-unavailable cases without making live network calls.
- [x] `uv run ruff check src tests` and `uv run pytest -v tests/test_sbom_exporter.py` pass cleanly.
