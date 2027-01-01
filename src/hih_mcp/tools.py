"""Tool implementations of `hih-mcp`, independent of the MCP SDK (tested directly).

Every tool opens the project store (local or server, per `.hih/config.yml`) in the project
directory: `$HIH_PROJECT_DIR`, else `$CLAUDE_PROJECT_DIR`, else the working directory.
Errors are raised as `ToolError` with a German message; rule rejections carry the spec code.
"""

from __future__ import annotations

import os
from pathlib import Path

from hih_core import knowledge, spec
from hih_core.store import RuleError, Store, StoreError, open_store, parse_actor


class ToolError(Exception):
    """Tool failed; the message is shown to the agent."""


def project_dir() -> Path:
    return Path(os.environ.get("HIH_PROJECT_DIR") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def _store() -> Store:
    try:
        return open_store(project_dir())
    except StoreError as e:
        raise ToolError(str(e)) from None


def _run(fn):
    try:
        return fn()
    except RuleError as e:
        raise ToolError(f"rejected: {e}") from None
    except StoreError as e:
        raise ToolError(str(e)) from None


def _actor(store: Store, actor: str | None, role: str | None = None) -> dict | None:
    value = actor or os.environ.get("HIH_ACTOR")
    if value:
        return parse_actor(value, role)
    if store.mode == "server":
        return None  # the server takes the actor from the API key
    raise StoreError("Actor is missing: give parameter `actor` as <kind>:<name> (or set HIH_ACTOR)")


def _summary(h: dict) -> dict:
    out = {k: h.get(k) for k in ("id", "title", "status", "version") if k in h}
    out["blocked"] = bool(h.get("blocked"))
    if h.get("work_item"):
        out["work_item"] = h["work_item"]
    return out


def hih_get(id: str, thread: bool = False) -> dict:
    """HIH document (and optionally its message thread)."""
    store = _store()

    def run():
        out = {"mode": store.mode, "hih": store.load_hih(id)}
        if thread:
            out["thread"] = store.load_thread(id)
        return out

    return _run(run)


def hih_list(status: str | None = None) -> dict:
    """HIHs of the project, optionally filtered by status."""
    store = _store()
    if status and status not in spec.status_machine()["states"]:
        raise ToolError(f"Unknown status `{status}`")
    return _run(lambda: {"mode": store.mode, "hihs": [_summary(h) for h in store.list_hihs(status)]})


def hih_update_section(id: str, sections: dict, actor: str | None = None) -> dict:
    """Replace sections of a HIH in `draft`/`in_review` (null removes a section); version +1."""
    store = _store()

    def run():
        doc = store.update_hih(id, sections, _actor(store, actor))
        return {"id": doc["id"], "status": doc["status"], "version": doc["version"]}

    return _run(run)


def hih_transition(
    id: str,
    name: str,
    reason: str | None = None,
    note: str | None = None,
    actor: str | None = None,
    role: str | None = None,
) -> dict:
    """Status transition (rules/status-machine.yaml). Approvals need a human; reject, falsify, rework also a reason."""
    store = _store()
    return _run(lambda: store.transition(id, name, _actor(store, actor, role), note=note, reason=reason))


def hih_message(id: str, message: dict, actor: str | None = None, role: str | None = None) -> dict:
    """Typed message (rules/messages.yaml); `hih_revision` carries the new sections in `revision.content`."""
    store = _store()

    def run():
        msg = dict(message)
        who = _actor(store, actor, role) if (actor or "author" not in msg) else None
        if who:
            msg["author"] = who
        return store.message(id, msg)

    return _run(run)


def adl_query(text: str | None = None, status: str | None = None, id: str | None = None) -> dict:
    """ADRs from the ADL (`.hih/adl/` in Git; server mirror if the repository has no ADL)."""
    store = _store()

    def run():
        entries = [
            {"path": store.rel(path), "frontmatter": front, "body": body}
            for path, front, body in store.adr_files()
            if isinstance(front, dict)
        ]
        source = "git"
        if not entries and store.mode == "server" and not store.has_adl():
            entries, source = store.server_adl(), "server"
        out = []
        needle = (text or "").casefold()
        for e in entries:
            f = e["frontmatter"]
            if id and f.get("id") != id:
                continue
            if status and f.get("status") != status:
                continue
            if needle and needle not in f"{f.get('id')} {f.get('title')} {e.get('body', '')}".casefold():
                continue
            item = dict(e)
            if not id:
                item.pop("body", None)
            out.append(item)
        return {"source": source, "adrs": out}

    return _run(run)


def lesson_create(lesson: dict) -> dict:
    """Create a lesson (schema/lesson.schema.json); the ID is assigned."""
    store = _store()
    return _run(lambda: store.create_lesson(lesson))


def knowledge_search(query: str, mode: str = "hybrid", key: str | None = None, limit: int = 20) -> dict:
    """Search project knowledge (@hih annotations). Server mode: server index plus local changes."""
    if mode not in knowledge.MODES:
        raise ToolError(f"Unknown mode `{mode}` (fts, semantic, hybrid)")
    store = _store()
    return _run(lambda: knowledge.search(store, query, mode=mode, key=key, limit=limit))


TOOLS = [
    hih_get,
    hih_list,
    hih_update_section,
    hih_transition,
    hih_message,
    adl_query,
    lesson_create,
    knowledge_search,
]
