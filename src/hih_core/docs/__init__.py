"""`hih docs`: the specification that lives in the code, in readable form.

Input are the annotations with the comment text around them, the ADL and the HIHs. `tree` writes it
as Markdown for the repository, `page` as one HTML page for reading.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from .. import git, lint
from ..annotations import sidecar
from ..annotations.parser import comment_text, recorded_blocks
from ..store.common import META, StoreError, config_problems, now
from . import api

# A directory with one of these files is a package of its own
MANIFESTS = (
    "Cargo.toml",
    "package.json",
    "pyproject.toml",
    "composer.json",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
)
# Files whose comment describes the whole package
ROOT_FILES = {"lib", "main", "mod", "index", "__init__", "package-info", "doc"}
API_HINT = (
    "Nothing is stated about an API. If the project has one, name its generated OpenAPI documents under `openapi` in "
    ".hih/config.yml; if it has none, enter `openapi: []`."
)
OVERVIEW_HINT = (
    "There is no general description. Say in `overview.hih.md` in the project directory what the product is and for "
    "whom (`hih guide`, section 3)."
)
KEY_LABELS = {"intent": "Purpose", "domain": "Domain", "invariant": "Always holds", "boundary": "Boundary"}
REFERENCES = ("adr", "hih")
RULES = ("invariant", "boundary")
# From these states on the code is expected to carry the annotations of the HIH
IN_CODE = ("verified", "implemented", "confirmed")
SEPARATOR = re.compile(r"^.*(?:::|[.\\:/#])")
INTRA_DOC_LINK = re.compile(r"\[(`[^`\]]+`)\](?![(\[:])")


@dataclass
class Entry:
    """One annotated target: a symbol, a module or a file."""

    file: str
    kind: str
    symbol: str | None
    line: int
    place: str  # file that holds the annotation (the sidecar, if there is one)
    records: list[dict] = field(default_factory=list)
    text: str = ""
    id: str = ""
    name: str = ""
    whole: bool = False  # describes the file itself, not a symbol in it

    def values(self, key: str) -> list[dict]:
        return [r for r in self.records if r["key"] == key]


@dataclass
class Model:
    project: str
    created: str
    commit: str | None
    source: str | None  # address of the files at this commit, ends with `/`
    entries: list[Entry]
    adrs: list[dict]  # frontmatter plus `body` and `path`
    hihs: list[dict]
    missing: dict[str, list[str]]  # HIH → expected annotations that are not in the code
    notes: list[str]
    hihs_known: bool = True  # False: the server could not be reached
    apis: list[api.Api] = field(default_factory=list)
    overview: str | None = None  # `overview.hih.md` as written
    api_stated: bool = True  # False: the project does not say whether it has an API
    hih_address: str | None = None  # HIHs are on a server: ID appended, this is the address of one

    def __post_init__(self) -> None:
        self.known = {a["id"] for a in self.adrs} | {h["id"] for h in self.hihs}
        self.places: dict[str, list[tuple[Entry, dict]]] = {}
        for e in self.entries:
            for r in e.records:
                if r["key"] in REFERENCES:
                    self.places.setdefault(r["value"], []).append((e, r))


# ---------------------------------------------------------------------------
# Reading the project
# ---------------------------------------------------------------------------


def source_address(root: Path) -> str | None:
    """`https://host/group/project/-/blob/<commit>/` for GitLab and GitHub, else None."""
    url, commit, top = git.remote_url(root), git.head(root, short=False), git.toplevel(root)
    if not url or not commit or top is None:
        return None
    url = git.strip_credentials(url)
    m = re.match(r"^(?:ssh://)?(?:[^@/]+@)?([^:/]+)(?::\d+/|[:/])(.+)$", url)
    if url.startswith(("https://", "http://")):
        address = url
    elif m and "://" not in url.removeprefix("ssh://"):
        address = f"https://{m[1]}/{m[2]}"
    else:
        return None
    address = address.rstrip("/").removesuffix(".git")
    host = address.split("/")[2]
    if "gitlab" in host:
        middle = "/-/blob/"
    elif "github" in host:
        middle = "/blob/"
    else:
        return None
    inner = Path(root).resolve().relative_to(Path(top).resolve()).as_posix()
    return address + middle + commit + "/" + ("" if inner == "." else quote(inner) + "/")


def setting(store, key: str, default):
    """Value from `.hih/config.yml`, checked against the schema so that paths stay inside the project."""
    config = store.config()
    problems = [p for p in config_problems(config) if key in p]
    if problems:
        raise StoreError(f"{META}/config.yml is invalid: " + "; ".join(problems))
    return config.get(key, default)


def relative_to_file(path: str, target: str) -> str:
    """`target` as seen from the file `path`; both are relative to the project."""
    return posixpath.normpath(posixpath.join(posixpath.dirname(path), target))


def _entries(files: list, blocks: list, config: dict, root: Path) -> list[Entry]:
    found: dict[tuple, Entry] = {}
    for rec in lint.effective_records(files, config, lint.exists_in(root)):
        t = rec["target"]
        key = (t["file"], t["kind"], t.get("symbol"))
        entry = found.get(key)
        if entry is None:
            place = rec.get("sidecar") or t["file"]
            entry = found[key] = Entry(t["file"], t["kind"], t.get("symbol"), t["line"], place)
        entry.records.append(rec)
    ignored = lint.placement(files, config, lint.exists_in(root)).ignored
    for f in files:
        if f.language != sidecar.LANGUAGE or f.file in ignored:
            continue
        for t, text in sidecar.free_text(f.file, (root / f.file).read_text(encoding="utf-8")):
            key = (t["file"], t["kind"], t.get("symbol"))
            # text alone is enough: whoever writes it next to the file wants it to be read
            line = next((s.line for s in f.sections if s.symbol == t.get("symbol")), 1)
            entry = found.setdefault(key, Entry(t["file"], t["kind"], t.get("symbol"), line, f.file))
            entry.text = "\n\n".join(filter(None, [entry.text, text]))
    for lines, t in blocks:
        entry = found.get((t["file"], t["kind"], t.get("symbol"))) if lines else None
        # only the comments that carry the annotations, not every remark inside a function
        if (
            entry
            and entry.place == entry.file
            and any(lines[0].line <= r["target"]["line"] <= lines[-1].line for r in entry.records)
        ):
            entry.text = "\n\n".join(filter(None, [entry.text, comment_text(lines)]))
    return sorted(found.values(), key=lambda e: (e.file, e.line))


def _name_entries(entries: list[Entry], files: list) -> None:
    """Short names inside the file, and an address that stays the same between two runs."""
    prefixes, inner = {}, {}
    for f in files:
        symbols = [d.symbol for d in f.declarations]
        m = SEPARATOR.match(posixpath.commonprefix(symbols)) if symbols else None
        prefixes[f.file] = m[0] if m else ""
        inner[f.file] = {d.symbol for d in f.declarations if d.kind == "module"}
    used: set[str] = {"overview", "rules", "decisions", "hihs", "terms", "search"}
    for e in entries:
        e.whole = e.kind == "file" or (e.kind == "module" and e.symbol not in inner.get(e.file, ()))
        e.name = (e.symbol or "").removeprefix(prefixes.get(e.file, "")) or e.symbol or posixpath.basename(e.file)
        base = re.sub(r"\s+", "-", f"{e.file}/{e.kind}/{e.symbol or ''}")
        e.id, n = base, 2
        while e.id in used:
            e.id, n = f"{base}~{n}", n + 1
        used.add(e.id)


def read_overview(root: Path) -> str | None:
    path = root / sidecar.OVERVIEW
    if not path.is_file() or (root / sidecar.referent_of(sidecar.OVERVIEW)).is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise StoreError(f"{sidecar.OVERVIEW} cannot be read: {e}") from None


def collect(store, with_hihs: bool = True, hih_address: str | None = None) -> Model:
    root, config, notes = store.root, store.knowledge_config(), []
    with recorded_blocks() as blocks:
        files = lint.parse_paths(root, lint.project_files(root, config))
    entries = _entries(files, blocks, config, root)
    _name_entries(entries, files)
    adrs = [
        {**front, "body": body, "path": store.rel(path)}
        for path, front, body in store.adr_files()
        if isinstance(front, dict) and front.get("id")
    ]
    hihs_known, apis = with_hihs, []
    try:
        hihs = store.all_hihs() if with_hihs else []
    except StoreError as e:
        hihs, hihs_known = [], False
        notes.append(f"The HIHs could not be read: {' '.join(str(e).split())}")
    for path in setting(store, "openapi", []):
        try:
            apis.append(api.load(root, path))
        except ValueError as e:
            notes.append(str(e))
    missing = {}
    for doc in hihs:
        if doc.get("status") in IN_CODE and (gaps := lint.missing_annotations(doc, files, config, root)):
            missing[doc["id"]] = gaps
    is_repo = git.is_repo(root)
    return Model(
        project=str(store.config().get("project") or root.name),
        created=now(),
        commit=git.head(root, short=False) if is_repo else None,
        source=source_address(root) if is_repo else None,
        entries=entries,
        adrs=sorted(adrs, key=lambda a: a["id"]),
        hihs=sorted(hihs, key=lambda h: h["id"]),
        missing=missing,
        notes=notes,
        hihs_known=hihs_known,
        apis=apis,
        overview=read_overview(root),
        api_stated="openapi" in store.config(),
        hih_address=hih_address,
    )


def summary(entries: list[Entry]) -> str:
    """What the header of a file says about it: the first paragraph, else its purpose."""
    e = next((e for e in entries if e.whole), None)
    if e is None:
        return ""
    text = e.text.split("\n\n")[0] or next((r["value"] for r in e.values("intent")), "")
    return INTRA_DOC_LINK.sub(r"\1", " ".join(text.split()))


def package_summary(files: dict[str, list[Entry]]) -> str:
    """Summary of the file that stands for the whole package (`lib.rs`, `__init__.py` …)."""
    for path, entries in sorted(files.items(), key=lambda f: f[0].count("/")):
        if posixpath.basename(path).partition(".")[0] in ROOT_FILES and (text := summary(entries)):
            return text
    return ""


def groups(root: Path, entries: Iterable[Entry]) -> dict[str, dict[str, list[Entry]]]:
    """Package (or directory, if the project is a single package) → file → entries."""
    out: dict[str, dict[str, list[Entry]]] = {}
    cache: dict[str, str] = {}

    def package(directory: str) -> str:
        if directory not in cache:
            cache[directory] = directory
            at = directory
            while at:
                if any((root / at / m).is_file() for m in MANIFESTS):
                    cache[directory] = at
                    break
                at = posixpath.dirname(at)
        return cache[directory]

    for e in entries:
        out.setdefault(package(posixpath.dirname(e.file)), {}).setdefault(e.file, []).append(e)
    return dict(sorted(out.items()))
