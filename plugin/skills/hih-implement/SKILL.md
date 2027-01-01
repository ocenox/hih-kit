---
name: hih-implement
description: Phase 3 of the HIH – implements a HIH in status verified with the subagent hih-coding, including the expected @hih annotations, and reports the implementation with an implementation_report. Use for "implement the HIH", "/hih-implement <ID>".
---

# /hih-implement – Design and coding (phase 3)

The subagent **hih-coding** does the implementation. It gets the HIH as its only specification and never changes it. Documents the approved HIH refers to are covered by its approval, even if they still say "draft".


## Tools: MCP or CLI

If the plugin's MCP server `hih` is connected (tools `hih_get`, `hih_list`, `hih_update_section`, `hih_transition`, `hih_message`, `adl_query`, `lesson_create`, `knowledge_search`), use it. Otherwise use the CLI `hih`. Both work on the same store, local or with a server (`store` in `.hih/config.yml`).

| CLI | MCP |
|---|---|
| `hih show <ID> --thread` | `hih_get` with `thread: true` |
| `hih message <ID> --file …` | `hih_message` |
| search project knowledge | `knowledge_search` |
| read the ADL | `adl_query` |
| `hih lint --hih <ID>` | – (CLI only) |

In **server mode** (`store: server`) HIHs and lessons live only in hih-server; there is no `hih/<ID>/`. The server determines the actor from the API key (`hih whoami`); `--actor` and `actor` are not needed. Without a connection to the server no writing is possible. Pass on messages verbatim.

## Procedure

1. `hih show <ID> --thread`. Continue only with status `verified` and without `blocked: true`; otherwise name the status or the open question and stop.
2. **Does anything stand against the implementation?** The human may have approved without an agent (hih-gui, terminal). Check the HIH against the accepted ADRs, the existing code it touches, and other running HIHs. If something does, do not start: write a message `type: question` with the conflict, tell the human, and stop. The HIH is back with them.
3. Set the active HIH for the lint hook: `export HIH_ACTIVE=<ID>` in the session, or `active_hih: <ID>` in `.hih/config.yml`. If exactly one HIH is `verified`, lint finds it by itself.
4. How good annotations look is in `hih guide`, section 5. Hand over to **hih-coding** with the ID. It implements, tests and maintains the annotations:
   ```
   @hih intent: …      (in the doc comment of the language; Python: docstring section `HIH:`;
                        without a binding or under `sidecar.include`: in `<file>.hih.md`)
   @hih adr: ADR-0007
   @hih hih: <ID>
   ```
   The PostToolUse hook reports lint errors after every edit; the Stop hook blocks completion if there are errors.
5. It writes questions or deviations as a message, never as a change to the HIH. That a referenced document says "draft" is no reason for a question; a contradiction between a document and the HIH or an ADR is:
   ```
   hih message <ID> --file question.yaml --actor coding_agent:hih-coding      # type: question | deviation
   ```
   The HIH is then blocked until the requirements side answers (`/hih-require` or subagent hih-requirements with `type: answer`).
6. Before the handover: `hih lint --hih <ID>` must have no errors. If the API changed, generate the OpenAPI documents named under `openapi` in `.hih/config.yml` again. Then run `hih docs --if-used`: it updates the readable specification if the project keeps one. Commit the result together with the code and never edit these files by hand. Then report the implementation:
   ```yaml
   # report.yaml
   type: implementation_report
   body: What was implemented, tests
   report:
     commits: [<hash>]
     lint: {errors: 0, warnings: <n>}
     expected_annotations_done: [<target>, …]
     open_points: []
   ```
   ```
   hih message <ID> --file report.yaml --actor coding_agent:hih-coding
   ```
   The CLI checks `lint_clean` and open questions, and sets `implemented`.

## Limits

- No change to `hih/**/hih.yaml`. The accepted ADRs apply; if one does not fit, that is a `deviation`. A revision can be proposed (`hih adr revise`), but it applies only once a human has accepted it.
- Commits and the merge request refer to the HIH ID.
