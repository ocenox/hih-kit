"""PHP binding: PHPDoc with canonical `@hih` lines, symbols per §5 (`NS\\Class::member`), via tree-sitter-php."""

from __future__ import annotations

from tree_sitter import Node

from . import treesitter as ts
from .parser import Declaration, ParseResult, associate, parse_canonical, target

CLASS_KINDS = {
    "class_declaration": "class",
    "interface_declaration": "interface",
    "trait_declaration": "class",
    "enum_declaration": "class",
}


def _is_public(node: Node) -> bool:
    return all(ts.text_of(c) == "public" for c in node.children if c.type == "visibility_modifier")


def _native_lines(node: Node) -> list[int]:
    """Lines of `#[Hih(…)]` attributes on a declaration (also `#[\\Hih]`, `#[Ns\\Hih]`)."""
    lines = []
    for attr_list in (c for c in node.children if c.type == "attribute_list"):
        for attr in (n for n in ts.walk(attr_list) if n.type == "attribute"):
            name = attr.named_children[0] if attr.named_children else None
            if ts.text_of(name).lstrip("\\").split("\\")[-1] == "Hih":
                lines.append(ts.line(attr))
    return lines


class _Collector:
    def __init__(self) -> None:
        self.decls: list[Declaration] = []
        self.attribute_lines: set[int] = set()

    def add(self, node: Node, kind: str, symbol: str, name: Node, public: bool = True) -> Declaration:
        self.attribute_lines |= ts.lines_of([c for c in node.children if c.type == "attribute_list"])
        decl = Declaration(kind, symbol, ts.line(name), ts.end_line(node), public, _native_lines(node))
        self.decls.append(decl)
        return decl

    def top_level(self, nodes: list[Node], namespace: str) -> None:
        for node in nodes:
            if node.type == "namespace_definition":
                namespace = ts.text_of(node.child_by_field_name("name"))
                body = node.child_by_field_name("body")
                if body is not None:
                    self.top_level(body.named_children, namespace)
                    namespace = ""
                continue
            prefix = namespace + "\\" if namespace else ""
            if node.type in CLASS_KINDS:
                name = node.child_by_field_name("name")
                owner = self.add(node, CLASS_KINDS[node.type], prefix + ts.text_of(name), name)
                body = node.child_by_field_name("body")
                if body is not None:
                    self.members(body.named_children, owner)
            elif node.type == "function_definition":
                name = node.child_by_field_name("name")
                self.add(node, "function", prefix + ts.text_of(name), name)
            elif node.type == "const_declaration":
                for el in (c for c in node.named_children if c.type == "const_element"):
                    name = el.named_children[0]
                    self.add(node, "constant", prefix + ts.text_of(name), name)

    def members(self, nodes: list[Node], owner: Declaration) -> None:
        for node in nodes:
            public = owner.public and _is_public(node)
            if node.type == "method_declaration":
                name = node.child_by_field_name("name")
                self.add(node, "method", f"{owner.symbol}::{ts.text_of(name)}", name, public)
            elif node.type == "const_declaration":
                for el in (c for c in node.named_children if c.type == "const_element"):
                    name = el.named_children[0]
                    self.add(node, "constant", f"{owner.symbol}::{ts.text_of(name)}", name, public)
            elif node.type == "property_declaration":
                for el in (c for c in node.named_children if c.type == "property_element"):
                    name = el.named_children[0]
                    self.add(node, "property", f"{owner.symbol}::{ts.text_of(name)}", name, public)


def parse(path: str, text: str, language: str = "php") -> ParseResult:
    src = ts.parse("php", text)
    collector = _Collector()
    collector.top_level(src.root.named_children, "")
    decls = collector.decls
    result = ParseResult(path, "php", declarations=decls, symbols=True)
    pairs = associate(ts.comments(src), decls, src.lines, ts.code_lines(src), collector.attribute_lines)
    for comment, decl in pairs:
        tgt = target("file", path) if decl is None else target(decl.kind, path, decl.symbol)
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()
