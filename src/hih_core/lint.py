"""`hih lint`: rules HIH001–HIH011 from rules/lint-rules.yaml (docs/annotations.md, §7).

Severity per level, required inputs (`needs`), `severity_for_keys` and `threshold` are read
from the YAML file. Rules whose inputs are missing are skipped and listed in `skipped_rules`.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import git, spec
from .annotations import SYMBOL_LANGUAGES, ParseResult, canonical_language, language_for, parse_file, sidecar
from .annotations.parser import Declaration, normalize


@dataclass
class Finding:
    code: str
    severity: str
    file: str
    line: int
    message: str
    symbol: str | None = None

    def as_dict(self) -> dict:
        d = {"code": self.code, "severity": self.severity, "file": self.file, "line": self.line}
        if self.symbol:
            d["symbol"] = self.symbol
        d["message"] = self.message
        return d


@dataclass
class LintInput:
    files: list[ParseResult]
    config: dict
    adl: list[dict] | None = None
    hihs: list[dict] | None = None
    active_hih: dict | None = None
    diff: dict[str, set[int]] | None = None
    diff_files: list[str] | None = None  # changed paths of the diff incl. deleted files (HIH011)
    full_scope: bool = False  # all configured paths were linted (not just --files/--diff)
    hih_location: Callable[[str], str] | None = None  # HIH id -> file used for unresolved targets
    exists: Callable[[str], bool] | None = None  # does a file exist? default: it is one of `files`


@dataclass
class LintResult:
    level: int
    findings: list[Finding] = field(default_factory=list)
    skipped_rules: list[str] = field(default_factory=list)
    active_hih: str | None = None
    files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # hints for the user, not part of the report

    @property
    def errors(self) -> int:
        return sum(f.severity == "error" for f in self.findings)

    @property
    def warnings(self) -> int:
        return sum(f.severity == "warning" for f in self.findings)

    def report(self) -> dict:
        """Lint report per schema/lint-report.schema.json."""
        out: dict = {"spec_version": spec.SPEC_VERSION, "level": self.level}
        if self.active_hih:
            out["active_hih"] = self.active_hih
        out["skipped_rules"] = self.skipped_rules
        out["findings"] = [f.as_dict() for f in self.findings]
        return out


def severity(code: str, level: int, key: str | None = None) -> str:
    rule = spec.lint_rules()["rules"][code]
    if key and key in (rule.get("severity_for_keys") or {}):
        return rule["severity_for_keys"][key][level]
    return rule["severity"][level]


def required_settings(config: dict) -> dict:
    level = config.get("level", 0)
    defaults = spec.lint_rules()["defaults_by_level"][level]["required"]
    return {**defaults, **(config.get("required") or {})}


# ---------------------------------------------------------------------------
# Index over records and declarations
# ---------------------------------------------------------------------------


def _target_key(rec: dict) -> tuple:
    t = rec["target"]
    return (t["file"], t["kind"], t.get("symbol"))


def _pos(rec: dict) -> tuple[str, int]:
    """Where a finding about a record points: the sidecar file for sidecar records, else the source file."""
    return rec.get("sidecar") or rec["target"]["file"], rec["target"]["line"]


# ---------------------------------------------------------------------------
# Sidecar mode (§4 group D)
# ---------------------------------------------------------------------------


def sidecar_mode(rel: str, config: dict) -> bool:
    """True if the knowledge of file `rel` lives in its sidecar `<rel>.hih.md` (§4 group D).

    Files without a binding always are; files under `sidecar.include` and not under `sidecar.exclude`
    are as well; all others are in inline mode.
    """
    if language_for(rel) is None:
        return True
    conf = config.get("sidecar") or {}
    if not any(_glob_regex(p).match(rel) for p in conf.get("include", [])):
        return False
    return not any(_glob_regex(p).match(rel) for p in conf.get("exclude", []))


@dataclass
class Placement:
    """Result of the placement check: files whose records are not used, and HIH010 positions."""

    ignored: set[str] = field(default_factory=set)  # ParseResult.file of files whose records are dropped
    findings: list[tuple[str, int, str]] = field(default_factory=list)  # (file, line, message)


def placement(files: list[ParseResult], config: dict, exists: Callable[[str], bool] | None = None) -> Placement:
    """Exactly one place per file (§4 group D): inline in inline mode, in the sidecar in sidecar mode."""
    out = Placement()
    sources = {f.file: f for f in files if f.language != sidecar.LANGUAGE}
    exists = exists or sources.__contains__
    for f in files:
        if f.language == sidecar.LANGUAGE:
            ref = f.referent or sidecar.referent_of(f.file)
            if f.file == sidecar.OVERVIEW and not exists(ref):
                out.ignored.add(f.file)
                for line in sorted({r["target"]["line"] for r in f.records}):
                    text = f"`@hih` in {f.file}: rules belong to the code they apply to"
                    out.findings.append((f.file, line, text))
                continue
            if not exists(ref):
                out.ignored.add(f.file)
                out.findings.append((f.file, 1, f"Sidecar file without its source file {ref}"))
                continue
            if not sidecar_mode(ref, config):
                out.ignored.add(f.file)
                out.findings.append((f.file, 1, f"Sidecar file for {ref}, which is in inline mode"))
                continue
            source = sources.get(ref)
            if source is not None and source.symbols:
                declared = {(d.kind, d.symbol) for d in source.declarations}
                for sec in f.sections:
                    if (sec.kind, sec.symbol) not in declared:
                        out.findings.append(
                            (f.file, sec.line, f"{sec.kind} `{sec.symbol}` is not a declaration in {ref}")
                        )
        elif sidecar_mode(f.file, config):
            out.ignored.add(f.file)
            for rec in f.records:
                out.findings.append(
                    (
                        f.file,
                        rec["target"]["line"],
                        f"Inline `@hih` in {f.file}, which is in sidecar mode; it belongs in "
                        f"{sidecar.sidecar_of(f.file)}",
                    )
                )
    return out


def effective_records(files: list[ParseResult], config: dict, exists: Callable[[str], bool] | None = None) -> list:
    """Records at their valid place only (for export and search)."""
    ignored = placement(files, config, exists).ignored
    return [r for f in files if f.file not in ignored for r in f.records]


class _Index:
    def __init__(self, files: list[ParseResult], place: Placement | None = None):
        self.placement = place or Placement()
        self.records = [r for f in files if f.file not in self.placement.ignored for r in f.records]
        self.files = {f.file for f in files}
        self.by_target: dict[tuple, list[dict]] = {}
        for r in self.records:
            self.by_target.setdefault(_target_key(r), []).append(r)
        self.decls: dict[str, list[tuple[str, Declaration]]] = {}
        for f in files:
            for d in f.declarations:
                self.decls.setdefault(d.symbol, []).append((f.file, d))

    def resolve(self, target: str) -> tuple[list[dict], tuple[str, int] | None]:
        """Records for an expected-annotation target and a fallback position (file, line)."""
        if target.startswith("module:"):
            name = target[7:]
            recs = [r for r in self.records if r["target"]["kind"] == "module" and r["target"].get("symbol") == name]
            return recs, None
        if target.startswith("file:"):
            path = target[5:]
            recs = [r for r in self.records if r["target"]["kind"] == "file" and r["target"]["file"] == path]
            return recs, (path, 1) if path in self.files else None
        recs = [
            r
            for r in self.records
            if r["target"].get("symbol") == target and r["target"]["kind"] not in ("file", "module")
        ]
        decl = self.decls.get(target)
        return recs, (decl[0][0], decl[0][1].line) if decl else None


def _first(recs: list[dict]) -> tuple[str, int]:
    return min(_pos(r) for r in recs)


def _norm(text: str) -> str:
    return normalize(text).casefold()


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------


def _hih001(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    for f in inp.files:
        for issue in f.issues:
            out.append(Finding("HIH001", sev, f.file, issue.line, issue.message))


def _adr_records(idx: _Index) -> list[dict]:
    return [r for r in idx.records if r["key"] == "adr"]


def _hih002(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    known = {a["id"] for a in inp.adl or []}
    for r in _adr_records(idx):
        if r["value"] not in known:
            out.append(
                Finding(
                    "HIH002",
                    sev,
                    *_pos(r),
                    f"ADR {r['value']} does not exist in the ADL",
                    r["target"].get("symbol"),
                )
            )


def _hih003(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    by_id = {a["id"]: a for a in inp.adl or []}
    for r in _adr_records(idx):
        adr = by_id.get(r["value"])
        if adr and adr.get("status") in ("superseded", "deprecated"):
            successor = f", successor: {adr['superseded_by']}" if adr.get("superseded_by") else ""
            out.append(
                Finding(
                    "HIH003",
                    sev,
                    *_pos(r),
                    f"ADR {r['value']} is {adr['status']}{successor}",
                    r["target"].get("symbol"),
                )
            )


def _hih004(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    known = {h["id"] for h in inp.hihs or []}
    for r in idx.records:
        if r["key"] == "hih" and r["value"] not in known:
            out.append(
                Finding(
                    "HIH004",
                    sev,
                    *_pos(r),
                    f"HIH {r['value']} is unknown",
                    r["target"].get("symbol"),
                )
            )


def _has_intent(idx: _Index, key: tuple) -> bool:
    return any(r["key"] == "intent" for r in idx.by_target.get(key, []))


def _hih005(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    req = required_settings(inp.config)
    mode = req.get("intent", "none")
    if mode in ("public", "all"):
        for f in inp.files:
            for d in f.declarations:
                if d.kind not in ("class", "interface", "function", "method"):
                    continue
                if mode == "public" and not d.public:
                    continue
                key = (f.file, d.kind, d.symbol)
                if not _has_intent(idx, key):
                    recs = idx.by_target.get(key)
                    file, line = _first(recs) if recs else (f.file, d.line)
                    out.append(Finding("HIH005", sev, file, line, f"`intent` is missing on {d.symbol}", d.symbol))
    if req.get("module_intent"):
        for f in inp.files:
            module = _module_of_entry(f)
            if module and not _has_intent(idx, (f.file, "module", module)):
                out.append(Finding("HIH005", sev, f.file, 1, f"`intent` is missing on module {module}", module))


def _module_of_entry(f: ParseResult) -> str | None:
    from .annotations import python, typescript

    if f.module:
        return f.module
    base = os.path.basename(f.file)
    if f.language == "python" and base == "__init__.py":
        return python.module_name(f.file)
    if f.language in ("typescript", "javascript") and base in typescript.INDEX_FILES:
        return os.path.dirname(f.file) or "."
    return None


def _hih006(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    hih = inp.active_hih
    level = inp.config.get("level", 0)
    for exp in hih.get("expected_annotations", []):
        tgt = exp["target"]
        recs, fallback = idx.resolve(tgt)
        if recs:
            position = _first(recs)
        elif fallback:
            position = fallback
        elif inp.full_scope and inp.hih_location:
            position = (inp.hih_location(hih["id"]), 1)
        else:
            continue  # target outside the linted files
        missing: list[tuple[str, str]] = []
        keys = exp["keys"]
        values = {k: [r["value"] for r in recs if r["key"] == k] for k in ("intent", "domain", "adr", "hih")}
        if "intent" in keys and not values["intent"]:
            missing.append(("intent", "`intent` is missing"))
        if "domain" in keys and _norm(keys["domain"]) not in {_norm(v) for v in values["domain"]}:
            missing.append(("domain", f"`domain: {keys['domain']}` is missing"))
        for k in ("adr", "hih"):
            for v in keys.get(k, []):
                if v not in values[k]:
                    missing.append((k, f"`{k}: {v}` is missing"))
        for k in ("invariant", "boundary"):
            present = {_norm(r["value"]) for r in recs if r["key"] == k}
            for v in keys.get(k, []):
                if _norm(v) not in present:
                    missing.append((k, f"`{k}: {v}` is missing"))
        for key, text in missing:
            s = severity("HIH006", level, key)
            if s == "disabled":
                continue
            out.append(
                Finding(
                    "HIH006", s, position[0], position[1], f"Expected annotation from {hih['id']} on {tgt}: {text}", tgt
                )
            )


def _hih007(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    for exp in inp.active_hih.get("expected_annotations", []):
        if exp["keys"].get("intent") != "changed":
            continue
        tgt = exp["target"]
        recs, _ = idx.resolve(tgt)
        intents = [r for r in recs if r["key"] == "intent"]
        if not intents:
            continue  # reported by HIH006
        file, _ = _pos(intents[0])
        added = inp.diff.get(file, set())
        if any(r["target"]["line"] in added for r in intents):
            continue
        spans = [(r["target"]["line"], r["target"]["line"]) for r in recs]
        spans += [(d.line, d.end) for f, d in idx.decls.get(tgt, []) if f == file]
        if any(a <= n <= b for n in added for a, b in spans):
            out.append(
                Finding(
                    "HIH007",
                    sev,
                    file,
                    intents[0]["target"]["line"],
                    f"{tgt} was changed but its `intent` was not, although {inp.active_hih['id']} "
                    "expects a functional change (hint)",
                    tgt,
                )
            )


def _hih008(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    threshold = spec.lint_rules()["rules"]["HIH008"].get("threshold", 5)
    for key, recs in idx.by_target.items():
        refs = [r for r in recs if r["key"] == "hih"]
        if len(refs) > threshold:
            file, line = _first(recs)
            out.append(
                Finding(
                    "HIH008",
                    sev,
                    file,
                    line,
                    f"{len(refs)} `hih` references on one target (at most {threshold}); history belongs in Git",
                    key[2],
                )
            )


def _hih009(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    for f in inp.files:
        for d in f.declarations:
            if d.native_lines and idx.by_target.get((f.file, d.kind, d.symbol)):
                out.append(
                    Finding(
                        "HIH009",
                        sev,
                        f.file,
                        d.native_lines[0],
                        f"Doc tag and native annotation mixed on {d.symbol}",
                        d.symbol,
                    )
                )


def _hih010(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    for file, line, message in idx.placement.findings:
        out.append(Finding("HIH010", sev, file, line, message))


ADL_PREFIX = ".hih/adl/"


def _hih011(inp: LintInput, idx: _Index, sev: str, out: list[Finding]) -> None:
    """ADL change in an implementation diff (since v0.6): ADRs only in a diff of their own."""
    changed = inp.diff_files if inp.diff_files is not None else sorted(inp.diff or {})
    adl = [f for f in changed if f.startswith(ADL_PREFIX)]
    other = [f for f in changed if not f.startswith(ADL_PREFIX)]
    if not adl or not other:
        return
    for f in sorted(adl):
        out.append(
            Finding(
                "HIH011",
                sev,
                f,
                1,
                f"ADR change in the implementation diff ({len(other)} other files changed). ADRs belong in a "
                "merge request of their own that a human approves (/hih-decide)",
            )
        )


CHECKS: dict[str, Callable[[LintInput, _Index, str, list[Finding]], None]] = {
    "HIH001": _hih001,
    "HIH002": _hih002,
    "HIH003": _hih003,
    "HIH004": _hih004,
    "HIH005": _hih005,
    "HIH006": _hih006,
    "HIH007": _hih007,
    "HIH008": _hih008,
    "HIH009": _hih009,
    "HIH010": _hih010,
    "HIH011": _hih011,
}

SEVERITY_ORDER = {"error": 0, "warning": 1}


def lint(inp: LintInput) -> LintResult:
    level = inp.config.get("level", 0)
    available = {
        "adl": inp.adl is not None,
        "hih_list": inp.hihs is not None,
        "symbols": any(f.symbols for f in inp.files),
        "active_hih": inp.active_hih is not None,
        "diff": inp.diff is not None,
    }
    place = placement(inp.files, inp.config, inp.exists)
    idx = _Index(inp.files, place)
    result = LintResult(level, active_hih=(inp.active_hih or {}).get("id"), files=[f.file for f in inp.files])
    for code, rule in spec.lint_rules()["rules"].items():
        sev = rule["severity"][level]
        levels = [sev, *(v[level] for v in (rule.get("severity_for_keys") or {}).values())]
        if all(s == "disabled" for s in levels):
            continue
        if not all(available.get(n, False) for n in rule.get("needs", [])):
            result.skipped_rules.append(code)
            continue
        check = CHECKS.get(code)
        if check is None:
            raise ValueError(f"No implementation for lint rule {code}")
        check(inp, idx, sev, result.findings)
    result.findings = [f for f in result.findings if f.severity != "disabled"]
    result.findings.sort(key=lambda f: (f.file, f.line, f.code, SEVERITY_ORDER[f.severity]))
    return result


# ---------------------------------------------------------------------------
# Project runner
# ---------------------------------------------------------------------------

PRUNE = {
    ".git",
    ".hih",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".idea",
    ".vscode",
}


def _glob_regex(pattern: str) -> re.Pattern:
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(f"^{out}$")


def path_filter(config: dict) -> Callable[[str], bool]:
    paths = config.get("paths") or {}
    include = [_glob_regex(p) for p in paths.get("include", [])]
    exclude = [_glob_regex(p) for p in paths.get("exclude", [])]

    def ok(rel: str) -> bool:
        if include and not any(p.match(rel) for p in include):
            return False
        return not any(p.match(rel) for p in exclude)

    return ok


def configured_languages(config: dict) -> set[str] | None:
    langs = config.get("languages")
    if not langs:
        return None
    out = {canonical_language(x) for x in langs}
    if out & {"typescript", "javascript"}:
        out |= {"typescript", "javascript"}
    return out


def lintable(rel: str, config: dict) -> bool:
    """File with a binding, or a sidecar `<file>.hih.md`; `paths` and `languages` apply to the referent.

    Sidecars of files without a binding are always lintable if `paths` matches.
    """
    if sidecar.is_sidecar(rel):
        ref = sidecar.referent_of(rel)
        lang = language_for(ref)
    else:
        ref, lang = rel, language_for(rel)
        if lang is None:
            return False
    langs = configured_languages(config)
    return (lang is None or langs is None or lang in langs) and path_filter(config)(ref)


def project_files(root: Path, config: dict) -> list[str]:
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        top = Path(dirpath) == root
        dirnames[:] = sorted(
            d for d in dirnames if d not in PRUNE and not d.startswith(".") and not (top and d == "hih")
        )
        for name in sorted(filenames):
            rel = (Path(dirpath) / name).relative_to(root).as_posix()
            if lintable(rel, config):
                out.append(rel)
    return out


def parse_source(rel: str, text: str, language: str | None = None) -> ParseResult:
    """Parse a source file or, for `<file>.hih.md` (language `sidecar`), a sidecar file."""
    if language == sidecar.LANGUAGE or (language is None and sidecar.is_sidecar(rel)):
        return sidecar.parse(rel, text)
    return parse_file(rel, text, language)


def parse_paths(root: Path, rels: list[str]) -> list[ParseResult]:
    out = []
    for rel in rels:
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        out.append(parse_source(rel, text))
    return out


def with_partners(root: Path, rels: list[str], config: dict) -> list[str]:
    """Add the referent of each sidecar (if it has a binding) and the sidecar of each file in sidecar mode.

    Needed to check sidecar symbols against declarations and to see sidecar records when only one of
    the pair is linted (`--files`, `--diff`, hook).
    """
    out = list(rels)
    seen = set(rels)
    for rel in rels:
        if sidecar.is_sidecar(rel):
            partner = sidecar.referent_of(rel)
            if language_for(partner) is None:
                continue
        elif sidecar_mode(rel, config):
            partner = sidecar.sidecar_of(rel)
        else:
            continue
        if partner not in seen and (root / partner).is_file():
            out.append(partner)
            seen.add(partner)
    return out


def exists_in(root: Path) -> Callable[[str], bool]:
    return lambda rel: (root / rel).is_file()


def missing_annotations(hih: dict, files: list[ParseResult], config: dict, root: Path) -> list[str]:
    """What HIH006 reports for one HIH over the whole project, independent of the active HIH."""
    inp = LintInput(files, config, active_hih=hih, full_scope=True, hih_location=lambda hih_id: hih_id)
    out: list[Finding] = []
    _hih006(inp, _Index(files, placement(files, config, exists_in(root))), "", out)
    return [f"{f.symbol}: {f.message.partition(f'on {f.symbol}: ')[2]}" for f in out]


def active_hih_id(store, explicit: str | None, hihs: list[dict] | None = None) -> str | None:
    """--hih > $HIH_ACTIVE > .hih/config.yml `active_hih` > the only HIH in status `verified`."""
    if explicit:
        return explicit
    if os.environ.get("HIH_ACTIVE"):
        return os.environ["HIH_ACTIVE"]
    if store.config().get("active_hih"):
        return store.config()["active_hih"]
    implementing = [h["id"] for h in (store.all_hihs() if hihs is None else hihs) if h.get("status") == "verified"]
    return implementing[0] if len(implementing) == 1 else None


def run(
    store,
    files: list[str] | None = None,
    diff_base: str | None = None,
    hih_id: str | None = None,
) -> LintResult:
    """Lint inside a project. `files` relative to the project root; None = all configured paths."""
    config = store.knowledge_config()
    root = store.root
    diff = git.added_lines(root, diff_base) if diff_base else None
    diff_files = git.changed_files(root, diff_base) if diff_base else None
    full_scope = files is None and diff is None
    if files is None:
        if diff is not None:
            files = [f for f in sorted(diff) if (root / f).is_file() and lintable(f, config)]
        else:
            files = project_files(root, config)
    else:
        files = [f for f in files if language_for(f) is not None or sidecar.is_sidecar(f)]
    if not full_scope:
        files = with_partners(root, files, config)
    from .store import ServerUnreachable

    active = None
    hihs = None
    notes: list[str] = []
    try:
        hihs = store.all_hihs()
        active_id = active_hih_id(store, hih_id, hihs)
        if active_id:
            active = store.load_hih(active_id)
    except ServerUnreachable as e:
        # server mode offline: rules that need the HIH list or the active HIH are skipped
        hihs, active = None, None
        notes.append(f"{e} Rules that need the HIH list or the active HIH are skipped.")
    inp = LintInput(
        files=parse_paths(root, files),
        config=config,
        adl=store.adl() if store.has_adl() else None,
        hihs=hihs,
        active_hih=active,
        diff=diff,
        diff_files=diff_files,
        full_scope=full_scope,
        hih_location=store.location,
        exists=exists_in(root),
    )
    result = lint(inp)
    result.notes = notes
    return result


__all__ = [
    "SYMBOL_LANGUAGES",
    "Finding",
    "LintInput",
    "LintResult",
    "effective_records",
    "lint",
    "parse_source",
    "run",
    "severity",
    "sidecar_mode",
]
