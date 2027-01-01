"""Java binding: Javadoc with canonical `@hih` lines, symbols `pkg.Type#member` (§5, spec 0.4), via tree-sitter-java."""

from __future__ import annotations

import posixpath

from tree_sitter import Node

from . import treesitter as ts
from .parser import Declaration, ParseResult, associate, parse_canonical, target

TYPES = {
    "class_declaration": "class",
    "record_declaration": "class",
    "enum_declaration": "class",
    "interface_declaration": "interface",
    "annotation_type_declaration": "interface",
}
# Types whose members are public without a modifier
IMPLICIT_PUBLIC = {"interface_declaration", "annotation_type_declaration"}
METHODS = {
    "method_declaration",
    "constructor_declaration",
    "compact_constructor_declaration",
    "annotation_type_element_declaration",
}
FIELDS = {"field_declaration", "constant_declaration"}
PACKAGE_INFO = "package-info.java"


def _modifiers(node: Node) -> Node | None:
    return next((c for c in node.named_children if c.type == "modifiers"), None)


def _modifier_words(node: Node) -> set[str]:
    mods = _modifiers(node)
    return {ts.text_of(c) for c in mods.children if not c.is_named} if mods is not None else set()


def _annotations(node: Node) -> list[Node]:
    mods = _modifiers(node)
    return [c for c in mods.named_children if c.type in ("annotation", "marker_annotation")] if mods else []


def _native_lines(annotations: list[Node]) -> list[int]:
    lines = []
    for ann in annotations:
        name = ann.child_by_field_name("name")
        if ts.text_of(name).split(".")[-1] == "Hih":
            lines.append(ts.line(ann))
    return lines


class _Collector:
    def __init__(self) -> None:
        self.decls: list[Declaration] = []
        self.annotation_lines: set[int] = set()

    def add(self, node: Node, kind: str, symbol: str, name: Node, public: bool) -> Declaration:
        annotations = _annotations(node)
        self.annotation_lines |= ts.lines_of(annotations)
        decl = Declaration(kind, symbol, ts.line(name), ts.end_line(node), public, _native_lines(annotations))
        self.decls.append(decl)
        return decl

    def type_decl(self, node: Node, qualified: str, public: bool) -> None:
        name = node.child_by_field_name("name")
        if name is None:
            return
        symbol = f"{qualified}.{ts.text_of(name)}" if qualified else ts.text_of(name)
        owner = self.add(node, TYPES[node.type], symbol, name, public)
        body = node.child_by_field_name("body")
        if body is not None:
            self.members(body, owner, node.type in IMPLICIT_PUBLIC)

    def members(self, body: Node, owner: Declaration, implicit_public: bool) -> None:
        for node in body.named_children:
            if node.type == "enum_body_declarations":
                self.members(node, owner, implicit_public)
                continue
            words = _modifier_words(node)
            public = owner.public and ("public" in words or (implicit_public and not words & {"private", "protected"}))
            if node.type in TYPES:
                self.type_decl(node, owner.symbol, public)
            elif node.type in METHODS:
                name = node.child_by_field_name("name")
                if name is not None:
                    self.add(node, "method", f"{owner.symbol}#{ts.text_of(name)}", name, public)
            elif node.type in FIELDS:
                constant = node.type == "constant_declaration" or implicit_public or {"static", "final"} <= words
                for var in (c for c in node.named_children if c.type == "variable_declarator"):
                    name = var.child_by_field_name("name")
                    kind = "constant" if constant else "property"
                    self.add(node, kind, f"{owner.symbol}#{ts.text_of(name)}", name, public)


def parse(path: str, text: str, language: str = "java") -> ParseResult:
    src = ts.parse("java", text)
    package_node = next((c for c in src.root.named_children if c.type == "package_declaration"), None)
    package = ts.text_of(package_node.named_children[0]) if package_node and package_node.named_children else ""
    collector = _Collector()
    for node in src.root.named_children:
        if node.type in TYPES:
            collector.type_decl(node, package, "public" in _modifier_words(node))
    decls = collector.decls
    result = ParseResult(path, "java", declarations=decls, symbols=True)
    is_package_info = posixpath.basename(path) == PACKAGE_INFO
    if is_package_info and package:
        result.module = package
    pairs = associate(ts.comments(src), decls, src.lines, ts.code_lines(src), collector.annotation_lines)
    for comment, decl in pairs:
        if decl is not None:
            tgt = target(decl.kind, path, decl.symbol)
        elif result.module:
            tgt = target("module", path, result.module)
        else:
            tgt = target("file", path)
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()
