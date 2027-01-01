"""Bash, SQL and HCL/Terraform bindings, the sidecar file `<file>.hih.md` and HIH010 (hih-spec 0.5)."""

from __future__ import annotations

import io
import json
import sys

from conftest import git_commit_all, write

from hih_cli.main import main
from hih_core import knowledge, validate
from hih_core.annotations import parse_file, sidecar
from hih_core.lint import LintInput, lint, parse_source, sidecar_mode
from hih_core.store import open_store


def _targets(result) -> list[tuple]:
    return [(r["target"]["kind"], r["target"].get("symbol"), r["target"]["line"]) for r in result.records]


# AppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendix---
# Bash
# AppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendix---

BASH = """#!/bin/sh
# Header without an annotation

# @hih intent: Outer: naïve.
outer() {
  # @hih intent: Inner.
  inner() { :; }
  cat <<EOF
# @hih intent: no comment, heredoc
EOF
}

# @hih intent: With parentheses.
function both() {
  echo '# @hih intent: no comment'
}

# @hih intent: Set apart, applies to the file.

_helper() { :; }
"""


def test_bash_functions_nesting_heredoc_and_visibility():
    result = parse_file("bin/run.sh", BASH)
    assert result.issues == []
    assert _targets(result) == [
        ("function", "bin/run:outer", 4),
        ("function", "bin/run:inner", 6),
        ("function", "bin/run:both", 13),
        ("file", None, 18),
    ]
    public = {d.symbol: d.public for d in result.declarations}
    assert public == {"bin/run:outer": True, "bin/run:inner": True, "bin/run:both": True, "bin/run:_helper": False}


def test_bash_syntax_error_and_bad_key():
    result = parse_file("x.bash", "# @hih owner: me\nf() {\n  if then\n}\n")
    assert [i.line for i in result.issues] == [1] and result.records == []


# AppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendix---
# SQL
# AppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendix---

SQL = """/*
 * @hih intent: Customers,
 *   multi-tenant: naïve.
 */
CREATE TABLE IF NOT EXISTS "crm"."Customer" (id int);

-- @hih intent: T-SQL.
CREATE OR ALTER PROCEDURE dbo.[Month End] AS SELECT 1;

SELECT 'CREATE TABLE fake (a int)';
-- @hih intent: No symbol, applies to the file.
CREATE INDEX idx ON t (a);

-- @hih intent: Trigger, façade.
create trigger trg_audit after insert on t for each row execute function audit();

-- @hih intent: Materialized.
CREATE MATERIALIZED VIEW reporting.mv AS SELECT 1;
"""


def test_sql_variants_quoted_names_and_non_declarations():
    result = parse_file("db/schema.sql", SQL)
    assert result.issues == []
    decls = [(d.kind, d.symbol, d.line) for d in result.declarations]
    assert decls == [
        ("class", '"crm"."Customer"', 5),
        ("function", "dbo.[Month End]", 8),
        ("function", "trg_audit", 15),
        ("class", "reporting.mv", 18),
    ]
    targets = _targets(result)
    assert targets[0] == ("class", '"crm"."Customer"', 2)
    assert result.records[0]["value"] == "Customers, multi-tenant: naïve."
    assert ("function", "dbo.[Month End]", 7) in targets
    assert ("file", None, 11) in targets  # CREATE INDEX is no declaration
    assert ("function", "trg_audit", 14) in targets
    assert ("class", "reporting.mv", 17) in targets


def test_sql_comment_inside_body_belongs_to_declaration():
    text = (
        "CREATE FUNCTION f() RETURNS int AS $$\nBEGIN\n  -- @hih invariant: never negative\n  RETURN 1;\nEND;\n"
        "$$ LANGUAGE plpgsql;\n\nCREATE TABLE t (a int);\n"
    )
    result = parse_file("f.sql", text)
    assert _targets(result) == [("function", "f", 3)]
    assert [d.symbol for d in result.declarations] == ["f", "t"]


# AppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendix---
# HCL / Terraform
# AppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendix---

HCL = """# @hih intent: Infrastructure of the application.

terraform {
  required_version = ">= 1.6"
}

# @hih intent: Current image.
data "aws_ami" "ubuntu" {
  # @hih boundary: Only official images
  owners = ["099720109477"]
}

/* @hih intent: Default provider. */
provider "aws" {
  region = var.region
}

resource aws_instance web {
  ami = data.aws_ami.ubuntu.id
}

locals {
  a = 1
  # @hih intent: Second attribute.
  b = 2
}
"""


def test_hcl_addresses_nested_comments_and_unlabelled_blocks():
    result = parse_file("infra/main.tf", HCL)
    assert result.issues == []
    assert _targets(result) == [
        ("file", None, 1),
        ("resource", "data.aws_ami.ubuntu", 7),
        ("resource", "data.aws_ami.ubuntu", 9),
        ("resource", "provider.aws", 13),
        ("constant", "local.b", 24),
    ]
    assert [(d.kind, d.symbol) for d in result.declarations] == [
        ("resource", "data.aws_ami.ubuntu"),
        ("resource", "provider.aws"),
        ("resource", "aws_instance.web"),
        ("constant", "local.a"),
        ("constant", "local.b"),
    ]
    assert all(d.public for d in result.declarations)


# AppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendix---
# Sidecar
# AppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendix---

SIDECAR = """# report.xlsx

@hih intent: Monthly report.

    @hih intent: indented code block, no value – naïve

## class: Report

@hih intent: Class.

### Details

@hih invariant: level 3 does not change the target

~~~
@hih intent: code block
~~~

- @hih domain: Controlling
    with continuation

## memo: unknown

@hih intent: without a valid target

Appendix
--------

@hih x-owner: team-finance
"""


def test_sidecar_targets_code_blocks_headings_and_unknown_kind():
    result = sidecar.parse("docs/report.xlsx.hih.md", SIDECAR)
    assert result.language == "sidecar" and result.referent == "docs/report.xlsx"
    assert _targets(result) == [
        ("file", None, 3),
        ("class", "Report", 9),
        ("class", "Report", 13),
        ("class", "Report", 19),
        ("file", None, 29),
    ]
    assert result.records[3]["value"] == "Controlling with continuation"
    assert [(i.line, "memo" in i.message) for i in result.issues] == [(22, True)]
    assert [(s.kind, s.symbol, s.line) for s in result.sections] == [("class", "Report", 7)]
    for rec in result.records:
        assert rec["source"] == "sidecar" and rec["sidecar"] == "docs/report.xlsx.hih.md"
        assert rec["target"]["file"] == "docs/report.xlsx"
        assert validate.errors("annotation", rec) == []


def test_sidecar_mode_per_file():
    config = {"sidecar": {"include": ["legacy/**"], "exclude": ["legacy/new/**"]}}
    assert sidecar_mode("rules/a.prolog", config)  # no binding
    assert sidecar_mode("legacy/A.java", config)
    assert not sidecar_mode("legacy/new/B.java", config)
    assert not sidecar_mode("src/a.py", config)
    assert not sidecar_mode("src/a.py", {})


def test_sidecar_issues_and_records_point_to_sidecar():
    config = {"level": 1, "sidecar": {"include": ["legacy/**"]}}
    files = [
        parse_source("legacy/a.sh", "f() { :; }\n"),
        parse_source("legacy/a.sh.hih.md", "## function: legacy/a:f\n\n@hih adr: ADR-9999\n@hih owner: x\n"),
    ]
    result = lint(LintInput(files=files, config=config, adl=[], hihs=[]))
    got = [(f.code, f.file, f.line) for f in result.findings]
    assert got == [("HIH002", "legacy/a.sh.hih.md", 3), ("HIH001", "legacy/a.sh.hih.md", 4)]


# AppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendix---
# Project integration: lint, export, search, hook
# AppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendixAppendix---

CONFIG = """spec: '0.5'
level: 2
languages: [python, bash]
paths:
  include: [src/**, legacy/**, rules/**]
sidecar:
  include: [legacy/**]
"""


def _sidecar_project(root):
    write(root / ".hih/knowledge/config.yml", CONFIG)
    write(root / "src/app/__init__.py", '"""App.\n\nHIH:\n    intent: Application.\n"""\n')
    write(root / "legacy/backup.sh", "# @hih intent: inline, wrong place\n\ndump() { :; }\nrestore() { :; }\n")
    write(root / "legacy/backup.sh.hih.md", "# backup.sh\n\n## function: legacy/backup:dump\n\n@hih intent: Dump.\n")
    write(root / "rules/tariff.prolog", "tariff(a).\n")
    write(root / "rules/tariff.prolog.hih.md", "@hih intent: Tariff rules.\n")
    write(root / "rules/gone.prolog.hih.md", "@hih intent: Gone.\n")


def test_lint_project_with_sidecars(project, capsys):
    _sidecar_project(project)
    assert main(["lint", "--format", "json"]) == 1
    report = json.loads(capsys.readouterr().out)
    got = [(f["code"], f["file"], f["line"]) for f in report["findings"]]
    assert got == [
        ("HIH010", "legacy/backup.sh", 1),  # inline @hih in sidecar mode
        ("HIH005", "legacy/backup.sh", 4),  # restore has no intent in the sidecar
        ("HIH010", "rules/gone.prolog.hih.md", 1),  # sidecar without referent
    ]
    # linting only the sidecar still checks against the referent's declarations
    write(project / "legacy/backup.sh.hih.md", "## function: legacy/backup:nothing\n\n@hih intent: Nothing.\n")
    assert main(["lint", "--format", "json", "--files", "legacy/backup.sh.hih.md"]) == 1
    got = {(f["code"], f["file"], f["line"]) for f in json.loads(capsys.readouterr().out)["findings"]}
    assert ("HIH010", "legacy/backup.sh.hih.md", 1) in got


def test_export_and_search_contain_sidecar_records(project, capsys):
    _sidecar_project(project)
    base = git_commit_all(project)
    assert main(["export", "--json", "--no-adl"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert validate.errors("annotation-export", doc) == []
    side = [(r["target"]["file"], r["sidecar"], r["value"]) for r in doc["records"] if r["source"] == "sidecar"]
    assert side == [
        ("legacy/backup.sh", "legacy/backup.sh.hih.md", "Dump."),
        ("rules/tariff.prolog", "rules/tariff.prolog.hih.md", "Tariff rules."),
    ]
    # records at the wrong place are not exported
    values = {r["value"] for r in doc["records"]}
    assert "inline, wrong place" not in values and "Gone." not in values

    hits = knowledge.search(open_store(project), "Tariff rules")["hits"]
    assert hits[0]["file"] == "rules/tariff.prolog" and hits[0]["sidecar"] == "rules/tariff.prolog.hih.md"

    # delta: a changed sidecar stands for its referent; a deleted one empties it
    write(project / "rules/tariff.prolog.hih.md", "@hih intent: New tariff rules.\n")
    (project / "legacy/backup.sh.hih.md").unlink()
    git_commit_all(project, "sidecars")
    assert main(["export", "--json", "--no-adl", "--base", base]) == 0
    delta = json.loads(capsys.readouterr().out)
    assert validate.errors("annotation-export", delta) == []
    assert delta["files"] == ["legacy/backup.sh", "rules/tariff.prolog"]
    assert [(r["target"]["file"], r["value"]) for r in delta["records"]] == [
        ("rules/tariff.prolog", "New tariff rules.")
    ]


def _hook(monkeypatch, capsys, path) -> tuple[int, dict | None]:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"file_path": str(path)}})))
    code = main(["lint", "--hook", "post-edit"])
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else None


def test_hook_points_to_sidecar(project, monkeypatch, capsys):
    _sidecar_project(project)
    write(project / "legacy/backup.sh", "dump() { :; }\nrestore() { :; }\n")
    write(project / "legacy/backup.sh.hih.md", "## function: legacy/backup:dump\n\n@hih intent: Dump.\n")
    # a file in sidecar mode: blocked by HIH005 (restore), with the hint to the sidecar
    code, out = _hook(monkeypatch, capsys, project / "legacy/backup.sh")
    assert code == 2 and "HIH005" in out["reason"] and "legacy/backup.sh.hih.md" in out["reason"]
    # a file without binding: hint only, as context
    code, out = _hook(monkeypatch, capsys, project / "rules/tariff.prolog")
    assert code == 0 and "rules/tariff.prolog.hih.md" in out["hookSpecificOutput"]["additionalContext"]
    # edits of the sidecar itself are linted
    write(project / "legacy/backup.sh.hih.md", "## function: legacy/backup:dump\n\n@hih owner: x\n")
    code, out = _hook(monkeypatch, capsys, project / "legacy/backup.sh.hih.md")
    assert code == 2 and "legacy/backup.sh.hih.md:3" in out["reason"]
    # unrelated files without binding and without sidecar get no hint
    code, out = _hook(monkeypatch, capsys, write(project / "src/data.json", "{}\n"))
    assert (code, out) == (0, None)
