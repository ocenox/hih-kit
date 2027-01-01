---
name: hih-learn
description: Learning loop of the HIH – after a falsified HIH or an AI error, records a lesson (AI error ticket according to ch. 5.34) under .hih/lessons/ and derives a new or revised ADR from it. Use for "lesson learned", "AI error ticket", "/hih-learn <ID>".
---

# /hih-learn – Lesson and ADR (learning loop)

What was learned does not go into the completed HIH, but is recorded as a lesson and, where needed, as an ADR in the ADL.


## Tools: MCP or CLI

If the plugin's MCP server `hih` is connected (tools `hih_get`, `hih_list`, `hih_update_section`, `hih_transition`, `hih_message`, `adl_query`, `lesson_create`, `knowledge_search`), use it. Otherwise use the CLI `hih`. Both work on the same store, local or with a server (`store` in `.hih/config.yml`).

| CLI | MCP |
|---|---|
| `hih show <ID> --thread` | `hih_get` with `thread: true` |
| `hih lesson new --file …` | `lesson_create` |
| read the ADL | `adl_query` |

In **server mode** (`store: server`) HIHs and lessons live only in hih-server; there is no `hih/<ID>/`. The server determines the actor from the API key (`hih whoami`); `--actor` and `actor` are not needed. Without a connection to the server no writing is possible. Pass on messages verbatim.

## Procedure

1. Read the HIH and the thread (`hih show <ID> --thread`), especially the `verification_result` from phase 4.
2. Work out the fields according to `schema/lesson.schema.json` with the human:
   - `observation` (what exactly went wrong, with references),
   - `mechanism.kind` (attention_distribution, stochastic_sampling, assumption_propagation, training_bias, existing_code_dominance or own_class with `class_name`),
   - `root_cause` (category and root cause hypothesis),
   - `conflict_with` (instruction, adl_decision with `conflicting_adr`, none),
   - `affected_agent` and matching `affected_source`,
   - `correction`, `check_sprint`, `origin_hih: <ID>`.
3. Write it as a YAML file and create it:
   ```
   hih lesson new --file lesson.yaml
   ```
   The CLI assigns the ID (`LL-xxxxxx`) and checks the schema. Pass on messages verbatim.
4. If the cause lies in an architecture decision, tell the human. If they decide on a new or changed ADR, you record it with `/hih-decide` as a proposal (`--origin <LL-ID>`), and the human accepts it; then enter `resulting_adr` in the lesson and set `status: addressed` (with `check_sprint`).
5. `hih validate` and `hih status`.
