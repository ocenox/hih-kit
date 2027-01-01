---
name: hih-status
description: Shows the HIH board – all HIHs per phase (Requirement, HIH verification, Design & coding, Implementation verification, Released), questions, lessons and ADL. Use for "status", "board", "which HIHs are open", "/hih-status".
---

# /hih-status – Board view

1. Run `hih status` (for further processing `hih status --format json`).
2. Summarize the output briefly: what is waiting for a human (ADRs with status `proposed`, phase 2 and 4), what is blocked (question), what is being implemented right now.
3. If needed, details with `hih show <ID> --thread` and the lint state with `hih lint`.
4. Name the next steps: first `hih adr accept <ADR-ID> …` for proposed ADRs (the human runs it), the check of newly accepted ADRs (`/hih-decide check`), then `/hih-verify` for `in_review`, `/hih-implement` for `verified`, `/hih-accept` for `implemented`, `/hih-learn` for `falsified` without a lesson.

Read only; do not run transitions.

If the human asks what is waiting for them: `hih inbox` (all projects: `hih inbox --all <directory>`).

## Tools: MCP or CLI

If the plugin's MCP server `hih` is connected (tools `hih_get`, `hih_list`, `hih_update_section`, `hih_transition`, `hih_message`, `adl_query`, `lesson_create`, `knowledge_search`), use it. Otherwise use the CLI `hih`. Both work on the same store, local or with a server (`store` in `.hih/config.yml`).

| CLI | MCP |
|---|---|
| `hih status` | `hih_list` |
| `hih show <ID> --thread` | `hih_get` with `thread: true` |

In **server mode** (`store: server`) HIHs and lessons live only in hih-server; there is no `hih/<ID>/`. The server determines the actor from the API key (`hih whoami`); `--actor` and `actor` are not needed. Without a connection to the server no writing is possible. Pass on messages verbatim.
