"""Tri-Layer Fingerprint Matcher and in-memory knowledge base registry."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from mcp_fingerprints.canonicalizer import (
    CANONICALIZER_VERSION,
    LEGACY_CANONICALIZER_VERSION,
    compute_toolset_canonical_hash,
    extract_tool_signature,
)
from mcp_fingerprints.distance import (
    compute_capability_similarity,
    compute_version_topology_similarity,
    jaccard_similarity,
)
from mcp_fingerprints.index import FingerprintFastIndex
from mcp_fingerprints.models import (
    FingerprintMatchResult,
    ServerPackageSpec,
    ToolContractSignature,
    VersionFingerprint,
)

logger = logging.getLogger("mcp_fingerprints.matcher")


class FingerprintMatcher:
    """High-performance Tri-Layer matching engine with O(1) multi-indexing."""

    def __init__(self, index: FingerprintFastIndex | None = None) -> None:
        self.fast_index = index or FingerprintFastIndex()

    @property
    def _packages(self) -> dict[str, ServerPackageSpec]:
        return self.fast_index.packages

    @property
    def _by_toolset_hash(self) -> dict[str, list[tuple[str, VersionFingerprint]]]:
        return self.fast_index.by_toolset_hash

    @property
    def _by_tool_name(self) -> dict[str, set[str]]:
        return self.fast_index.by_tool_name

    @property
    def total_packages(self) -> int:
        return len(self.fast_index.packages)

    @property
    def total_version_signatures(self) -> int:
        return sum(len(p.versions) for p in self.fast_index.packages.values())

    def register_package(self, spec: ServerPackageSpec) -> None:
        """Add or update a ServerPackageSpec in the in-memory fingerprint registry."""
        self.fast_index.register_package(spec)

    def load_from_directory(self, directory: str | Path, use_cache: bool = True) -> int:
        """Load and index all JSON fingerprint files using fast binary cache."""
        return self.fast_index.load_from_directory(directory, use_cache=use_cache)

    def load_from_snapshot(self, snapshot_path: str | Path) -> int:
        """Load and index all passports from a compiled JSON or GZ snapshot."""
        return self.fast_index.load_from_snapshot(snapshot_path)

    def load_default(self, download_if_missing: bool = True) -> int:
        """Load passports via multi-tier fallback (local repo -> user cache -> CDN)."""
        from mcp_fingerprints.data_loader import get_passports_path
        target = get_passports_path(download_if_missing=download_if_missing)
        if target.is_dir():
            return self.load_from_directory(target)
        return self.load_from_snapshot(target)

    def match(
        self,
        tools: list[dict[str, Any]],
        prompts: list[dict[str, Any]] | None = None,
        resources: list[dict[str, Any]] | None = None,
        server_name_hint: str | None = None,
        min_confidence_threshold: float = 0.65,
        verify_descriptions: bool = True,
    ) -> FingerprintMatchResult:
        """Match observed tools/prompts/resources against the fingerprint knowledge base.

        Evaluates across 3 layers:
        - Layer 1: Exact canonical toolset contract hash.
        - Layer 2: Tool/schema topology Jaccard distance.
        - Layer 3: Protocol capability vector (prompts & resources).
        """
        if not tools:
            return FingerprintMatchResult(
                matched=False,
                confidence_score=0.0,
                match_layer="NONE",
            )

        observed_tool_sigs_v2 = tuple(
            sorted(
                (
                    extract_tool_signature(
                        t, canonicalizer_version=CANONICALIZER_VERSION
                    )
                    for t in tools
                ),
                key=lambda x: x.name,
            )
        )
        observed_toolset_hash_v2 = compute_toolset_canonical_hash(
            tools, canonicalizer_version=CANONICALIZER_VERSION
        )
        observed_tool_names = [t.name for t in observed_tool_sigs_v2]

        observed_tool_sigs_v1: tuple[ToolContractSignature, ...] | None = None
        observed_toolset_hash_v1: str | None = None

        observed_prompt_names = tuple(
            p.get("name", "") for p in prompts or [] if isinstance(p, dict)
        )
        observed_resource_uris = tuple(
            r.get("uriTemplate") or r.get("uri", "") for r in resources or [] if isinstance(r, dict)
        )

        def _v1_sigs() -> tuple[ToolContractSignature, ...]:
            nonlocal observed_tool_sigs_v1
            if observed_tool_sigs_v1 is None:
                observed_tool_sigs_v1 = tuple(
                    sorted(
                        (
                            extract_tool_signature(
                                t,
                                canonicalizer_version=LEGACY_CANONICALIZER_VERSION,
                            )
                            for t in tools
                        ),
                        key=lambda x: x.name,
                    )
                )
            return observed_tool_sigs_v1

        def _pick_candidates(cands, major: str):
            out = []
            for pkg_name, ver in cands:
                cv = str(getattr(ver, "canonicalizer_version", "1.x") or "1.x")
                if cv.split(".")[0] == major:
                    out.append((pkg_name, ver))
            return out

        # ---------------------------------------------------------------------
        # LAYER 1: Exact Canonical Toolset Hash Match (Fast-Path)
        # ---------------------------------------------------------------------
        layer1_candidates: list[tuple[str, VersionFingerprint]] = []
        layer1_used_v2_hash = False
        if observed_toolset_hash_v2 in self._by_toolset_hash:
            cands = self._by_toolset_hash[observed_toolset_hash_v2]
            cands_v2 = _pick_candidates(cands, "2")
            if cands_v2:
                layer1_candidates = cands_v2
                layer1_used_v2_hash = True
            elif cands:
                layer1_candidates = list(cands)
                layer1_used_v2_hash = True

        if not layer1_candidates:
            observed_toolset_hash_v1 = compute_toolset_canonical_hash(
                tools, canonicalizer_version=LEGACY_CANONICALIZER_VERSION
            )
            layer1_candidates = _pick_candidates(
                self._by_toolset_hash.get(observed_toolset_hash_v1, []), "1"
            )
        if layer1_candidates:
            best_pkg_name, best_ver = layer1_candidates[0]
            if server_name_hint:
                for pkg_name, ver in layer1_candidates:
                    if server_name_hint.lower() in pkg_name.lower():
                        best_pkg_name, best_ver = pkg_name, ver
                        break

            matched_cv = str(getattr(best_ver, "canonicalizer_version", "1.x") or "1.x")
            obs_sigs_for_cmp = (
                observed_tool_sigs_v2
                if layer1_used_v2_hash or matched_cv.startswith("2.")
                else _v1_sigs()
            )
            description_drift: list[str] = []
            schema_drift: list[str] = []
            if verify_descriptions:
                description_drift, schema_drift = self._compute_tool_drift(
                    getattr(best_ver, "tool_signatures", ()),
                    obs_sigs_for_cmp,
                    strict_none=matched_cv.startswith("2."),
                )

            pkg_spec = self._packages.get(best_pkg_name)
            return FingerprintMatchResult(
                matched=True,
                package_name=best_pkg_name,
                purl=pkg_spec.purl if pkg_spec else None,
                matched_version=best_ver.version,
                confidence_score=1.0,
                match_layer="LAYER_1_EXACT",
                layer1_exact_match=True,
                layer2_topology_score=1.0,
                layer3_capability_score=1.0,
                matched_tool_count=len(obs_sigs_for_cmp),
                total_observed_tools=len(obs_sigs_for_cmp),
                matched_canonicalizer_version=matched_cv,
                description_drift_tools=description_drift,
                schema_drift_tools=schema_drift,
                trust_source="passport",
            )

        # ---------------------------------------------------------------------
        # LAYER 2 & 3: Fuzzy Topology & Protocol Capability Similarity
        # ---------------------------------------------------------------------
        best_match: FingerprintMatchResult | None = None
        highest_score = 0.0
        best_matched_count = 0
        best_jaccard = 0.0

        # Narrow candidate packages by tool name overlap or server name hint
        candidate_pkg_names: set[str] = set()
        if server_name_hint:
            norm_hint = server_name_hint.strip().lower()
            for p_name in self._packages:
                if norm_hint in p_name.lower():
                    candidate_pkg_names.add(p_name)

        if not candidate_pkg_names:
            for t_name in observed_tool_names:
                for p_name in self._by_tool_name.get(t_name, ()):
                    candidate_pkg_names.add(p_name)

        # If still empty, evaluate all packages in registry
        if not candidate_pkg_names:
            candidate_pkg_names = set(self._packages.keys())

        for p_name in candidate_pkg_names:
            pkg_spec = self._packages[p_name]
            for ver_sig in pkg_spec.versions:
                topo_score, unmatched_obs, missing_known = compute_version_topology_similarity(
                    observed_tools=observed_tool_sigs_v2,
                    known_version=ver_sig,
                )

                cap_score = compute_capability_similarity(
                    observed_prompts=observed_prompt_names,
                    observed_resources=observed_resource_uris,
                    known_version=ver_sig,
                )

                known_has_caps = bool(
                    getattr(ver_sig, "prompt_signatures", ())
                ) or bool(getattr(ver_sig, "resource_signatures", ()))
                observed_has_caps = bool(observed_prompt_names) or bool(
                    observed_resource_uris
                )

                # Composite score: 70% topology + 30% capabilities. When
                # neither side declares any prompts/resources there is no
                # capability signal, so topology alone drives the score.
                if not observed_has_caps and not known_has_caps:
                    composite_score = topo_score
                    match_layer = "LAYER_2_TOPOLOGY"
                else:
                    composite_score = 0.7 * topo_score + 0.3 * cap_score
                    match_layer = (
                        "LAYER_2_TOPOLOGY"
                        if topo_score >= cap_score
                        else "LAYER_3_CAPABILITY"
                    )

                if composite_score > highest_score:
                    highest_score = composite_score
                    matched_count = max(
                        0, len(observed_tool_names) - len(unmatched_obs)
                    )
                    best_matched_count = matched_count
                    best_jaccard = jaccard_similarity(
                        set(observed_tool_names),
                        {s.name for s in ver_sig.tool_signatures},
                    )
                    matched_cv = str(
                        getattr(ver_sig, "canonicalizer_version", "1.x") or "1.x"
                    )
                    description_drift = []
                    schema_drift = []
                    if verify_descriptions:
                        obs_sigs_cmp = (
                            observed_tool_sigs_v2
                            if matched_cv.startswith("2.")
                            else _v1_sigs()
                        )
                        description_drift, schema_drift = self._compute_tool_drift(
                            getattr(ver_sig, "tool_signatures", ()),
                            obs_sigs_cmp,
                            strict_none=matched_cv.startswith("2."),
                        )
                    best_match = FingerprintMatchResult(
                        matched=False,
                        package_name=p_name,
                        purl=pkg_spec.purl,
                        matched_version=ver_sig.version,
                        confidence_score=composite_score,
                        match_layer=match_layer,
                        layer1_exact_match=False,
                        layer2_topology_score=topo_score,
                        layer3_capability_score=cap_score,
                        matched_tool_count=max(0, matched_count),
                        total_observed_tools=len(observed_tool_sigs_v2),
                        unmatched_observed_tools=unmatched_obs,
                        missing_expected_tools=missing_known,
                        matched_canonicalizer_version=matched_cv,
                        description_drift_tools=description_drift,
                        schema_drift_tools=schema_drift,
                        trust_source="passport",
                    )

        total_observed = len(observed_tool_sigs_v2)
        if best_match is not None:
            overlap_ratio = (
                (best_matched_count / total_observed) if total_observed else 0.0
            )
            single_tool_match = (
                total_observed == 1
                and best_matched_count == 1
                and best_jaccard >= 1.0
                and not best_match.missing_expected_tools
            )
            overlap_gate_ok = single_tool_match or (
                best_matched_count >= 2
                and (overlap_ratio >= 0.4 or best_jaccard >= 0.35)
            )
            if (
                overlap_gate_ok
                and best_match.confidence_score >= min_confidence_threshold
            ):
                best_match.matched = True
                return best_match
            if best_matched_count >= 1:
                best_match.matched = False
                best_match.match_layer = "AMBIGUOUS_PARTIAL"
                return best_match
            return FingerprintMatchResult(
                matched=False,
                confidence_score=highest_score,
                match_layer="NONE",
                total_observed_tools=total_observed,
                unmatched_observed_tools=observed_tool_names,
            )

        return FingerprintMatchResult(
            matched=False,
            confidence_score=highest_score,
            match_layer="NONE",
            total_observed_tools=total_observed,
            unmatched_observed_tools=observed_tool_names,
        )

    @staticmethod
    def _compute_tool_drift(
        known_sigs: tuple[ToolContractSignature, ...],
        observed_sigs: tuple[ToolContractSignature, ...],
        strict_none: bool = False,
    ) -> tuple[list[str], list[str]]:
        description_drift: list[str] = []
        schema_drift: list[str] = []
        known_by_name = {
            getattr(t, "name", ""): t for t in (known_sigs or ())
        }
        for obs_sig in observed_sigs:
            known = known_by_name.get(obs_sig.name)
            if known is None:
                continue
            known_desc_hash = getattr(known, "description_hash", None)
            obs_desc_hash = getattr(obs_sig, "description_hash", None)
            if strict_none:
                if known_desc_hash != obs_desc_hash:
                    description_drift.append(obs_sig.name)
            elif (
                known_desc_hash is not None
                and obs_desc_hash is not None
                and known_desc_hash != obs_desc_hash
            ):
                description_drift.append(obs_sig.name)
            known_canonical_hash = getattr(known, "canonical_hash", None)
            obs_canonical_hash = getattr(obs_sig, "canonical_hash", None)
            if (
                known_canonical_hash
                and obs_canonical_hash
                and known_canonical_hash != obs_canonical_hash
            ):
                schema_drift.append(obs_sig.name)
        return description_drift, schema_drift
