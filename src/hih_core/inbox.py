"""What waits for a human decision: `hih inbox` and the task list of hih-gui.

Everything follows from the files and rules/status-machine.yaml; nothing is stored.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from . import spec, statemachine
from .store.common import CONFIG, META, StoreError

ADR_REF = re.compile(r"\b(?:ORG-)?ADR-\d{4}\b")
HUMAN = {"kind": "human", "name": "-"}
SKIP_DIRS = {"node_modules", "vendor", "target", "dist", "build", "venv", "__pycache__"}
KINDS = {
    "adr": "Accept ADR",
    "check": "Check new ADR",
    "question": "Open question",
    "message": "Question from implementation",
    "verify": "Approve HIH",
    "accept": "Accept implementation",
}
# Transitions a human picks directly; `implement` and `revise_content` need a report or a revision.
LABELS = {
    "submit": "Submit for review",
    "verify": "Approve",
    "reject": "Reject, back to draft",
    "accept": "Accept, hypothesis confirmed",
    "rework": "Send back for rework",
    "falsify": "Hypothesis falsified",
}


def _blocker(guard: str, doc: dict) -> str:
    if guard == "open_questions_resolved":
        ids = [q["id"] for q in doc.get("open_questions", []) if not q.get("resolved")]
        return "Open questions: " + ", ".join(ids)
    return {
        "acceptance_criteria_present": "Acceptance criteria are missing",
        "falsification_criteria_present": "Falsification criteria are missing",
        "base_commit_present": "Code state (`base_commit`) is missing",
    }.get(guard) or spec.status_machine()["guards"].get(guard, {}).get("description", guard)


def options(doc: dict, adl: list[dict]) -> list[dict]:
    """Status changes a human can choose for this HIH, each with everything that still blocks it.

    `via` names transitions that `decide` runs first: a human who approves a draft has reviewed it,
    so `submit` needs no decision of its own.
    """
    transitions = spec.status_machine()["transitions"]
    names = [(n, []) for n, t in transitions.items() if doc.get("status") in t["from"]]
    if any(n == "submit" for n, _ in names):
        names.insert(0, ("verify", ["submit"]))
    out = []
    for name, via in names:
        t = transitions[name]
        if name not in LABELS or any("human" not in transitions[n]["actors"] for n in [*via, name]):
            continue
        guards = dict.fromkeys(g for n in [*via, name] for g in transitions[n].get("guards", []))
        failed = [g for g in guards if not statemachine.guard_ok(g, doc, adl, None)]
        blockers = [_blocker(g, doc) for g in failed]
        out.append(
            {
                "name": name,
                "label": LABELS[name],
                "to": t["to"],
                "via": via,
                "takes_reason": statemachine.takes_reason(name),
                "needs_reason": statemachine.needs_reason(name),
                "blockers": blockers,
            }
        )
    return out


def decide(store, hih_id: str, name: str, actor: dict, reason: str | None = None) -> dict:
    """Run one of `options`. Everything is checked before the first step, so a draft that cannot be
    approved stays a draft."""
    doc = store.load_hih(hih_id)
    option = next((o for o in options(doc, store.adl()) if o["name"] == name), None)
    if option is None:
        raise StoreError(f"{hih_id}: `{name}` is not possible in status `{doc.get('status')}`")
    if option["blockers"]:
        raise StoreError(f"{hih_id}: " + "; ".join(option["blockers"]))
    for step in option["via"]:
        store.transition(hih_id, step, actor)
    return store.transition(hih_id, name, actor, reason=reason)


def _mentioned_adrs(doc: dict) -> set[str]:
    texts = [d.get("adr", "") for d in doc.get("applied_decisions", [])]
    texts += [k.get("ref", "") for k in doc.get("knowledge_context", [])]
    return {ref for t in texts for ref in ADR_REF.findall(t)}


def items(store) -> list[dict]:
    """Tasks: proposed ADRs (first those a HIH refers to), accepted ADRs still to be checked, then HIHs."""
    adl = store.adl()
    hihs = store.all_hihs()
    needed: dict[str, list[str]] = {}
    for doc in hihs:
        if doc.get("status") in ("draft", "in_review"):
            for ref in _mentioned_adrs(doc):
                needed.setdefault(ref, []).append(doc["id"])

    def item(kind: str, id_: str, title: str, command: str, text: str = "", **extra) -> dict:
        return {
            "kind": kind,
            "label": KINDS[kind],
            "id": id_,
            "title": title,
            "text": text,
            "command": command,
            **extra,
        }

    urgent, later = [], []
    for a in sorted(adl, key=lambda a: str(a["id"])):
        if a.get("status") == "proposed":
            hih_ids = sorted(needed.get(a["id"], []))
            entry = item("adr", a["id"], str(a.get("title", "")), f"hih adr accept {a['id']}", needed_by=hih_ids)
            (urgent if hih_ids else later).append(entry)

    for i, (_, front, _) in store.revisions().items():
        text = "Revision. The accepted version stays in force until you accept this one."
        later.append(item("adr", i, str(front.get("title", "")), f"hih adr accept {i}", text, needed_by=[]))

    titles = {a["id"]: str(a.get("title", "")) for a in adl}
    text = "Accepted. Not yet checked whether existing code or HIHs violate it."
    out = [item("check", i, titles[i], f"/hih-decide check {i}", text) for i in store.pending_checks()]
    for doc in hihs:
        hid, title, status = doc["id"], doc.get("title", ""), doc.get("status")
        blocked_by = {o["name"]: o["blockers"] for o in options(doc, adl)}
        questions = [q for q in doc.get("open_questions", []) if not q.get("resolved")]
        if status in ("draft", "in_review"):
            for q in questions:
                out.append(item("question", hid, title, f"hih show {hid}", q["text"], ref=q["id"]))
        if doc.get("blocked"):
            thread = store.load_thread(hid)
            waiting = statemachine.open_items(thread)
            for m in thread:
                if m["id"] in waiting:
                    text = "\n".join(filter(None, [m.get("body"), m.get("proposal")]))
                    out.append(item("message", hid, title, f"hih show {hid} --thread", text, ref=m["id"]))
        if status == "in_review" or (status == "draft" and not blocked_by["submit"] and not questions):
            blockers = blocked_by["verify"]
            out.append(item("verify", hid, title, f"/hih-verify {hid}", "; ".join(blockers)))
        elif status == "implemented":
            out.append(item("accept", hid, title, f"/hih-accept {hid}"))
    return urgent + later + out


def find_projects(base: Path, depth: int = 4) -> list[Path]:
    """HIH projects (`.hih/config.yml`) below `base`."""
    base = Path(base).resolve()
    found = []
    for current, dirs, _ in os.walk(base):
        path = Path(current)
        if (path / META / CONFIG).is_file():
            found.append(path)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS)
        if len(path.relative_to(base).parts) >= depth:
            dirs[:] = []
    return found
