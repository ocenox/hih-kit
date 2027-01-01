"""Lint output formats: text, json (lint-report.schema.json), codeclimate (GitLab Code Quality)."""

from __future__ import annotations

import hashlib
import json

from . import spec
from .lint import LintResult

LABEL = {"error": "error", "warning": "warning"}


def text(result: LintResult) -> str:
    lines = [f"{f.file}:{f.line}: {LABEL[f.severity]} {f.code} {f.message}" for f in result.findings]
    summary = f"{result.errors} errors, {result.warnings} warnings in {len(result.files)} files (level {result.level}"
    summary += f", active HIH {result.active_hih})" if result.active_hih else ")"
    lines.append(summary)
    if result.skipped_rules:
        lines.append("Skipped for lack of input: " + ", ".join(result.skipped_rules))
    return "\n".join(lines)


def as_json(result: LintResult) -> str:
    return json.dumps(result.report(), ensure_ascii=False, indent=2)


def codeclimate(result: LintResult) -> str:
    mapping = spec.lint_rules()["output"]["codeclimate_severity"]
    issues = []
    for f in result.findings:
        fingerprint = hashlib.sha1(f"{f.code}:{f.file}:{f.line}:{f.message}".encode()).hexdigest()
        issues.append(
            {
                "type": "issue",
                "check_name": f.code,
                "description": f"{f.code} {f.message}",
                "categories": ["Style"],
                "severity": mapping[f.severity],
                "fingerprint": fingerprint,
                "location": {"path": f.file, "lines": {"begin": f.line}},
            }
        )
    return json.dumps(issues, ensure_ascii=False, indent=2)


def render(result: LintResult, fmt: str) -> str:
    if fmt == "json":
        return as_json(result)
    if fmt == "codeclimate":
        return codeclimate(result)
    return text(result)
