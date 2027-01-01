"""File-level bindings (§4 group C, §5): HTML, CSS, Markdown and YAML have no symbols.

Comments come from the language's own grammar. In Markdown, comments are HTML comments in
`html_block` nodes; they are read with the HTML grammar. Inline code and code blocks are not
comments.
"""

from __future__ import annotations

from . import treesitter as ts
from .parser import Comment, ParseResult, parse_canonical, target


def _markdown_comments(src: ts.Source) -> list[Comment]:
    out: list[Comment] = []
    for node in ts.walk(src.root):
        if node.type == "html_block":
            out += ts.comments(ts.parse("html", ts.text_of(node)), row_offset=node.start_point[0])
    return out


def parse(path: str, text: str, language: str = "yaml") -> ParseResult:
    src = ts.parse(language, text)
    found = _markdown_comments(src) if language == "markdown" else ts.comments(src)
    result = ParseResult(path, language)
    tgt = target("file", path)
    for comment in found:
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()
