"""Tree-sitter plumbing shared by all language bindings (§9).

Grammars come as wheels (`tree-sitter-<lang>`), so no Node, PHP, JDK, .NET or compiler toolchain
is needed. Comments and declarations are read from the syntax tree; the canonical `@hih` syntax
inside a comment is handled by `parser.parse_canonical`.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache

import tree_sitter
import tree_sitter_bash
import tree_sitter_c
import tree_sitter_c_sharp
import tree_sitter_cpp
import tree_sitter_css
import tree_sitter_go
import tree_sitter_hcl
import tree_sitter_html
import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_markdown
import tree_sitter_php
import tree_sitter_python
import tree_sitter_rust
import tree_sitter_sql
import tree_sitter_typescript
import tree_sitter_yaml

from .parser import Comment, CommentLine

GRAMMARS = {
    "php": tree_sitter_php.language_php,
    "typescript": tree_sitter_typescript.language_typescript,
    "tsx": tree_sitter_typescript.language_tsx,
    "javascript": tree_sitter_javascript.language,
    "java": tree_sitter_java.language,
    "csharp": tree_sitter_c_sharp.language,
    "python": tree_sitter_python.language,
    "c": tree_sitter_c.language,
    "cpp": tree_sitter_cpp.language,
    "go": tree_sitter_go.language,
    "rust": tree_sitter_rust.language,
    "bash": tree_sitter_bash.language,
    "sql": tree_sitter_sql.language,
    "hcl": tree_sitter_hcl.language,
    "html": tree_sitter_html.language,
    "css": tree_sitter_css.language,
    "markdown": tree_sitter_markdown.language,
    "yaml": tree_sitter_yaml.language,
}
# Node types that are comments (`marginalia` = SQL block comment in tree-sitter-sql,
# `documentation_comment` = consecutive `///` lines in tree-sitter-c-sharp since 0.25)
COMMENT_TYPES = {"comment", "line_comment", "block_comment", "marginalia", "documentation_comment"}
# Block comment delimiters: (open, close); the content may start with repeated `*` (`/**`)
BLOCK_DELIMITERS = (("/*", "*/"), ("<!--", "-->"))
# Line comment prefixes, longest first; the matched prefix is kept in `Comment.prefix`
LINE_PREFIXES = ("//!", "///", "//", "--", "#")


@cache
def _parser(grammar: str) -> tree_sitter.Parser:
    return tree_sitter.Parser(tree_sitter.Language(GRAMMARS[grammar]()))


@dataclass
class Source:
    """Parsed file with helpers for 1-based lines and character columns."""

    text: str
    tree: tree_sitter.Tree

    def __post_init__(self) -> None:
        self.lines = self.text.split("\n")
        self._bytes = [line.encode("utf-8") for line in self.lines]

    @property
    def root(self) -> tree_sitter.Node:
        return self.tree.root_node

    def col(self, point: tree_sitter.Point) -> int:
        """Tree-sitter columns are UTF-8 byte offsets; convert to a character index."""
        row, byte = point
        return len(self._bytes[row][:byte].decode("utf-8", errors="ignore"))


def parse(grammar: str, text: str) -> Source:
    return Source(text, _parser(grammar).parse(text.encode("utf-8")))


def text_of(node: tree_sitter.Node | None) -> str:
    return node.text.decode("utf-8") if node is not None and node.text is not None else ""


def line(node: tree_sitter.Node) -> int:
    return node.start_point[0] + 1


def end_line(node: tree_sitter.Node) -> int:
    return node.end_point[0] + 1


def walk(node: tree_sitter.Node) -> Iterator[tree_sitter.Node]:
    yield node
    for child in node.children:
        yield from walk(child)


def lines_of(nodes: list[tree_sitter.Node]) -> set[int]:
    return {ln for n in nodes for ln in range(line(n), end_line(n) + 1)}


def _block_lines(src: Source, node: tree_sitter.Node, opening: str, closing: str) -> list[CommentLine]:
    """Content lines of a block comment without delimiters and leading `*`."""
    sl, el = node.start_point[0], node.end_point[0]
    sc, ec = src.col(node.start_point), src.col(node.end_point)
    if src.lines[el][:ec].endswith(closing):
        ec -= len(closing)
    out: list[CommentLine] = []
    for ln in range(sl, el + 1):
        raw = src.lines[ln]
        stop = ec if ln == el else len(raw)
        if ln == sl:
            start = sc + len(opening)
            while start < stop and raw[start] == "*" and opening == "/*":
                start += 1
        else:
            start = len(raw) - len(raw.lstrip(" \t"))
            if start < stop and raw[start] == "*" and opening == "/*":
                start += 1
        seg = raw[start:stop]
        stripped = seg.lstrip()
        out.append(CommentLine(ln + 1, stripped.rstrip(), start + len(seg) - len(stripped)))
    return out


def _comment_rows(src: Source, node: tree_sitter.Node) -> Iterator[tuple[int, int, int]]:
    """(row, start, stop) per line of a line comment node. Some grammars include the newline or
    put several lines into one node."""
    (first, _), (last, end_byte) = node.start_point, node.end_point
    if last > first and end_byte == 0:
        last -= 1
    for row in range(first, last + 1):
        raw = src.lines[row]
        start = src.col(node.start_point) if row == first else len(raw) - len(raw.lstrip(" \t"))
        yield row, start, src.col(node.end_point) if row == node.end_point[0] else len(raw)


def comments(src: Source, row_offset: int = 0) -> list[Comment]:
    """All comments; consecutive full-line comments with the same prefix form one block.

    `row_offset` shifts line numbers (for comments of an embedded document, e.g. HTML in Markdown).
    """
    out: list[Comment] = []
    line_block = False  # last entry in `out` is a block of full-line comments
    for node in walk(src.root):
        if node.type not in COMMENT_TYPES:
            continue
        body = text_of(node)
        ln, sc = node.start_point[0], src.col(node.start_point)
        trailing = src.lines[ln][:sc].strip() != ""
        block = next(((o, c) for o, c in BLOCK_DELIMITERS if body.startswith(o)), None)
        if block is not None:
            doc = body.startswith("/**") and not body.startswith("/**/")
            lines = [_shift(cl, row_offset) for cl in _block_lines(src, node, *block)]
            first, last = ln + 1 + row_offset, end_line(node) + row_offset
            out.append(Comment(first, last, lines, doc=doc, trailing=trailing, prefix=block[0]))
            line_block = False
            continue
        prefix = next((p for p in LINE_PREFIXES if body.startswith(p)), "")
        for row, col, stop in _comment_rows(src, node):
            trailing = src.lines[row][:col].strip() != ""
            start = col + len(prefix)
            seg = src.lines[row][start:stop]
            stripped = seg.lstrip()
            cl = CommentLine(row + 1 + row_offset, stripped.rstrip(), start + len(seg) - len(stripped))
            prev = out[-1] if out else None
            if line_block and prev and not trailing and prev.end == cl.line - 1 and prev.prefix == prefix:
                prev.lines.append(cl)
                prev.end = cl.line
                continue
            out.append(Comment(cl.line, cl.line, [cl], trailing=trailing, prefix=prefix))
            line_block = not trailing
    return out


def _shift(cl: CommentLine, rows: int) -> CommentLine:
    return CommentLine(cl.line + rows, cl.text, cl.col) if rows else cl


def code_lines(src: Source) -> list[str]:
    """Source lines with comments blanked, for `associate`'s look-ahead to the next code line."""
    code = [list(row) for row in src.lines]
    for node in walk(src.root):
        if node.type not in COMMENT_TYPES:
            continue
        (sl, _), (el, _) = node.start_point, node.end_point
        sc, ec = src.col(node.start_point), src.col(node.end_point)
        if el > sl and ec == 0:  # line comment node that includes the newline
            el, ec = el - 1, len(code[el - 1])
        for k in range(sl, el + 1):
            a = sc if k == sl else 0
            b = ec if k == el else len(code[k])
            code[k][a:b] = " " * (b - a)
    return ["".join(row) for row in code]
