"""Unit tests for audit_200 deep verification fixes (issue 1612)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.audit_200_deep_verification import (
    _passport_key,
    select_stratified_200,
)


def _make_passport(
    package_name: str | None, ecosystem: str | None
) -> dict[str, Any]:
    passport: dict[str, Any] = {
        "versions": [{"version": "1.0.0", "tool_signatures": []}]
    }
    if package_name is not None:
        passport["package_name"] = package_name
    if ecosystem is not None:
        passport["ecosystem"] = ecosystem
    return passport


def test_passport_key_includes_ecosystem_and_keeps_both_passports() -> None:
    npm_passport = _make_passport("shared-name", "npm")
    pypi_passport = _make_passport("shared-name", "pypi")

    assert _passport_key(npm_passport) != _passport_key(pypi_passport)

    selected = select_stratified_200([npm_passport, pypi_passport], seed=42, limit=10)
    assert len(selected) == 2
    assert {p["ecosystem"] for p in selected} == {"npm", "pypi"}


def test_passport_key_deduplicates_same_ecosystem_case_insensitively() -> None:
    first = _make_passport("same-pkg", "npm")
    second = _make_passport("same-pkg", "NPM")

    assert _passport_key(first) == _passport_key(second)

    selected = select_stratified_200([first, second], seed=42, limit=10)
    assert len(selected) == 1


def test_passport_key_falls_back_to_id_when_name_missing() -> None:
    first = _make_passport(None, None)
    second = _make_passport(None, None)

    assert _passport_key(first) == id(first)
    assert _passport_key(second) == id(second)
    assert _passport_key(first) != _passport_key(second)
