"""Local store (docs/method.md, "Store in local mode").

    hih/<ID>/hih.yaml          HIH (schema/hih.schema.json)
    hih/<ID>/thread.yaml       messages (schema/ticket-message.schema.json)
    .hih/adl/ADR-NNNN-<slug>.md   ADR, YAML frontmatter (schema/adr.schema.json)
    .hih/lessons/<ID>.yaml     lessons (schema/lesson.schema.json)
    .hih/knowledge/config.yml  knowledge config (schema/knowledge-config.schema.json)
    .hih/config.yml            project config of the kit

Every status change goes through the rule engine and is logged in `status_log`;
every message is appended to `thread.yaml`.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path

from .. import ids, spec, statemachine, validate, yamlio
from .common import (
    HIH_DIR,
    MANAGED,
    META,
    RuleError,
    StoreError,
    build_dir,
    config_path,
    config_problems,
    find_root,
    now,
    ordered,
    parse_actor,
    read_config,
    sections,
    slugify,
    today,
)

ADR_FILE = re.compile(r"^((?:ORG-)?ADR-\d{4})(?:-.*)?\.md$")
_ordered = ordered

__all__ = ["ADR_FILE", "LocalStore", "RuleError", "StoreError", "find_root", "parse_actor"]


class LocalStore:
    """HIHs, threads and lessons as files in the repository (`store: local`)."""

    mode = "local"

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.meta = self.root / META
        self.hih_dir = self.root / HIH_DIR
        self.adl_dir = self.meta / "adl"
        self.lessons_dir = self.meta / "lessons"
        self.knowledge_path = self.meta / "knowledge" / "config.yml"
        self.config_path = config_path(self.root)

    # -- project ----------------------------------------------------------

    @classmethod
    def open(cls, start: Path) -> LocalStore:
        root = find_root(start)
        if root is None:
            raise StoreError("No HIH project found (directory .hih/ is missing). Run `hih init` first.")
        store = cls(root)
        mode = store.config().get("store", "local")
        if mode != "local":
            raise StoreError(f"The project works in mode `{mode}`; please use `open_store()`.")
        return store

    @classmethod
    def init(
        cls,
        root: Path,
        name: str | None = None,
        level: int = 1,
        languages: list[str] | None = None,
        include: list[str] | None = None,
        exclude: list[str] | None = None,
        server_url: str | None = None,
        server_project: str | None = None,
        adl_protection: str | None = None,
    ) -> tuple[LocalStore, list[Path]]:
        """Create `.hih/` (and `hih/` in local mode). With `server_url` the project uses `store: server`:
        HIHs and lessons then live only in the server, the ADL stays in Git."""
        store = cls(root)
        created: list[Path] = []
        dirs = [store.meta, store.adl_dir, store.knowledge_path.parent]
        if not server_url:
            dirs += [store.lessons_dir, store.hih_dir]
        for d in dirs:
            if not d.exists():
                d.mkdir(parents=True)
                created.append(d)
        for d in dirs[1:]:
            if d.is_dir() and d != store.knowledge_path.parent and not any(d.iterdir()):
                (d / ".gitkeep").touch()
        if not store.config_path.exists():
            project_cfg: dict = {"spec": spec.spec_minor(), "project": slugify(name or store.root.name)}
            project_cfg["store"] = "server" if server_url else "local"
            if server_url:
                project_cfg["server"] = {"url": server_url.rstrip("/")}
                if server_project:
                    project_cfg["server"]["project"] = server_project
            if adl_protection:
                project_cfg["adl_protection"] = adl_protection
            problems = config_problems(project_cfg)
            if problems:
                raise StoreError("Invalid project configuration: " + "; ".join(problems))
            yamlio.dump(store.config_path, project_cfg)
            created.append(store.config_path)
        if not store.knowledge_path.exists():
            cfg: dict = {"spec": spec.spec_minor(), "level": level}
            if languages:
                cfg["languages"] = languages
            paths = {}
            if include:
                paths["include"] = include
            if exclude:
                paths["exclude"] = exclude
            if paths:
                cfg["paths"] = paths
            cfg["hih_tag_policy"] = "contract"
            problems = validate.errors("knowledge-config", cfg)
            if problems:
                raise StoreError("Invalid configuration: " + "; ".join(problems))
            yamlio.dump(store.knowledge_path, cfg)
            created.append(store.knowledge_path)
        return store, created

    def rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return str(path)

    def config(self) -> dict:
        return read_config(self.root)

    def default_actor(self) -> dict | None:
        """Actor if none is given. Locally there is none (`--actor` / HIH_ACTOR)."""
        return None

    def location(self, hih_id: str) -> str:
        """Where a HIH lives, for messages and lint findings."""
        return self.rel(self.hih_path(hih_id))

    def knowledge_config(self) -> dict:
        if not self.knowledge_path.exists():
            return {"spec": spec.spec_minor(), "level": 0}
        cfg = yamlio.load(self.knowledge_path) or {}
        if isinstance(cfg.get("spec"), (int, float)):
            cfg["spec"] = str(cfg["spec"])  # `spec: 0.2` without quotes, as in docs/annotations.md
        problems = validate.errors("knowledge-config", cfg)
        if problems:
            raise StoreError(f"{self.rel(self.knowledge_path)} is invalid: " + "; ".join(problems))
        return cfg

    # -- HIHs -------------------------------------------------------------

    def hih_path(self, hih_id: str) -> Path:
        return self.hih_dir / hih_id / "hih.yaml"

    def thread_path(self, hih_id: str) -> Path:
        return self.hih_dir / hih_id / "thread.yaml"

    def hih_ids(self) -> list[str]:
        if not self.hih_dir.is_dir():
            return []
        return sorted(p.parent.name for p in self.hih_dir.glob("*/hih.yaml"))

    def exists(self, hih_id: str) -> bool:
        return self.hih_path(hih_id).is_file()

    def load_hih(self, hih_id: str) -> dict:
        if not ids.is_hih_id(hih_id):
            raise StoreError(f"`{hih_id}` is not a valid HIH ID (format HIH-xxxxxx)")
        path = self.hih_path(hih_id)
        if not path.is_file():
            raise StoreError(f"HIH {hih_id} not found ({self.rel(path)})")
        doc = yamlio.load(path)
        if not isinstance(doc, dict):
            raise StoreError(f"{self.rel(path)} does not contain a YAML object")
        return doc

    def all_hihs(self) -> list[dict]:
        out = []
        for hih_id in self.hih_ids():
            try:
                out.append(self.load_hih(hih_id))
            except Exception:
                continue
        return out

    def list_hihs(self, status: str | None = None) -> list[dict]:
        return [h for h in self.all_hihs() if status is None or h.get("status") == status]

    def save_hih(self, doc: dict) -> None:
        problems = validate.errors("hih", doc)
        if problems:
            raise RuleError({"error": "invalid_document", "details": "; ".join(problems)})
        yamlio.dump(self.hih_path(doc["id"]), _ordered(doc, "hih"))

    def load_thread(self, hih_id: str) -> list[dict]:
        path = self.thread_path(hih_id)
        if not path.is_file():
            return []
        data = yamlio.load(path) or []
        if not isinstance(data, list):
            raise StoreError(f"{self.rel(path)} must be a list of messages")
        return data

    def save_thread(self, hih_id: str, thread: list[dict]) -> None:
        yamlio.dump(self.thread_path(hih_id), [_ordered(m, "ticket-message") for m in thread])

    def taken_id(self, candidate: str) -> bool:
        return candidate in self.hih_ids() or candidate in {lesson.get("id") for lesson in self.lessons()}

    def new_hih(
        self, title: str, what: str, why: str, actor: dict, base_commit: str | None = None, fields: dict | None = None
    ) -> dict:
        sm = spec.status_machine()
        initial = sm["initial_state"]
        hih_id = ids.new_hih_id(self.taken_id)
        doc: dict = {k: v for k, v in (fields or {}).items() if k not in MANAGED}
        doc.update({"spec_version": spec.SPEC_VERSION, "id": hih_id, "title": title, "status": initial, "version": 1})
        doc.setdefault("requirement", {})
        if what:
            doc["requirement"]["what"] = what
        if why:
            doc["requirement"]["why"] = why
        if base_commit and "base_commit" not in doc:
            doc["base_commit"] = base_commit
        doc["status_log"] = [
            {"at": now(), "transition": "create", "from": initial, "to": initial, "actor": actor, "version": 1}
        ]
        self.save_hih(doc)
        self.save_thread(hih_id, [])
        return doc

    def update_hih(self, hih_id: str, new: dict, actor: dict) -> dict:
        """Direct edit in an editable state (status-machine.yaml `editable_by`); version +1.

        Sections in `new` replace the current ones, `null` removes a section.
        """
        doc = self.load_hih(hih_id)
        state = spec.status_machine()["states"][doc["status"]]
        editable_by = state.get("editable_by")
        if not editable_by:
            raise RuleError(
                {
                    "error": "state_not_editable",
                    "details": f"HIH {hih_id} is frozen in status `{doc['status']}`; "
                    "changes only by a `hih_revision` message",
                }
            )
        if actor["kind"] not in editable_by:
            raise RuleError(
                {
                    "error": "state_not_editable",
                    "details": f"`{actor['kind']}` may not edit HIHs in status `{doc['status']}`",
                }
            )
        updated = copy.deepcopy(doc)
        for k, v in new.items():
            if k in MANAGED:
                continue
            if v is None:
                updated.pop(k, None)
            else:
                updated[k] = v
        if {k: v for k, v in updated.items() if k != "version"} == {k: v for k, v in doc.items() if k != "version"}:
            return doc
        updated["version"] = doc["version"] + 1
        self.save_hih(updated)
        return updated

    # -- transitions and messages ------------------------------------------

    def _log(self, doc: dict, transition: str, before: str, actor: dict, note: str | None) -> None:
        entry = {
            "at": now(),
            "transition": transition,
            "from": before,
            "to": doc["status"],
            "actor": actor,
            "version": doc["version"],
        }
        if note:
            entry["note"] = note
        doc.setdefault("status_log", []).append(entry)

    def transition(
        self, hih_id: str, name: str, actor: dict, note: str | None = None, reason: str | None = None
    ) -> dict:
        """Run a transition. Transitions triggered by a `verification_result` become that message."""
        t = spec.status_machine()["transitions"].get(name)
        trigger = (t or {}).get("trigger")
        if trigger:
            if trigger.get("message") == "verification_result":
                reason = (reason or "").strip()
                if not reason and statemachine.needs_reason(name):
                    raise StoreError(f"Transition `{name}` needs a reason: say with --reason what has to change.")
                verification = {"phase": trigger["phase"], "outcome": trigger["outcome"]}
                if reason:
                    verification["reason"] = reason
                return self.message(
                    hih_id, {"type": "verification_result", "author": actor, "verification": verification}
                )
            raise StoreError(
                f"Transition `{name}` is triggered by the message `{trigger['message']}`; "
                f"please use `hih message {hih_id} --file …`."
            )
        doc = self.load_hih(hih_id)
        result = statemachine.eval_transition(name, doc, actor, self.adl())
        if not result["allowed"]:
            raise RuleError(result)
        before = doc["status"]
        doc["status"] = result["to"]
        self._log(doc, name, before, actor, note)
        self.save_hih(doc)
        return {"transition": name, "from": before, "to": doc["status"], "version": doc["version"]}

    def message(self, hih_id: str, msg: dict, revised: dict | None = None) -> dict:
        doc = self.load_hih(hih_id)
        thread = self.load_thread(hih_id)
        msg = copy.deepcopy(msg)
        numbers = [int(m["id"][2:]) for m in thread if re.fullmatch(r"M-\d+", str(m.get("id", "")))]
        msg.setdefault("id", f"M-{max(numbers, default=0) + 1}")
        msg.setdefault("hih", hih_id)
        msg.setdefault("hih_version", doc["version"])
        msg.setdefault("created_at", now())
        if msg["hih"] != hih_id:
            raise StoreError(f"Message belongs to {msg['hih']}, not to {hih_id}")
        if msg.get("id") in {m.get("id") for m in thread}:
            raise StoreError(f"Message {msg['id']} already exists in {hih_id}")

        if revised is not None:
            if msg.get("type") != "hih_revision":
                raise StoreError("--revised is only possible with messages of type `hih_revision`")
            msg["revision"] = revision_from_document(doc, revised, msg.get("revision"))

        result = statemachine.eval_message(doc, thread, self.adl(), msg)
        if not result["accepted"]:
            if result["error"] == "invalid_message":
                details = "; ".join(validate.errors("ticket-message", msg))
                raise RuleError({**result, "details": details})
            raise RuleError(result)

        before = doc["status"]
        for section, value in ((msg.get("revision") or {}).get("content") or {}).items():
            if value is None:
                doc.pop(section, None)
            else:
                doc[section] = copy.deepcopy(value)
        doc["status"] = result["status_after"]
        doc["version"] = result["version_after"]
        if result["blocked_after"]:
            doc["blocked"] = True
        else:
            doc.pop("blocked", None)
        if result["transition"]:
            note = (msg.get("verification") or {}).get("reason") or (msg.get("revision") or {}).get("reason")
            self._log(doc, result["transition"], before, msg["author"], note or f"Message {msg['id']}")
        self.save_hih(doc)
        self.save_thread(hih_id, [*thread, msg])
        return {**result, "message": msg["id"], "status_before": before}

    # -- ADL and lessons -----------------------------------------------------

    def adr_files(self) -> list[tuple[Path, dict | None, str]]:
        if not self.adl_dir.is_dir():
            return []
        out = []
        for path in sorted(self.adl_dir.glob("*.md")):
            if not ADR_FILE.match(path.name):
                continue
            front, body = yamlio.split_frontmatter(path.read_text(encoding="utf-8"))
            out.append((path, front, body))
        return out

    # Revisions of accepted ADRs (hih-spec docs/method.md, "Revising an ADR"): `.hih/adr-revisions/<file name of the
    # ADR>`. The accepted version in `.hih/adl/` stays in force until a human accepts the revision.

    @property
    def revisions_dir(self) -> Path:
        return self.meta / "adr-revisions"

    def _adr(self, adr_id: str) -> tuple[Path, dict]:
        found = [(p, f) for p, f, _ in self.adr_files() if isinstance(f, dict) and f.get("id") == adr_id]
        if len(found) != 1:
            raise StoreError(f"{adr_id}: " + ("number used more than once" if found else "not found"))
        return found[0]

    def revisions(self) -> dict[str, tuple[Path, dict, str]]:
        """Revisions that wait for a decision: ADR ID → (path, frontmatter, text)."""
        out = {}
        for path in sorted(self.revisions_dir.glob("*.md")) if self.revisions_dir.is_dir() else []:
            if match := ADR_FILE.match(path.name):
                front, body = yamlio.split_frontmatter(path.read_text(encoding="utf-8"))
                out[match.group(1)] = (path, front if isinstance(front, dict) else {}, body)
        return out

    def revise_adr(self, adr_id: str) -> Path:
        """Copy an accepted ADR as a revision to work on, or return the one that already exists."""
        path, front = self._adr(adr_id)
        if front.get("status") != "accepted":
            raise StoreError(f"{adr_id}: status is `{front.get('status')}`; only an accepted ADR needs a revision")
        target = self.revisions_dir / path.name
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
            self.set_adr_status(target, "proposed")
        return target

    def reject_revision(self, adr_id: str) -> None:
        if adr_id not in self.revisions():
            raise StoreError(f"{adr_id}: no revision waits for a decision")
        self.revisions()[adr_id][0].unlink()

    def adl(self) -> list[dict]:
        return [front for _, front, _ in self.adr_files() if isinstance(front, dict) and "id" in front]

    def has_adl(self) -> bool:
        return self.adl_dir.is_dir()

    def next_adr_id(self) -> str:
        numbers = [int(a["id"][-4:]) for a in self.adl() if str(a.get("id", "")).startswith("ADR-")]
        return f"ADR-{max(numbers, default=0) + 1:04d}"

    def create_adr(
        self,
        title: str,
        slug: str | None = None,
        status: str = "proposed",
        scope: list[str] | None = None,
        supersedes: list[str] | None = None,
        origin: str | None = None,
        body: str | None = None,
    ) -> Path:
        adr_id = self.next_adr_id()
        front: dict = {"id": adr_id, "title": title, "status": status, "date": today()}
        if scope:
            front["scope"] = scope
        if supersedes:
            front["supersedes"] = supersedes
        if origin:
            front["origin"] = origin
        problems = validate.errors("adr", front)
        if problems:
            raise StoreError("ADR is invalid: " + "; ".join(problems))
        slug = slug or re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "decision"
        path = self.adl_dir / f"{adr_id}-{slug}.md"
        text = body or f"\n# {adr_id}: {title}\n\n## Context\n\n## Decision\n\n## Consequences\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yamlio.join_frontmatter(_ordered(front, "adr"), text), encoding="utf-8")
        if status == "accepted":
            self._note_checks([adr_id])
        return path

    # An accepted ADR is checked against existing code and HIHs right away (hih-spec docs/method.md, "HIHs and
    # ADRs"). Which ones are still to be checked is a local note, not part of the ADR, a HIH or Git.

    @property
    def _checks_file(self) -> Path:
        return self.meta / "build" / "adr-checks"

    def pending_checks(self) -> list[str]:
        """Accepted ADRs that have not been checked against existing code and HIHs yet."""
        if not self._checks_file.is_file():
            return []
        noted = self._checks_file.read_text(encoding="utf-8").split()
        accepted = {a["id"] for a in self.adl() if a.get("status") == "accepted"}
        return [i for i in dict.fromkeys(noted) if i in accepted]

    def _note_checks(self, adr_ids: list[str]) -> None:
        self._write_checks([*self.pending_checks(), *adr_ids])

    def _write_checks(self, adr_ids: list[str]) -> None:
        build_dir(self.meta)
        self._checks_file.write_text("".join(f"{i}\n" for i in dict.fromkeys(adr_ids)), encoding="utf-8")

    def adr_checked(self, adr_ids: list[str]) -> list[str]:
        """Remove ADRs from the note. Returns those that are still pending."""
        unknown = sorted(set(adr_ids) - {a["id"] for a in self.adl()})
        if unknown:
            raise StoreError(f"{', '.join(unknown)}: not found")
        rest = [i for i in self.pending_checks() if i not in adr_ids]
        self._write_checks(rest)
        return rest

    def set_adr_status(self, path: Path, status: str) -> None:
        with path.open(encoding="utf-8", newline="") as f:  # keep line endings
            text = f.read()
        new = yamlio.set_frontmatter_status(text, status)
        if new != text:
            with path.open("w", encoding="utf-8", newline="") as f:
                f.write(new)

    def accept_adrs(self, adr_ids: list[str]) -> list[tuple[str, bool]]:
        """`proposed` → `accepted` for all given ADRs or none. Returns (id, changed) per ADR.

        A waiting revision replaces the version in force."""
        revisions = self.revisions()
        files: dict[str, list[tuple[Path, dict]]] = {}
        for path, front, _ in self.adr_files():
            if isinstance(front, dict):
                files.setdefault(str(front.get("id")), []).append((path, front))
        todo: list[tuple[str, Path, bool]] = []
        problems: list[str] = []
        for adr_id in dict.fromkeys(adr_ids):
            found = files.get(adr_id, [])
            if len(found) != 1:
                problems.append(f"{adr_id}: " + ("number used more than once" if found else "not found"))
                continue
            path, front = found[0]
            errors = validate.errors("adr", front)
            if errors:
                problems.append(f"{adr_id}: invalid ({'; '.join(errors)})")
            elif adr_id in revisions and (errors := _revision_errors(adr_id, revisions[adr_id][1])):
                problems.append(f"{adr_id}: revision is invalid ({'; '.join(errors)})")
            elif front["status"] not in ("proposed", "accepted"):
                problems.append(f"{adr_id}: status is `{front['status']}`, only `proposed` can be accepted")
            else:
                todo.append((adr_id, path, front["status"] == "proposed"))
        if problems:
            raise StoreError("No ADR accepted. " + "; ".join(problems))
        for adr_id, path, change in todo:
            if adr_id in revisions and not change:
                revisions[adr_id][0].replace(path)
            if change or adr_id in revisions:
                self.set_adr_status(path, "accepted")
        self._note_checks([adr_id for adr_id, _, change in todo if change or adr_id in revisions])
        return [(adr_id, change or adr_id in revisions) for adr_id, _, change in todo]

    def write_adr(
        self,
        adr_id: str,
        *,
        title: str | None = None,
        body: str | None = None,
        status: str | None = None,
        superseded_by: str | None = None,
    ) -> Path:
        """Change an existing ADR on behalf of a human. A new title or text of an accepted ADR becomes a revision.

        The frontmatter keeps its notation where possible."""
        path, old = self._adr(adr_id)
        if status is None and old.get("status") == "accepted":
            path = self.revise_adr(adr_id)
            old = self.revisions()[adr_id][1]
        front = dict(old)
        if title is not None:
            front["title"] = title.strip()
        if status is not None:
            front["status"] = status
            front.pop("superseded_by", None)
            if status == "superseded" and superseded_by:
                if superseded_by == adr_id or superseded_by not in {a["id"] for a in self.adl()}:
                    raise StoreError(f"Successor {superseded_by} is not another ADR of this project")
                front["superseded_by"] = superseded_by
        problems = validate.errors("adr", front)
        if problems:
            raise StoreError("ADR is invalid: " + "; ".join(problems))
        with path.open(encoding="utf-8", newline="") as f:
            text = f.read()
        if {**front, "status": old.get("status")} == old:
            text = yamlio.set_frontmatter_status(text, front["status"])
        else:
            text = yamlio.join_frontmatter(_ordered(front, "adr"), yamlio.split_frontmatter(text)[1])
        if body is not None:
            head = text[: len(text) - len(yamlio.split_frontmatter(text)[1])]
            text = head + body.rstrip() + "\n"
        with path.open("w", encoding="utf-8", newline="") as f:
            f.write(text)
        if front["status"] == "accepted" and old.get("status") != "accepted":
            self._note_checks([adr_id])
        return path

    def lessons(self) -> list[dict]:
        if not self.lessons_dir.is_dir():
            return []
        out = []
        for path in sorted(self.lessons_dir.glob("*.yaml")):
            data = yamlio.load(path)
            if isinstance(data, dict):
                out.append(data)
        return out

    def create_lesson(self, fields: dict) -> dict:
        doc = {k: v for k, v in fields.items() if k != "id"}
        doc = {"id": ids.new_lesson_id(self.taken_id), **doc}
        doc.setdefault("status", "open")
        doc.setdefault("created", today())
        problems = validate.errors("lesson", doc)
        if problems:
            raise StoreError("Lesson is invalid: " + "; ".join(problems))
        yamlio.dump(self.lessons_dir / f"{doc['id']}.yaml", _ordered(doc, "lesson"))
        return doc

    # -- validation ------------------------------------------------------------

    def validate_all(self, only: list[str] | None = None) -> list[tuple[str, str]]:
        """Schema and consistency problems as (file, message)."""
        problems: list[tuple[str, str]] = []

        def add(path: Path, msg: str) -> None:
            problems.append((self.rel(path), msg))

        if only is None:
            problems += self.local_config_problems()
        hih_dirs = sorted(p for p in self.hih_dir.iterdir() if p.is_dir()) if self.hih_dir.is_dir() else []
        for d in hih_dirs:
            if only is not None and d.name not in only:
                continue
            path = d / "hih.yaml"
            if not path.is_file():
                add(d, "hih.yaml is missing")
                continue
            try:
                doc = yamlio.load(path)
            except Exception as e:
                add(path, f"YAML error: {e}")
                continue
            for err in validate.errors("hih", doc):
                add(path, err)
            if isinstance(doc, dict) and doc.get("id") != d.name:
                add(path, f"id `{doc.get('id')}` does not match the directory `{d.name}`")
            problems += [(self.rel(d / "thread.yaml"), m) for m in self._thread_problems(d.name, doc)]
        if only is not None:
            return problems

        seen: dict[str, Path] = {}
        adl_ids = {a["id"] for a in self.adl()}
        for path, front, _ in self.adr_files():
            if not isinstance(front, dict):
                add(path, "YAML frontmatter is missing")
                continue
            for err in validate.errors("adr", front):
                add(path, err)
            file_id = ADR_FILE.match(path.name).group(1)
            if front.get("id") != file_id:
                add(path, f"id `{front.get('id')}` does not match the file name")
            if front.get("id") in seen:
                add(path, f"ADR number {front.get('id')} used twice (also {self.rel(seen[front['id']])})")
            seen[front.get("id")] = path
            for ref in [
                *front.get("supersedes", []),
                *([front["superseded_by"]] if front.get("superseded_by") else []),
            ]:
                if ref not in adl_ids:
                    add(path, f"Reference to unknown ADR {ref}")
        for adr_id, (path, front, _) in self.revisions().items():
            for err in _revision_errors(adr_id, front):
                add(path, err)
            if adr_id not in adl_ids:
                add(path, f"Revision of unknown ADR {adr_id}")
        for path in sorted(self.lessons_dir.glob("*.yaml")) if self.lessons_dir.is_dir() else []:
            try:
                doc = yamlio.load(path)
            except Exception as e:
                add(path, f"YAML error: {e}")
                continue
            for err in validate.errors("lesson", doc):
                add(path, err)
            if isinstance(doc, dict) and doc.get("id") != path.stem:
                add(path, f"id `{doc.get('id')}` does not match the file name")
        return problems

    def local_config_problems(self) -> list[tuple[str, str]]:
        """Problems in `.hih/config.yml` and `.hih/knowledge/config.yml`."""
        out: list[tuple[str, str]] = []
        if self.config_path.exists():
            try:
                cfg = self.config()
                out += [(self.rel(self.config_path), m) for m in config_problems(cfg)]
            except Exception as e:
                out.append((self.rel(self.config_path), f"YAML error: {e}"))
        try:
            self.knowledge_config()
        except StoreError as e:
            out.append((self.rel(self.knowledge_path), str(e)))
        return out

    def _thread_problems(self, hih_id: str, doc) -> list[str]:
        try:
            thread = self.load_thread(hih_id)
        except Exception as e:
            return [str(e)]
        out = []
        seen = set()
        version = doc.get("version", 0) if isinstance(doc, dict) else 0
        for i, m in enumerate(thread):
            for err in validate.errors("ticket-message", m):
                out.append(f"Message {i + 1}: {err}")
            if not isinstance(m, dict):
                continue
            if m.get("hih") != hih_id:
                out.append(f"Message {m.get('id')}: belongs to {m.get('hih')}")
            if m.get("id") in seen:
                out.append(f"Message {m.get('id')} appears twice")
            seen.add(m.get("id"))
            if isinstance(m.get("hih_version"), int) and m["hih_version"] > version:
                out.append(f"Message {m.get('id')}: hih_version {m['hih_version']} is greater than version {version}")
        return out


def _revision_errors(adr_id: str, front: dict) -> list[str]:
    errors = validate.errors("adr", front)
    if not errors and front["id"] != adr_id:
        errors = [f"id `{front['id']}` does not match the file name"]
    return errors


def revision_from_document(current: dict, revised: dict, revision: dict | None = None) -> dict:
    """`revision` block (spec 0.3, with `content`) from the current and a revised HIH document."""
    changed = [s for s in sections() if current.get(s) != revised.get(s)]
    if not changed:
        raise StoreError("The revised HIH does not differ from the current version")
    rv = dict(revision or {})
    rv.setdefault("from_version", current["version"])
    rv.setdefault("to_version", rv["from_version"] + 1)
    rv.setdefault("changed_sections", changed)
    rv.setdefault("change_kind", statemachine.minimum_change_kind(changed))
    if set(rv["changed_sections"]) != set(changed):
        raise StoreError(f"changed_sections {rv['changed_sections']} does not match the change: {changed}")
    rv.setdefault("content", {s: copy.deepcopy(revised.get(s)) for s in changed})
    return rv
