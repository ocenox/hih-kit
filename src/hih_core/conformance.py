"""Runner for the conformance cases of hih-spec (spec/conformance, format case.schema.json)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import statemachine, validate, workitems
from .annotations import parse_file
from .lint import LintInput, lint, parse_source, sidecar_mode


@dataclass
class CaseResult:
    path: Path
    kind: str
    ok: bool
    expected: object
    got: object


def case_files(root: Path) -> list[Path]:
    files = sorted(root.rglob("*.json"))
    return [p for p in files if p.name != "case.schema.json" and "files" not in p.relative_to(root).parts]


def _strip_record(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if k != "commit"}


def evaluate(case: dict, base: Path) -> tuple[object, object]:
    """(expected, got) for one case; `base` is the case directory (for `files/`)."""
    kind, exp = case["kind"], case["expected"]
    if kind == "schema":
        return exp, {"valid": validate.is_valid(case["schema"], case["document"])}
    if kind == "transition":
        got = statemachine.eval_transition(
            case["transition"],
            case["hih"],
            case["actor"],
            case.get("adl", []),
            case.get("message"),
        )
        return exp, got
    if kind == "message":
        got = statemachine.eval_message(case["hih"], case.get("thread", []), case.get("adl", []), case["message"])
        return exp, got
    if kind == "work_item":
        return exp, workitems.eval_work_item(case["tree"], case.get("hihs", []), case["action"])
    if kind == "annotation":
        text = (base / "files" / case["file"]).read_text(encoding="utf-8")
        result = parse_file(case["file"], text, case["language"])
        if case.get("sidecar"):
            # sidecar mode: the knowledge comes from `<file>.hih.md`, inline records are not used
            if not sidecar_mode(case["file"], case.get("config") or {}):
                raise ValueError(f"{case['file']} is not in sidecar mode according to `config`")
            side = (base / "files" / case["sidecar"]).read_text(encoding="utf-8")
            result = parse_source(case["sidecar"], side, "sidecar")
        expected = {"records": [_strip_record(r) for r in exp["records"]]}
        return expected, {"records": [_strip_record(r) for r in result.records]}
    if kind == "lint":
        files = []
        for f in case["files"]:
            text = (base / "files" / f["path"]).read_text(encoding="utf-8")
            files.append(parse_source(f["path"], text, f["language"]))
        hihs = case.get("hihs")
        active = None
        if case.get("active_hih"):
            active = next(h for h in hihs or [] if h["id"] == case["active_hih"])
        diff_files = case.get("diff_files")
        # the case names changed paths only, no changed lines
        diff = {f: set() for f in diff_files} if diff_files is not None else None
        inp = LintInput(
            files=files,
            config=case["config"],
            adl=case.get("adl"),
            hihs=hihs,
            active_hih=active,
            diff=diff,
            diff_files=diff_files,
        )
        result = lint(inp)
        got = [{k: f.as_dict()[k] for k in ("code", "severity", "file", "line")} for f in result.findings]
        return exp, {"findings": got}
    raise ValueError(f"unknown case kind {kind!r}")


def run_case(path: Path) -> CaseResult:
    case = json.loads(path.read_text(encoding="utf-8"))
    exp, got = evaluate(case, path.parent)
    return CaseResult(path, case["kind"], exp == got, exp, got)


def run_all(root: Path) -> list[CaseResult]:
    return [run_case(p) for p in case_files(root)]
