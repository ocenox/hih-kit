---
name: hih-accept
description: Phase 4 of the HIH – checks the implementation of a HIH in status implemented against its acceptance and falsification criteria and records a human's decision (confirmed, falsified or rework). Use for "accept the implementation", "/hih-accept <ID>".
---

# /hih-accept – Verification of the implementation (phase 4)

The second verification step checks the result against the hypothesis. **Only a human may decide.**


## Tools: MCP or CLI

If the plugin's MCP server `hih` is connected (tools `hih_get`, `hih_list`, `hih_update_section`, `hih_transition`, `hih_message`, `adl_query`, `lesson_create`, `knowledge_search`), use it. Otherwise use the CLI `hih`. Both work on the same store, local or with a server (`store` in `.hih/config.yml`).

| CLI | MCP |
|---|---|
| `hih show <ID> --thread` | `hih_get` with `thread: true` |
| `hih transition <ID> accept\|falsify\|rework [--reason …]` | `hih_transition` (`reason` required for `falsify` and `rework`) |
| `hih message <ID> --file result.yaml` | `hih_message` |

In **server mode** (`store: server`) HIHs and lessons live only in hih-server; there is no `hih/<ID>/`. The server determines the actor from the API key (`hih whoami`); `--actor` and `actor` are not needed. Without a connection to the server no writing is possible. Pass on messages verbatim.

## Procedure

1. `hih show <ID> --thread`. The status must be `implemented`.
2. Prepare the check:
   - every acceptance criterion (`AC-n`) with evidence (test, diff, behavior): met / not met,
   - every falsification criterion (`F-n`): occurs / does not occur,
   - `hih lint --hih <ID>`: expected annotations present (HIH006),
   - report of the Coding Agent from `thread.yaml` (`implementation_report`, open points).
3. Ask the human for their decision:
   - `confirmed` – hypothesis confirmed,
   - `falsified` – hypothesis falsified (then `/hih-learn`),
   - `rework` – the hypothesis still holds, the implementation does not meet it yet.
   Do not ask for a reason when they accept; if they give one, record it. For `falsified` and `rework` ask for the reason, because there it is required.
   Without an explicit decision you execute **nothing**.
4. Record it. Short form:
   ```
   hih transition <ID> accept  --actor human:<name> --role architect [--reason "<reason>"]
   hih transition <ID> falsify --actor human:<name> --role stakeholder --reason "<reason>"
   hih transition <ID> rework  --actor human:<name> --role qa --reason "<reason>"
   ```
   With a result per criterion as a file:
   ```yaml
   type: verification_result
   verification:
     phase: 4
     outcome: confirmed        # falsified | rework
     reason: …               # optional for confirmed
     criteria:
       - {id: AC-1, result: met}
       - {id: F-1, result: not_met}
   ```
   `hih message <ID> --file result.yaml --actor human:<name> --role <role>`
5. If `falsified`: point to `/hih-learn`.

## Limits

- Never decide yourself; the actor is always `human:<name>`.
- Completed HIHs (`confirmed`, `falsified`) are not changed any more.
