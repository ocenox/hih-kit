"""All conformance cases of hih-spec (spec/conformance), every kind."""

from __future__ import annotations

from collections import Counter

import pytest

from hih_core import conformance, spec

ROOT = spec.repo_spec_dir()
CASES = conformance.case_files(ROOT / "conformance") if ROOT else []


def test_cases_found():
    assert ROOT is not None, "spec/ submodule is missing (git submodule update --init)"
    kinds = Counter(conformance.run_case(p).kind for p in CASES)
    assert set(kinds) == {"schema", "transition", "message", "work_item", "annotation", "lint"}
    assert len(CASES) == 157


@pytest.mark.parametrize("path", CASES, ids=lambda p: str(p.relative_to(ROOT / "conformance")))
def test_case(path):
    result = conformance.run_case(path)
    assert result.got == result.expected


def test_spec_version_matches_submodule():
    assert f"**{spec.SPEC_VERSION}**" in (ROOT / "README.md").read_text(encoding="utf-8")
