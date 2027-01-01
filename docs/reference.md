# hih-kit reference

German: [de/reference.md](de/reference.md). Start with the [README](../README.md) and the [guide](guide.md).

Method, formats and rules are in [hih-spec](https://github.com/ocenox/hih-spec), included as the submodule `spec/`. The kit only implements them: schemas and rules (`spec/schema`, `spec/rules`) are read at runtime.

## Status

**hih-kit 0.13 fulfills hih-spec 0.7.14**, all 159 conformance cases (schema, transition, message, work_item, annotation, lint). Per project the kit works in **local mode** (files in the repo) or in **server mode** against hih-server (REST API `/api/v1`). In addition there are the local MCP server `hih-mcp`, a GitLab CI template and the protection of the ADL (hih-spec 0.6, "ADL as guardrail"): lint rule HIH011 in the merge request, and hooks that let agents only propose ADRs but never accept them (strict mode per project with `adl_protection`, see "ADRs and agents"). Tree-sitter index, the status gate (no implementation without `verified`) and OIDC follow later.

## Installation

Python 3.12 or later. To use it in a project:

```
python3 -m venv .venv
.venv/bin/pip install "hih-kit[mcp] @ git+https://github.com/ocenox/hih-kit.git"
.venv/bin/hih --version
```

The packages are not on PyPI, so a plain `pip install hih-kit` does not work. To develop the kit itself:

```
git clone --recurse-submodules https://github.com/ocenox/hih-kit.git    # or: git submodule update --init
cd hih-kit
python3 -m venv .venv
.venv/bin/pip install -e '.[dev,mcp]'      # without the MCP server: '.[dev]'
.venv/bin/hih --version
```

Runtime dependencies: `jsonschema`, `pyyaml`, `markdown-it-py`, `tree-sitter` with the grammars of the languages; the REST client uses only the standard library (`urllib`). The extra `[mcp]` brings the official MCP SDK (`mcp` 2.x) for `hih-mcp`. In the wheel, schemas and rules are under `hih_core/_spec/`; the conformance cases exist only in the repo.

## CLI

All commands work in the nearest directory with `.hih/` (upwards from the current directory), local or with a server depending on `store` in `.hih/config.yml`. In local mode actors are given as `<kind>:<name>` (`human:petra.po`, `requirements_agent:hih-requirements`, `coding_agent:hih-coding`), or through `HIH_ACTOR`. In server mode the server determines the actor from the API key; `--actor` and `--role` have no effect there.

| Command | Purpose |
|---|---|
| `hih init [--name] [--level 0-3] [--languages php,python] [--include 'src/**'] [--claude-md] [--ci] [--adl-protection propose\|locked] [--server URL [--server-project SLUG]]` | create `.hih/` (ADL, lessons, `config.yml`, `knowledge/config.yml`) and `hih/`; with `--server` server mode (no `hih/`); with `--ci` `.gitlab-ci.yml` (include of `ci/hih.gitlab-ci.yml`) and `.gitlab/CODEOWNERS` (`/.hih/adl/`, from `ci/CODEOWNERS.example`), existing files stay unchanged |
| `hih new --title … --what … --why … [--file sections.yaml] [--work-item gitlab:#12] --actor …` | new HIH (`draft`) with a random ID, `base_commit` = current HEAD; in server mode `--work-item <key>` is required |
| `hih show <ID> [--thread] [--format yaml\|json]` | show a HIH and its messages |
| `hih update <ID> --file sections.yaml --actor …` | change sections in `draft`/`in_review` (version +1, `null` deletes) |
| `hih validate [<ID> …]` | check HIHs, threads, ADRs, lessons and configuration against the schemas |
| `hih transition <ID> <name> --actor … [--role …] [--reason …]` | transition according to `rules/status-machine.yaml`; approval decisions (`verify`, `reject`, `accept`, `falsify`, `rework`) are recorded as a message `verification_result`; `--reason` is required for `reject`, `falsify` and `rework`, optional for `verify` and `accept` |
| `hih message <ID> --file message.yaml [--actor …] [--revised hih.yaml]` | typed message according to `rules/messages.yaml` (`question`, `answer`, `deviation`, `hih_revision`, `implementation_report`, `verification_result`, `comment`); the CLI fills in `id`, `hih`, `hih_version`, `created_at` |
| `hih lint [--files …] [--diff <base>] [--hih <ID>] [--format text\|json\|codeclimate]` | rules HIH001–HIH011 (HIH007 and HIH011 only with `--diff`) |
| `hih lint --hook pre-tool\|post-edit\|stop` | hook mode for Claude Code (reads the hook JSON from stdin) |
| `hih status [--format json]` | board per phase, lessons, ADL |
| `hih inbox [--all <directory>] [--format json]` | what waits for a human decision: proposed ADRs (first those a HIH refers to), open questions, questions from the implementation, approvals and acceptances, each with the next command; `--all` for all projects under a directory |
| `hih gui […]` | the same list as an interface in the browser, to view, edit and decide; separate package [hih-gui](https://github.com/ocenox/hih-gui) |
| `hih adr new --title … [--scope …] [--supersedes ADR-0003] [--origin LL-…]` | ADR with the next number (`proposed`) |
| `hih adr accept <ADR-ID> …` | accept one or more ADRs (`proposed` → `accepted`), all or none; only for humans, the hook denies the command to agents |
| `hih adr revise <ADR-ID>` | revise an accepted ADR: creates a copy in `.hih/adr-revisions/`; the accepted version stays in force until a human accepts the new one |
| `hih adr reject <ADR-ID>` | discard a revision, the accepted version stays; only for humans |
| `hih adr checked <ADR-ID> …` | accepted ADRs have been checked against existing code and HIHs |
| `hih lesson new --file lesson.yaml` | create a lesson with a random ID |
| `hih login [--server URL] [--key-stdin]` | paste an API key, check it through `GET /me` and save it |
| `hih logout [--server URL]`, `hih whoami [--format json]` | remove the key; show actor, project and scopes (key only masked) |
| `hih export --json [--base <commit>] [--no-adl] [-o file]` | annotation export with ADL according to `annotation-export.schema.json`; with `--base` a delta (`base_commit`, `files`) |
| `hih guide [--lang de]` | print the guide: what the specification consists of, inline or Markdown, good annotations, setup |
| `hih docs [-o <directory>]` | write the specification that lives in the code as Markdown to `docs_folder` (`.hih/config.yml`, default `hihSpec`), for the repository (see "Readable specification") |
| `hih docs --check` | write nothing; exit code `1` if the files do not match the code; with `--if-used` nothing happens in projects that do not keep them |
| `hih docs --open`, `hih docs --html <file>` | the same as one HTML page for reading, with ADRs, HIHs, gaps and search |
| `hih index [--push] [--base <commit>]` | build the export; with `--push` send it to the server, together with the readable specification |
| `hih search <text> [--mode fts\|semantic\|hybrid] [--key intent] [--limit n] [--format json]` | search project knowledge: server index plus locally changed files, locally full text |
| `hih conformance [path]` | run the conformance cases of the spec |

Exit codes: `0` ok, `1` rejected by the rules (also `state_not_editable`, `invalid_document` and in server mode 403/409/422) or lint errors or invalid files, `2` hook mode with lint errors, `3` usage, configuration, login or connection error.

One pass:

```
hih init --name shop --level 2 --languages python --include 'src/**'
ID=$(hih new --title "Tiered discount" --what "…" --why "…" --actor requirements_agent:hih-requirements)
# the Requirements Agent completes hih/$ID/hih.yaml (acceptance and falsification criteria, ADRs, expected annotations)
hih transition $ID submit --actor requirements_agent:hih-requirements
hih transition $ID verify --actor human:petra.po --role stakeholder
hih message $ID --file report.yaml --actor coding_agent:hih-coding     # type: implementation_report
hih transition $ID accept --actor human:arch.anton --role architect
```

### Readable specification

**How to write and set it up: [guide.md](guide.md)**, in every project with `hih guide` (German: `--lang de`).

The permanent specification is the code with its annotations plus the ADL. `hih docs` makes it readable, in two forms:

- **Markdown** belongs in the repository, in the folder `docs_folder` from `.hih/config.yml` (default `hihSpec`), so that `git diff` shows how the specification changes. `README.md` begins with `overview.hih.md` (general description, placeholders filled from the code) and lists all parts, `rules.md` all invariants and boundaries, `decisions.md` where the code refers to each ADR and HIH, and `code/` has one file per source file. The same code always gives the same text: no time, commit, line number or status. Files of deleted sources disappear with the next run; files that `hih docs` did not create are neither changed nor deleted, so the folder can also hold texts of your own. `hih docs --check` is meant for CI and check scripts.
- **HTML** (`--open`, `--html`) is one file without a server or network access, for reading and searching. It also contains the text of the ADRs and HIHs, links to the lines in GitLab or GitHub, and gaps: accepted ADRs without a place in the code, expected annotations that are missing, unknown IDs. `--open` writes it to `.hih/build/`, which Git ignores.

Both contain the annotated symbols with the comment text around the `@hih` lines. From sidecar files (`<file>.hih.md`) the whole text is taken over. Code without annotations does not appear.

**API:** Every project with an API must have an OpenAPI document (hih-spec 0.7.6). Documents (3.0 or 3.1, JSON or YAML) named under `openapi` in `.hih/config.yml` become the section "API". The project generates them from its code; `hih docs` only reads them. The Markdown links to them, the HTML page shows operations, parameters, input, answers and types.

### Lint

- Inputs: `.hih/knowledge/config.yml` (level, languages, paths, `required`), ADL from `.hih/adl/`, known HIHs from `hih/`.
- **Active HIH** for HIH006/HIH007: `--hih` > environment variable `HIH_ACTIVE` > `active_hih` in `.hih/config.yml` > the only HIH in status `verified`.
- Parsers: all languages through Tree-sitter, fault-tolerant, without regex and without a foreign runtime. With symbol names according to hih-spec: PHP, TypeScript/JavaScript (also TSX/JSX), Python, Java, C# (`///` with `<hih key>` or a canonical line), C, C++, Go, Rust, Bash, SQL (also dialects, through the token sequence `CREATE … <name>`), HCL/Terraform (addresses such as `aws_s3_bucket.logs`). File level only: HTML, CSS, Markdown, YAML.
- Sidecar file `<file>.hih.md` (Markdown, `@hih` lines, sections `## <kind>: <symbol>`): for files without a binding (Prolog, COBOL, JSON …) and for files under `sidecar.include` in `.hih/knowledge/config.yml` (legacy, generated, third-party code). For languages with a grammar, lint checks the symbols against the source file; HIH010 reports knowledge in the wrong place.
- HIH011 (since hih-spec 0.6): if the diff (`--diff <base>`, also deleted files) changes `.hih/adl/` and other files at the same time, there is an error in line 1 per changed ADL file. A diff only under `.hih/adl/` (separate ADR MR) is allowed.
- Rules without a required input (`needs`) are skipped and named in the report under `skipped_rules`.
- CI (GitLab Code Quality): `hih lint --diff origin/main --format codeclimate > gl-code-quality-report.json`, ready as a template in `ci/hih.gitlab-ci.yml` (see below).
- In server mode the HIH list comes from the server. If the server is not reachable, `hih lint` says so on stderr and skips HIH004, HIH006 and HIH007 (`skipped_rules`).

## Server mode

A project works either locally or with hih-server, never mixed (hih-spec 0.3, `schema/project-config.schema.json`):

```yaml
# .hih/config.yml
spec: '0.7'
project: greenfield-todo
store: server
server:
  url: https://hih.example.com     # without /api/v1
  project: greenfield-todo           # optional, default: project
```

Set up and log in:

```
hih init --name greenfield-todo --level 2 --languages python --include 'src/**' --server https://hih.example.com
hih login            # paste the API key from the server (create it there), hidden input
hih whoami           # actor (e.g. coding_agent:…), project, scopes
hih new --title … --what … --why … --work-item 23
```

- HIHs, messages and lessons live only on the server; ADL (`.hih/adl/`) and knowledge configuration stay in Git, `hih adr new` writes locally.
- No local copy, no write cache: without a connection every write fails with "Server … not reachable".
- **Access:** `HIH_API_KEY` from the environment takes precedence, otherwise `~/.config/hih/credentials.yaml` (or `$XDG_CONFIG_HOME/hih/`), mode 0600, per server URL. The key is never in `.hih/config.yml` and is never printed (`whoami` shows only the first six characters).
- The server determines the actor from the key and enforces the separation of powers: a coding agent key cannot change a HIH and cannot approve anything.

### API contract the kit expects

Base `<server.url>/api/v1`, `Authorization: Bearer <key>`, JSON. Responses may be wrapped in `{"data": …}`; a HIH may come as a document or as `{"document": …}`.

| Call | Kit command | Expectation |
|---|---|---|
| `GET /me` | `login`, `whoami`, default author | `{actor: {kind, name, role?}, project: {slug}?, scopes: [...], key?: {name, expires_at}}` |
| `GET /projects/{slug}/hihs?status=` | `status`, `lint`, `hih_list` | list of HIH documents |
| `POST /projects/{slug}/work-items/{key}/hih` | `new` | body `{title, requirement: {what, why}, base_commit?, …sections}`; response HIH, `ETag` |
| `GET /hihs/{id}` | `show`, before every write | HIH document, `ETag: "v<version>"` |
| `PATCH /hihs/{id}` | `update`, `hih_update_section` | body `{sections: {…}}` (`null` removes), `If-Match: "v<version>"` |
| `POST /hihs/{id}/transitions/{name}` | `transition` | body `{reason?, note?}`, `If-Match`; response `{transition, from, to, version, message?}` or HIH. The server creates approval decisions (`verify`, `reject`, `accept`, `falsify`, `rework`) as a `verification_result`; `reason` is left out if none was given |
| `GET\|POST /hihs/{id}/messages` | `show --thread`, `message` | message without `id`/`created_at`, with `hih_version`; `hih_revision` with `revision.content`; `If-Match`. Response `{accepted, transition, status_after, blocked_after, version_after, message: {id}}` or HIH |
| `GET\|POST /projects/{slug}/lessons` | `status`, `lesson new` | lesson without `id`; response lesson with `id` |
| `GET /projects/{slug}/adrs` | `adl_query` without a local ADL | list of `{frontmatter, body?, path?}` or ADR frontmatter |
| `POST /projects/{slug}/ingest` | `index --push` | body = annotation export |
| `PUT /projects/{slug}/docs` | `index --push` | `{repository, branch, commit, html}`: the page of `hih docs --html`; with `store: server` without HIHs, their IDs lead to the server |
| `POST /projects/{slug}/adrs/{key}/checked` | `adr checked` | ADR accepted on the server has been checked |
| `GET /projects/{slug}/search?q=&mode=&key=&limit=` | `search`, `knowledge_search` | list of hits with `key, value, note?, file, line, symbol?, target_kind, score` (or `target`) |

Errors: `{error, guard?, conflicting_hih?, message, details?}`. 422 (rule violation), 409 (`stale_version`) and 403 (policy or scope, without a code as `forbidden`) become "rejected: …" with exit code 1; 401 (invalid key), 404, 412 without a code (`If-Match` is missing or wrong) and connection errors become exit code 3.

## MCP server `hih-mcp`

Local MCP server over stdio (extra `[mcp]`), the same store as the CLI: locally the files, in server mode a proxy to hih-server with the user's key. Project directory: `HIH_PROJECT_DIR`, otherwise `CLAUDE_PROJECT_DIR`, otherwise the working directory.

| Tool | Purpose |
|---|---|
| `hih_get(id, thread?)`, `hih_list(status?)` | read HIHs, list them |
| `hih_update_section(id, sections, actor?)` | replace sections in `draft`/`in_review` |
| `hih_transition(id, name, reason?, note?, actor?, role?)` | status transition; `reason` required for `reject`, `falsify` and `rework` |
| `hih_message(id, message, actor?, role?)` | typed message, `hih_revision` with `revision.content` |
| `adl_query(text?, status?, id?)` | search ADRs or read one ADR with its text |
| `lesson_create(lesson)` | create a lesson |
| `knowledge_search(query, mode?, key?, limit?)` | search project knowledge; in server mode with the files changed locally against the default branch |

Only local mode needs `actor` (or `HIH_ACTOR`). Manual start: `.venv/bin/hih-mcp`.

## CI template (GitLab)

Include `ci/hih.gitlab-ci.yml`:

```yaml
include:
  - remote: https://raw.githubusercontent.com/ocenox/hih-kit/main/ci/hih.gitlab-ci.yml
```

- `hih-lint`: in merge requests `hih lint --diff origin/<target branch>`, otherwise the whole project; report `gl-code-quality-report.json` as a Code Quality artifact.
- `hih-docs`: `hih docs --check --if-used`, so only in projects that keep the generated specification.
- `hih-index`: only on the default branch, `hih index --push` with the CI variable `HIH_API_KEY` (key with scope `ingest`, masked and protected). Server and project come from `.hih/config.yml` (`server.url`), also with `store: local`.
- Variables: `HIH_KIT_PIP` (pip source, default: `git+https://github.com/ocenox/hih-kit.git@main`), `HIH_PROJECT_DIR`, `HIH_LINT_ARGS`, `HIH_INDEX_ARGS` (e.g. `--base $CI_COMMIT_BEFORE_SHA` for a delta). Runner tags come from `default: tags:` of your own file.

**GitHub Actions:** there is no template yet. These steps are enough (`fetch-depth: 0` for the diff):

```yaml
- uses: actions/checkout@v4
  with: { fetch-depth: 0 }
- uses: actions/setup-python@v5
  with: { python-version: "3.12" }
- run: pip install "hih-kit @ git+https://github.com/ocenox/hih-kit.git"
- run: hih lint
- run: hih docs --check --if-used
```

## Claude Code plugin

```
/plugin marketplace add ocenox/hih-kit
/plugin install hih@hih-kit
```

Contents (`plugin/`):

- Skills, called with the plugin name in front (`/hih:hih-require`): `/hih-init`, `/hih-require`, `/hih-verify`, `/hih-implement`, `/hih-accept`, `/hih-learn`, `/hih-decide`, `/hih-status`. They use the MCP tools if the MCP server `hih` is connected, otherwise the CLI; approvals in phase 2 and 4 only after explicit confirmation by a human.
- MCP server `hih` (`.mcp.json` → `bin/hih-mcp`). The wrapper looks for `hih-mcp` like `bin/hih-hook` (`$HIH_VENV`, `.venv` in the project, `PATH`). If the program or the extra `[mcp]` is missing, it prints a note on stderr and ends with exit code 3; the skills then work with the CLI.
- Subagents `hih-requirements` (Read, Grep, Glob, Write, Edit; writes only `hih/**`, only reads ADRs) and `hih-coding` (never changes the HIH, communicates through messages). The other write limits (e.g. `hih/**/hih.yaml` for the Coding Agent) are only in the prompt.
- Hooks: PreToolUse (`Edit|Write|MultiEdit|NotebookEdit|Bash`) protects the ADL, see "ADRs and agents". PostToolUse (`Edit|Write|MultiEdit`) lints the changed file or validates changed HIH files and sets changed ADRs to `proposed`; Stop lints the diff against `HEAD` (without Git the whole project). On errors the hook blocks with `{"decision": "block", "reason": …}`.
- `bin/hih-hook` looks for the CLI in `$HIH_VENV/bin/hih`, then `.venv/bin/hih` in the project, then in `PATH`. If it is missing, there is only a note and the agent is not blocked (the ADL protection is then missing too; HIH011 still works). For projects without their own installation: `export HIH_VENV=/path/to/.venv`.

### ADRs and agents

Agents may propose new ADRs and revisions of accepted ones at any time; only a human accepts them (hih-spec `docs/annotations.md` §8.7). An accepted ADR is not edited directly: `hih adr revise <ADR-ID>` creates a copy in `.hih/adr-revisions/`, and **the accepted version stays in force until a human accepts the revision.** If they reject it, nothing changes.

How strict the project is, is set in `.hih/config.yml`:

```yaml
adl_protection: locked   # propose (default if the field is missing) | locked
```

| Access by the agent | `propose` | `locked` |
|---|---|---|
| create or change a proposed ADR with Edit/Write | allowed | denied |
| edit an accepted ADR directly | denied, use `hih adr revise` | denied, use `hih adr revise` |
| `hih adr new`, `hih adr revise` | allowed | allowed |
| set `accepted`, `hih adr accept`, `hih adr reject` | denied | denied |
| Bash command that names `.hih/adl` | only single read commands, `git add`, `git commit` | only single read commands |
| turn `locked` off again | – | denied |

- **HIHs and ADRs do not block each other.** Both can be created at any time. `applied_decisions` lists the relevant ADRs if the analysis found any; the list is information, not a condition. Whether an ADR is accepted is decided only at the ADR (`hih adr accept`, hih-gui), never as an open question in a HIH.
- **After an ADR was accepted,** an agent checks whether existing code or HIHs violate it (`/hih-decide check <ADR-ID>`). `hih adr accept` and `hih inbox` name the ADRs still to be checked, and the Stop hook asks the agent once. Code that violates it is reported; affected HIHs go back to the human. `hih adr checked <ADR-ID>` ends the check. The note is local (`.hih/build/`, ignored by Git).
- **When a HIH is approved,** `/hih-verify` checks whether anything stands against the implementation, and `/hih-implement` checks it again before it starts. If so, the HIH goes back to the human with a question.
- **The approval of a HIH covers the documents it refers to** (`knowledge_context`, paths in `implementation`), even if a document itself still says "draft". `/hih-verify` lists them before the decision. An open question is right only for content that is really undecided.
- **An unreadable configuration or an unknown value** counts as `locked`.
- **Limits:** the hook does not catch commands that reach the ADL without naming the path (`cd .hih && …`). In the merge request, HIH011 reports changes to ADRs next to other code.

## Example

`examples/greenfield-todo/`: small Python todo service with an ADL (three ADRs, one replaced), a falsified HIH with the lesson that led to ADR-0002, and the successor HIH that applies it and was confirmed.

```
cd examples/greenfield-todo
../../.venv/bin/hih status
../../.venv/bin/hih lint --hih HIH-119ha0
```

## Tests

```
.venv/bin/pytest -q              # conformance cases of the spec, CLI, store, lint, hooks, server mode (stub server), MCP
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/hih conformance        # only the spec cases, with a summary
```
