"""In-memory stand-in for hih-server's REST API `/api/v1`, for tests of RemoteStore, CLI and MCP.

It implements the contract the kit expects (docs/reference.md, "Server mode"): Bearer key → actor,
ETag `"v<version>"`, `If-Match` required on HIH writes (412 if missing, 409 `stale_version` if
outdated), error envelope `{error, guard?, conflicting_hih?, message, details?}`, 422 for rule
violations, 403 for scope/policy, 404. The rules themselves come from a LocalStore in a temp dir,
so the stub behaves like the spec.
"""

from __future__ import annotations

import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from hih_core import validate
from hih_core.store import LocalStore, RuleError, StoreError

KEYS = {
    "key-req-0123456789": {"actor": {"kind": "requirements_agent", "name": "hih-requirements"}, "scopes": ["*"]},
    "key-human-0123456789": {
        "actor": {"kind": "human", "name": "petra.po", "role": "stakeholder"},
        "scopes": ["*"],
    },
    "key-coding-0123456789": {"actor": {"kind": "coding_agent", "name": "hih-coding"}, "scopes": ["*"]},
    "key-ci-0123456789": {"actor": {"kind": "service", "name": "ci"}, "scopes": ["ingest"]},
}
WORK_ITEMS = {"23": {"level": "story", "title": "Complete todos"}, "24": {"level": "task", "title": "Subtask"}}


class ApiFailure(Exception):
    def __init__(self, status: int, error: str, message: str = "", **extra):
        super().__init__(message)
        self.status, self.body = status, {"error": error, "message": message or error, **extra}


class StubServer:
    def __init__(self, data_dir: Path, project: str = "demo"):
        self.project = project
        self.store, _ = LocalStore.init(Path(data_dir), name=project, level=1)
        self.requests: list[dict] = []
        self.ingests: list[dict] = []
        self.lessons: list[dict] = []
        self.docs: list[dict] | None = []  # None: a server that does not know the call
        self.check_pending: set[str] = set()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def __enter__(self) -> StubServer:
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    # -- routing --------------------------------------------------------------

    def handle(self, method: str, path: str, query: dict, headers: dict, body) -> tuple[int, object, dict]:
        auth = headers.get("authorization", "")
        key = auth.removeprefix("Bearer ").strip()
        self.requests.append({"method": method, "path": path, "query": query, "headers": headers, "body": body})
        if key not in KEYS:
            raise ApiFailure(401, "unauthenticated", "Unauthenticated.")
        who = KEYS[key]
        actor = who["actor"]
        if not path.startswith("/api/v1/"):
            raise ApiFailure(404, "not_found")
        parts = [urllib.parse.unquote(p) for p in path[len("/api/v1/") :].split("/")]

        def need(scope: str) -> None:
            if "*" not in who["scopes"] and scope not in who["scopes"]:
                raise ApiFailure(403, "forbidden", f"Scope {scope} is missing.")

        if parts == ["me"]:
            return 200, {"data": {"actor": actor, "project": {"slug": self.project}, "scopes": who["scopes"]}}, {}
        if parts[:1] == ["projects"]:
            if len(parts) < 3 or parts[1] != self.project:
                raise ApiFailure(404, "not_found", "Unknown project")
            rest = parts[2:]
            if rest == ["hihs"] and method == "GET":
                need("hih:read")
                return 200, {"data": self.store.list_hihs(query.get("status"))}, {}
            if len(rest) == 3 and rest[0] == "work-items" and rest[2] == "hih" and method == "POST":
                need("hih:write")
                return self._create(rest[1], body, actor)
            if rest == ["lessons"]:
                if method == "GET":
                    return 200, {"data": self.lessons}, {}
                need("lessons:write")
                doc = {"id": f"LL-{len(self.lessons) + 1:06d}", "status": "open", "created": "2026-10-20", **body}
                problems = validate.errors("lesson", doc)
                if problems:
                    raise ApiFailure(422, "invalid_document", details="; ".join(problems))
                self.lessons.append(doc)
                return 201, {"data": doc}, {}
            if rest == ["adrs"]:
                adrs = [{"id": a["id"], "frontmatter": a} for a in self.store.adl()]
                adrs += [{"id": i, "check_pending": True} for i in sorted(self.check_pending)]
                return 200, {"data": adrs}, {}
            if len(rest) == 3 and rest[0] == "adrs" and rest[2] == "checked" and method == "POST":
                if rest[1] not in self.check_pending:
                    raise ApiFailure(404, "not_found")
                self.check_pending.discard(rest[1])
                return 200, {"data": {"id": rest[1]}}, {}
            if rest == ["docs"] and method == "PUT" and self.docs is not None:
                need("ingest")
                self.docs.append(body)
                return 200, {"data": {"commit": body["commit"]}}, {}
            if rest == ["ingest"] and method == "POST":
                need("ingest")
                problems = validate.errors("annotation-export", body)
                if problems:
                    raise ApiFailure(422, "invalid_document", details="; ".join(problems[:3]))
                self.ingests.append(body)
                return 202, {"data": {"ingest": len(self.ingests), "records": len(body["records"])}}, {}
            if rest == ["search"]:
                need("search")
                q = query.get("q", "").casefold()
                recs = self.ingests[-1]["records"] if self.ingests else []
                hits = [
                    {
                        "key": r["key"],
                        "value": r["value"],
                        "file": r["target"]["file"],
                        "line": r["target"]["line"],
                        "symbol": r["target"].get("symbol"),
                        "target_kind": r["target"]["kind"],
                        "score": 1.0,
                    }
                    for r in recs
                    if any(w in r["value"].casefold() for w in q.split())
                ]
                return 200, {"data": hits}, {}
        if parts[:1] == ["hihs"] and len(parts) >= 2:
            need("hih:read")
            hih_id = parts[1]
            if not self.store.exists(hih_id):
                raise ApiFailure(404, "not_found", f"HIH {hih_id} unknown")
            doc = self.store.load_hih(hih_id)
            rest = parts[2:]
            if not rest and method == "GET":
                return 200, {"data": doc}, self._etag(doc)
            if rest == ["messages"] and method == "GET":
                return 200, {"data": self.store.load_thread(hih_id)}, {}
            self._check_if_match(headers, doc)
            if not rest and method == "PATCH":
                if actor["kind"] == "coding_agent":
                    raise ApiFailure(403, "forbidden", "Coding agent keys may not change HIHs.")
                updated = self.store.update_hih(hih_id, body.get("sections") or {}, actor)
                return 200, {"data": updated}, self._etag(updated)
            if len(rest) == 2 and rest[0] == "transitions" and method == "POST":
                res = self.store.transition(hih_id, rest[1], actor, note=body.get("note"), reason=body.get("reason"))
                after = self.store.load_hih(hih_id)
                out = {"transition": rest[1], "from": doc["status"], "to": after["status"], "version": after["version"]}
                if "message" in res:
                    out["message"] = {"id": res["message"]}
                return 200, {"data": out}, self._etag(after)
            if rest == ["messages"] and method == "POST":
                msg = {k: v for k, v in body.items() if k not in ("id", "created_at")}
                msg["author"] = actor  # the server decides the actor
                res = self.store.message(hih_id, msg)
                after = self.store.load_hih(hih_id)
                out = {k: res[k] for k in ("accepted", "transition", "status_after", "blocked_after", "version_after")}
                out["message"] = {"id": res["message"]}
                return 201, {"data": out}, self._etag(after)
        raise ApiFailure(404, "not_found", f"{method} {path}")

    def _etag(self, doc: dict) -> dict:
        return {"ETag": f'"v{doc["version"]}"'}

    def _check_if_match(self, headers: dict, doc: dict) -> None:
        tag = headers.get("if-match")
        if not tag:
            raise ApiFailure(412, "", "If-Match is missing.")
        if not re.fullmatch(r'(W/)?"v\d+"', tag):
            raise ApiFailure(412, "", "If-Match is invalid.")
        if tag.removeprefix("W/") != f'"v{doc["version"]}"':
            raise ApiFailure(409, "stale_version", "Version is outdated.")

    def _create(self, key: str, body: dict, actor: dict):
        item = WORK_ITEMS.get(key)
        if item is None:
            raise ApiFailure(422, "unknown_work_item", "Unknown work item.")
        for h in self.store.all_hihs():
            if h.get("work_item", {}).get("key") == key and h["status"] not in ("confirmed", "falsified"):
                raise ApiFailure(422, "overlap", "Overlap.", conflicting_hih=h["id"])
        fields = {k: v for k, v in body.items() if k not in ("title", "requirement")}
        fields["work_item"] = {"system": "hih-server", "key": key, **item}
        req = body.get("requirement") or {}
        doc = self.store.new_hih(body["title"], req.get("what"), req.get("why"), actor, fields=fields)
        return 201, {"data": doc}, self._etag(doc)

    # -- HTTP glue -----------------------------------------------------------------

    def _handler(self):
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep test output clean
                pass

            def _do(self):
                url = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(url.query))
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw) if raw else None
                headers = {k.lower(): v for k, v in self.headers.items()}
                try:
                    status, data, extra = stub.handle(self.command, url.path, query, headers, body or {})
                except ApiFailure as e:
                    status, data, extra = e.status, {k: v for k, v in e.body.items() if v != ""}, {}
                except RuleError as e:
                    r = e.result
                    code = 409 if r.get("error") == "stale_version" else 422
                    status, data, extra = code, {**r, "message": str(e)}, {}
                except StoreError as e:
                    status, data, extra = 422, {"error": "invalid_request", "message": str(e)}, {}
                payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                for k, v in extra.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = do_PATCH = do_PUT = _do

        return Handler
