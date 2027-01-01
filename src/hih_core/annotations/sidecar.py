"""Sidecar file `<file>.hih.md` (docs/annotations.md §4 group D, spec 0.5), via tree-sitter-markdown.

`@hih` lines before the first symbol heading belong to the referent file (`kind: file`). A level-2
heading `## <kind>: <symbol>` opens a section for a symbol; any other level-1 or level-2 heading
ends it, headings from level 3 on do not change the target. `@hih` lines start a line of a
paragraph or list item and follow §3 (continuation lines indented further than `@hih`); code blocks
are not read. Records carry `source: sidecar`, `sidecar` = path of this file, `target.file` = the
referent and `target.line` = the line in this file.
"""

from __future__ import annotations

from functools import cache

from tree_sitter import Node

from .. import spec
from . import treesitter as ts
from .parser import TAG, CommentLine, Declaration, Issue, ParseResult, after_continuation, parse_canonical, target

SUFFIX = ".hih.md"
LANGUAGE = "sidecar"
OVERVIEW = "overview.hih.md"  # in the project directory: general description, no sidecar file (spec 0.7.7)
SKIP = {"fenced_code_block", "indented_code_block", "html_block"}


def _symbol_heading(heading: str) -> tuple[str, str] | None:
    """`<kind>: <symbol>`; only a lowercase word before the colon makes a symbol heading."""
    word, sep, rest = heading.partition(":")
    if not sep or not rest[:1].isspace() or not rest.strip():
        return None
    if not word or not word[0].isascii() or not word[0].islower():
        return None
    if not all(c.isascii() and (c.islower() or c in "_-") for c in word):
        return None
    return word, rest.strip()


def is_sidecar(path: str) -> bool:
    return path.endswith(SUFFIX)


def referent_of(path: str) -> str:
    """`rules/class23.prolog.hih.md` → `rules/class23.prolog`."""
    return path[: -len(SUFFIX)]


def sidecar_of(path: str) -> str:
    return path + SUFFIX


@cache
def symbol_kinds() -> frozenset[str]:
    kinds = spec.schemas()["annotation"]["properties"]["target"]["properties"]["kind"]["enum"]
    return frozenset(kinds) - {"file"}


def _heading(node: Node) -> tuple[int, str]:
    """(level, text) of an ATX or setext heading."""
    level, text = 0, ""
    for child in node.named_children:
        if child.type.startswith("atx_h") and child.type.endswith("_marker"):
            level = int(child.type[5])
        elif child.type == "setext_h1_underline":
            level = 1
        elif child.type == "setext_h2_underline":
            level = 2
        elif child.type == "inline":
            text = ts.text_of(child)
        elif child.type == "paragraph":  # setext heading text
            text = " ".join(ts.text_of(c) for c in child.named_children if c.type == "inline")
    return level, text.strip()


def _lines(src: ts.Source, inline: Node) -> list[CommentLine]:
    """Lines of a paragraph's inline content, without list or block quote continuation markers."""
    first, last = inline.start_point[0], inline.end_point[0]
    starts = {c.start_point[0]: src.col(c.end_point) for c in inline.children if c.type == "block_continuation"}
    out = []
    for row in range(first, last + 1):
        raw = src.lines[row]
        start = src.col(inline.start_point) if row == first else starts.get(row, 0)
        stop = src.col(inline.end_point) if row == last else len(raw)
        seg = raw[start:stop]
        stripped = seg.lstrip()
        out.append(CommentLine(row + 1, stripped.rstrip(), start + len(seg) - len(stripped)))
    return out


def _blocks(node: Node):
    """Headings and paragraph inlines in document order, skipping code and HTML blocks."""
    for child in node.children:
        if child.type in SKIP:
            continue
        if child.type in ("atx_heading", "setext_heading") or (child.type == "inline" and node.type == "paragraph"):
            yield child
        else:
            yield from _blocks(child)


def free_text(path: str, text: str) -> list[tuple[dict, str]]:
    """The Markdown of a sidecar file without `@hih` lines, per target in the order of the file.

    Free text produces no records and is not checked, but it belongs to the readable specification.
    """
    src = ts.parse("markdown", text)
    file_target = target("file", referent_of(path))
    parts: list[tuple[dict, int]] = [(file_target, 0)]
    drop: set[int] = set()
    for node in _blocks(src.root):
        if node.type == "inline":
            lines = _lines(src, node)
            i = 0
            while i < len(lines):
                end = after_continuation(lines, i + 1, lines[i])
                if not TAG.match(lines[i].text):
                    end = i + 1
                else:
                    drop.update(cl.line - 1 for cl in lines[i:end])
                i = end
            continue
        level, heading = _heading(node)
        m = _symbol_heading(heading) if level == 2 else None
        symbol = m if m is not None and m[0] in symbol_kinds() else None
        if level == 1 or symbol:  # a title or a target, not text
            drop |= {r - 1 for r in ts.lines_of([node]) if src.lines[r - 1].strip()}
        if level <= 2:
            parts.append(
                (target(symbol[0], referent_of(path), symbol[1]) if symbol else file_target, node.start_point[0])
            )
    out = []
    for (tgt, start), end in zip(parts, [p[1] for p in parts[1:]] + [len(src.lines)], strict=True):
        body = "\n".join(line for row, line in enumerate(src.lines[start:end], start) if row not in drop).strip()
        if body:
            out.append((tgt, body))
    return out


def parse(path: str, text: str, language: str = LANGUAGE) -> ParseResult:
    """Parse a sidecar file. `path` is the sidecar's own path (ending in `.hih.md`)."""
    referent = referent_of(path) if is_sidecar(path) else path
    src = ts.parse("markdown", text)
    result = ParseResult(path, LANGUAGE, referent=referent)
    tgt: dict | None = target("file", referent)
    for node in _blocks(src.root):
        if node.type != "inline":
            level, heading = _heading(node)
            if level > 2:
                continue
            m = _symbol_heading(heading) if level == 2 else None
            if m is None:
                tgt = target("file", referent)
            elif m[0] not in symbol_kinds():
                result.issues.append(Issue(ts.line(node), f"Unknown symbol kind `{m[0]}` in the heading"))
                tgt = None  # lines of this section have no valid target
            else:
                kind, symbol = m
                tgt = target(kind, referent, symbol)
                result.sections.append(Declaration(kind, symbol, ts.line(node), ts.line(node)))
            continue
        recs, issues = parse_canonical(_lines(src, node), tgt or target("file", referent))
        result.issues += issues
        if tgt is None:
            continue
        for rec in recs:
            rec["source"] = "sidecar"
            rec["sidecar"] = path
        result.records += recs
    return result.sort()
