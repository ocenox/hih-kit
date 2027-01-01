"""Canonical `@hih <key>: <value>` syntax shared by all languages (docs/annotations.md, §3).

Language modules turn source text into comment lines and declarations; this module
turns comment lines into annotation records and HIH001 issues.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import cache
from xml.parsers import expat

from .. import spec


@dataclass
class CommentLine:
    line: int  # 1-based
    text: str  # content after the comment prefix, stripped
    col: int  # absolute column of the content's first character


@dataclass
class Comment:
    start: int
    end: int
    lines: list[CommentLine]
    doc: bool = False
    trailing: bool = False  # starts after code on the same line
    prefix: str = ""  # comment opener as written: `/*`, `<!--`, `//`, `///`, `//!`, `--`, `#`


@dataclass
class Issue:
    line: int
    message: str


@dataclass
class Declaration:
    kind: str
    symbol: str
    line: int
    end: int
    public: bool = True
    native_lines: list[int] = field(default_factory=list)


@dataclass
class ParseResult:
    file: str
    language: str
    records: list[dict] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    declarations: list[Declaration] = field(default_factory=list)
    symbols: bool = False  # language has symbol rules (PHP, TS/JS, Python, Java, C#)
    module: str | None = None  # module name if this file is a module entry (e.g. package-info.java)
    referent: str | None = None  # sidecar `<file>.hih.md` (language `sidecar`): path of the file it describes
    sections: list[Declaration] = field(default_factory=list)  # sidecar symbol headings (line = heading line)

    def sort(self) -> ParseResult:
        self.records.sort(key=lambda r: r["target"]["line"])
        self.issues.sort(key=lambda i: i.line)
        return self


TAG = re.compile(r"^@(hih)(?=[\s:]|$)", re.IGNORECASE)
KEY_VALUE = re.compile(r"^\s+([^\s:]+):(.*)$")
ENTRY = re.compile(r"^([^\s:]+):(.*)$")
WS = re.compile(r"\s+")


@cache
def _key_rules() -> tuple[frozenset[str], re.Pattern]:
    any_of = spec.schemas()["annotation"]["properties"]["key"]["anyOf"]
    keys = frozenset(next(a["enum"] for a in any_of if "enum" in a))
    x_key = re.compile(next(a["pattern"] for a in any_of if "pattern" in a))
    return keys, x_key


def known_keys() -> frozenset[str]:
    return _key_rules()[0]


def is_valid_key(key: str) -> bool:
    keys, x_key = _key_rules()
    return key in keys or x_key.search(key) is not None


def normalize(text: str) -> str:
    return WS.sub(" ", text).strip()


def target(kind: str, file: str, symbol: str | None = None) -> dict:
    t = {"kind": kind}
    if symbol is not None and kind != "file":
        t["symbol"] = symbol
    t["file"] = file
    return t


def make_record(key: str, value: str, line: int, tgt: dict, form: str) -> tuple[dict | None, Issue | None]:
    """Validate one annotation and build its record, or report HIH001."""
    if not is_valid_key(key):
        hint = " (write the key in lower case)" if key.lower() != key and is_valid_key(key.lower()) else ""
        return None, Issue(line, f"Unknown key `{key}`{hint}")
    value = normalize(value)
    if not value:
        return None, Issue(line, f"Empty value for `{key}`")
    note = None
    if key in ("adr", "hih"):
        ident, _, rest = value.partition(" ")
        pattern = spec.pattern("adrId" if key == "adr" else "hihId")
        if not re.fullmatch(pattern, ident):
            return None, Issue(line, f"`{key}` needs a valid ID, found `{ident}`")
        value, note = ident, normalize(rest) or None
    rec = {"key": key, "value": value}
    if note:
        rec["note"] = note
    rec["target"] = {**tgt, "line": line}
    rec["source"] = "inline"
    rec["form"] = form
    return rec, None


_blocks: ContextVar[list[tuple[list[CommentLine], dict]] | None] = ContextVar("blocks", default=None)


@contextmanager
def recorded_blocks() -> Iterator[list[tuple[list[CommentLine], dict]]]:
    """Collects every comment block with its target while files are parsed.

    Records carry only the `@hih` lines; `hih docs` also needs the text around them.
    """
    blocks: list[tuple[list[CommentLine], dict]] = []
    token = _blocks.set(blocks)
    try:
        yield blocks
    finally:
        _blocks.reset(token)


def after_continuation(lines: list[CommentLine], i: int, tag: CommentLine) -> int:
    """Index after the continuation lines of `tag`, whose next line is `lines[i]` (§3)."""
    prev = tag.line
    while i < len(lines):
        nxt = lines[i]
        if nxt.line != prev + 1 or not nxt.text or nxt.col <= tag.col or nxt.text.startswith("@"):
            break
        prev = nxt.line
        i += 1
    return i


def comment_text(lines: list[CommentLine]) -> str:
    """Text of a comment without annotations and doc tags (`@param` …); indentation is kept."""
    kept: list[CommentLine] = []
    i = 0
    while i < len(lines):
        cl = lines[i]
        i += 1
        if cl.text == "HIH:":  # Python section
            while i < len(lines) and lines[i].text and lines[i].col > cl.col:
                i += 1
        elif cl.text.startswith("@"):
            i = after_continuation(lines, i, cl)
        else:
            kept.append(cl)
    # a one-line opener (`/** Text`, a docstring) says nothing about the indentation of the rest
    base = min((cl.col for cl in kept[1:] if cl.text), default=0)
    text = "\n".join((" " * (cl.col - base) if k and cl.text else "") + cl.text for k, cl in enumerate(kept))
    if "<" in text:  # C# XML comments
        text = re.sub(r"<hih\b[^>]*>.*?</hih>", "", text, flags=re.DOTALL)
        text = re.sub(r"</?(?:summary|remarks|para)\s*/?>", "", text)
    return text.strip()


def parse_canonical(
    lines: list[CommentLine], tgt: dict, skip: set[int] | None = None
) -> tuple[list[dict], list[Issue]]:
    """Canonical `@hih` lines with continuation lines (§3)."""
    records: list[dict] = []
    issues: list[Issue] = []
    skip = skip or set()
    blocks = _blocks.get()
    if blocks is not None:
        blocks.append((lines, tgt))
    i = 0
    while i < len(lines):
        cl = lines[i]
        i += 1
        if cl.line in skip:
            continue
        m = TAG.match(cl.text)
        if not m:
            continue
        if m.group(1) != "hih":
            issues.append(Issue(cl.line, f"Write the tag `@{m.group(1)}` in lower case: `@hih`"))
            continue
        kv = KEY_VALUE.match(cl.text[m.end() :])
        if not kv:
            issues.append(Issue(cl.line, "`@hih` without `<key>: <value>`"))
            continue
        key, value = kv.group(1), kv.group(2)
        end = after_continuation(lines, i, cl)
        value = " ".join([value, *(nxt.text for nxt in lines[i:end])])
        i = end
        rec, issue = make_record(key, value, cl.line, tgt, "canonical")
        if rec:
            records.append(rec)
        if issue:
            issues.append(issue)
    return records, issues


def parse_python_section(lines: list[CommentLine], tgt: dict) -> tuple[list[dict], list[Issue], set[int]]:
    """`HIH:` docstring section (§4, Python). Returns the consumed line numbers as well."""
    entries: list[list] = []  # [key, value, line, col]
    issues: list[Issue] = []
    consumed: set[int] = set()
    i = 0
    while i < len(lines):
        head = lines[i]
        i += 1
        if head.text != "HIH:":
            continue
        consumed.add(head.line)
        entry: list | None = None
        while i < len(lines):
            cl = lines[i]
            if not cl.text or cl.col <= head.col:
                break
            consumed.add(cl.line)
            i += 1
            if entry is not None and cl.col > entry[3]:
                entry[1] += " " + cl.text
                continue
            m = ENTRY.match(cl.text)
            if not m:
                entry = None
                issues.append(Issue(cl.line, "Entry of the `HIH:` section without `<key>: <value>`"))
                continue
            entry = [m.group(1), m.group(2), cl.line, cl.col]
            entries.append(entry)
    records: list[dict] = []
    for key, value, line, _ in entries:
        rec, issue = make_record(key, value, line, tgt, "python_section")
        if rec:
            records.append(rec)
        if issue:
            issues.append(issue)
    return records, issues, consumed


def parse_csharp_xml(lines: list[CommentLine], tgt: dict) -> tuple[list[dict], list[Issue]]:
    """`<hih key="…">…</hih>` elements in a C# doc comment (§4, form `csharp_xml`).

    The comment is read as XML only if it contains `<hih`; other doc comments are not checked.
    """
    if not any("<hih" in cl.text for cl in lines):
        return [], []
    records: list[dict] = []
    issues: list[Issue] = []
    source_line = [cl.line for cl in lines]
    found: list[list] = []  # [key or None, text parts, source line]
    stack: list[str] = []

    def start(name: str, attrs: dict) -> None:
        stack.append(name)
        if name == "hih":
            found.append([attrs.get("key"), [], source_line[parser.CurrentLineNumber - 1]])

    def end(name: str) -> None:
        stack.pop()

    def chars(data: str) -> None:
        if "hih" in stack and found:
            found[-1][1].append(data)

    parser = expat.ParserCreate()
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = chars
    try:
        parser.Parse("<doc>" + "\n".join(cl.text for cl in lines) + "</doc>", True)
    except expat.ExpatError as e:
        line = source_line[min(max(e.lineno, 1), len(source_line)) - 1]
        return [], [Issue(line, f"Doc comment with `<hih>` is not well-formed XML: {expat.ErrorString(e.code)}")]
    for key, parts, line in found:
        if not key:
            issues.append(Issue(line, "`<hih>` without attribute `key`"))
            continue
        rec, issue = make_record(key, " ".join(parts), line, tgt, "csharp_xml")
        if rec:
            records.append(rec)
        if issue:
            issues.append(issue)
    return records, issues


def associate(
    comments: list[Comment],
    declarations: list[Declaration],
    src_lines: list[str],
    code: list[str],
    skippable: set[int] | None = None,
) -> list[tuple[Comment, Declaration | None]]:
    """Bind each comment to a declaration (§5) or to the file (None).

    `code` holds the source lines with comments blanked; `skippable` are the lines of decorators
    and attributes that may stand between a doc comment and its declaration.
    """
    skippable = skippable or set()
    by_line = {}
    for d in declarations:
        by_line.setdefault(d.line, d)
    out: list[tuple[Comment, Declaration | None]] = []
    for c in comments:
        if c.trailing:
            out.append((c, by_line.get(c.start) or _enclosing(declarations, c.start)))
            continue
        nxt, blank_between = None, False
        for k in range(c.end, len(src_lines)):  # 0-based index k = line k+1
            if not src_lines[k].strip():
                blank_between = True
                continue
            if not code[k].strip():
                continue  # another comment
            if (k + 1) in skippable and (k + 1) not in by_line:
                continue
            nxt = k + 1
            break
        if nxt is not None and not blank_between and nxt in by_line:
            out.append((c, by_line[nxt]))
            continue
        out.append((c, _enclosing(declarations, c.start)))
    return out


def _enclosing(declarations: list[Declaration], line: int) -> Declaration | None:
    best = None
    for d in declarations:
        if d.line <= line <= d.end and (best is None or d.line >= best.line):
            best = d
    return best
