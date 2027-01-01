"""General description of the project: `overview.hih.md` in the project directory (hih-spec 0.7.7).

By hand it says only what the code cannot say: what the product is and for whom. Placeholders on a
line of their own take the rest from the comments in the code, so that it changes with the code:

    {{parts}}                     every part with its summary
    {{parts | Works with}}        from every part the section "Works with" of its comment
    {{<symbol or file>}}          the comment of a symbol, a module or a file
    {{<symbol or file> | Title}}  one section of it
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from . import ROOT_FILES, Entry, Model, groups, package_summary

MAX_WORDS = 400  # by hand; more than that belongs into the code
FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
PLACEHOLDER = re.compile(r"^\s*\{\{\s*([^{}|]+?)\s*(?:\|\s*([^{}]+?)\s*)?\}\}\s*$")
ADR = re.compile(r"\b(?:ORG-)?ADR-\d{4}\b")


@dataclass
class Overview:
    title: str = ""
    text: str = ""
    problems: list[str] = field(default_factory=list)  # placeholders and IDs that do not fit the code
    lists_parts: bool = False


def _outside_code(text: str):
    """(line number, line, heading match or None, is code) for every line."""
    fence = None
    for n, line in enumerate(text.split("\n"), 1):
        m = FENCE.match(line)
        if m and fence in (None, m[1]):
            fence = None if fence else m[1]
            yield n, line, None, True
        else:
            yield n, line, None if fence else HEADING.match(line), fence is not None


def section(text: str, title: str) -> str:
    """Body of the first heading `title` up to the next heading of the same or a higher level."""
    level, out = 0, []
    for _, line, heading, _ in _outside_code(text):
        if level and heading and len(heading[1]) <= level:
            break
        if level:
            out.append(line)
        elif heading and heading[2].casefold() == title.casefold():
            level = len(heading[1])
    return "\n".join(out).strip()


def _below(text: str, level: int) -> str:
    """Moves the headings of an inserted text below heading level `level`."""
    rows = list(_outside_code(text))
    shift = level + 1 - min((len(h[1]) for _, _, h, _ in rows if h), default=level + 1)
    return "\n".join("#" * min(len(h[1]) + shift, 6) + " " + h[2] if h else line for _, line, h, _ in rows)


def root_entry(files: dict[str, list[Entry]]) -> Entry | None:
    """The comment that stands for a whole part."""
    for path, entries in sorted(files.items(), key=lambda f: f[0].count("/")):
        if posixpath.basename(path).partition(".")[0] in ROOT_FILES:
            for e in entries:
                if e.whole:
                    return e
    return None


class _Filler:
    def __init__(self, model: Model, root, link: Callable[[str, dict[str, list[Entry]]], str]):
        self.model = model
        self.packages = groups(root, model.entries)
        self.link = link

    def parts(self, title: str | None) -> str:
        rows = []
        for package, files in self.packages.items():
            name = f"[{package or self.model.project}]({self.link(package, files)})"
            if title is None:
                about = package_summary(files)
                rows.append(f"- {name}" + (f": {about}" if about else ""))
                continue
            entry = root_entry(files)
            if entry and (body := section(entry.text, title)):
                rows.append(f"**{name}**\n\n{body}")
        if not rows:
            what = f"no part has a section `{title}` in the comment of its main file" if title else "no annotated code"
            raise ValueError(what)
        return ("\n" if title is None else "\n\n").join(rows)

    def entry(self, name: str, title: str | None) -> str:
        found = [e for e in self.model.entries if e.symbol == name] or [
            e for e in self.model.entries if e.file == name and e.whole
        ]
        if not found:
            raise ValueError(f"`{name}` is not an annotated symbol or file")
        if title:
            body = next((b for e in found if (b := section(e.text, title))), "")
            if not body:
                raise ValueError(f"the comment of `{name}` has no section `{title}`")
            return body
        e = found[0]
        return e.text or "\n\n".join(r["value"] for r in e.values("intent"))

    def fill(self, name: str, title: str | None) -> str:
        return self.parts(title) if name == "parts" else self.entry(name, title)


def build(
    model: Model,
    root,
    link: Callable[[str, dict[str, list[Entry]]], str],
    by_hand: Callable[[str], str] = lambda line: line,
) -> Overview:
    """`link` gives the address of a part, `by_hand` adjusts the lines that were written by hand."""
    out, rows, level = Overview(), [], 1
    filler = _Filler(model, root, link)
    adrs = {a["id"] for a in model.adrs}
    for n, line, heading, code in _outside_code(model.overview or ""):
        if code:
            rows.append(line)
            continue
        if heading and len(heading[1]) == 1 and not out.title:
            out.title = heading[2]
            continue
        if m := PLACEHOLDER.match(line):
            try:
                rows += ["", _below(filler.fill(m[1], m[2]), level), ""]
                out.lists_parts |= m[1] == "parts" and not m[2]
            except ValueError as e:
                out.problems.append(f"line {n}: {e}")
            continue
        if "{{" in re.sub(r"`[^`]*`", "", line):
            out.problems.append(f"line {n}: a placeholder `{{{{…}}}}` needs a line of its own")
        out.problems += [f"line {n}: {i} does not exist" for i in ADR.findall(line) if i not in adrs]
        if heading:
            level = len(heading[1])
        rows.append(by_hand(line))
    out.text = re.sub(r"\n{3,}", "\n\n", "\n".join(rows)).strip()
    return out
