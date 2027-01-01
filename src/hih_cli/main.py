"""Command line `hih` (local and server mode, chosen per project in `.hih/config.yml`).

Exit codes: 0 ok, 1 rejected by the rules / lint errors / invalid files,
2 hook mode with lint errors, 3 usage or configuration error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

from hih_core import __version__, credentials, git, lint, report, spec, yamlio
from hih_core.store import LocalStore, RuleError, Store, StoreError, find_root, open_store, parse_actor
from hih_core.store.common import ADL_PROTECTION, build_dir

EXIT_OK, EXIT_FAIL, EXIT_HOOK, EXIT_USAGE = 0, 1, 2, 3

COLUMN_LABELS = {
    "backlog": "Backlog",
    "requirement": "Requirement",
    "verification_hih": "HIH verification",
    "implementation": "Design & coding",
    "verification_implementation": "Implementation verification",
    "released": "Released",
    "question": "Question",
}

CLAUDE_MD_MARKER = "<!-- hih-kit -->"
CLAUDE_MD_SNIPPET = f"""
{CLAUDE_MD_MARKER}
## HIH (Hybrid Implementation Hypothesis)

- Implement only a HIH in status `verified` (`hih status`). The Coding Agent never changes the HIH under
  `hih/<ID>/hih.yaml`; questions and deviations go to the HIH as messages (`hih message`).
- HIHs and ADRs can be created at any time and do not block each other. Every agent may propose new ADRs (`hih adr new`)
  and revisions (`hih adr revise <ADR-ID>`). The accepted version stays in force until a human accepts the new one
  (`hih adr accept <ADR-ID>`).
- Right after an ADR was accepted, check whether existing code or HIHs violate it (`/hih-decide`). Before a HIH is
  approved and before it is implemented, check whether anything stands against it; if so, it goes back to the human.
- Project knowledge lives inline in the code: `@hih <key>: <value>` with the keys intent, domain, adr, hih, invariant,
  boundary (Python: docstring section `HIH:`). Maintain the annotations of the changed symbols and implement the
  expected annotations from the HIH. Check with `hih lint`.
- The code is the specification: write as much as possible inline, and describe behavior (what someone can rely on, what
  happens in special cases), not the code. Read `hih guide` before you annotate or set up the documentation.
- `hih docs` generates the readable specification. Run it after every change and commit the result together with the
  code; never edit the generated files by hand.
- A project with an API always has an OpenAPI document that is generated from the code and named under `openapi` in
  `.hih/config.yml`. A change of the API is finished only when the document has been generated again.
"""


CI_INCLUDE_MARKER = "ci/hih.gitlab-ci.yml"
CI_INCLUDE = """# hih-kit: lint of the @hih annotations (HIH001–HIH011, in the merge request with --diff), index push.
# Variables and notes: ci/hih.gitlab-ci.yml in hih-kit.
include:
  - remote: https://raw.githubusercontent.com/ocenox/hih-kit/main/ci/hih.gitlab-ci.yml
"""
CODEOWNERS_LOCATIONS = ("CODEOWNERS", "docs/CODEOWNERS", ".gitlab/CODEOWNERS")


def ci_template_dir() -> Path:
    """`ci/` of hih-kit: packaged as `hih_cli/_ci` in the wheel, else the repository directory."""
    here = Path(__file__).resolve().parent
    for candidate in (here / "_ci", here.parents[1] / "ci"):
        if (candidate / "CODEOWNERS.example").is_file():
            return candidate
    raise StoreError("CI templates of hih-kit not found (hih_cli/_ci or ci/)")


def init_ci(project: Path) -> list[str]:
    """`hih init --ci`: `.gitlab-ci.yml` with the include and `.gitlab/CODEOWNERS` for `/.hih/adl/`.

    Existing files are never changed; the output says what to add by hand. Paths in CODEOWNERS and
    `HIH_PROJECT_DIR` are relative to the Git root when `.hih/` lives in a subdirectory.
    """
    top = git.toplevel(project) or project
    try:
        prefix = project.resolve().relative_to(top.resolve()).as_posix()
    except ValueError:
        prefix = "."
    sub = "" if prefix == "." else prefix + "/"
    lines: list[str] = []
    include = CI_INCLUDE
    if sub:
        include += f'\nvariables:\n  HIH_PROJECT_DIR: "{prefix}"\n'
    ci = top / ".gitlab-ci.yml"
    if not ci.exists():
        ci.write_text(include, encoding="utf-8")
        lines.append("created: .gitlab-ci.yml (include ci/hih.gitlab-ci.yml)")
    elif CI_INCLUDE_MARKER not in ci.read_text(encoding="utf-8"):
        lines.append(".gitlab-ci.yml exists; please add:\n" + include)
    owners = (ci_template_dir() / "CODEOWNERS.example").read_text(encoding="utf-8")
    owners = owners.replace("/.hih/adl/ ", f"/{sub}.hih/adl/ ")
    existing = next((top / loc for loc in CODEOWNERS_LOCATIONS if (top / loc).exists()), None)
    if existing is None:
        target = top / ".gitlab" / "CODEOWNERS"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(owners, encoding="utf-8")
        lines.append("created: .gitlab/CODEOWNERS (/.hih/adl/ @architects, adjust the group)")
    elif f"/{sub}.hih/adl/" not in existing.read_text(encoding="utf-8"):
        rel = existing.relative_to(top).as_posix()
        lines.append(f"{rel} exists; please add: /{sub}.hih/adl/ @architects")
    lines.append(
        "GitLab CE does not enforce code owner approvals: protect the default branch (merge only by maintainers) "
        "and make `hih-lint` (HIH011) mandatory in the merge request."
    )
    return lines


class Parser(argparse.ArgumentParser):
    def error(self, message: str):  # usage errors are exit code 3 (rules/lint-rules.yaml)
        self.print_usage(sys.stderr)
        print(f"hih: error: {message}", file=sys.stderr)
        sys.exit(EXIT_USAGE)


def _store() -> Store:
    return open_store(Path.cwd())


def _actor(value: str | None, role: str | None = None, required: bool = True) -> dict | None:
    value = value or os.environ.get("HIH_ACTOR")
    if not value:
        if required:
            raise StoreError("Actor is missing: give --actor <kind>:<name> (or set HIH_ACTOR)")
        return None
    return parse_actor(value, role)


def _store_actor(store: Store, value: str | None, role: str | None = None) -> dict | None:
    """Locally the actor is required; in server mode the server takes it from the API key."""
    if store.mode == "server":
        return _actor(value, role, required=False)
    return _actor(value, role)


def _load_file(path: str) -> dict:
    p = Path(path)
    if path == "-":
        data = yamlio.loads(sys.stdin.read())
    elif not p.exists():
        raise StoreError(f"File {path} not found")
    else:
        data = yamlio.load(p)
    if not isinstance(data, dict):
        raise StoreError(f"{path} must contain a YAML or JSON object")
    return data


def _print_doc(doc, fmt: str) -> None:
    if fmt == "json":
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        print(yamlio.dumps(doc), end="")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_init(args) -> int:
    languages = [x.strip() for x in args.languages.split(",") if x.strip()] if args.languages else None
    if args.server_project and not args.server:
        raise StoreError("--server-project only together with --server")
    store, created = LocalStore.init(
        Path.cwd(),
        name=args.name,
        level=args.level,
        languages=languages,
        include=args.include,
        exclude=args.exclude,
        server_url=args.server,
        server_project=args.server_project,
        adl_protection=args.adl_protection,
    )
    for p in created:
        print(f"created: {store.rel(p)}")
    if not created:
        print("HIH project already exists, nothing changed.")
    elif args.server:
        print(f"Server mode: HIHs and lessons live in {args.server}. Log in with `hih login`.")
    if args.ci:
        for line in init_ci(store.root):
            print(line)
    if args.claude_md:
        path = store.root / "CLAUDE.md"
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        if CLAUDE_MD_MARKER not in existing:
            path.write_text(existing + CLAUDE_MD_SNIPPET, encoding="utf-8")
            print("CLAUDE.md: section HIH added")
    return EXIT_OK


def cmd_new(args) -> int:
    store = _store()
    fields = _load_file(args.file) if args.file else {}
    title = args.title or fields.pop("title", None)
    requirement = fields.get("requirement") or {}
    what = args.what or requirement.get("what")
    why = args.why or requirement.get("why")
    if not title or not what or not why:
        raise StoreError("Title, what and why are required (--title, --what, --why or in --file)")
    if args.work_item:
        system, sep, key = args.work_item.partition(":")
        if store.mode == "server" and not sep:
            system, key = "hih-server", system
        if not key:
            raise StoreError("--work-item expects <system>:<key>, e.g. jira:SHOP-12")
        fields["work_item"] = {"system": system, "key": key}
    elif store.mode == "server":
        raise StoreError("In server mode every HIH belongs to a work item: give --work-item <key>.")
    base = args.base_commit
    if base is None and not args.no_base_commit and git.is_repo(store.root):
        base = git.head(store.root)
    doc = store.new_hih(title, what, why, _store_actor(store, args.actor), base_commit=base, fields=fields)
    print(doc["id"])
    print(
        f"created: {store.location(doc['id'])} (status {doc['status']}, version {doc['version']})",
        file=sys.stderr,
    )
    return EXIT_OK


def cmd_show(args) -> int:
    store = _store()
    doc = store.load_hih(args.id)
    _print_doc({"hih": doc, "thread": store.load_thread(args.id)} if args.thread else doc, args.format)
    return EXIT_OK


def cmd_update(args) -> int:
    store = _store()
    doc = store.update_hih(args.id, _load_file(args.file), _store_actor(store, args.actor))
    print(f"{doc['id']}: version {doc['version']}")
    return EXIT_OK


def cmd_validate(args) -> int:
    store = _store()
    problems = store.validate_all(only=args.ids or None)
    for path, msg in problems:
        print(f"{path}: {msg}")
    if problems:
        print(f"{len(problems)} problems")
        return EXIT_FAIL
    print("OK: all files are valid")
    return EXIT_OK


def cmd_transition(args) -> int:
    store = _store()
    actor = _store_actor(store, args.actor, args.role)
    res = store.transition(args.id, args.name, actor, note=args.note, reason=args.reason)
    _print_result(args.id, res)
    return EXIT_OK


def cmd_message(args) -> int:
    store = _store()
    msg = _load_file(args.file)
    actor = _actor(args.actor, args.role, required="author" not in msg and store.mode == "local")
    if actor:
        if "author" in msg and msg["author"] != actor:
            raise StoreError("The author in the file and --actor contradict each other")
        msg["author"] = actor
    revised = _load_file(args.revised) if args.revised else None
    res = store.message(args.id, msg, revised=revised)
    print(f"{args.id}: message {res['message']} ({msg['type']}) accepted")
    if res["transition"]:
        print(f"{args.id}: {res['transition']}: {res['status_before']} → {res['status_after']}")
    print(
        f"{args.id}: status {res['status_after']}, version {res['version_after']}"
        + (", blocked by a question" if res["blocked_after"] else "")
    )
    return EXIT_OK


def _print_result(hih_id: str, res: dict) -> None:
    if "message" in res:
        print(f"{hih_id}: message {res['message']} accepted")
        print(f"{hih_id}: {res['transition']}: {res['status_before']} → {res['status_after']}")
    else:
        print(f"{hih_id}: {res['transition']}: {res['from']} → {res['to']}")


def cmd_lint(args) -> int:
    if args.hook:
        from hih_cli import hook

        return hook.run(args.hook)
    try:
        store = _store()
    except StoreError as e:
        print(f"hih lint: {e}", file=sys.stderr)
        return EXIT_USAGE
    files = None
    if args.files:
        files = []
        for f in args.files:
            p = Path(f).resolve()
            try:
                files.append(p.relative_to(store.root).as_posix())
            except ValueError:
                print(f"hih lint: {f} is outside the project {store.root}", file=sys.stderr)
                return EXIT_USAGE
    try:
        result = lint.run(store, files=files, diff_base=args.diff, hih_id=args.hih)
    except (StoreError, git.GitError) as e:
        print(f"hih lint: {e}", file=sys.stderr)
        return EXIT_USAGE
    for note in result.notes:
        print(f"hih lint: {note}", file=sys.stderr)
    print(report.render(result, args.format))
    return EXIT_FAIL if result.errors else EXIT_OK


def cmd_status(args) -> int:
    store = _store()
    sm = spec.status_machine()
    hihs = store.all_hihs()
    lessons = store.lessons()
    by_origin: dict[str, list[str]] = {}
    for lesson in lessons:
        if lesson.get("origin_hih"):
            by_origin.setdefault(lesson["origin_hih"], []).append(lesson["id"])
    columns = [c for c in sm["board_columns"] if c != "backlog"]
    board = {c: [h for h in hihs if sm["states"].get(h.get("status"), {}).get("board_column") == c] for c in columns}
    if args.format == "json":
        out = {
            "project": store.config().get("project"),
            "columns": {
                c: [
                    {
                        "id": h["id"],
                        "title": h["title"],
                        "status": h["status"],
                        "version": h["version"],
                        "blocked": bool(h.get("blocked")),
                        "lessons": by_origin.get(h["id"], []),
                    }
                    for h in board[c]
                ]
                for c in columns
            },
            "lessons": [{"id": x["id"], "title": x["title"], "status": x["status"]} for x in lessons],
            "adl": [{"id": a["id"], "title": a.get("title"), "status": a.get("status")} for a in store.adl()],
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return EXIT_OK
    phases = {s["board_column"]: s.get("phase") for s in sm["states"].values()}
    mode = f" (server {store.server_url})" if store.mode == "server" else ""
    print(f"HIH board: {store.config().get('project', store.root.name)}{mode}")
    for c in columns:
        phase = phases.get(c)
        print(f"\n{f'{phase} ' if phase else ''}{COLUMN_LABELS.get(c, c)} ({len(board[c])})")
        for h in board[c]:
            flags = []
            if h.get("blocked"):
                flags.append(COLUMN_LABELS["question"])
            if c == "released":
                flags.append(h["status"])
            if by_origin.get(h["id"]):
                flags.append("Lesson " + ", ".join(by_origin[h["id"]]))
            suffix = f"  [{'; '.join(flags)}]" if flags else ""
            print(f"  {h['id']}  v{h['version']}  {h['title']}{suffix}")
    if lessons:
        print(f"\nLessons ({len(lessons)})")
        for x in lessons:
            print(f"  {x['id']}  {x['status']}  {x['title']}")
    adl = store.adl()
    if adl:
        print(f"\nADL ({len(adl)})")
        for a in sorted(adl, key=lambda a: a["id"]):
            extra = f" → {a['superseded_by']}" if a.get("superseded_by") else ""
            print(f"  {a['id']}  {a.get('status')}{extra}  {a.get('title')}")
    return EXIT_OK


def cmd_inbox(args) -> int:
    from hih_core import inbox

    if args.all:
        base = Path(args.all)
        if not base.is_dir():
            raise StoreError(f"Directory {args.all} not found")
        roots = inbox.find_projects(base)
    else:
        roots = [_store().root]
    projects = []
    for root in roots:  # one unreadable project must not hide the others
        entry = {"project": root.name, "path": str(root), "items": [], "error": None}
        try:
            store = open_store(root)
            entry["project"] = store.config().get("project", root.name)
            entry["items"] = inbox.items(store)
        except (StoreError, RuleError, yaml.YAMLError) as e:
            entry["error"] = " ".join(str(e).split())
        projects.append(entry)
    if args.format == "json":
        print(json.dumps(projects, ensure_ascii=False, indent=2))
        return EXIT_OK
    total = 0
    for p in projects:
        total += len(p["items"])
        if not p["items"] and not p["error"]:
            continue
        print(f"{p['project']}  ({len(p['items'])} open)  {p['path']}")
        if p["error"]:
            print(f"  not readable: {p['error']}")
        for i in p["items"]:
            ref = f" {i['ref']}" if i.get("ref") else ""
            print(f"\n  {i['label']}: {i['id']}{ref}  {i['title']}")
            if i.get("needed_by"):
                print(f"    needed by {', '.join(i['needed_by'])}")
            for line in i["text"].splitlines():
                print(f"    {line}")
            print(f"    → {i['command']}")
        print()
    if not total and not any(p["error"] for p in projects):
        print("Nothing open: no decision is waiting for you.")
    return EXIT_OK


def run_gui(argv: list[str]) -> int:
    """`hih gui …` is the separate package hih-gui (hih/hih-gui); all arguments are passed on."""
    try:
        from hih_gui.main import main as gui_main
    except ModuleNotFoundError as e:
        if e.name not in ("hih_gui", "hih_gui.main"):
            raise
        print("hih gui: hih-gui is not installed: pip install -e <path-to-hih-gui>", file=sys.stderr)
        return EXIT_USAGE
    return gui_main(argv)


def cmd_adr_new(args) -> int:
    store = _store()
    scope = [x.strip() for x in args.scope.split(",")] if args.scope else None
    supersedes = [x.strip() for x in args.supersedes.split(",")] if args.supersedes else None
    body = None
    if args.body_file == "-":
        body = sys.stdin.read()
    elif args.body_file:
        if not Path(args.body_file).exists():
            raise StoreError(f"File {args.body_file} not found")
        body = Path(args.body_file).read_text(encoding="utf-8")
    path = store.create_adr(
        args.title,
        slug=args.slug,
        status=args.status,
        scope=scope,
        supersedes=supersedes,
        origin=args.origin,
        body=body,
    )
    print(store.rel(path))
    return EXIT_OK


def cmd_adr_revise(args) -> int:
    store = _store()
    print(store.rel(store.revise_adr(args.id)))
    return EXIT_OK


def cmd_adr_reject(args) -> int:
    """Human decision, like `accept`. The version in force stays as it is."""
    _human_only()
    _store().reject_revision(args.id)
    print(f"{args.id}: revision rejected, the accepted version stays in force")
    return EXIT_OK


def _human_only() -> None:
    actor = _actor(None, required=False)  # HIH_ACTOR, as set by agent environments
    if actor and actor["kind"] != "human":
        raise StoreError(f"Only a human decides on ADRs, HIH_ACTOR is `{actor['kind']}:{actor['name']}`.")


def cmd_adr_accept(args) -> int:
    """Human decision. The plugin hook denies the command to agents (docs/annotations.md §8.7)."""
    _human_only()
    store = _store()
    for adr_id, changed in store.accept_adrs(args.ids):
        print(f"{adr_id}: accepted" if changed else f"{adr_id}: was already accepted")
    if pending := store.pending_checks():
        command = "/hih-decide check " + " ".join(pending)
        print(f"Next: an agent checks whether existing code or HIHs violate them: {command}")
    return EXIT_OK


def cmd_adr_checked(args) -> int:
    rest = _store().adr_checked(args.ids)
    print(f"Still to be checked: {', '.join(rest)}" if rest else "No ADR left to check.")
    return EXIT_OK


def cmd_lesson_new(args) -> int:
    store = _store()
    doc = store.create_lesson(_load_file(args.file))
    print(doc["id"])
    return EXIT_OK


# -- server: login, whoami, export, index, search -------------------------------


def _server_url(explicit: str | None) -> str:
    if explicit:
        return credentials.normalize_url(explicit)
    root = find_root(Path.cwd())
    if root is not None:
        from hih_core.store.common import read_config, server_settings

        settings = server_settings(read_config(root))
        if settings:
            return settings[0]
    raise StoreError("No server configured: give --server <url> or set `server.url` in .hih/config.yml.")


def _me(url: str, key: str) -> dict:
    from hih_core.http import Client, unwrap

    data = unwrap(Client(url, key).get("/me").data)
    return data if isinstance(data, dict) else {}


def _describe_me(me: dict) -> list[str]:
    actor = me.get("actor") or {}
    lines = []
    if actor:
        role = f", role {actor['role']}" if actor.get("role") else ""
        lines.append(f"Actor:    {actor.get('kind')}:{actor.get('name')}{role}")
    project = me.get("project")
    if isinstance(project, dict):
        project = project.get("slug") or project.get("name")
    lines.append(f"Project:  {project or '– (all projects)'}")
    if me.get("scopes"):
        lines.append(f"Scopes:   {', '.join(map(str, me['scopes']))}")
    key = me.get("key") if isinstance(me.get("key"), dict) else {}
    if key.get("name"):
        lines.append(
            f"Key name: {key['name']}" + (f" (valid until {key['expires_at']})" if key.get("expires_at") else "")
        )
    return lines


def cmd_login(args) -> int:
    import getpass

    url = _server_url(args.server)
    if args.key_stdin or not sys.stdin.isatty():
        key = sys.stdin.readline().strip()
    else:
        print(f"Paste the API key for {url} (create it on the server under API keys; the input stays hidden).")
        key = getpass.getpass("API key: ").strip()
    if not key:
        raise StoreError("No key entered")
    me = _me(url, key)
    actor = me.get("actor") or {}
    info = {"actor": f"{actor.get('kind')}:{actor.get('name')}"} if actor else None
    path = credentials.store(url, key, info)
    print(f"Logged in to {url} with key {credentials.mask(key)}")
    for line in _describe_me(me):
        print(line)
    print(f"saved: {path} (readable only by you)")
    if os.environ.get(credentials.ENV):
        print(f"Note: {credentials.ENV} is set and takes precedence over the saved login.", file=sys.stderr)
    return EXIT_OK


def cmd_logout(args) -> int:
    url = _server_url(args.server)
    if credentials.remove(url):
        print(f"Logged out: key for {url} removed from {credentials.credentials_path()}.")
    else:
        print(f"No key is saved for {url}.")
    if os.environ.get(credentials.ENV):
        print(f"Note: {credentials.ENV} is still set.", file=sys.stderr)
    return EXIT_OK


def cmd_whoami(args) -> int:
    url = _server_url(args.server)
    key, source = credentials.lookup(url)
    if not key:
        raise StoreError(f"Not logged in to {url}: run `hih login` or set {credentials.ENV}.")
    me = _me(url, key)
    if args.format == "json":
        out = {"server": url, "key": credentials.mask(key), "key_source": source, **me}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return EXIT_OK
    print(f"Server:   {url}")
    print(f"Key:      {credentials.mask(key)} (from {source})")
    for line in _describe_me(me):
        print(line)
    return EXIT_OK


def cmd_export(args) -> int:
    from hih_core import export

    store = _store()
    doc = export.build(store, base=args.base, include_adl=not args.no_adl)
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
        print(f"{len(doc['records'])} annotations, {len(doc.get('adl', []))} ADRs → {args.output}", file=sys.stderr)
    else:
        print(text)
    return EXIT_OK


def cmd_guide(args) -> int:
    here = Path(__file__).resolve().parent
    german = args.lang == "de"
    packaged = here / ("_guide_de.md" if german else "_guide.md")  # in the wheel, else the repository
    print(
        (
            packaged if packaged.is_file() else here.parents[1] / ("docs/de/guide.md" if german else "docs/guide.md")
        ).read_text(encoding="utf-8"),
        end="",
    )
    return EXIT_OK


def cmd_docs(args) -> int:
    store = _store()
    if args.html or args.open:
        return _docs_page(store, Path(args.html) if args.html else None, args.open)
    from hih_core.docs import API_HINT, OVERVIEW_HINT, overview, read_overview, tree

    target = Path(args.output) if args.output else tree.default_target(store)
    if args.if_used and not tree.used(target):
        print(f"No generated files in {target}, nothing to do.")
        return EXIT_OK
    files = tree.build(store, target.resolve())
    diff = tree.compare(files, target) if args.check else tree.write(files, target)
    text = read_overview(store.root)
    if text is None:
        print(f"hih docs: {OVERVIEW_HINT}", file=sys.stderr)
    elif len(text.split()) > overview.MAX_WORDS:
        print("hih docs: overview.hih.md is long. What describes the code belongs into the code.", file=sys.stderr)
    if "openapi" not in store.config():
        print(f"hih docs: {API_HINT}", file=sys.stderr)
    counts = ", ".join(f"{len(names)} {what}" for what, names in diff.items())
    if not args.check:
        print(f"{len(files)} files in {target}: {counts}")
        return EXIT_OK
    if not any(diff.values()):
        print(f"{target} matches the code.")
        return EXIT_OK
    for what, names in diff.items():
        for name in names:
            print(f"{what}: {target / name}")
    print(f"{target} does not match the code ({counts}). Run `hih docs` and commit the result.", file=sys.stderr)
    return EXIT_FAIL


def _docs_page(store: Store, path: Path | None, show: bool) -> int:
    import webbrowser

    from hih_core.docs import page

    text, model = page.build(store)
    if path is None:
        path = build_dir(store.root / ".hih") / "docs.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    for note in model.notes:
        print(f"hih docs: {note}", file=sys.stderr)
    print(f"{len(model.entries)} places in the code, {len(model.adrs)} ADRs, {len(model.hihs)} HIHs → {path}")
    if show:
        webbrowser.open(path.resolve().as_uri())
    return EXIT_OK


def cmd_index(args) -> int:
    from hih_core import export
    from hih_core.store.remote import RemoteStore

    store = _store()
    doc = export.build(store, base=args.base)
    kind = f"Delta against {doc['base_commit'][:12]} ({len(doc['files'])} files)" if args.base else "Full export"
    summary = f"{kind}: {len(doc['records'])} annotations, {len(doc.get('adl', []))} ADRs, commit {doc['commit'][:12]}"
    if not args.push:
        print(summary)
        print("Nothing sent; use --push to send it to the server.")
        return EXIT_OK
    remote = store if store.mode == "server" else RemoteStore(store.root)
    result = remote.ingest(doc)
    print(summary)
    print(f"sent to {remote.server_url} (project {remote.project})")
    for k in ("ingest", "id", "records", "files", "adrs", "status"):
        if k in result:
            print(f"  {k}: {result[k]}")
    print("  specification: " + ("sent" if remote.push_docs(doc) else "not sent, this server cannot show it yet"))
    return EXIT_OK


def cmd_search(args) -> int:
    from hih_core import knowledge

    store = _store()
    result = knowledge.search(store, " ".join(args.text), mode=args.mode, key=args.key, limit=args.limit)
    for note in result.get("notes", []):
        print(f"hih search: {note}", file=sys.stderr)
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(knowledge.format_hits(result))
    return EXIT_OK


def cmd_conformance(args) -> int:
    from hih_core import conformance

    if args.path:
        root = Path(args.path)
    else:
        base = spec.repo_spec_dir()
        if base is None:
            print("hih conformance: cases not found; give the path to spec/conformance", file=sys.stderr)
            return EXIT_USAGE
        root = base / "conformance"
    results = conformance.run_all(root)
    failed = [r for r in results if not r.ok]
    for r in failed:
        print(f"FAILED {r.path.relative_to(root)}\n  expected: {r.expected}\n  got: {r.got}")
    kinds: dict[str, int] = {}
    for r in results:
        kinds[r.kind] = kinds.get(r.kind, 0) + 1
    summary = ", ".join(f"{k} {n}" for k, n in sorted(kinds.items()))
    passed = len(results) - len(failed)
    print(f"{passed}/{len(results)} conformance cases passed ({summary}), hih-spec {spec.SPEC_VERSION}")
    return EXIT_FAIL if failed else EXIT_OK


# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = Parser(
        prog="hih",
        description="HIH toolkit: hypotheses, messages, ADL and lint according to hih-spec "
        f"{spec.SPEC_VERSION}, local or with hih-server.",
    )
    p.add_argument("--version", action="version", version=f"hih-kit {__version__} (hih-spec {spec.SPEC_VERSION})")
    sub = p.add_subparsers(dest="command", required=True, parser_class=Parser)

    s = sub.add_parser("init", help="create a HIH project (.hih/, hih/)")
    s.add_argument("--name", help="project name (default: directory name)")
    s.add_argument("--level", type=int, default=1, choices=range(4), help="level 0–3 (default 1)")
    s.add_argument("--languages", help="languages, comma-separated, e.g. php,python")
    s.add_argument("--include", action="append", help="path pattern for lint, e.g. 'src/**' (repeatable)")
    s.add_argument("--exclude", action="append", help="path patterns to exclude (repeatable)")
    s.add_argument("--claude-md", action="store_true", help="add the HIH section to CLAUDE.md")
    s.add_argument(
        "--ci", action="store_true", help="create the GitLab CI include and CODEOWNERS for .hih/adl/ (HIH011)"
    )
    s.add_argument(
        "--server", metavar="URL", help="server mode: base URL of the hih-server, e.g. https://hih.example.com"
    )
    s.add_argument("--server-project", metavar="SLUG", help="project slug on the server, if different from --name")
    s.add_argument(
        "--adl-protection",
        choices=ADL_PROTECTION,
        help="agents and ADRs: propose = may change, status becomes proposed (default); locked = only `hih adr new`",
    )
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("new", help="create a new HIH in status draft")
    s.add_argument("--title")
    s.add_argument("--what", help="requirement: what")
    s.add_argument("--why", help="requirement: why")
    s.add_argument("--file", help="YAML with further sections (without id/status/version)")
    s.add_argument("--work-item", help="work item <system>:<key>, e.g. jira:SHOP-12; required in server mode (<key>)")
    s.add_argument("--base-commit", help="code state (default: current HEAD)")
    s.add_argument("--no-base-commit", action="store_true")
    s.add_argument("--actor", help="<kind>:<name>, e.g. requirements_agent:hih-requirements")
    s.set_defaults(func=cmd_new)

    s = sub.add_parser("show", help="show a HIH")
    s.add_argument("id")
    s.add_argument("--thread", action="store_true", help="with messages")
    s.add_argument("--format", choices=["yaml", "json"], default="yaml")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("update", help="change sections of a HIH in draft/in_review (version +1, null deletes)")
    s.add_argument("id")
    s.add_argument("--file", required=True)
    s.add_argument("--actor")
    s.set_defaults(func=cmd_update)

    s = sub.add_parser("validate", help="check HIHs, threads, ADL, lessons and configuration against the schemas")
    s.add_argument("ids", nargs="*")
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser("transition", help="status transition according to rules/status-machine.yaml")
    s.add_argument("id")
    s.add_argument("name", help="e.g. submit, verify, reject, accept, falsify, rework")
    s.add_argument("--actor")
    s.add_argument("--role", help="functional role (stakeholder, developer, architect, qa, requirements_engineer)")
    s.add_argument("--reason", help="reason; required for reject, falsify and rework, optional for verify and accept")
    s.add_argument("--note")
    s.set_defaults(func=cmd_transition)

    s = sub.add_parser("message", help="typed message to a HIH (rules/messages.yaml)")
    s.add_argument("id")
    s.add_argument("--file", required=True, help="message as YAML/JSON ('-' = stdin)")
    s.add_argument("--actor")
    s.add_argument("--role")
    s.add_argument("--revised", help="for hih_revision: revised HIH as YAML")
    s.set_defaults(func=cmd_message)

    s = sub.add_parser("lint", help="check @hih annotations (HIH001–HIH011)")
    s.add_argument("--files", nargs="+")
    s.add_argument("--diff", metavar="BASE", help="only files and lines that changed against BASE")
    s.add_argument("--hih", help="active HIH for HIH006/HIH007")
    s.add_argument("--format", choices=spec.lint_rules()["output"]["formats"], default="text")
    s.add_argument(
        "--hook", choices=["pre-tool", "post-edit", "stop"], help="Claude Code hook, reads the hook JSON from stdin"
    )
    s.set_defaults(func=cmd_lint)

    s = sub.add_parser("status", help="board view per phase")
    s.add_argument("--format", choices=["text", "json"], default="text")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("inbox", help="what waits for a human decision")
    s.add_argument("--all", metavar="DIRECTORY", help="all HIH projects under DIRECTORY")
    s.add_argument("--format", choices=["text", "json"], default="text")
    s.set_defaults(func=cmd_inbox)

    s = sub.add_parser("gui", help="interface in the browser (package hih-gui)", add_help=False)
    s.set_defaults(func=lambda args: run_gui([]))

    adr = sub.add_parser("adr", help="Architecture Decision Log").add_subparsers(
        dest="adr_command", required=True, parser_class=Parser
    )
    s = adr.add_parser("new", help="create a new ADR with the next number")
    s.add_argument("--title", required=True)
    s.add_argument("--slug")
    s.add_argument("--status", default="proposed", choices=["proposed", "accepted"])
    s.add_argument("--scope", help="comma-separated")
    s.add_argument("--supersedes", help="replaced ADRs, comma-separated")
    s.add_argument("--origin", help="lesson or HIH ID")
    s.add_argument("--body-file", help="Markdown text below the frontmatter ('-' = stdin)")
    s.set_defaults(func=cmd_adr_new)
    s = adr.add_parser("accept", help="accept ADRs (proposed → accepted); only for humans")
    s.add_argument("ids", nargs="+", metavar="ADR-ID", help="e.g. ADR-0014, several possible")
    s.set_defaults(func=cmd_adr_accept)
    s = adr.add_parser("revise", help="revise an accepted ADR; it stays in force until a human accepts the revision")
    s.add_argument("id", metavar="ADR-ID")
    s.set_defaults(func=cmd_adr_revise)
    s = adr.add_parser("reject", help="discard the revision of an ADR; only for humans")
    s.add_argument("id", metavar="ADR-ID")
    s.set_defaults(func=cmd_adr_reject)
    s = adr.add_parser("checked", help="accepted ADRs have been checked against existing code and HIHs")
    s.add_argument("ids", nargs="+", metavar="ADR-ID")
    s.set_defaults(func=cmd_adr_checked)

    lesson = sub.add_parser("lesson", help="lessons learned / AI error tickets").add_subparsers(
        dest="lesson_command", required=True, parser_class=Parser
    )
    s = lesson.add_parser("new", help="create a lesson from YAML (the ID is assigned)")
    s.add_argument("--file", required=True)
    s.set_defaults(func=cmd_lesson_new)

    s = sub.add_parser("login", help="log in to hih-server (paste the API key, checked through /me)")
    s.add_argument("--server", metavar="URL", help="default: server.url from .hih/config.yml")
    s.add_argument("--key-stdin", action="store_true", help="read the key from stdin instead of asking")
    s.set_defaults(func=cmd_login)

    s = sub.add_parser("logout", help="remove the saved API key")
    s.add_argument("--server", metavar="URL")
    s.set_defaults(func=cmd_logout)

    s = sub.add_parser("whoami", help="show actor, project and scopes of the API key")
    s.add_argument("--server", metavar="URL")
    s.add_argument("--format", choices=["text", "json"], default="text")
    s.set_defaults(func=cmd_whoami)

    s = sub.add_parser("export", help="annotation export with ADL (schema/annotation-export.schema.json)")
    s.add_argument("--json", action="store_true", help="print JSON (only format, default)")
    s.add_argument("--base", metavar="COMMIT", help="delta: only files changed since COMMIT")
    s.add_argument("--no-adl", action="store_true", help="do not export the ADL")
    s.add_argument("--output", "-o", help="write to a file instead of stdout")
    s.set_defaults(func=cmd_export)

    s = sub.add_parser("guide", help="how to write the specification of a project (Markdown)")
    s.add_argument("--lang", choices=("en", "de"), default="en", help="language (default: en)")
    s.set_defaults(func=cmd_guide)

    s = sub.add_parser("docs", help="build the readable specification from the code (Markdown, or an HTML page)")
    s.add_argument(
        "--output",
        "-o",
        metavar="DIRECTORY",
        help="directory for the Markdown files (default: `docs_folder` in .hih/config.yml, else hihSpec)",
    )
    s.add_argument("--if-used", action="store_true", help="do nothing if the directory has no generated files yet")
    kind = s.add_mutually_exclusive_group()
    kind.add_argument(
        "--check", action="store_true", help="write nothing, exit code 1 if the files do not match the code"
    )
    kind.add_argument("--html", metavar="FILE", help="one HTML page for reading instead, with ADRs, HIHs and search")
    kind.add_argument("--open", action="store_true", help="build the HTML page in .hih/build/ and open it")
    s.set_defaults(func=cmd_docs)

    s = sub.add_parser("index", help="build the export and send it to the server with --push (CI ingest)")
    s.add_argument("--push", action="store_true", help="send to POST /projects/{slug}/ingest")
    s.add_argument("--base", metavar="COMMIT", help="delta against COMMIT instead of a full export")
    s.set_defaults(func=cmd_index)

    s = sub.add_parser("search", help="search project knowledge (server index, or local full text)")
    s.add_argument("text", nargs="+")
    s.add_argument("--mode", choices=["fts", "semantic", "hybrid"], default="hybrid", help="server mode only")
    s.add_argument("--key", help="only annotations with this key, e.g. intent")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--format", choices=["text", "json"], default="text")
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("conformance", help="run the conformance cases of the spec")
    s.add_argument("path", nargs="?")
    s.set_defaults(func=cmd_conformance)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv[:1] == ["gui"]:
            return run_gui(argv[1:])
        args = build_parser().parse_args(argv)
        return args.func(args)
    except RuleError as e:
        print(f"rejected: {e}", file=sys.stderr)
        return EXIT_FAIL
    except StoreError as e:
        print(f"hih: {e}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
