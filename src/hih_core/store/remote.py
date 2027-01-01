"""Server store (`store: server`): HIHs, threads and lessons live only in hih-server.

A thin client of the REST API `/api/v1` (see docs/reference.md, "Server mode"). There is no local copy
and no write cache: every read goes to the server, every write is sent with `If-Match: "v<version>"`
and fails with a clear message when the server is unreachable. The server determines the actor
from the API key, never from the request; `actor` arguments are therefore ignored here.

The ADL (`.hih/adl/`), the knowledge configuration and the project configuration stay in Git,
so `create_adr` and ADL reads use the local files, as in local mode.
"""

from __future__ import annotations

import copy
import urllib.parse
from pathlib import Path

from .. import credentials, ids, spec, statemachine, validate
from ..http import ApiError, Client, unwrap
from .common import MANAGED, RuleError, StoreError, read_config, server_settings
from .local import LocalStore, revision_from_document


def _hih_from(data) -> dict | None:
    data = unwrap(data)
    if not isinstance(data, dict):
        return None
    for key in ("hih", "document"):
        if isinstance(data.get(key), dict):
            inner = data[key]
            return inner.get("document") if isinstance(inner.get("document"), dict) else inner
    if "id" in data and "status" in data:
        return data
    return None


def _items(data) -> list[dict]:
    data = unwrap(data)
    if isinstance(data, dict):
        for key in ("items", "hihs", "messages", "lessons", "adrs", "results", "hits"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        if isinstance(item, dict):
            out.append(item["document"] if isinstance(item.get("document"), dict) else item)
    return out


def _message_id(data) -> str | None:
    if not isinstance(data, dict):
        return None
    m = data.get("message")
    if isinstance(m, str):
        return m
    if isinstance(m, dict) and m.get("id"):
        return str(m["id"])
    return str(data["id"]) if data.get("id") and str(data["id"]).startswith("M-") else None


class NotFound(StoreError):
    pass


class RemoteStore:
    mode = "server"

    def __init__(self, root: Path, client: Client | None = None):
        self.root = Path(root).resolve()
        self._files = LocalStore(self.root)
        cfg = read_config(self.root)
        settings = server_settings(cfg)
        if settings is None:
            raise StoreError("Server mode without `server.url` in .hih/config.yml")
        self.server_url, self.project = settings
        if not self.project:
            raise StoreError("Project slug is missing (`project` or `server.project` in .hih/config.yml)")
        if client is None:
            key, _ = credentials.lookup(self.server_url)
            client = Client(self.server_url, key)
        self.client = client
        self._me: dict | None = None
        self._etags: dict[str, str] = {}

    # -- project ----------------------------------------------------------

    @property
    def meta(self) -> Path:
        return self._files.meta

    @property
    def config_path(self) -> Path:
        return self._files.config_path

    @property
    def knowledge_path(self) -> Path:
        return self._files.knowledge_path

    @property
    def adl_dir(self) -> Path:
        return self._files.adl_dir

    def rel(self, path: Path) -> str:
        return self._files.rel(path)

    def config(self) -> dict:
        return self._files.config()

    def knowledge_config(self) -> dict:
        return self._files.knowledge_config()

    def _p(self, *parts: str) -> str:
        return "/" + "/".join(urllib.parse.quote(p, safe="") for p in parts)

    def me(self) -> dict:
        """`GET /me`: actor, project and scopes of the API key."""
        if self._me is None:
            data = unwrap(self.client.get("/me").data)
            self._me = data if isinstance(data, dict) else {}
        return self._me

    def default_actor(self) -> dict | None:
        actor = self.me().get("actor")
        return actor if isinstance(actor, dict) else None

    def location(self, hih_id: str) -> str:
        return f"hih:{hih_id}"

    # -- HIHs -------------------------------------------------------------

    def _remember(self, doc: dict, etag: str | None) -> dict:
        self._etags[doc["id"]] = etag or f'"v{doc["version"]}"'
        return doc

    def _if_match(self, doc: dict) -> str:
        """ETag of the last read (`"v<version>"`), else derived from the document version."""
        return self._etags.get(doc["id"]) or f'"v{doc["version"]}"'

    def list_hihs(self, status: str | None = None) -> list[dict]:
        return _items(self.client.get(self._p("projects", self.project, "hihs"), {"status": status}).data)

    def all_hihs(self) -> list[dict]:
        return self.list_hihs()

    def hih_ids(self) -> list[str]:
        return sorted(h["id"] for h in self.list_hihs() if h.get("id"))

    def exists(self, hih_id: str) -> bool:
        try:
            self.load_hih(hih_id)
        except NotFound:
            return False
        return True

    def load_hih(self, hih_id: str) -> dict:
        if not ids.is_hih_id(hih_id):
            raise StoreError(f"`{hih_id}` is not a valid HIH ID (format HIH-xxxxxx)")
        try:
            resp = self.client.get(self._p("hihs", hih_id))
        except ApiError as e:
            if e.status == 404:
                raise NotFound(f"HIH {hih_id} not found on the server ({self.server_url})") from None
            raise
        doc = _hih_from(resp.data)
        if doc is None:
            raise StoreError(f"Unexpected server response for HIH {hih_id}")
        return self._remember(doc, resp.etag)

    def load_thread(self, hih_id: str) -> list[dict]:
        return _items(self.client.get(self._p("hihs", hih_id, "messages")).data)

    def new_hih(
        self, title: str, what: str, why: str, actor: dict, base_commit: str | None = None, fields: dict | None = None
    ) -> dict:
        body = {k: copy.deepcopy(v) for k, v in (fields or {}).items() if k not in MANAGED}
        work_item = body.pop("work_item", None) or {}
        key = work_item.get("key") if isinstance(work_item, dict) else None
        if not key:
            raise StoreError("In server mode every HIH belongs to a work item: give --work-item <key>.")
        body.pop("covered_items", None)
        body["title"] = title
        requirement = dict(body.get("requirement") or {})
        requirement.update({k: v for k, v in (("what", what), ("why", why)) if v})
        body["requirement"] = requirement
        if base_commit and "base_commit" not in body:
            body["base_commit"] = base_commit
        resp = self.client.post(self._p("projects", self.project, "work-items", str(key), "hih"), body)
        doc = _hih_from(resp.data)
        if doc is None:
            raise StoreError("Unexpected server response while creating the HIH")
        return self._remember(doc, resp.etag)

    def update_hih(self, hih_id: str, new: dict, actor: dict) -> dict:
        doc = self.load_hih(hih_id)
        sections = {k: v for k, v in new.items() if k not in MANAGED}
        resp = self.client.patch(self._p("hihs", hih_id), {"sections": sections}, if_match=self._if_match(doc))
        updated = _hih_from(resp.data)
        return self._remember(updated, resp.etag) if updated else self.load_hih(hih_id)

    def transition(
        self, hih_id: str, name: str, actor: dict, note: str | None = None, reason: str | None = None
    ) -> dict:
        t = spec.status_machine()["transitions"].get(name)
        trigger = (t or {}).get("trigger")
        reason = (reason or "").strip()
        if not reason and statemachine.needs_reason(name):
            raise StoreError(f"Transition `{name}` needs a reason: say with --reason what has to change.")
        if trigger and trigger.get("message") != "verification_result":
            raise StoreError(
                f"Transition `{name}` is triggered by the message `{trigger['message']}`; "
                f"please use `hih message {hih_id} --file …`."
            )
        doc = self.load_hih(hih_id)
        body = {k: v for k, v in (("reason", reason), ("note", note)) if v}
        resp = self.client.post(self._p("hihs", hih_id, "transitions", name), body, if_match=self._if_match(doc))
        data = unwrap(resp.data) if isinstance(resp.data, dict) else {}
        after = _hih_from(resp.data)
        if after:
            self._remember(after, resp.etag)
        to = (data or {}).get("to") or (after or {}).get("status")
        version = (data or {}).get("version") or (after or {}).get("version")
        if to is None or version is None:
            after = self.load_hih(hih_id)
            to, version = after["status"], after["version"]
        result = {"transition": name, "from": doc["status"], "to": to, "version": version}
        msg_id = _message_id(data)
        if msg_id:
            result.update({"message": msg_id, "status_before": doc["status"], "status_after": to})
        return result

    def message(self, hih_id: str, msg: dict, revised: dict | None = None) -> dict:
        doc = self.load_hih(hih_id)
        msg = copy.deepcopy(msg)
        if revised is not None:
            if msg.get("type") != "hih_revision":
                raise StoreError("--revised is only possible with messages of type `hih_revision`")
            msg["revision"] = revision_from_document(doc, revised, msg.get("revision"))
        msg.setdefault("hih", hih_id)
        msg.setdefault("hih_version", doc["version"])
        if "author" not in msg and self.default_actor():
            msg["author"] = self.default_actor()
        if msg["hih"] != hih_id:
            raise StoreError(f"Message belongs to {msg['hih']}, not to {hih_id}")
        resp = self.client.post(self._p("hihs", hih_id, "messages"), msg, if_match=self._if_match(doc))
        data = unwrap(resp.data) if isinstance(resp.data, dict) else {}
        data = data if isinstance(data, dict) else {}
        result = {
            "accepted": True,
            "transition": data.get("transition"),
            "status_before": doc["status"],
            "message": _message_id(data) or "?",
        }
        after = _hih_from(resp.data)
        if all(k in data for k in ("status_after", "version_after")):
            result.update(
                status_after=data["status_after"],
                version_after=data["version_after"],
                blocked_after=bool(data.get("blocked_after")),
            )
        else:
            after = after or self.load_hih(hih_id)
            result.update(
                status_after=after["status"], version_after=after["version"], blocked_after=bool(after.get("blocked"))
            )
        if after:
            self._remember(after, resp.etag)
        return result

    # -- ADL (Git) and lessons (server) --------------------------------------

    def adr_files(self) -> list[tuple[Path, dict | None, str]]:
        return self._files.adr_files()

    def adl(self) -> list[dict]:
        return self._files.adl()

    def has_adl(self) -> bool:
        return self._files.has_adl()

    def pending_checks(self) -> list[str]:
        """Also ADRs that were accepted on the server; without a connection only the local note."""
        local = self._files.pending_checks()
        known = {a["id"] for a in self.adl()}
        try:
            mirrored = _items(self.client.get(self._p("projects", self.project, "adrs")).data)
        except (StoreError, RuleError):
            mirrored = []
        return local + [a["id"] for a in mirrored if a.get("check_pending") and a["id"] in known - set(local)]

    def adr_checked(self, adr_ids: list[str]) -> list[str]:
        self._files.adr_checked(adr_ids)
        for adr_id in adr_ids:
            try:
                self.client.post(self._p("projects", self.project, "adrs", adr_id, "checked"))
            except ApiError as e:
                if e.status not in (404, 405):  # not mirrored yet, or a server without this call
                    raise
        return self.pending_checks()

    def revisions(self) -> dict[str, tuple[Path, dict, str]]:
        return self._files.revisions()

    def revise_adr(self, adr_id: str) -> Path:
        return self._files.revise_adr(adr_id)

    def reject_revision(self, adr_id: str) -> None:
        self._files.reject_revision(adr_id)

    def next_adr_id(self) -> str:
        return self._files.next_adr_id()

    def create_adr(self, title: str, **kwargs) -> Path:
        return self._files.create_adr(title, **kwargs)

    def set_adr_status(self, path: Path, status: str) -> None:
        self._files.set_adr_status(path, status)

    def accept_adrs(self, adr_ids: list[str]) -> list[tuple[str, bool]]:
        return self._files.accept_adrs(adr_ids)

    def write_adr(self, adr_id: str, **kwargs) -> Path:
        return self._files.write_adr(adr_id, **kwargs)

    def server_adl(self) -> list[dict]:
        """ADL mirror in the server (from the CI ingest), as `{frontmatter, body?, path?}`."""
        out = []
        for item in _items(self.client.get(self._p("projects", self.project, "adrs")).data):
            out.append(item if isinstance(item.get("frontmatter"), dict) else {"frontmatter": item})
        return out

    def lessons(self) -> list[dict]:
        return _items(self.client.get(self._p("projects", self.project, "lessons")).data)

    def create_lesson(self, fields: dict) -> dict:
        body = {k: v for k, v in fields.items() if k != "id"}
        probe = {"id": "LL-000000", "status": "open", "created": "2000-01-01", **body}
        problems = validate.errors("lesson", probe)
        if problems:
            raise StoreError("Lesson is invalid: " + "; ".join(problems))
        data = unwrap(self.client.post(self._p("projects", self.project, "lessons"), body).data)
        if isinstance(data, dict) and isinstance(data.get("document"), dict):
            data = data["document"]
        if not isinstance(data, dict) or "id" not in data:
            raise StoreError("Unexpected server response while creating the lesson")
        return data

    # -- validation ------------------------------------------------------------

    def validate_all(self, only: list[str] | None = None) -> list[tuple[str, str]]:
        """Local files (configuration, ADL); HIHs from the server only when named in `only`."""
        if only is None:
            return self._files.validate_all()
        problems: list[tuple[str, str]] = []
        for hih_id in only:
            doc = self.load_hih(hih_id)
            problems += [(self.location(hih_id), err) for err in validate.errors("hih", doc)]
        return problems

    # -- index and search --------------------------------------------------------

    def ingest(self, export: dict) -> dict:
        data = unwrap(self.client.post(self._p("projects", self.project, "ingest"), export).data)
        return data if isinstance(data, dict) else {}

    def push_docs(self, export: dict) -> bool:
        """Send the readable specification; False if the server is too old to show it."""
        from ..docs import page

        # a project that keeps its HIHs in files has them in the page, otherwise the server shows them
        local = self.config().get("store", "local") == "local"
        text, _ = page.build(self._files, hih_address=None if local else f"{self.server_url}/hih/")
        body = {k: export[k] for k in ("repository", "branch", "commit") if k in export} | {"html": text}
        try:
            self.client.put(self._p("projects", self.project, "docs"), body)
        except ApiError as e:
            if e.status in (404, 405):
                return False
            raise
        return True

    def search(self, query: str, mode: str = "hybrid", key: str | None = None, limit: int | None = None) -> list[dict]:
        params = {"q": query, "mode": mode, "key": key, "limit": limit}
        return _items(self.client.get(self._p("projects", self.project, "search"), params).data)
