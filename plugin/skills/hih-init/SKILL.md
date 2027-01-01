---
name: hih-init
description: Sets up a project for the Hybrid Implementation Hypothesis (HIH) – creates .hih/ (ADL, lessons, knowledge configuration) and hih/ and extends CLAUDE.md. Use when a repo is to introduce HIH or `hih` reports "No HIH project found".
---

# /hih-init – Set up a project

You set up the project. Rules, formats and checks come from the CLI `hih` (hih-spec); you do not invent your own.


## Tools: MCP or CLI

If the plugin's MCP server `hih` is connected (tools `hih_get`, `hih_list`, `hih_update_section`, `hih_transition`, `hih_message`, `adl_query`, `lesson_create`, `knowledge_search`), use it. Otherwise use the CLI `hih`. Both work on the same store, local or with a server (`store` in `.hih/config.yml`).

| CLI | MCP |
|---|---|
| `hih init …`, `hih guide`, `hih docs` | – (CLI only) |
| `hih login`, `hih whoami` | – (CLI only) |

In **server mode** (`store: server`) HIHs and lessons live only in hih-server; there is no `hih/<ID>/`. The server determines the actor from the API key (`hih whoami`); `--actor` and `actor` are not needed. Without a connection to the server no writing is possible. Pass on messages verbatim.

## Procedure

1. Check that the CLI is available: `hih --version` (or `.venv/bin/hih --version`). If it is missing, name the installation steps from the README of hih-kit and stop.
2. Ask the human briefly for:
   - project name (default: directory name),
   - languages in the code (e.g. `php,typescript,python`; files of other languages use `<file>.hih.md`),
   - paths for lint (e.g. `src/**`),
   - level 0–3. Recommendation: 0 for existing code, 1 to start with an ADL, 2 for regular operation.
3. Run:
   ```
   hih init --name <name> --languages <list> --include '<pattern>' --level <n> --claude-md
   ```
   `--claude-md` adds the annotation rules to CLAUDE.md (enforcement level 2). If the project uses GitLab, also `--ci`: creates `.gitlab-ci.yml` with the include of the kit template (lint with HIH011 in the merge request) and `.gitlab/CODEOWNERS` for `/.hih/adl/`; existing files stay unchanged, and the output names what has to be added. A human sets up the protected default branch in GitLab.

   Agents may change ADRs; the status then becomes `proposed`. If the human wants this stricter, also `--adl-protection locked`: then only humans change existing ADRs. In an existing project this is `adl_protection: locked` in `.hih/config.yml`; only a human can turn it off.

   If the team works with hih-server, also `--server <url> [--server-project <slug>]` (e.g. `https://hih.example.com`). Then `store: server`: HIHs and lessons live only on the server, ADL and knowledge configuration stay in the repo. After that the human logs in personally: `hih login` (paste the API key from the server), and checks with `hih whoami`. You never take the key and never print it.
4. Brownfield: read the README and existing architecture documents and name to the human the decisions already documented there, as candidates for the ADL. The human decides which of them apply; they are recorded with `/hih-decide`. ADRs are accepted (`accepted`) by a human with `hih adr accept`, not by you.
5. Readable specification: read `hih guide`, sections 3, 6 and 7. Ask the human in a few sentences what the product is, for whom, and what it deliberately does not do, and write `overview.hih.md` from the answer; do not invent anything. Ask the human for the folder (`docs_folder`, default `hihSpec`) and whether the project has an API. Enter both in `.hih/config.yml` (no API: `openapi: []`). An OpenAPI document is mandatory for every API and is generated from the code with an existing generator, never written by hand. If the project has a check script, propose adding `hih docs --check`.
6. Finish: `hih validate` and `hih status`; show the result.

## Limits

- No code changes.
- The mode applies per project (`store: local` or `server`), never mixed. A human decides on a switch.
