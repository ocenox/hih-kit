"""Bash binding: `#` comments with canonical `@hih` lines, symbols `path:function` (§5, spec 0.5), via tree-sitter-bash.

Both `name() { … }` and `function name { … }` are function definitions; nested definitions get the
same `path:name` form. The shebang is a comment like any other; `#` inside strings is not one.
"""

from __future__ import annotations

import posixpath

from . import treesitter as ts
from .parser import Declaration, ParseResult, associate, parse_canonical, target


def file_stem(path: str) -> str:
    """Path without extension (`scripts/backup.sh` → `scripts/backup`)."""
    return posixpath.splitext(path)[0]


def parse(path: str, text: str, language: str = "bash") -> ParseResult:
    src = ts.parse("bash", text)
    stem = file_stem(path)
    decls: list[Declaration] = []
    for node in ts.walk(src.root):
        if node.type != "function_definition":
            continue
        name = node.child_by_field_name("name")
        if name is None:
            continue
        fn = ts.text_of(name)
        decls.append(Declaration("function", f"{stem}:{fn}", ts.line(name), ts.end_line(node), not fn.startswith("_")))
    result = ParseResult(path, "bash", declarations=decls, symbols=True)
    for comment, decl in associate(ts.comments(src), decls, src.lines, ts.code_lines(src)):
        tgt = target(decl.kind, path, decl.symbol) if decl is not None else target("file", path)
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()
