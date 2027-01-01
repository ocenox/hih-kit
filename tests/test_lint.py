"""Lint rules beyond the conformance cases (HIH005, HIH006 targets, HIH007, HIH009) and the example project."""

from __future__ import annotations

import json
import subprocess

from conftest import write

from hih_cli.main import main
from hih_core import validate
from hih_core.annotations import parse_file
from hih_core.lint import LintInput, lint

PHP = """<?php

namespace Shop;

/**
 * @hih intent: Shopping cart.
 */
final class Cart
{
    public function add(Item $item): void {}

    private function recalc(): void {}

    function legacy() {}
}
"""

TS = """/** @hih intent: Calculates. */
export function sum(a: number): number { return a; }

export function noDoc(): void {}

function internal(): void {}

export class Box {
  /** @hih intent: Opens the café. */
  open(): void {}
  close(): void {}
  private hidden(): void {}
}
"""

PY = '''"""Package.

HIH:
    intent: Demo package.
"""


def public():
    pass


def _private():
    pass


class Service:
    """@hih intent: Service."""

    def run(self):
        pass

    def __init__(self):
        pass
'''


def _codes(files, **kw) -> list[tuple[str, str, int]]:
    config = kw.pop("config", {"spec": "0.2", "level": 2})
    res = lint(LintInput(files=files, config=config, adl=[], hihs=[], **kw))
    return [(f.code, f.file, f.line) for f in res.findings]


def test_hih005_public_symbols():
    files = [parse_file("src/Shop/Cart.php", PHP), parse_file("src/box.ts", TS), parse_file("src/demo/__init__.py", PY)]
    found = _codes(files)
    assert ("HIH005", "src/Shop/Cart.php", 10) in found  # public add
    assert ("HIH005", "src/Shop/Cart.php", 14) in found  # no modifier = public
    assert ("HIH005", "src/Shop/Cart.php", 12) not in found  # private
    assert ("HIH005", "src/box.ts", 4) in found  # exported, no intent
    assert ("HIH005", "src/box.ts", 6) not in found  # not exported
    assert ("HIH005", "src/box.ts", 11) in found  # public member of exported class
    assert ("HIH005", "src/box.ts", 12) not in found  # private member
    assert ("HIH005", "src/demo/__init__.py", 8) in found  # public()
    assert ("HIH005", "src/demo/__init__.py", 19) in found  # Service.run
    assert not any(c == "HIH005" and line in (12, 22) for c, f, line in found if f.endswith(".py"))


def test_hih005_module_intent():
    files = [parse_file("src/empty/__init__.py", ""), parse_file("src/demo/__init__.py", PY)]
    found = _codes(files)
    assert ("HIH005", "src/empty/__init__.py", 1) in found
    assert ("HIH005", "src/demo/__init__.py", 1) not in found


def test_hih005_disabled_below_level_2():
    assert not [
        c for c in _codes([parse_file("src/box.ts", TS)], config={"spec": "0.2", "level": 1}) if c[0] == "HIH005"
    ]


def _hih(expected):
    return {
        "spec_version": "0.2.1",
        "id": "HIH-7k3f2q",
        "title": "T",
        "status": "verified",
        "version": 1,
        "requirement": {"what": "a", "why": "b"},
        "expected_annotations": expected,
    }


def test_hih006_without_annotation_uses_declaration_and_file_line():
    files = [parse_file("src/box.ts", TS), parse_file("sql/x.sql", "SELECT 1;\n")]
    hih = _hih(
        [
            {"target": "src/box:noDoc", "keys": {"intent": "required"}},
            {"target": "file:sql/x.sql", "keys": {"adr": ["ADR-0001"]}},
            {"target": "src/elsewhere:fn", "keys": {"intent": "required"}},
        ]
    )
    assert validate.is_valid("hih", hih)
    found = [c for c in _codes(files, active_hih=hih) if c[0] == "HIH006"]
    assert found == [("HIH006", "sql/x.sql", 1), ("HIH006", "src/box.ts", 4)]


def test_hih007_intent_changed_heuristic():
    file = parse_file("src/box.ts", TS)
    hih = _hih([{"target": "src/box:sum", "keys": {"intent": "changed"}}])
    config = {"spec": "0.2", "level": 1}
    assert ("HIH007", "src/box.ts", 1) in _codes([file], active_hih=hih, diff={"src/box.ts": {2}}, config=config)
    assert not _codes([file], active_hih=hih, diff={"src/box.ts": {1, 2}}, config=config)
    assert not _codes([file], active_hih=hih, diff={"src/box.ts": {11}}, config=config)


def test_hih009_mixed_native_and_doc():
    php = "<?php\n/**\n * @hih intent: X.\n */\n#[Hih(intent: 'X')]\nfunction f() {}\n"
    assert ("HIH009", "a.php", 5) in _codes([parse_file("a.php", php)], config={"spec": "0.2", "level": 1})


def test_comment_inside_body_belongs_to_enclosing_symbol():
    php = "<?php\nclass A\n{\n    public function f()\n    {\n        // @hih invariant: never negative\n    }\n}\n"
    rec = parse_file("A.php", php).records[0]
    assert rec["target"] == {"kind": "method", "symbol": "A::f", "file": "A.php", "line": 6}


def test_python_symbol_names():
    recs = parse_file("src/demo/__init__.py", PY).records
    assert recs[0]["target"] == {"kind": "module", "symbol": "demo", "file": "src/demo/__init__.py", "line": 4}
    assert recs[1]["target"]["symbol"] == "demo.Service"


def test_example_project_is_clean(example, capsys):
    assert main(["lint"]) == 0
    assert main(["lint", "--hih", "HIH-119ha0", "--format", "json"]) == 0
    out = capsys.readouterr().out
    report = json.loads(out[out.index("{") :])
    assert validate.is_valid("lint-report", report)
    assert report["findings"] == [] and report["active_hih"] == "HIH-119ha0"
    assert main(["validate"]) == 0
    capsys.readouterr()
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "HIH-119ha0" in out and "HIH-sg5g2f" in out and "LL-erb9at" in out


def test_example_expected_annotation_missing(example, capsys):
    service = example / "src/todo/service.py"
    service.write_text(
        service.read_text(encoding="utf-8").replace("            invariant: Completed todos are never overdue\n", ""),
        encoding="utf-8",
    )
    assert main(["lint", "--hih", "HIH-119ha0", "--format", "codeclimate"]) == 0  # invariant below level 3: warning
    issues = json.loads(capsys.readouterr().out)
    assert [(i["check_name"], i["severity"]) for i in issues] == [("HIH006", "minor")]


def test_diff_mode(example, capsys):
    subprocess.run(["git", "init", "-q"], cwd=example, check=True)
    subprocess.run(["git", "add", "."], cwd=example, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "init"],
        cwd=example,
        check=True,
    )
    assert main(["lint", "--diff", "HEAD"]) == 0
    assert "in 0 files" in capsys.readouterr().out
    write(example / "src/todo/extra.py", '"""@hih Intent: naïve"""\n')
    assert main(["lint", "--diff", "HEAD"]) == 1
    out = capsys.readouterr().out
    assert "src/todo/extra.py:1" in out and "HIH001" in out


def test_js_function_expressions_and_member_assignments_are_symbols():
    js = """var app = {};

/**
 * @hih intent: Checks the required fields: naïve.
 */
app.validateForm = function (form) {
  return true;
};

/** @hih intent: Shows the thank-you message. */
const showThanks = () => {};

/** @hih intent: Submits. */
window.app.submit = async (event) => {};
"""
    result = parse_file("app.js", js)
    symbols = {(r["target"]["kind"], r["target"].get("symbol")) for r in result.records}
    assert symbols == {
        ("method", "app:app.validateForm"),
        ("function", "app:showThanks"),
        ("method", "app:window.app.submit"),
    }


def test_tree_sitter_ignores_comment_syntax_in_strings():
    ts = """const tpl = `
/** @hih intent: no comment */
`;
const s = "/* @hih intent: not this either */";

/** @hih intent: Real. */
export const real = 1;
"""
    recs = parse_file("src/a.ts", ts).records
    assert [(r["value"], r["target"]["symbol"]) for r in recs] == [("Real.", "src/a:real")]


def test_ts_decorators_native_and_tsx():
    ts = """/** @hih intent: Component. */
@Component({ selector: 'x' })
export class Widget {
  /** @hih intent: Draws. */
  @Input()
  @Hih({ intent: 'Draws.' })
  render(): void {}
}
"""
    result = parse_file("src/widget.ts", ts)
    assert [(r["target"]["kind"], r["target"]["symbol"]) for r in result.records] == [
        ("class", "src/widget:Widget"),
        ("method", "src/widget:Widget.render"),
    ]
    assert ("HIH009", "src/widget.ts", 6) in _codes([result], config={"spec": "0.2", "level": 1})

    tsx = "/** @hih intent: Displays. */\nexport const View = () => <div>{'/* x */'}</div>;\n"
    recs = parse_file("src/view.tsx", tsx).records
    assert recs[0]["target"] == {"kind": "function", "symbol": "src/view:View", "file": "src/view.tsx", "line": 1}


def test_php_namespace_block_attributes_and_properties():
    php = """<?php
namespace Shop {
    /** @hih intent: Warehouse. */
    #[Entity]
    class Stock
    {
        /** @hih invariant: never negative */
        private int $count = 0;

        /** @hih intent: Limit. */
        public const MAX = 10;
    }
}
"""
    recs = parse_file("src/Stock.php", php).records
    assert [(r["target"]["kind"], r["target"]["symbol"]) for r in recs] == [
        ("class", "Shop\\Stock"),
        ("property", "Shop\\Stock::$count"),
        ("constant", "Shop\\Stock::MAX"),
    ]


def test_python_syntax_error_still_reads_annotations():
    text = 'def f(:\n    pass\n\n\ndef g():\n    """@hih intent: Afterwards."""\n'
    result = parse_file("src/x.py", text)
    assert result.issues == []
    assert [(r["target"]["symbol"], r["value"]) for r in result.records] == [("x.g", "Afterwards.")]


def _symbols(result) -> list[tuple[str, str]]:
    return [(r["target"]["kind"], r["target"].get("symbol")) for r in result.records]


def test_java_symbols_visibility_and_text_blocks():
    java = '''package com.acme;

/** @hih intent: Warehouse. */
public interface Store {
    /** @hih invariant: Upper limit */
    int LIMIT = 10;

    /** @hih intent: Stores. */
    void save();

    /** @hih intent: Entry. */
    class Entry {}
}

enum Level {
    /** @hih intent: low */
    LOW;

    void raise() {
        // @hih invariant: never above HIGH, naïve
        String doc = """
            /** @hih intent: no comment */
            """;
    }
}
'''
    result = parse_file("src/main/java/com/acme/Store.java", java)
    assert _symbols(result) == [
        ("interface", "com.acme.Store"),
        ("constant", "com.acme.Store#LIMIT"),
        ("method", "com.acme.Store#save"),
        ("class", "com.acme.Store.Entry"),
        ("class", "com.acme.Level"),
        ("method", "com.acme.Level#raise"),
    ]
    public = {d.symbol for d in result.declarations if d.public}
    assert public == {"com.acme.Store", "com.acme.Store#LIMIT", "com.acme.Store#save", "com.acme.Store.Entry"}


def test_csharp_comment_blocks_and_file_scoped_namespace():
    """Must hold for every grammar version: older ones have one node per `///` line and flat namespaces."""
    cs = """namespace Shop.Cart;

/// <summary>Größe</summary>
/// @hih intent: Class.
public class Box
{
    /// Text.
    ///
    ///   @hih intent: Naïve sum.
    ///   @hih adr: ADR-0001
    public int Sum() => 1; /// @hih intent: trailing
    /// <hih key="intent">Next.</hih>
    public int Next { get; }
}
"""
    for text in (cs, cs.replace("\n", "\r\n")):
        result = parse_file("src/Box.cs", text)
        assert result.issues == []
        assert [(r["key"], r["value"], r["target"]["symbol"], r["target"]["line"]) for r in result.records] == [
            ("intent", "Class.", "Shop.Cart.Box", 4),
            ("intent", "Naïve sum.", "Shop.Cart.Box.Sum", 9),
            ("adr", "ADR-0001", "Shop.Cart.Box.Sum", 10),
            ("intent", "trailing", "Shop.Cart.Box.Sum", 11),
            ("intent", "Next.", "Shop.Cart.Box.Next", 12),
        ]


def test_csharp_namespaces_members_and_xml_errors():
    cs = """namespace Outer
{
    namespace Inner
    {
        public class Box
        {
            /// <hih key="intent">Is triggered: naïve.</hih>
            public event EventHandler Opened;

            /// <hih>without a key</hih>
            public int Size { get; }

            /// <summary>broken & irrelevant</summary>
            public void Open() { var s = @"/* @hih intent: no */"; }

            /// <hih key="intent">broken & relevant</hih>
            public void Close() { }

            int hidden;
        }
    }
}
"""
    result = parse_file("src/Box.cs", cs)
    assert _symbols(result) == [("property", "Outer.Inner.Box.Opened")]
    assert [(i.line, i.message.split(":")[0]) for i in result.issues] == [
        (10, "`<hih>` without attribute `key`"),
        (16, "Doc comment with `<hih>` is not well-formed XML"),
    ]
    assert not next(d for d in result.declarations if d.symbol == "Outer.Inner.Box.hidden").public
