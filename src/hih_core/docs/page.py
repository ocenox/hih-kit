"""One self-contained HTML page for reading: works from a file, needs no server and no network.

It shows the working tree at the moment it was built and is not meant for the repository. Without
JavaScript it is a single long document.
"""

from __future__ import annotations

import base64
import hashlib
import html
import re
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import quote

from markdown_it import MarkdownIt

from .. import spec
from ..annotations.sidecar import OVERVIEW
from . import (
    API_HINT,
    INTRA_DOC_LINK,
    KEY_LABELS,
    OVERVIEW_HINT,
    REFERENCES,
    RULES,
    Entry,
    Model,
    collect,
    groups,
    package_summary,
    relative_to_file,
    summary,
)
from .api import Renderer
from .overview import build as build_overview

ASSETS = Path(__file__).resolve().parent
CSS = (ASSETS / "page.css").read_text(encoding="utf-8")
JS = (ASSETS / "page.js").read_text(encoding="utf-8")


def _hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"


# Only the page's own style and script run. Also for whoever serves the page (hih-gui).
CSP = (
    f"default-src 'none'; style-src {_hash(CSS)}; script-src {_hash(JS)}; img-src data:; "
    "base-uri 'none'; form-action 'none'"
)

STATUS = {"in_review": "in review", "verified": "approved, in implementation"}
IDENTIFIER = re.compile(r"\b(?:(?:ORG-)?ADR-\d{4}|HIH-[a-z0-9]{6})\b")


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _render_text(self, tokens, idx, options, env) -> str:
    """Text with ADR and HIH IDs turned into links."""
    text = html.escape(tokens[idx].content)
    depth = sum((t.type == "link_open") - (t.type == "link_close") for t in tokens[:idx])
    return text if depth else IDENTIFIER.sub(lambda m: _ref(env["model"], m[0]), text)


def _render_link(self, tokens, idx, options, env) -> str:
    """Relative links lead to the file in the repository, or nowhere if its address is unknown."""
    token = tokens[idx]
    href = str(token.attrs.get("href", ""))
    if not re.match(r"[a-z][a-z0-9+.-]*:|//|#", href, re.IGNORECASE):
        model, path = env["model"], relative_to_file(env["path"], href)
        adr = next((a["id"] for a in model.adrs if a["path"] == path.partition("#")[0]), None)
        if adr:
            token.attrs["href"] = f"#{adr}"
        elif model.source and not path.startswith(("../", "/")):
            token.attrs["href"] = model.source + path
        else:
            del token.attrs["href"]
    return self.renderToken(tokens, idx, options, env)


def _markdown(prose: bool) -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False}).enable("table").disable("image")
    if prose:  # indentation in comments is layout, not code
        md.disable("code")
    md.add_render_rule("text", _render_text)
    md.add_render_rule("link_open", _render_link)
    return md


MARKDOWN = {prose: _markdown(prose) for prose in (False, True)}


def _md(model: Model, text: str, path: str = "", prose: bool = False, below: int = 1) -> str:
    """Markdown as HTML; its headings start below heading level `below`."""
    env = {"model": model, "path": path}
    tokens = MARKDOWN[prose].parse(INTRA_DOC_LINK.sub(r"\1", text) if prose else text, env)
    levels = [int(t.tag[1]) for t in tokens if t.type == "heading_open"]
    shift = below + 1 - min(levels, default=0)
    for t in tokens:
        if t.type in ("heading_open", "heading_close"):
            t.tag = f"h{min(int(t.tag[1]) + shift, 6)}"
    return MARKDOWN[prose].renderer.render(tokens, MARKDOWN[prose].options, env)


def _inline(model: Model, text: str) -> str:
    env = {"model": model, "path": ""}
    return MARKDOWN[True].renderInline(INTRA_DOC_LINK.sub(r"\1", str(text)), env)


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

esc = html.escape


def _href(target: str) -> str:
    return "#" + quote(target, safe="/:~.-_")


def _ref(model: Model, ident: str) -> str:
    if ident in model.known:
        return f'<a href="#{ident}">{ident}</a>'
    if model.hih_address and re.fullmatch(r"HIH-[a-z0-9]{6}", ident):
        return f'<a href="{esc(model.hih_address + ident)}">{ident}</a>'
    return esc(ident)


def _link(e: Entry) -> str:
    return f'<a class="mono" href="{esc(_href(e.id))}">{esc(e.symbol or e.file)}</a>'


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _badge(status: str) -> str:
    return f'<span class="badge">{esc(STATUS.get(status, status))}</span>'


def _source(model: Model, path: str, line: int | None = None) -> str:
    label = esc(path + (f":{line}" if line else ""))
    if not model.source:
        return f'<span class="source mono">{label}</span>'
    address = model.source + quote(path) + (f"#L{line}" if line else "")
    return f'<a class="source mono" href="{esc(address)}">{label}</a>'


def _list(items: Iterable[str], cls: str = "") -> str:
    rows = "".join(f"<li>{i}</li>" for i in items)
    return f'<ul class="{cls}">{rows}</ul>' if cls else f"<ul>{rows}</ul>"


def _page(ident: str, title: str, *content: str, head: str = "") -> str:
    return (
        f'<article id="{esc(ident)}" class="page"><header><h1>{title}</h1>{head}</header>{"".join(content)}</article>'
    )


def _entry(model: Model, e: Entry) -> str:
    facts = "".join(
        f"<dt>{esc(KEY_LABELS.get(r['key'], r['key']))}</dt><dd>{_inline(model, r['value'])}</dd>"
        for r in sorted(
            (r for r in e.records if r["key"] not in REFERENCES),
            key=lambda r: list(KEY_LABELS).index(r["key"]) if r["key"] in KEY_LABELS else 9,
        )
    )
    refs = _list(
        (
            _ref(model, r["value"]) + (f" {_inline(model, r['note'])}" if r.get("note") else "")
            for key in REFERENCES
            for r in e.values(key)
        ),
        "refs",
    )
    return (
        f'<section class="entry" id="{esc(e.id)}" data-title="{esc(e.symbol or e.file)}">'
        f'<h2><span class="kind">{esc(e.kind)}</span> <a class="mono" href="{esc(_href(e.id))}">{esc(e.name)}</a></h2>'
        + (f'<div class="prose">{_md(model, e.text, e.file, prose=True, below=2)}</div>' if e.text else "")
        + (f'<dl class="facts">{facts}</dl>' if facts else "")
        + (refs if any(r["key"] in REFERENCES for r in e.records) else "")
        + _source(model, e.place, e.line)
        + "</section>"
    )


def _places(model: Model, ident: str) -> str:
    places = model.places.get(ident, [])
    if not places:
        return '<p class="gap">No place in the code refers to it.</p>'
    items = (_link(e) + (f" {_inline(model, r['note'])}" if r.get("note") else "") for e, r in places)
    return f"<p>{_count(len(places), 'place', 'places')}</p>" + _list(items, "rows")


def _adr_page(model: Model, a: dict) -> str:
    facts = [("Date", esc(str(a.get("date", ""))))]
    if a.get("scope"):
        facts.append(("Scope", esc(", ".join(map(str, a["scope"])))))
    if a.get("supersedes"):
        facts.append(("Supersedes", ", ".join(_ref(model, i) for i in a["supersedes"])))
    if a.get("superseded_by"):
        facts.append(("Superseded by", _ref(model, a["superseded_by"])))
    applied = [h for h in model.hihs if any(d.get("adr") == a["id"] for d in h.get("applied_decisions", []))]
    if applied:
        facts.append(("Applied in", ", ".join(f"{_ref(model, h['id'])} {esc(h.get('title', ''))}" for h in applied)))
    return _page(
        a["id"],
        f"{a['id']} {esc(str(a.get('title', '')))}",
        '<dl class="facts">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts) + "</dl>",
        f'<div class="prose">{_md(model, a["body"] or "", a["path"])}</div>',
        "<h2>In the code</h2>",
        _places(model, a["id"]),
        _source(model, a["path"]),
        head=_badge(str(a.get("status", ""))),
    )


def _hih_page(model: Model, h: dict) -> str:
    out = []

    def block(title: str, body: str) -> None:
        if body:
            out.append(f"<h2>{title}</h2>{body}")

    def criteria(key: str) -> str:
        rows = [f"<b>{esc(str(c.get('id', '')))}</b> {_inline(model, c.get('text', ''))}" for c in h.get(key) or []]
        return _list(rows, "rows") if rows else ""

    need = h.get("requirement") or {}
    block("What", _md(model, need.get("what", ""), below=2))
    block("Why", _md(model, need.get("why", ""), below=2))
    block("Acceptance criteria", criteria("acceptance_criteria"))
    block("Falsified if", criteria("falsification_criteria"))
    decisions = [f"{_ref(model, d['adr'])} {_inline(model, d['reason'])}" for d in h.get("applied_decisions") or []]
    block("Applied decisions", _list(decisions, "rows") if decisions else "")
    how = h.get("implementation") or {}
    block("Approach", _md(model, how.get("approach", ""), below=2))
    limits = [_inline(model, b) for b in how.get("boundaries") or []]
    block("Not touched", _list(limits, "rows") if limits else "")
    gaps = model.missing.get(h["id"])
    block("Expected, but not in the code", _list((esc(g) for g in gaps), "rows gap") if gaps else "")
    block("In the code", _places(model, h["id"]))
    return _page(h["id"], f"{h['id']} {esc(h.get('title', ''))}", *out, head=_badge(h.get("status", "")))


def _index_page(model: Model, ident: str, title: str, intro: str, docs: list[dict]) -> str:
    rows = "".join(
        f'<tr><td><a href="#{d["id"]}">{d["id"]}</a></td><td>{esc(str(d.get("title", "")))}</td>'
        f"<td>{_badge(str(d.get('status', '')))}</td><td>{len(model.places.get(d['id'], []))}</td></tr>"
        for d in docs
    )
    table = (
        '<div class="scroll"><table><thead><tr><th>ID</th><th>Title</th><th>Status</th><th>Places in the code</th>'
        f"</tr></thead><tbody>{rows}</tbody></table></div>"
    )
    return _page(ident, title, f"<p>{intro}</p>", table if docs else "<p>None yet.</p>")


def _rules_page(model: Model, packages: dict[str, dict[str, list[Entry]]]) -> str:
    out = []
    for package, files in packages.items():
        rows = [
            f'<span class="label">{KEY_LABELS[r["key"]]}</span> <span>{_inline(model, r["value"])}</span> {_link(e)}'
            for entries in files.values()
            for e in entries
            for key in RULES
            for r in e.values(key)
        ]
        if rows:
            out.append(f"<h2>{esc(package or model.project)}</h2>{_list(rows, 'rows rules')}")
    intro = "What always holds in this project, and what its parts must not do or do not know."
    return _page("rules", "Rules and boundaries", f"<p>{intro}</p>", *(out or ["<p>None yet.</p>"]))


def _terms_page(model: Model) -> str:
    terms: dict[str, list[Entry]] = {}
    for e in model.entries:
        for r in e.values("domain"):
            terms.setdefault(r["value"], []).append(e)
    if not terms:
        return ""
    body = "".join(f"<h2>{esc(t)}</h2>{_list(map(_link, es), 'rows')}" for t, es in sorted(terms.items()))
    return _page("terms", "Domain terms", body)


def _gaps(model: Model) -> str:
    """What a reader should know is missing."""
    rows = [] if model.overview else [_inline(model, OVERVIEW_HINT)]
    rows += [] if model.api_stated else [_inline(model, API_HINT)]
    for a in model.adrs:
        if a.get("status") == "proposed":
            rows.append(f"{_ref(model, a['id'])} {esc(str(a.get('title', '')))}: not decided yet")
        elif a.get("status") == "accepted" and not model.places.get(a["id"]):
            rows.append(f"{_ref(model, a['id'])} {esc(str(a.get('title', '')))}: no place in the code refers to it")
    for h in model.hihs:
        title = f"{_ref(model, h['id'])} {esc(h.get('title', ''))}"
        if n := len(model.missing.get(h["id"], [])):
            rows.append(f"{title}: {_count(n, 'expected annotation is', 'expected annotations are')} not in the code")
        elif h.get("status") in ("implemented", "confirmed") and not model.places.get(h["id"]):
            rows.append(f"{title}: no place in the code refers to it")
    for ident in sorted(model.places):
        if ident not in model.known and (model.hihs_known or not ident.startswith("HIH-")):
            n = _count(len(model.places[ident]), "place refers", "places refer")
            rows.append(f"{esc(ident)}: {n} to it, but it is not in this project")
    return "<h2>Gaps</h2>" + (_list(rows, "rows") if rows else "<p>None found.</p>")


def _file_id(path: str) -> str:
    return f"file:{re.sub(r'\s+', '-', path)}"


def _package_id(package: str) -> str:
    return f"package:{re.sub(r'\s+', '-', package or '.')}"


def _inside(path: str, package: str) -> str:
    return path.removeprefix(package + "/") if package else path


def render(model: Model, root: Path) -> str:
    packages = groups(root, model.entries)
    keys = [r["key"] for e in model.entries for r in e.records]
    stamp = f"Created {esc(model.created)}" + (f" from commit {model.commit[:12]}" if model.commit else "")

    pages, nav, overview = [], [], []
    for package, files in packages.items():
        title = esc(package or model.project)
        head = _inline(model, package_summary(files))
        overview.append(f'<a href="{esc(_href(_package_id(package)))}">{title}</a> {head}')
        rows = []
        for p, es in files.items():
            about = _inline(model, summary(es))
            rows.append(f'<a class="mono" href="{esc(_href(_file_id(p)))}">{esc(_inside(p, package))}</a> {about}')
        pages.append(_page(_package_id(package), title, f"<p>{head}</p>" if head else "", _list(rows, "rows")))
        for path, entries in files.items():
            up = f'<p><a href="{esc(_href(_package_id(package)))}">{title}</a></p>'
            body = "".join(_entry(model, e) for e in entries)
            pages.append(_page(_file_id(path), f'<span class="mono">{esc(_inside(path, package))}</span>', up, body))
        links = (f'<a href="{esc(_href(_file_id(p)))}">{esc(_inside(p, package))}</a>' for p in files)
        nav.append(
            f'<details><summary>{title}</summary><ul><li><a href="{esc(_href(_package_id(package)))}">Overview</a></li>'
            + "".join(f"<li>{x}</li>" for x in links)
            + "</ul></details>"
        )

    api_pages, api_nav, api_rows = [], [], []
    for a in model.apis:
        renderer = Renderer(a, lambda text, path: _md(model, text, path, below=3), _href, _source(model, a.path))
        found = renderer.pages()
        api_pages += [_page(p.id, p.title, p.body) for p in found]
        links = "".join(f'<li><a href="{esc(_href(p.id))}">{p.nav}</a></li>' for p in found)
        api_nav.append(f"<details><summary>{esc(a.title)}</summary><ul>{links}</ul></details>")
        n = _count(sum(map(len, a.tags.values())), "operation", "operations")
        api_rows.append(f'<a href="{esc(_href(found[0].id))}">{esc(a.title)}</a> {n}')
    if api_pages:
        intro = "<p>The interfaces of this project, generated from its code.</p>"
        api_pages.insert(0, _page("api", "API", intro, _list(api_rows, "rows")))

    preamble = build_overview(model, root, lambda package, _: _href(_package_id(package)))
    problems = [f"{OVERVIEW}: {p}" for p in preamble.problems]
    terms = _terms_page(model)
    counts = [
        _count(len(model.entries), "described place", "described places")
        + f" in {_count(len(packages), 'part', 'parts')}",
        _count(sum(k in RULES for k in keys), "rule or boundary", "rules and boundaries"),
        *(
            [_count(sum(len(o) for a in model.apis for o in a.tags.values()), "API operation", "API operations")]
            * bool(api_pages)
        ),
        _count(len(model.adrs), "decision", "decisions"),
        *([] if model.hih_address else [_count(len(model.hihs), "HIH", "HIHs")]),
    ]
    main = [
        _page(
            "overview",
            esc(preamble.title or model.project),
            f'<div class="prose">{_md(model, preamble.text, OVERVIEW, prose=True)}</div>' if preamble.text else "",
            "<h2>Specification</h2>" if preamble.text else "",
            "<p>The specification of this project, read from its code, its architecture decisions and its HIHs.</p>",
            *(f'<p class="gap">{esc(n)}</p>' for n in [*model.notes, *problems]),
            _list(counts),
            *(
                []
                if preamble.lists_parts
                else ["<h2>Parts</h2>", _list(overview, "rows") if overview else "<p>No annotated code yet.</p>"]
            ),
            _gaps(model),
            f'<p class="stamp">{stamp}, hih-spec {spec.SPEC_VERSION}</p>',
        ),
        _rules_page(model, packages),
        *api_pages,
        terms,
        _index_page(model, "decisions", "Decisions", "The architecture decisions that apply to all code.", model.adrs),
        *(_adr_page(model, a) for a in model.adrs),
        *(
            []
            if model.hih_address
            else [_index_page(model, "hihs", "HIHs", "The changes this code was built with.", model.hihs)]
        ),
        *(_hih_page(model, h) for h in model.hihs),
        *pages,
    ]
    top = [("overview", "Overview"), ("rules", "Rules and boundaries")]
    top += [("api", "API")] if api_pages else []
    top += [("terms", "Domain terms")] if terms else []
    top += [("decisions", "Decisions")] + ([] if model.hih_address else [("hihs", "HIHs")])
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{esc(CSP)}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<title>{esc(model.project)}: specification</title>
<style>{CSS}</style>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<nav id="nav" aria-label="Contents">
<p class="brand">{esc(model.project)}</p>
<div id="tools" hidden><label for="query">Search</label><input id="query" type="search" autocomplete="off"></div>
<ul>{"".join(f'<li><a href="#{i}">{t}</a></li>' for i, t in top)}</ul>
{"".join(api_nav)}{"".join(nav)}
</nav>
<main id="main" tabindex="-1">
<article id="search" class="page" hidden><header><h1>Search</h1></header>
<p id="found" role="status"></p><ul id="hits" class="rows"></ul></article>
{"".join(main)}
</main>
<script>{JS}</script>
</body>
</html>
"""


def build(store, hih_address: str | None = None) -> tuple[str, Model]:
    """With `hih_address` the HIHs are left out and their IDs lead to the server, where their status is current."""
    model = collect(store, with_hihs=hih_address is None, hih_address=hih_address)
    return render(model, store.root), model
