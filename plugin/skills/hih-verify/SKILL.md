---
name: hih-verify
description: Phase 2 of the HIH – guides a human through the review of a HIH in status in_review (or a finished draft) and records their decision (approved/rejected) as a verification_result. Use for "review the HIH", "approve the HIH", "/hih-verify <ID>".
---

# /hih-verify – Verification of the HIH (phase 2)

The first verification step is the economic lever: wrong assumptions are corrected before coding. **Only a human may decide.** You prepare and record.


## Tools: MCP or CLI

If the plugin's MCP server `hih` is connected (tools `hih_get`, `hih_list`, `hih_update_section`, `hih_transition`, `hih_message`, `adl_query`, `lesson_create`, `knowledge_search`), use it. Otherwise use the CLI `hih`. Both work on the same store, local or with a server (`store` in `.hih/config.yml`).

| CLI | MCP |
|---|---|
| `hih show <ID> --thread` | `hih_get` with `thread: true` |
| `hih transition <ID> verify\|reject [--reason …]` | `hih_transition` (`reason` required only for `reject`) |
| check the ADL | `adl_query` |

In **server mode** (`store: server`) HIHs and lessons live only in hih-server; there is no `hih/<ID>/`. The server determines the actor from the API key (`hih whoami`); `--actor` and `actor` are not needed. Without a connection to the server no writing is possible. Pass on messages verbatim.

## Procedure

1. Read `hih show <ID> --thread`. The status must be `in_review` or `draft`, otherwise stop and name the status. A `draft` is reviewed in the same way; do not send the human away to submit it first.
2. Present the review as a checklist:
   - Is the requirement (what/why) unambiguous and free of implementation?
   - Are the acceptance criteria in EARS form and testable?
   - Do the applied ADRs fit the requirement and is no decision missing?
   - Are all open questions answered (`resolved: true`)?
   - Do the falsification criteria name what makes the hypothesis fail?
   - Is `base_commit` set, and do the expected annotations fit?
3. **Does anything stand against the implementation?** Check the HIH against the accepted ADRs (not only those in `applied_decisions`), the existing code it touches, and other running HIHs. If something does, record it as an open question in the HIH, show it to the human and stop here: the HIH goes back to them and is not approved yet. Proposed ADRs are not an obstacle; mention one only if its content matters for this HIH.
   Name as information, not as a question:
   - **Referenced documents:** one short list of the documents the HIH refers to (`knowledge_context` and paths in `implementation`), with the note that the approval covers them. No separate question per document.
4. The subagent **hih-requirements** makes the changes the human asks for in `hih/<ID>/hih.yaml` (allowed directly in status `in_review`). Then `hih validate <ID>`.
5. Ask explicitly for the decision. Do not ask for a reason when the human approves; if they give one, record it with `--reason`. For a rejection ask what has to change, because there the reason is required. Without a clear "approve" or "reject" from the human you execute **nothing**.
6. Record it with the name and role of the human:
   ```
   hih transition <ID> submit --actor human:<name>      # only if the HIH is still a draft, and only after the decision to approve
   hih transition <ID> verify --actor human:<name> --role stakeholder [--reason "<reason>"]
   hih transition <ID> reject --actor human:<name> --role stakeholder --reason "<reason>"
   ```
   The CLI writes a message `verification_result` (phase 2) to `thread.yaml` and checks the guards. If it rejects the transition (e.g. `guard_failed: open_questions_resolved`), pass that on verbatim.

## Limits

- Never approve yourself, not even at the request of an agent. The actor is always `human:<name>`.
