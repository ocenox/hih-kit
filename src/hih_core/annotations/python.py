"""Python binding: docstring section `HIH:` and canonical lines, symbols as dotted module paths.

Read through tree-sitter-python (§9), so a syntax error does not stop the rest of the file from being read.
"""

from __future__ import annotations

import posixpath

from tree_sitter import Node

from . import treesitter as ts
from .parser import CommentLine, Declaration, ParseResult, associate, parse_canonical, parse_python_section, target

DEFINITIONS = {"function_definition", "class_definition"}
NATIVE = ("Hih", "hih")


def module_name(path: str) -> str:
    root, _ = posixpath.splitext(path)
    parts = root.split("/")
    if parts and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) or "."


def _statements(body: Node | None) -> list[Node]:
    """Statements of a module or block; statements inside ERROR nodes count as well (error tolerance)."""
    out: list[Node] = []
    for node in body.named_children if body is not None else []:
        if node.type == "ERROR":
            out += _statements(node)
        elif node.type != "comment":
            out.append(node)
    return out


def _docstring_node(body: Node | None) -> Node | None:
    """The string of the first statement, if it is a plain (not f-, not byte) string literal."""
    stmts = _statements(body)
    first = stmts[0] if stmts else None
    if first is None or first.type != "expression_statement" or first.named_child_count != 1:
        return None
    string = first.named_children[0]
    if string.type != "string":
        return None
    start = next((c for c in string.children if c.type == "string_start"), None)
    if start is None or any(ch in ts.text_of(start).lower() for ch in "fb"):
        return None
    return string


def _docstring_lines(src: ts.Source, node: Node) -> list[CommentLine]:
    """Raw docstring lines (without quotes) with exact line numbers and columns."""
    start = next(c for c in node.children if c.type == "string_start")
    end = next((c for c in node.children if c.type == "string_end"), None)
    (sl, _), (el, _) = start.end_point, (end.start_point if end is not None else node.end_point)
    sc = src.col(start.end_point)
    ec = src.col(end.start_point) if end is not None else src.col(node.end_point)
    out: list[CommentLine] = []
    for ln in range(sl, el + 1):
        raw = src.lines[ln]
        begin = sc if ln == sl else 0
        stop = ec if ln == el else len(raw)
        seg = raw[begin:stop]
        stripped = seg.lstrip()
        out.append(CommentLine(ln + 1, stripped.rstrip(), begin + len(seg) - len(stripped)))
    return out


def _native_lines(decorators: list[Node]) -> list[int]:
    lines = []
    for dec in decorators:
        expr = dec.named_children[0] if dec.named_children else None
        if expr is not None and expr.type == "call":
            expr = expr.child_by_field_name("function")
        if ts.text_of(expr).split(".")[-1].strip() in NATIVE:
            lines.append(ts.line(dec))
    return lines


def _assigned_names(stmt: Node) -> list[Node]:
    """Plain names bound by `a = 1`, `a = b = 1` and `a: int [= 1]` (no tuples, attributes or `+=`)."""
    if stmt.type != "expression_statement" or stmt.named_child_count != 1:
        return []
    node = stmt.named_children[0]
    names = []
    while node is not None and node.type == "assignment":
        left = node.child_by_field_name("left")
        if left is not None and left.type == "identifier":
            names.append(left)
        node = node.child_by_field_name("right")
    return names


class _Collector:
    def __init__(self) -> None:
        self.pairs: list[tuple[Declaration, Node | None]] = []
        self.decorator_lines: set[int] = set()

    def body(self, nodes: list[Node], prefix: str, owner: str | None, public: bool) -> None:
        """owner: None (module), 'class' or 'function'."""
        for node in nodes:
            decorators: list[Node] = []
            span = node
            if node.type == "decorated_definition":
                decorators = [c for c in node.named_children if c.type == "decorator"]
                self.decorator_lines |= ts.lines_of(decorators)
                node = node.child_by_field_name("definition")
                if node is None:
                    continue
            if node.type in DEFINITIONS:
                self.definition(node, span, decorators, prefix, owner, public)
            elif owner != "function":
                for name in _assigned_names(node):
                    kind = "constant" if owner is None else "property"
                    text = ts.text_of(name)
                    decl = Declaration(
                        kind, f"{prefix}.{text}", ts.line(node), ts.end_line(node), public and not text.startswith("_")
                    )
                    self.pairs.append((decl, None))

    def definition(
        self, node: Node, span: Node, decorators: list[Node], prefix: str, owner: str | None, public: bool
    ) -> None:
        name = node.child_by_field_name("name")
        if name is None:
            return
        text = ts.text_of(name)
        symbol = f"{prefix}.{text}"
        is_public = public and owner != "function" and not text.startswith("_")
        if node.type == "class_definition":
            kind, child_owner = "class", "class"
        else:
            kind, child_owner = ("method" if owner == "class" else "function"), "function"
        decl = Declaration(kind, symbol, ts.line(name), ts.end_line(span), is_public, _native_lines(decorators))
        body = node.child_by_field_name("body")
        self.pairs.append((decl, _docstring_node(body)))
        self.body(_statements(body), symbol, child_owner, is_public)


def parse(path: str, text: str, language: str = "python") -> ParseResult:
    src = ts.parse("python", text)
    is_init = posixpath.basename(path) == "__init__.py"
    mod = module_name(path)
    file_target = target("module", path, mod) if is_init else target("file", path)
    collector = _Collector()
    collector.body(_statements(src.root), mod, None, True)
    decls = [d for d, _ in collector.pairs]
    result = ParseResult(path, "python", declarations=decls, symbols=True)

    docstrings = [(file_target, _docstring_node(src.root))]
    docstrings += [(target(d.kind, path, d.symbol), node) for d, node in collector.pairs]
    for tgt, node in docstrings:
        if node is None:
            continue
        lines = _docstring_lines(src, node)
        recs, issues, consumed = parse_python_section(lines, tgt)
        crecs, cissues = parse_canonical(lines, tgt, skip=consumed)
        result.records += recs + crecs
        result.issues += issues + cissues

    pairs = associate(ts.comments(src), decls, src.lines, ts.code_lines(src), collector.decorator_lines)
    for comment, decl in pairs:
        tgt = file_target if decl is None else target(decl.kind, path, decl.symbol)
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()
