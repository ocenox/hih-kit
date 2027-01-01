"""C# binding: `///` doc comments with `<hih key="…">` elements and canonical lines,
symbols `Ns.Type.Member` (§4, §5, since spec 0.4), via tree-sitter-c-sharp."""

from __future__ import annotations

from tree_sitter import Node

from . import treesitter as ts
from .parser import Declaration, ParseResult, associate, parse_canonical, parse_csharp_xml, target

TYPES = {
    "class_declaration": "class",
    "struct_declaration": "class",
    "record_declaration": "class",
    "record_struct_declaration": "class",
    "enum_declaration": "class",
    "interface_declaration": "interface",
    "delegate_declaration": "interface",
}
METHODS = {"method_declaration", "constructor_declaration", "destructor_declaration", "operator_declaration"}
MEMBERS = {"property_declaration", "event_declaration", "indexer_declaration"}
FIELDS = {"field_declaration", "event_field_declaration"}
NAMESPACES = {"namespace_declaration", "file_scoped_namespace_declaration"}
ACCESS = {"public", "private", "protected", "internal"}


def _modifiers(node: Node) -> set[str]:
    return {ts.text_of(c) for c in node.named_children if c.type == "modifier"}


def _attribute_lists(node: Node) -> list[Node]:
    return [c for c in node.named_children if c.type == "attribute_list"]


def _native_lines(attribute_lists: list[Node]) -> list[int]:
    lines = []
    for attr_list in attribute_lists:
        for attr in (c for c in attr_list.named_children if c.type == "attribute"):
            name = ts.text_of(attr.child_by_field_name("name")).split(".")[-1]
            if name in ("Hih", "HihAttribute"):
                lines.append(ts.line(attr))
    return lines


def _member_name(node: Node) -> tuple[str, Node] | None:
    if node.type == "indexer_declaration":
        return "this", node
    if node.type == "operator_declaration":
        op = node.child_by_field_name("operator")
        return (f"operator{ts.text_of(op)}", op) if op is not None else None
    if node.type == "destructor_declaration":
        name = node.child_by_field_name("name")
        return (f"~{ts.text_of(name)}", name) if name is not None else None
    name = node.child_by_field_name("name")
    return (ts.text_of(name), name) if name is not None else None


class _Collector:
    def __init__(self) -> None:
        self.decls: list[Declaration] = []
        self.attribute_lines: set[int] = set()

    def add(self, node: Node, kind: str, symbol: str, name: Node, public: bool) -> Declaration:
        attribute_lists = _attribute_lists(node)
        self.attribute_lines |= ts.lines_of(attribute_lists)
        decl = Declaration(kind, symbol, ts.line(name), ts.end_line(node), public, _native_lines(attribute_lists))
        self.decls.append(decl)
        return decl

    def scope(self, nodes: list[Node], namespace: str) -> None:
        """Top level or namespace body. The types of a file-scoped namespace are its following siblings,
        since tree-sitter-c-sharp 0.25 its children."""
        for node in nodes:
            if node.type in NAMESPACES:
                name = ts.text_of(node.child_by_field_name("name"))
                qualified = f"{namespace}.{name}" if namespace else name
                body = node.child_by_field_name("body")
                if node.type == "file_scoped_namespace_declaration":
                    namespace = qualified
                    self.scope(node.named_children, qualified)
                elif body is not None:
                    self.scope(body.named_children, qualified)
            elif node.type in TYPES:
                self.type_decl(node, namespace, "public" in _modifiers(node))

    def type_decl(self, node: Node, qualified: str, public: bool) -> None:
        name = node.child_by_field_name("name")
        if name is None:
            return
        symbol = f"{qualified}.{ts.text_of(name)}" if qualified else ts.text_of(name)
        owner = self.add(node, TYPES[node.type], symbol, name, public)
        body = node.child_by_field_name("body")
        if body is not None and node.type != "enum_declaration":
            self.members(body, owner, node.type == "interface_declaration")

    def members(self, body: Node, owner: Declaration, interface: bool) -> None:
        for node in body.named_children:
            mods = _modifiers(node)
            public = owner.public and ("public" in mods or (interface and not mods & ACCESS))
            if node.type in TYPES:
                self.type_decl(node, owner.symbol, public)
            elif node.type in METHODS or node.type in MEMBERS:
                named = _member_name(node)
                if named is None:
                    continue
                kind = "method" if node.type in METHODS else "property"
                self.add(node, kind, f"{owner.symbol}.{named[0]}", named[1], public)
            elif node.type in FIELDS:
                kind = "constant" if "const" in mods else "property"
                decl = next((c for c in node.named_children if c.type == "variable_declaration"), None)
                for var in (c for c in decl.named_children if c.type == "variable_declarator") if decl else []:
                    name = var.child_by_field_name("name") or var.named_children[0]
                    self.add(node, kind, f"{owner.symbol}.{ts.text_of(name)}", name, public)


def parse(path: str, text: str, language: str = "csharp") -> ParseResult:
    src = ts.parse("csharp", text)
    collector = _Collector()
    collector.scope(src.root.named_children, "")
    decls = collector.decls
    result = ParseResult(path, "csharp", declarations=decls, symbols=True)
    pairs = associate(ts.comments(src), decls, src.lines, ts.code_lines(src), collector.attribute_lines)
    for comment, decl in pairs:
        tgt = target("file", path) if decl is None else target(decl.kind, path, decl.symbol)
        recs, issues = parse_canonical(comment.lines, tgt)
        xml_recs, xml_issues = parse_csharp_xml(comment.lines, tgt)
        result.records += recs + xml_recs
        result.issues += issues + xml_issues
    return result.sort()
