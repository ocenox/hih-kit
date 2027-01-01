"""TypeScript/JavaScript binding: JSDoc/TSDoc with canonical lines, symbols `path:Name` and `path:Class.member`.

Uses tree-sitter-typescript (`.ts`, `.mts`, `.cts`, `tsx` for `.tsx`) and tree-sitter-javascript
(`.js`, `.jsx`, `.mjs`, `.cjs`).
"""

from __future__ import annotations

import posixpath

from tree_sitter import Node

from . import treesitter as ts
from .parser import Declaration, ParseResult, associate, parse_canonical, target

INDEX_FILES = {"index.ts", "index.tsx", "index.js", "index.jsx", "index.mjs", "index.cjs"}
FUNCTION_VALUES = {"arrow_function", "function_expression", "function", "generator_function"}
CLASSES = {"class_declaration", "abstract_class_declaration"}
FUNCTIONS = {"function_declaration", "generator_function_declaration", "function_signature"}
VARIABLES = {"lexical_declaration", "variable_declaration"}
METHODS = {"method_definition", "method_signature", "abstract_method_signature"}
FIELDS = {"public_field_definition", "field_definition", "property_signature"}


def module_path(path: str) -> str:
    root, _ = posixpath.splitext(path)
    return root


def grammar_for(path: str, language: str) -> str:
    ext = posixpath.splitext(path)[1].lower()
    if ext == ".tsx":
        return "tsx"
    if ext in (".js", ".jsx", ".mjs", ".cjs"):
        return "javascript"
    return "typescript" if language == "typescript" else "javascript"


def _decorators(node: Node) -> list[Node]:
    """Decorators of a declaration: own children (JS, non-exported TS classes) and preceding siblings
    (TS class members, `export` statements)."""
    own = [c for c in node.children if c.type == "decorator"]
    before = []
    sib = node.prev_named_sibling
    while sib is not None and sib.type == "decorator":
        before.append(sib)
        sib = sib.prev_named_sibling
    return own + before


def _native_lines(decorators: list[Node]) -> list[int]:
    lines = []
    for dec in decorators:
        expr = dec.named_children[0] if dec.named_children else None
        if expr is not None and expr.type == "call_expression":
            expr = expr.child_by_field_name("function")
        if ts.text_of(expr).split(".")[-1] == "Hih":
            lines.append(ts.line(dec))
    return lines


def _member_public(node: Node, name: Node) -> bool:
    if name.type == "private_property_identifier":
        return False
    modifiers = (ts.text_of(c) for c in node.children if c.type == "accessibility_modifier")
    return not any(m in ("private", "protected") for m in modifiers)


class _Collector:
    def __init__(self, base: str) -> None:
        self.base = base
        self.decls: list[Declaration] = []
        self.decorator_lines: set[int] = set()

    def add(self, kind: str, symbol: str, name: Node, span: Node, public: bool, decorators: list[Node]) -> Declaration:
        self.decorator_lines |= ts.lines_of(decorators)
        decl = Declaration(kind, symbol, ts.line(name), ts.end_line(span), public, _native_lines(decorators))
        self.decls.append(decl)
        return decl

    def top_level(self, nodes: list[Node]) -> None:
        for node in nodes:
            exported, span, decorators = False, node, []
            if node.type == "export_statement":
                exported, decorators = True, [c for c in node.children if c.type == "decorator"]
                node = node.child_by_field_name("declaration") or node.child_by_field_name("value")
                if node is None:
                    continue
            if node.type == "ambient_declaration":  # `declare …`
                inner = [c for c in node.named_children if c.type != "comment"]
                if not inner:
                    continue
                node = inner[0]
            self.declaration(node, span, exported, decorators + _decorators(node))

    def declaration(self, node: Node, span: Node, exported: bool, decorators: list[Node]) -> None:
        name = node.child_by_field_name("name")
        if node.type in CLASSES or node.type == "interface_declaration":
            if name is None:
                return
            kind = "class" if node.type in CLASSES else "interface"
            owner = self.add(kind, f"{self.base}:{ts.text_of(name)}", name, span, exported, decorators)
            body = node.child_by_field_name("body")
            if body is not None:
                self.members(body.named_children, owner)
        elif node.type == "enum_declaration" and name is not None:
            self.add("class", f"{self.base}:{ts.text_of(name)}", name, span, exported, decorators)
        elif node.type == "type_alias_declaration" and name is not None:
            self.add("interface", f"{self.base}:{ts.text_of(name)}", name, span, exported, decorators)
        elif node.type in FUNCTIONS and name is not None:
            self.add("function", f"{self.base}:{ts.text_of(name)}", name, span, exported, decorators)
        elif node.type in VARIABLES:
            for var in (c for c in node.named_children if c.type == "variable_declarator"):
                var_name, value = var.child_by_field_name("name"), var.child_by_field_name("value")
                if var_name is None or var_name.type != "identifier":
                    continue  # destructuring
                kind = "function" if value is not None and value.type in FUNCTION_VALUES else "constant"
                self.add(kind, f"{self.base}:{ts.text_of(var_name)}", var_name, span, exported, decorators)
        elif node.type == "expression_statement":
            # obj.name = function … / obj.name = (…) => … (symbol path:obj.name)
            expr = node.named_children[0] if node.named_children else None
            if expr is None or expr.type != "assignment_expression":
                return
            left, right = expr.child_by_field_name("left"), expr.child_by_field_name("right")
            if left is None or right is None:
                return
            if left.type == "member_expression" and right.type in FUNCTION_VALUES:
                self.add("method", f"{self.base}:{ts.text_of(left)}", left, span, True, [])

    def members(self, nodes: list[Node], owner: Declaration) -> None:
        for node in nodes:
            if node.type in METHODS:
                kind = "method"
            elif node.type in FIELDS:
                kind = "property"
            else:
                continue
            name = node.child_by_field_name("name") or node.child_by_field_name("property")
            if name is None:
                continue
            public = owner.public and _member_public(node, name)
            self.add(kind, f"{owner.symbol}.{ts.text_of(name)}", name, node, public, _decorators(node))


def parse(path: str, text: str, language: str = "typescript") -> ParseResult:
    src = ts.parse(grammar_for(path, language), text)
    collector = _Collector(module_path(path))
    collector.top_level(src.root.named_children)
    decls = collector.decls
    result = ParseResult(path, language, declarations=decls, symbols=True)
    is_index = posixpath.basename(path) in INDEX_FILES
    module = posixpath.dirname(path) or "."
    pairs = associate(ts.comments(src), decls, src.lines, ts.code_lines(src), collector.decorator_lines)
    for comment, decl in pairs:
        if decl is not None:
            tgt = target(decl.kind, path, decl.symbol)
        elif is_index:
            tgt = target("module", path, module)
        else:
            tgt = target("file", path)
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()
