"""C binding (§4 group A, §5, spec 0.5) via tree-sitter-c; the declaration walk is shared with C++ (`cpp.py`).

Doc comments are `/** */`, `///` or `//` directly before the declaration. Symbols: the name (global
binding); `static` declarations `path:name` (path without extension). C++ uses `::` scopes instead.
"""

from __future__ import annotations

import posixpath

from tree_sitter import Node

from . import treesitter as ts
from .parser import Declaration, ParseResult, associate, parse_canonical, target

# Nodes whose named children are declarations of the same scope
CONTAINERS = {"ERROR", "preproc_if", "preproc_ifdef", "preproc_else", "preproc_elif", "preproc_elifdef"}
MACROS = {"preproc_def", "preproc_function_def"}
RECORDS = {"struct_specifier", "union_specifier", "enum_specifier", "class_specifier"}
# Declarator wrappers between a declaration and its name
WRAPPERS = {
    "pointer_declarator",
    "init_declarator",
    "array_declarator",
    "parenthesized_declarator",
    "attributed_declarator",
    "reference_declarator",
}
NAMES = {
    "identifier",
    "field_identifier",
    "type_identifier",
    "destructor_name",
    "operator_name",
    "qualified_identifier",
}


def unwrap(declarator: Node | None) -> tuple[Node | None, bool]:
    """Name node of a declarator and whether it declares a function (`int (*fp)(int)` is a variable)."""
    function = False
    node = declarator
    while node is not None and node.type not in NAMES:
        if node.type == "function_declarator":
            inner = node.child_by_field_name("declarator")
            function = inner is not None and inner.type in NAMES
            node = inner
        elif node.type in WRAPPERS:
            node = node.child_by_field_name("declarator") or next(
                (c for c in node.named_children if c.type in NAMES or c.type in WRAPPERS or "declarator" in c.type),
                None,
            )
        else:
            return None, False
    return node, function


def scoped_name(node: Node) -> list[str]:
    """`a::B<T>::f` → ['a', 'B', 'f'] (template arguments dropped)."""
    if node.type == "qualified_identifier":
        scope, name = node.child_by_field_name("scope"), node.child_by_field_name("name")
        parts = scoped_name(scope) if scope is not None else []
        return parts + (scoped_name(name) if name is not None else [])
    if node.type == "template_type" or node.type == "template_function":
        return scoped_name(node.child_by_field_name("name")) if node.child_by_field_name("name") else []
    return ["".join(ts.text_of(node).split())]


def _words(node: Node) -> set[str]:
    return {ts.text_of(c) for c in node.named_children if c.type in ("storage_class_specifier", "type_qualifier")}


def _const_object(declarator: Node, words: set[str]) -> bool:
    """`const int x` and `char *const p` are constant objects, `const char *p` is not."""
    node = declarator
    while node is not None and node.type not in NAMES:
        if node.type == "pointer_declarator":
            return any(ts.text_of(c) == "const" for c in node.named_children if c.type == "type_qualifier")
        node = node.child_by_field_name("declarator")
    return bool(words & {"const", "constexpr"})


def _macro_end(node: Node) -> int:
    """Preprocessor nodes include the line break; their last line is the one before."""
    end = node.end_point
    return end[0] if end[1] == 0 and end[0] > node.start_point[0] else end[0] + 1


class Collector:
    """Declarations of a C or C++ translation unit."""

    def __init__(self, path: str, cpp: bool) -> None:
        self.base = posixpath.splitext(path)[0]
        self.cpp = cpp
        self.decls: list[Declaration] = []
        self.namespaces: set[str] = set()
        self.attribute_lines: set[int] = set()

    def add(self, kind: str, symbol: str, name: Node, span: Node, public: bool) -> Declaration:
        end = _macro_end(span) if span.type in MACROS else ts.end_line(span)
        decl = Declaration(kind, symbol, ts.line(name), end, public)
        self.decls.append(decl)
        return decl

    def symbol(self, scope: list[str], name: str, static: bool) -> str:
        if self.cpp:
            return "::".join([*scope, name])
        return f"{self.base}:{name}" if static else name

    def template(self, node: Node) -> list[Node]:
        """Declarations inside `template <…>`; the header lines may stand between doc comment and declaration."""
        params = node.child_by_field_name("parameters")
        if params is not None:
            self.attribute_lines |= set(range(ts.line(node), ts.end_line(params) + 1))
        return [c for c in node.named_children if c.type not in ("template_parameter_list", "comment")]

    # --- scope level (file, namespace) ---

    def scope(self, nodes: list[Node], scope: list[str], public: bool) -> None:
        for node in nodes:
            self.item(node, scope, public)

    def item(self, node: Node, scope: list[str], public: bool) -> None:
        t = node.type
        if t in CONTAINERS:
            self.scope(node.named_children, scope, public)
        elif t in MACROS:
            name = node.child_by_field_name("name")
            if name is not None:
                self.add("constant", ts.text_of(name), name, node, True)
        elif t == "namespace_definition":
            name = node.child_by_field_name("name")
            inner = scope + (scoped_name(name) if name is not None else [])
            if name is not None:
                self.namespaces.add("::".join(inner))
            body = node.child_by_field_name("body")
            if body is not None:
                self.scope(body.named_children, inner, public and name is not None)
        elif t == "linkage_specification":
            body = node.child_by_field_name("body")
            if body is not None:
                self.scope(body.named_children if body.type == "declaration_list" else [body], scope, public)
        elif t == "template_declaration":
            for child in self.template(node):
                self.item(child, scope, public)
        elif t in RECORDS:
            self.record(node, scope, public)
        elif t in ("type_definition", "alias_declaration"):
            self.typedef(node, scope, public)
        elif t == "function_definition":
            self.function(node, node, scope, public)
        elif t == "declaration":
            self.declaration(node, scope, public)

    def typedef(self, node: Node, scope: list[str], public: bool) -> None:
        typ = node.child_by_field_name("type")
        if typ is not None and typ.type in RECORDS:
            self.record(typ, scope, public)
        if node.type == "alias_declaration":
            names = [node.child_by_field_name("name")]
        else:
            names = [unwrap(d)[0] for d in node.children_by_field_name("declarator")]
        for name in names:
            if name is not None:
                self.add("interface", self.symbol(scope, ts.text_of(name), False), name, node, public)

    def declaration(self, node: Node, scope: list[str], public: bool) -> None:
        typ = node.child_by_field_name("type")
        if typ is not None and typ.type in RECORDS:
            self.record(typ, scope, public)
        words = _words(node)
        static = "static" in words
        for declarator in node.children_by_field_name("declarator"):
            name, function = unwrap(declarator)
            if name is None:
                continue
            if name.type == "qualified_identifier":
                self.out_of_line(name, node, scope, "method" if function else "property")
                continue
            kind = "function" if function else "constant" if _const_object(declarator, words) else "property"
            self.add(kind, self.symbol(scope, ts.text_of(name), static), name, node, public and not static)

    def function(self, node: Node, span: Node, scope: list[str], public: bool) -> None:
        name, _ = unwrap(node.child_by_field_name("declarator"))
        if name is None:
            return
        if name.type == "qualified_identifier":
            self.out_of_line(name, span, scope, "method")
            return
        static = "static" in _words(node)
        self.add("function", self.symbol(scope, ts.text_of(name), static), name, span, public and not static)

    def out_of_line(self, name: Node, span: Node, scope: list[str], kind: str) -> None:
        """`void Foo::bar() {}`: same symbol as the declaration in the class; a namespace scope means a function."""
        parts = scope + scoped_name(name)
        symbol = "::".join(parts)
        owner = "::".join(parts[:-1])
        if owner in self.namespaces or not parts[:-1]:
            kind = "function" if kind == "method" else kind
        known = next((d for d in self.decls if d.symbol == symbol), None)
        # Visibility comes from the declaration; one declared elsewhere (header) does not count twice.
        public = known.public if known is not None else False
        self.add(known.kind if known is not None else kind, symbol, _last_name(name), span, public)

    # --- class level ---

    def record(self, node: Node, scope: list[str], public: bool) -> None:
        name = node.child_by_field_name("name")
        body = node.child_by_field_name("body")
        if name is None or body is None:
            return  # anonymous or forward declaration
        parts = scope + scoped_name(name)
        owner = self.add("class", self.symbol(parts[:-1], parts[-1], False), name, node, public)
        if not self.cpp or node.type == "enum_specifier":
            return
        access = "private" if node.type == "class_specifier" else "public"
        for member in body.named_children:
            if member.type == "access_specifier":
                access = ts.text_of(member).strip()
                continue
            self.member(member, parts, owner.public and access == "public")

    def member(self, node: Node, scope: list[str], public: bool) -> None:
        t = node.type
        if t == "template_declaration":
            for child in self.template(node):
                self.member(child, scope, public)
        elif t == "function_definition":
            name, _ = unwrap(node.child_by_field_name("declarator"))
            if name is not None:
                self.add("method", "::".join([*scope, ts.text_of(name)]), name, node, public)
        elif t in ("field_declaration", "declaration"):
            typ = node.child_by_field_name("type")
            if typ is not None and typ.type in RECORDS:
                self.record(typ, scope, public)
            for declarator in node.children_by_field_name("declarator"):
                name, function = unwrap(declarator)
                if name is not None:
                    kind = "method" if function else "property"
                    self.add(kind, "::".join([*scope, ts.text_of(name)]), name, node, public)
        elif t in ("type_definition", "alias_declaration"):
            self.typedef(node, scope, public)
        elif t in RECORDS:
            self.record(node, scope, public)


def _last_name(node: Node) -> Node:
    while node.type == "qualified_identifier" and node.child_by_field_name("name") is not None:
        node = node.child_by_field_name("name")
    return node


def parse_unit(path: str, text: str, language: str, cpp: bool) -> ParseResult:
    src = ts.parse("cpp" if cpp else "c", text)
    collector = Collector(path, cpp)
    collector.scope(src.root.named_children, [], True)
    decls = collector.decls
    result = ParseResult(path, language, declarations=decls, symbols=True)
    pairs = associate(ts.comments(src), decls, src.lines, ts.code_lines(src), collector.attribute_lines)
    for comment, decl in pairs:
        tgt = target("file", path) if decl is None else target(decl.kind, path, decl.symbol)
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()


def parse(path: str, text: str, language: str = "c") -> ParseResult:
    return parse_unit(path, text, language, cpp=False)
