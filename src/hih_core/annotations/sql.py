"""SQL binding: `--` and `/* */` comments with canonical `@hih` lines, symbols per §5 (spec 0.5), via tree-sitter-sql.

Declarations are recognised by the token sequence `CREATE [OR REPLACE|ALTER] [TEMP|TEMPORARY|MATERIALIZED]
TABLE|VIEW|FUNCTION|PROCEDURE|TRIGGER [IF NOT EXISTS] <name>`, read from the leaves of the syntax
tree, including leaves inside `ERROR` nodes. The grammar does not know every dialect: where error
recovery skips source text (e.g. `PROCEDURE billing` in `CREATE PROCEDURE billing.p()`), the skipped
text is tokenised by the same grammar as a select list. The name is written as in the source,
schema-qualified if it is. All declarations are public; SQL has no module level.
"""

from __future__ import annotations

from dataclasses import dataclass

from tree_sitter import Node

from . import treesitter as ts
from .parser import Declaration, ParseResult, associate, parse_canonical, target

KINDS = {"TABLE": "class", "VIEW": "class", "FUNCTION": "function", "PROCEDURE": "function", "TRIGGER": "function"}
MODIFIERS = {"TEMP", "TEMPORARY", "MATERIALIZED", "RECURSIVE"}
# leaf types that make up a (qualified, possibly quoted) name
NAME_PARTS = {"identifier", ".", "[", "]", "`"}
GAP_PREFIX = b"SELECT "


@dataclass
class _Token:
    text: str
    type: str
    start: int  # byte offsets in the source
    end: int
    row: int  # 0-based
    top: int  # index of the top-level node that contains the token


def _leaves(node: Node):
    if node.child_count == 0 or node.type in ts.COMMENT_TYPES:
        yield node
        return
    for child in node.children:
        yield from _leaves(child)


def _gap_tokens(data: bytes, start: int, end: int, top: int) -> list[_Token]:
    """Tokens of source text that error recovery skipped, read as a select list."""
    gap = data[start:end]
    if not gap.strip():
        return []
    inner = ts.parse("sql", (GAP_PREFIX + gap).decode("utf-8", errors="replace"))
    out = []
    for leaf in _leaves(inner.root):
        a, b = leaf.start_byte - len(GAP_PREFIX), leaf.end_byte - len(GAP_PREFIX)
        if a < 0 or b <= a or leaf.type in ts.COMMENT_TYPES or leaf.type == "ERROR":
            continue
        text = gap[a:b].decode("utf-8", errors="replace")
        out.append(_Token(text, leaf.type, start + a, start + b, data.count(b"\n", 0, start + a), top))
    return out


def _tokens(src: ts.Source, data: bytes) -> list[_Token]:
    out: list[_Token] = []
    pos = 0
    for top, node in enumerate(src.root.children):
        for leaf in _leaves(node):
            if leaf.start_byte > pos:
                out += _gap_tokens(data, pos, leaf.start_byte, top)
            pos = max(pos, leaf.end_byte)
            if leaf.type in ts.COMMENT_TYPES or leaf.end_byte <= leaf.start_byte:
                continue
            out.append(_Token(ts.text_of(leaf), leaf.type, leaf.start_byte, leaf.end_byte, leaf.start_point[0], top))
        if node.end_byte > pos:
            out += _gap_tokens(data, pos, node.end_byte, top)
            pos = node.end_byte
    return out


def _declaration(tokens: list[_Token], i: int) -> tuple[str, int, int] | None:
    """(kind, first, last) token indices of the name if a declaration starts at `i` (a CREATE token)."""
    words = [t.text.upper() for t in tokens]
    j = i + 1
    if j + 1 < len(words) and words[j] == "OR" and words[j + 1] in ("REPLACE", "ALTER"):
        j += 2
    while j < len(words) and words[j] in MODIFIERS:
        j += 1
    if j >= len(words) or words[j] not in KINDS:
        return None
    kind = KINDS[words[j]]
    j += 1
    if words[j : j + 3] == ["IF", "NOT", "EXISTS"]:
        j += 3
    first = j
    while j < len(tokens) and _name_part(tokens[j]):
        if j > first and tokens[j].start != tokens[j - 1].end:
            break  # names are written without spaces between their parts
        if tokens[j].type == "[":  # T-SQL quoted part, may contain spaces
            close = next((k for k in range(j + 1, len(tokens)) if tokens[k].type == "]"), None)
            if close is None:
                break
            j = close
        j += 1
    if j == first or tokens[first].type in (".", "]"):
        return None
    return kind, first, j - 1


def _name_part(tok: _Token) -> bool:
    return tok.type in NAME_PARTS or (tok.type == "literal" and tok.text.startswith('"'))


def parse(path: str, text: str, language: str = "sql") -> ParseResult:
    src = ts.parse("sql", text)
    data = text.encode("utf-8")
    tokens = _tokens(src, data)
    tops = src.root.children
    found: list[tuple[int, Declaration]] = []  # (row of CREATE, declaration)
    for i, tok in enumerate(tokens):
        if tok.text.upper() != "CREATE":
            continue
        decl = _declaration(tokens, i)
        if decl is None:
            continue
        kind, first, last = decl
        name = data[tokens[first].start : tokens[last].end].decode("utf-8")
        end = ts.end_line(tops[tok.top]) if tok.top < len(tops) else tokens[last].row + 1
        found.append((tok.row + 1, Declaration(kind, name, tokens[first].row + 1, end)))
    decls = []
    for k, (_, decl) in enumerate(found):
        if k + 1 < len(found) and found[k + 1][0] <= decl.end:
            decl.end = max(decl.line, found[k + 1][0] - 1)
        decls.append(decl)
    result = ParseResult(path, "sql", declarations=decls, symbols=True)
    for comment, decl in associate(ts.comments(src), decls, src.lines, ts.code_lines(src)):
        tgt = target(decl.kind, path, decl.symbol) if decl is not None else target("file", path)
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()
