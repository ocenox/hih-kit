"""Rust binding (§4 group A, §5, spec 0.5) via tree-sitter-rust.

Symbols `<crate>::<module path>::Item`: the crate is the directory that contains `src/` (`crate` if
`src/` is at the repository root), the module path comes from the file under `src/` (`lib.rs`,
`main.rs` = crate root, `a/mod.rs` and `a.rs` = `a`) plus inline `mod`. Methods of `impl`/`trait`
are `…::Type::method`. `///` belongs to the following item, `//!` to the enclosing module.
Public: `pub` without restriction (`pub(crate)` etc. are not).
"""

from __future__ import annotations

import posixpath

from tree_sitter import Node

from . import treesitter as ts
from .parser import Declaration, ParseResult, associate, parse_canonical, target

CRATE_ROOTS = {"lib", "main"}
RECORDS = {"struct_item", "enum_item", "union_item"}
FUNCTIONS = {"function_item", "function_signature_item"}
CONSTANTS = {"const_item", "static_item"}
ATTRIBUTES = {"attribute_item", "inner_attribute_item"}


def module_path(path: str) -> list[str]:
    """`billing/src/discount.rs` → ['billing', 'discount']; `src/lib.rs` → ['crate']."""
    parts = path.split("/")
    if "src" in parts[:-1]:
        i = parts.index("src")
        crate, rest = (parts[i - 1] if i > 0 else "crate"), parts[i + 1 :]
    else:  # no `src/` (build scripts, tests, examples): path relative to the crate
        crate, rest = "crate", parts
    rest = [*rest[:-1], posixpath.splitext(rest[-1])[0]]
    if rest[-1] == "mod" or (len(rest) == 1 and rest[0] in CRATE_ROOTS):
        rest = rest[:-1]
    return [crate, *rest]


def _public(node: Node) -> bool:
    vis = next((c for c in node.named_children if c.type == "visibility_modifier"), None)
    return vis is not None and ts.text_of(vis).strip() == "pub"


def _type_name(node: Node | None) -> str:
    """`Wrapper<T>`, `crate::a::B`, `&T` → last type name."""
    while node is not None and node.type in ("generic_type", "reference_type", "pointer_type"):
        node = node.child_by_field_name("type")
    if node is not None and node.type == "scoped_type_identifier":
        node = node.child_by_field_name("name")
    return ts.text_of(node)


class _Collector:
    def __init__(self) -> None:
        self.decls: list[Declaration] = []
        self.modules: list[Declaration] = []  # inline `mod` items (for `//!` inside them)
        self.attribute_lines: set[int] = set()
        self.impls: list[tuple[Node, list[str]]] = []  # read after all types are known

    def collect(self, nodes: list[Node], path: list[str]) -> None:
        self.items(nodes, path, True)
        for node, impl_path in self.impls:
            self.impl(node, impl_path)

    def add(self, kind: str, path: list[str], name: Node, span: Node, public: bool) -> Declaration:
        decl = Declaration(kind, "::".join(path), ts.line(name), ts.end_line(span), public)
        self.decls.append(decl)
        return decl

    def items(self, nodes: list[Node], path: list[str], public: bool) -> None:
        for node in nodes:
            t = node.type
            name = node.child_by_field_name("name")
            if t == "ERROR":
                self.items(node.named_children, path, public)
            elif t in ATTRIBUTES:
                self.attribute_lines |= ts.lines_of([node])
            elif t == "foreign_mod_item":
                body = node.child_by_field_name("body")
                if body is not None:
                    self.items(body.named_children, path, public)
            elif t == "impl_item":
                self.impls.append((node, path))
            elif name is None:
                continue
            elif t == "mod_item":
                body = node.child_by_field_name("body")
                if body is None:
                    continue  # `mod a;` declares a module defined in another file
                inner = [*path, ts.text_of(name)]
                is_public = public and _public(node)
                self.modules.append(self.add("module", inner, name, node, is_public))
                self.items(body.named_children, inner, is_public)
            elif t in FUNCTIONS:
                self.add("function", [*path, ts.text_of(name)], name, node, public and _public(node))
            elif t in RECORDS:
                owner = [*path, ts.text_of(name)]
                is_public = public and _public(node)
                self.add("class", owner, name, node, is_public)
                body = node.child_by_field_name("body")
                if body is not None and body.type == "field_declaration_list":
                    self.fields(body, owner, is_public)
            elif t == "trait_item":
                owner = [*path, ts.text_of(name)]
                is_public = public and _public(node)
                self.add("interface", owner, name, node, is_public)
                self.members(node.child_by_field_name("body"), owner, is_public, implicit=True)
            elif t == "type_item":
                self.add("interface", [*path, ts.text_of(name)], name, node, public and _public(node))
            elif t in CONSTANTS:
                self.add("constant", [*path, ts.text_of(name)], name, node, public and _public(node))

    def fields(self, body: Node, owner: list[str], public: bool) -> None:
        for node in body.named_children:
            if node.type in ATTRIBUTES:
                self.attribute_lines |= ts.lines_of([node])
            elif node.type == "field_declaration":
                name = node.child_by_field_name("name")
                if name is not None:
                    self.add("property", [*owner, ts.text_of(name)], name, node, public and _public(node))

    def impl(self, node: Node, path: list[str]) -> None:
        type_name = _type_name(node.child_by_field_name("type"))
        if not type_name:
            return
        owner = [*path, type_name]
        known = next((d for d in self.decls if d.symbol == "::".join(owner) and d.kind == "class"), None)
        type_public = known.public if known is not None else True  # type declared in another file
        trait_impl = node.child_by_field_name("trait") is not None
        self.members(node.child_by_field_name("body"), owner, type_public, implicit=trait_impl)

    def members(self, body: Node | None, owner: list[str], public: bool, implicit: bool) -> None:
        """Items of `impl`/`trait`; `implicit`: members are public with their type (trait, trait impl)."""
        for node in body.named_children if body is not None else []:
            if node.type in ATTRIBUTES:
                self.attribute_lines |= ts.lines_of([node])
                continue
            name = node.child_by_field_name("name")
            if name is None:
                continue
            is_public = public and (implicit or _public(node))
            if node.type in FUNCTIONS:
                self.add("method", [*owner, ts.text_of(name)], name, node, is_public)
            elif node.type in CONSTANTS:
                self.add("constant", [*owner, ts.text_of(name)], name, node, is_public)
            elif node.type in ("type_item", "associated_type"):
                self.add("interface", [*owner, ts.text_of(name)], name, node, is_public)


def _inner_doc_lines(src: ts.Source) -> set[int]:
    """Start lines of inner doc comments (`//!`, `/*! */`)."""
    return {
        ts.line(n)
        for n in ts.walk(src.root)
        if n.type in ("line_comment", "block_comment") and n.child_by_field_name("inner") is not None
    }


def parse(path: str, text: str, language: str = "rust") -> ParseResult:
    src = ts.parse("rust", text)
    file_module = module_path(path)
    collector = _Collector()
    collector.collect(src.root.named_children, file_module)
    decls = collector.decls
    result = ParseResult(path, "rust", declarations=decls, symbols=True)
    inner_lines = _inner_doc_lines(src)
    comments = ts.comments(src)
    outer = [c for c in comments if c.start not in inner_lines]
    for comment in (c for c in comments if c.start in inner_lines):
        enclosing = [m for m in collector.modules if m.line <= comment.start <= m.end]
        if enclosing:
            symbol = max(enclosing, key=lambda m: m.line).symbol
        else:
            symbol = "::".join(file_module)
            result.module = symbol
        recs, issues = parse_canonical(comment.lines, target("module", path, symbol))
        result.records += recs
        result.issues += issues
    for comment, decl in associate(outer, decls, src.lines, ts.code_lines(src), collector.attribute_lines):
        tgt = target("file", path) if decl is None else target(decl.kind, path, decl.symbol)
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()
