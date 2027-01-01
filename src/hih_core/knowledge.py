"""Knowledge search over `@hih` annotations.

Local mode: simple full-text search over the parsed annotations of the working tree.
Server mode: the server's index (`GET /projects/{slug}/search`, fts|semantic|hybrid), overlaid with
the annotations of files changed locally against the default branch (`git diff`), because the
server only knows what the CI ingested from the default branch.
"""

from __future__ import annotations

import re

from . import git, lint
from .annotations import sidecar
from .store.common import ServerUnreachable

MODES = ("fts", "semantic", "hybrid")
WORD = re.compile(r"\w+", re.UNICODE)


def _tokens(text: str) -> list[str]:
    return [t for t in WORD.findall(text.casefold()) if len(t) >= 2]


def hit_from_record(rec: dict, score: float, source: str) -> dict:
    t = rec["target"]
    hit = {"key": rec["key"], "value": rec["value"]}
    if rec.get("note"):
        hit["note"] = rec["note"]
    hit.update({"file": t["file"], "line": t["line"], "kind": t["kind"]})
    if t.get("symbol"):
        hit["symbol"] = t["symbol"]
    if rec.get("sidecar"):
        hit["sidecar"] = rec["sidecar"]
    hit.update({"score": round(score, 4), "source": source})
    return hit


def normalize_server_hit(h: dict) -> dict:
    """Server hit (flat columns or nested `target`) in the same shape as local hits."""
    t = h.get("target") if isinstance(h.get("target"), dict) else {}
    hit = {"key": h.get("key"), "value": h.get("value")}
    if h.get("note"):
        hit["note"] = h["note"]
    hit["file"] = t.get("file") or h.get("file")
    hit["line"] = t.get("line") or h.get("line")
    hit["kind"] = t.get("kind") or h.get("target_kind") or h.get("kind")
    symbol = t.get("symbol") or h.get("symbol")
    if symbol:
        hit["symbol"] = symbol
    for k in ("repository", "commit"):
        if h.get(k):
            hit[k] = h[k]
    hit["score"] = h.get("score") if h.get("score") is not None else h.get("rank")
    hit["source"] = "server"
    return hit


def search_records(records: list[dict], query: str, key: str | None = None, limit: int = 20) -> list[dict]:
    terms = _tokens(query)
    if not terms:
        return []
    hits = []
    for rec in records:
        if key and rec["key"] != key:
            continue
        t = rec["target"]
        hay = " ".join(
            str(x)
            for x in (rec["key"], rec["value"], rec.get("note"), t.get("symbol"), t["file"], rec.get("sidecar"))
            if x
        ).casefold()
        words = set(_tokens(hay))
        matched = sum(1 for term in terms if term in words or term in hay)
        if matched:
            hits.append(hit_from_record(rec, matched / len(terms), "local"))
    hits.sort(key=lambda h: (-h["score"], h["file"], h["line"]))
    return hits[:limit]


def _records(store, files: list[str] | None = None) -> list[dict]:
    config = store.knowledge_config()
    paths = lint.project_files(store.root, config) if files is None else files
    if files is not None:
        paths = lint.with_partners(store.root, paths, config)
    return lint.effective_records(lint.parse_paths(store.root, paths), config, lint.exists_in(store.root))


def search(store, query: str, mode: str = "hybrid", key: str | None = None, limit: int = 20) -> dict:
    """`{hits, mode, source, notes, overlay?}`; hits sorted, local overlay first in server mode."""
    if store.mode != "server":
        return {"mode": "fts-local", "source": "local", "hits": search_records(_records(store), query, key, limit)}
    notes: list[str] = []
    try:
        server_hits = [normalize_server_hit(h) for h in store.search(query, mode=mode, key=key, limit=limit)]
    except ServerUnreachable as e:
        notes.append(f"{e} Using local full-text search instead.")
        hits = search_records(_records(store), query, key, limit)
        return {"mode": "fts-local", "source": "local", "hits": hits, "notes": notes}
    overlay: dict = {"base": None, "files": []}
    changed: list[str] = []
    if git.is_repo(store.root):
        base = git.default_branch(store.root)
        if base:
            try:
                config = store.knowledge_config()
                changed = [f for f in git.changed_files(store.root, base) if lint.lintable(f, config)]
            except git.GitError as e:
                notes.append(str(e))
            overlay = {"base": base, "files": changed}
    # a changed sidecar replaces the records of its referent
    changed_set = {sidecar.referent_of(f) if sidecar.is_sidecar(f) else f for f in changed}
    local_hits = search_records(_records(store, [f for f in changed if (store.root / f).is_file()]), query, key, limit)
    for h in local_hits:
        h["source"] = "local-changed"
    hits = local_hits + [h for h in server_hits if h.get("file") not in changed_set]
    return {"mode": mode, "source": "server", "hits": hits[:limit], "overlay": overlay, "notes": notes}


def format_hits(result: dict) -> str:
    lines = []
    for h in result["hits"]:
        where = f"{h.get('file')}:{h.get('line')}"
        symbol = f"  [{h['symbol']}]" if h.get("symbol") else ""
        tag = "  (changed locally)" if h.get("source") == "local-changed" else ""
        lines.append(f"{where}  {h.get('key')}: {h.get('value')}{symbol}{tag}")
    if not lines:
        lines.append("No hits.")
    return "\n".join(lines)
