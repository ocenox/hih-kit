---
name: hih-require
description: Phase 1 of the HIH – turns a requirement into a requirement HIH (draft) with EARS acceptance criteria, applied ADRs, falsification criteria and expected annotations. Use for "new requirement", "create a HIH", "/hih-require <requirement>".
---

# /hih-require – Create a requirement HIH (phase 1)

The subagent **hih-requirements** does the work. You collect the task, call it and run the CLI steps. Whether a HIH is complete enough is decided by the CLI (guards from `rules/status-machine.yaml`), not by you.


## Tools: MCP or CLI

If the plugin's MCP server `hih` is connected (tools `hih_get`, `hih_list`, `hih_update_section`, `hih_transition`, `hih_message`, `adl_query`, `lesson_create`, `knowledge_search`), use it. Otherwise use the CLI `hih`. Both work on the same store, local or with a server (`store` in `.hih/config.yml`).

| CLI | MCP |
|---|---|
| `hih new … --work-item …` | – (CLI only) |
| `hih show <ID>` | `hih_get` |
| `hih update <ID> --file …` | `hih_update_section` |
| `hih transition <ID> submit` | `hih_transition` |
| read the ADL | `adl_query` |
| search project knowledge | `knowledge_search` |

In **server mode** (`store: server`) HIHs and lessons live only in hih-server; there is no `hih/<ID>/`. The server determines the actor from the API key (`hih whoami`); `--actor` and `actor` are not needed. Without a connection to the server no writing is possible. Pass on messages verbatim.

## Procedure

1. Clarify with the human the work item (ticket, e.g. `gitlab:#15`) and the core of the requirement.
2. Create the HIH:
   ```
   hih new --title "<title>" --what "<what>" --why "<why>" --work-item <system>:<key> --actor requirements_agent:hih-requirements
   ```
   The output is the random ID (`HIH-xxxxxx`). It is never rewritten.
   In server mode `--work-item <key>` is required (key of the work item on the server, e.g. `23`); the server checks the overlap with other active HIHs and sets `covered_items`.
3. Hand over to the subagent **hih-requirements** with the ID and the task. It
   - reads the ADL (`.hih/adl/`) and the project knowledge in the code (`@hih` annotations via grep),
   - asks questions about ambiguities instead of silently assuming,
   - completes the HIH (locally `hih/<ID>/hih.yaml`, in server mode through `hih_update_section` or `hih update <ID> --file sections.yaml`): acceptance criteria (EARS), applied ADRs with reasons, context, implementation guidance with boundaries, assumptions, open questions, falsification criteria and `expected_annotations`,
   - lists the relevant ADRs in `applied_decisions` if the analysis found any (also `proposed` ones; the list is information and blocks nothing) and to other documents in `knowledge_context`.
   An open question asks about undecided content, never whether an ADR is accepted or a referenced document is approved: ADRs are decided at the ADR, and the approval of the HIH covers the documents it refers to.
4. Check the result: `hih validate <ID>`. If there are errors, back to the subagent.
5. Release the finished draft for review yourself. This is your signal "ready for the human", not a decision, so do not ask for it and do not leave a finished HIH in `draft`. Open questions do not prevent it. Keep `draft` only while you are still working on the HIH or the human wants to go on drafting:
   ```
   hih transition <ID> submit --actor requirements_agent:hih-requirements
   ```
   If ADRs are still `proposed`, name them once with the command `hih adr accept <ADR-ID> …`. They do not block the HIH.
   If the CLI rejects it (e.g. `guard_failed: acceptance_criteria_present`), pass on the message verbatim and have it improved.
6. Show the human the HIH (`hih show <ID>`) with its open questions, and name the next step: answer them, then approve (`/hih-verify <ID>` or hih-gui).

## Limits

- No code, no tests, no changes outside `hih/**`. ADRs are only read; they are created in a separate process outside the HIH (`/hih-decide`), and humans accept them.
- Never change `status`, `version`, `status_log` and `thread.yaml` by hand; the CLI does that.
