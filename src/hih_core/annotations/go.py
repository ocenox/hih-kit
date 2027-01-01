"""Go binding (§4 group A, §5, spec 0.5) via tree-sitter-go.

Symbols: directory relative to the repository (`.` at the root), `.`, name; methods
`dir.Type.Method` (pointer and generic receivers alike). Public: name starts with an upper-case
letter, methods only if their type is public as well. The comment directly before `package` in
`doc.go` belongs to the package (`kind: module`, symbol = directory).
"""

from __future__ import annotations

import posixpath

from tree_sitter import Node

from . import treesitter as ts
from .parser import Declaration, ParseResult, associate, parse_canonical, target

DOC_FILE = "doc.go"


def _exported(name: str) -> bool:
    return name[:1].isupper()


def _receiver_type(method: Node) -> str:
    """`(s *Service)`, `(Map[K, V])` → type name."""
    receiver = method.child_by_field_name("receiver")
    param = next((c for c in receiver.named_children if c.type == "parameter_declaration"), None) if receiver else None
    node = param.child_by_field_name("type") if param is not None else None
    while node is not None and node.type in ("pointer_type", "generic_type", "parenthesized_type"):
        node = node.child_by_field_name("type") or (node.named_children[0] if node.named_children else None)
    return ts.text_of(node)


class _Collector:
    def __init__(self, package: str) -> None:
        self.package = package
        self.decls: list[Declaration] = []

    def add(self, kind: str, name: Node, span: Node, public: bool, owner: str | None = None) -> None:
        symbol = f"{self.package}.{owner + '.' if owner else ''}{ts.text_of(name)}"
        self.decls.append(Declaration(kind, symbol, ts.line(name), ts.end_line(span), public))

    def top_level(self, nodes: list[Node]) -> None:
        for node in nodes:
            if node.type == "ERROR":
                self.top_level(node.named_children)
            elif node.type == "function_declaration":
                name = node.child_by_field_name("name")
                if name is not None:
                    self.add("function", name, node, _exported(ts.text_of(name)))
            elif node.type == "method_declaration":
                name, owner = node.child_by_field_name("name"), _receiver_type(node)
                if name is not None and owner:
                    public = _exported(ts.text_of(name)) and _exported(owner)
                    self.add("method", name, node, public, owner)
            elif node.type == "type_declaration":
                for spec in node.named_children:
                    if spec.type not in ("type_spec", "type_alias"):
                        continue
                    name, typ = spec.child_by_field_name("name"), spec.child_by_field_name("type")
                    if name is None:
                        continue
                    kind = "interface" if typ is not None and typ.type == "interface_type" else "class"
                    self.add(kind, name, spec, _exported(ts.text_of(name)))
            elif node.type in ("const_declaration", "var_declaration"):
                kind = "constant" if node.type == "const_declaration" else "property"
                specs = [c for c in node.named_children if c.type in ("const_spec", "var_spec")]
                for group in (c for c in node.named_children if c.type == "var_spec_list"):
                    specs += [c for c in group.named_children if c.type == "var_spec"]
                for spec in specs:
                    for name in spec.children_by_field_name("name"):
                        if name.type == "identifier" and ts.text_of(name) != "_":
                            self.add(kind, name, spec, _exported(ts.text_of(name)))


def _package_name(clause) -> str:
    name = next((c for c in clause.named_children if c.type == "package_identifier"), None) if clause else None
    return ts.text_of(name)


def parse(path: str, text: str, language: str = "go") -> ParseResult:
    src = ts.parse("go", text)
    clause = next((c for c in src.root.named_children if c.type == "package_clause"), None)
    # Directory relative to the repo; in the root directory the package name from the package clause (§5)
    package = posixpath.dirname(path) or _package_name(clause) or "main"
    collector = _Collector(package)
    collector.top_level(src.root.named_children)
    decls = collector.decls
    result = ParseResult(path, "go", declarations=decls, symbols=True)
    is_doc = posixpath.basename(path) == DOC_FILE and clause is not None
    if is_doc:
        result.module = package
    pairs = associate(ts.comments(src), decls, src.lines, ts.code_lines(src))
    for comment, decl in pairs:
        if decl is not None:
            tgt = target(decl.kind, path, decl.symbol)
        elif is_doc and not comment.trailing and comment.end == ts.line(clause) - 1:
            tgt = target("module", path, package)
        else:
            tgt = target("file", path)
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()
