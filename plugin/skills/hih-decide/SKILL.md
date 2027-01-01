---
name: hih-decide
description: Records a human's architecture decision in the Architecture Decision Log (.hih/adl/) – a new ADR, a change, or the replacement of an existing one (supersedes/superseded_by). Always as a proposal (proposed); only a human can accept it. Use for "create an ADR", "record a decision", "change an ADR", "replace an ADR", "/hih-decide".
---

# /hih-decide – Create, change or replace an ADR

ADRs are **decisions made by humans**. You write down what the human has decided and do not decide yourself. This skill belongs to a separate process outside the HIH workflow.

**Rule (hih-spec, "HIHs and ADRs"):** You may propose new ADRs and revisions at any time, also while HIHs are being implemented. Only a human accepts or rejects them (`hih adr accept`, `hih adr reject`; the hooks deny both to you).

- **New ADR:** `hih adr new`, status `proposed`. Until it is accepted you can change it with `Edit`.
- **Change an accepted ADR:** `hih adr revise ADR-0007` prints a file under `.hih/adr-revisions/`; edit that one. The accepted version stays in force until the human accepts the revision. If they reject it, nothing changes.

Write the ADR in the language of the project (English if nothing else is evident); talk to the human in their language.


## Tools: MCP or CLI

If the plugin's MCP server `hih` is connected (tools `hih_get`, `hih_list`, `hih_update_section`, `hih_transition`, `hih_message`, `adl_query`, `lesson_create`, `knowledge_search`), use it. Otherwise use the CLI `hih`. Both work on the same store, local or with a server (`store` in `.hih/config.yml`).

| CLI | MCP |
|---|---|
| read the ADL | `adl_query` |
| `hih adr new …`, edit the ADR file | – (only CLI and file tools; ADRs stay in Git in server mode too) |

In **server mode** (`store: server`) HIHs and lessons live only in hih-server; there is no `hih/<ID>/`. The server determines the actor from the API key (`hih whoami`); `--actor` and `actor` are not needed. Without a connection to the server no writing is possible. Pass on messages verbatim.

## Procedure

1. Clarify with the human the title, scope (`scope`), context, decision and consequences; if it comes from the learning loop, also the lesson ID. The decision comes from the human; if it is missing, ask instead of suggesting one and creating it.
2. Create it with the next free number:
   ```
   hih adr new --title "<title>" --scope backend,persistence [--supersedes ADR-0003] [--origin LL-xxxxxx] --body-file <text.md>
   ```
   First write the text (Context, Decision, Consequences) as the human specified it into a file outside the repo (e.g. in the temp directory) and show it for review. The status is `proposed`. Not through the subagent hih-requirements.
   For a revision (`hih adr revise`), show the human what is different from the version in force.
3. If the new ADR replaces an old one: `--supersedes <old>` sets `supersedes` in the new ADR. Entering `status: superseded` and `superseded_by: <new>` in the old ADR is up to the human (own editor, same ADR MR) as soon as the new ADR is accepted; give them the two lines.
4. `hih validate` checks frontmatter, numbers and references. `hih lint` then reports code locations that refer to the replaced ADR (HIH003); this leads to rework, not to silent inconsistency.
5. Put ADRs into a commit or merge request of their own, without other code (HIH011).
6. Accepting is up to the human, and it happens only here at the ADR (`hih adr accept` or hih-gui), never as a question in a HIH. Give them the ready command for their terminal, also for several at once: `hih adr accept ADR-0014 ADR-0015`. Ask them to tell you when it is done, and then do the check below.

## After the acceptance: check what exists

Do this immediately after a human has accepted an ADR, or when called as `/hih-decide check ADR-0014 …`. Which ADRs are still to be checked is shown by `hih inbox`; the Stop hook reminds you as well.

1. Read the ADR and say in one sentence which rule it sets and for which area (`scope`).
2. **Code:** look for places that violate the rule (`hih search`, grep, read the files in the area). Read every place before you report it, and do not guess. An ADR for a new component often concerns no existing code; then say so.
3. **HIHs** that are not finished (`hih status`): do acceptance criteria, approach or boundaries violate the rule? If so, the HIH goes back to the human:
   - `draft`, `in_review`: an open question in `open_questions`, about the substance.
   - `verified`: a message `type: question` (`hih message <ID> --file question.yaml --actor coding_agent:hih-coding`). It pauses this HIH only.
   - `implemented`: tell the human before they accept it.
4. Report to the human: violations in the code with file and symbol, affected HIHs, and what you searched. You do not fix the code yourself; suggest an HIH for it (`/hih-require`).
5. `hih adr checked ADR-0014 …`
