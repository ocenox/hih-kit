"""Access to the hih-spec files: JSON schemas and YAML rules.

The wheel ships `spec/schema` and `spec/rules` as `hih_core/_spec/`. In an editable
install that copy does not exist and the repository submodule `spec/` is used.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

import yaml
from referencing import Registry, Resource

# Version of hih-spec this kit implements (git tag of the `spec/` submodule).
SPEC_VERSION = "0.7.11"

_PACKAGED = Path(__file__).resolve().parent / "_spec"
_REPO = Path(__file__).resolve().parents[2] / "spec"


def spec_dir() -> Path:
    for candidate in (_PACKAGED, _REPO):
        if (candidate / "schema").is_dir() and (candidate / "rules").is_dir():
            return candidate
    raise FileNotFoundError("hih-spec not found (neither hih_core/_spec nor spec/ in the repository)")


def repo_spec_dir() -> Path | None:
    """The full spec checkout (with conformance cases), only available in the repository."""
    return _REPO if (_REPO / "conformance").is_dir() else None


@cache
def schemas() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in sorted((spec_dir() / "schema").glob("*.schema.json")):
        out[path.name.removesuffix(".schema.json")] = json.loads(path.read_text(encoding="utf-8"))
    return out


@cache
def registry() -> Registry:
    reg = Registry()
    for doc in schemas().values():
        reg = reg.with_resource(doc["$id"], Resource.from_contents(doc))
    return reg


@cache
def rules() -> dict[str, dict]:
    return {
        p.stem: yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted((spec_dir() / "rules").glob("*.yaml"))
    }


def status_machine() -> dict:
    return rules()["status-machine"]


def message_rules() -> dict:
    return rules()["messages"]


def revision_rules() -> dict:
    return rules()["revisions"]


def work_item_rules() -> dict:
    return rules()["work-items"]


def lint_rules() -> dict:
    return rules()["lint-rules"]


def spec_minor() -> str:
    """`Major.Minor` of SPEC_VERSION, as used in `.hih/config.yml` and the knowledge config."""
    return ".".join(SPEC_VERSION.split(".")[:2])


def pattern(name: str) -> str:
    """Regex of a definition in common.schema.json (e.g. `hihId`, `adrId`)."""
    return schemas()["common"]["$defs"][name]["pattern"]


def error_text(code: str) -> str:
    """German description of an error code from any rules file."""
    for doc in rules().values():
        text = (doc.get("error_codes") or {}).get(code)
        if text:
            return text
    return code
