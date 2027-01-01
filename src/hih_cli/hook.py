"""Claude Code hooks: `hih lint --hook pre-tool|post-edit|stop` (docs/annotations.md, §8.3, §8.4, §8.7).

Reads the hook JSON from stdin. post-edit/stop: on errors it prints `{"decision": "block", "reason": …}`
on stdout, repeats the reason on stderr and exits with 2 (rules/lint-rules.yaml). The plugin
wrapper `bin/hih-hook` maps that to exit 0, so Claude Code evaluates the JSON decision.

pre-tool (hih-spec "ADL as guardrail"): agents may propose ADRs and revisions but never accept them.
An accepted ADR is not edited directly, it stays in force until a human accepts the revision.
With `adl_protection: locked` agents cannot write to `.hih/adl/` at all. Denied calls give
`permissionDecision: deny` on stdout and exit 0; allowed calls produce no output. post-edit sets a
new or changed ADR to `proposed`.

stop: asks once for the check of ADRs that a human has accepted (docs/method.md, "HIHs and ADRs").
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

import yaml

from hih_core import git, lint, yamlio
from hih_core.annotations import language_for, sidecar
from hih_core.lint import LintResult
from hih_core.report import LABEL
from hih_core.store import Store, StoreError, find_root, open_store
from hih_core.store.common import adl_protection, read_config
from hih_core.store.local import ADR_FILE

MAX_LINES = 30
HIH_PATH = re.compile(r"^hih/(HIH-[^/]+)/")


def _read_input() -> dict:
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    if not raw.strip():
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _emit(event: str, errors: list[str], warnings: list[str], intro: str, hints: list[str] | None = None) -> int:
    hints = hints or []
    if errors:
        lines = errors + warnings
        shown = lines[:MAX_LINES]
        if len(lines) > MAX_LINES:
            shown.append(f"… and {len(lines) - MAX_LINES} more")
        reason = intro + "\n" + "\n".join(shown + hints)
        print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
        print(reason, file=sys.stderr)
        return 2
    if (warnings or hints) and event == "PostToolUse":
        parts = hints[:]
        if warnings:
            parts.append("hih lint reports warnings (not blocking):\n" + "\n".join(warnings[:MAX_LINES]))
        context = "\n".join(parts)
        print(
            json.dumps(
                {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}, ensure_ascii=False
            )
        )
    return 0


def _finding_lines(result: LintResult) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    for f in result.findings:
        line = f"{f.file}:{f.line}: {LABEL[f.severity]} {f.code} {f.message}"
        (errors if f.severity == "error" else warnings).append(line)
    return errors, warnings


def _artifact_problems(store: Store, rel: str) -> list[str]:
    m = HIH_PATH.match(rel)
    problems = store.validate_all(only=[m.group(1)]) if m else store.validate_all()
    if not m:
        problems = [p for p in problems if p[0] == rel]
    return [f"{path}: {msg}" for path, msg in problems]


def post_edit(data: dict) -> int:
    tool_input = data.get("tool_input") or {}
    file_path = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not file_path:
        return 0
    cwd = Path(data.get("cwd") or os.getcwd())
    path = Path(file_path)
    if not path.is_absolute():
        path = cwd / path
    root = find_root(path.parent) or find_root(cwd)
    if root is None:
        return 0
    store = open_store(root)
    try:
        rel = path.resolve().relative_to(store.root).as_posix()
    except ValueError:
        return 0
    if rel.startswith(("hih/", ".hih/")):
        intro = f"The HIH store is invalid after the change to {rel}:"
        hints = []
        if rel.startswith(lint.ADL_PREFIX) and ADR_FILE.match(path.name) and path.is_file():
            try:
                hints = _reset_adr(store, path.resolve(), rel)
            except (yaml.YAMLError, ValueError) as e:
                return _emit("PostToolUse", [f"{rel}: YAML frontmatter not readable: {e}"], [], intro)
        return _emit("PostToolUse", _artifact_problems(store, rel), [], intro, hints)
    config = store.knowledge_config()
    hints = _sidecar_hints(store.root, rel, config)
    if not path.is_file() or not lint.lintable(rel, config):
        return _emit("PostToolUse", [], [], "", hints)
    result = lint.run(store, files=[rel])
    errors, warnings = _finding_lines(result)
    return _emit(
        "PostToolUse",
        errors,
        warnings,
        f"hih lint: {result.errors} errors in {rel}. Please fix them in the same step:",
        hints,
    )


def _reset_adr(store: Store, path: Path, rel: str) -> list[str]:
    """Every ADR change by an agent ends in `proposed` (docs/method.md, "ADL as guardrail")."""
    before = _adr_status(path.read_text(encoding="utf-8"))
    if before == "proposed":
        return []
    store.set_adr_status(path, "proposed")
    adr_id = ADR_FILE.match(path.name).group(1)
    return [
        f"{rel}: status set from `{before}` to `proposed` because an agent changed the ADR. "
        f"Tell the human that they have to accept it again: `hih adr accept {adr_id}`."
    ]


def _sidecar_hints(root: Path, rel: str, config: dict) -> list[str]:
    """A file in sidecar mode keeps its knowledge in `<file>.hih.md` (§4 group D).

    Files without a binding get the hint only if they have a sidecar (else every edit of a JSON or
    config file would carry it); files under `sidecar.include` always get it.
    """
    if sidecar.is_sidecar(rel) or not lint.path_filter(config)(rel) or not lint.sidecar_mode(rel, config):
        return []
    side = sidecar.sidecar_of(rel)
    present = (root / side).is_file()
    if not present and language_for(rel) is None:
        return []
    state = "" if present else " (does not exist yet)"
    return [
        f"{rel} is in sidecar mode: `@hih` does not belong in the file but in {side}{state}. "
        "Please check the sidecar file against the change and update it if needed (`## <kind>: <symbol>` per symbol)."
    ]


CHECK_REASON = (
    "A human has accepted ADRs that have not been checked yet. Check now whether existing code or HIHs violate them "
    '(`/hih-decide`, section "After the acceptance"), report the result to the human, and then run '
    "`hih adr checked <ADR-ID> …`:"
)


def stop(data: dict) -> int:
    cwd = Path(data.get("cwd") or os.getcwd())
    root = find_root(cwd)
    if root is None:
        return 0
    store = open_store(root)
    base = "HEAD" if git.is_repo(store.root) and git.head(store.root) else None
    result = lint.run(store, diff_base=base)
    # ADRs next to code: HIH011 is checked in the merge request
    result.findings = [f for f in result.findings if f.code != "HIH011"]
    errors, _ = _finding_lines(result)
    errors += [f"{p}: {m}" for p, m in store.validate_all()]
    scope = "in the diff against HEAD" if base else "in the project"
    if errors:
        return _emit("Stop", errors, [], f"hih lint: errors {scope}. No handover to phase 4 without a clean lint:")
    pending = [] if data.get("stop_hook_active") else store.pending_checks()
    if not pending:
        return 0
    return _emit("Stop", pending, [], CHECK_REASON)


# ---------------------------------------------------------------------------
# PreToolUse: ADL write protection (docs/annotations.md §8.7)
# ---------------------------------------------------------------------------

ADL_PARTS = (".hih", "adl")
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
READ_COMMANDS = {"cat", "ls", "head", "tail", "grep", "rg", "wc", "less"}
GIT_READ = {"log", "show", "diff", "status", "blame"}
GIT_RECORD = {"add", "commit"}  # does not change the files; allowed with `adl_protection: propose`
SHELLS = {"bash", "sh", "zsh", "dash", "eval"}
# shell syntax that chains, redirects or substitutes; with `.hih/adl` in the command always denied
SHELL_OPERATORS = (";", "&", "|", ">", "<", "`", "$(", "\n", "\r")
LOCKED_REASON = (
    "This project is in strict mode (`adl_protection: locked` in .hih/config.yml): only humans change existing ADRs "
    "under .hih/adl/, in their own editor. Create new proposals with `hih adr new`. If a decision is "
    "missing or an ADR does not fit, ask on the HIH about the substance (open question, `question` or `deviation`), "
    "never whether an ADR is accepted. Propose a new version with `hih adr revise <ADR-ID>`."
)
SHELL_REASON = (
    "Agents may not write to .hih/adl/ through the shell, because the status would not be reset to `proposed` "
    "afterwards; only humans accept an ADR. Change ADRs with Edit/Write or create them with `hih adr new`. Run read "
    "commands, `git add` and `git commit` one at a time, without chaining, pipe or redirection."
)
ACCEPTED_REASON = (
    "Agents may not set `accepted`: only humans accept ADRs, with `hih adr accept <ADR-ID>` in their own terminal, "
    "or reject a revision. "
    "A proposal (`proposed`) is allowed."
)
REVISE_REASON = (
    "This ADR is accepted and stays in force until a human accepts a new version. Run `hih adr revise <ADR-ID>` and "
    "edit the file it prints under .hih/adr-revisions/. The human then decides with `hih adr accept` or "
    "`hih adr reject`."
)
CONFIG_REASON = (
    "`adl_protection: locked` in .hih/config.yml is the strict mode of the project; only humans can turn it off, in "
    "their own editor."
)


def _protection(root: Path | None) -> str:
    """`adl_protection` of the project; an unreadable configuration counts as `locked`."""
    if root is None:
        return adl_protection({})
    try:
        return adl_protection(read_config(root))
    except (StoreError, yaml.YAMLError, OSError, ValueError):
        return "locked"


def _adr_status(text: str) -> str | None:
    front, _ = yamlio.split_frontmatter(text)
    return front.get("status") if isinstance(front, dict) else None


def _text_after(tool: str, tool_input: dict, before: str) -> str:
    """File content after a write tool. An edit that does not match changes nothing (the tool then fails)."""
    if tool == "Write":
        return str(tool_input.get("content") or "")
    edits = tool_input.get("edits") if tool == "MultiEdit" else [tool_input]
    text = before
    for edit in edits if isinstance(edits, list) else []:
        old, new = str(edit.get("old_string") or ""), str(edit.get("new_string") or "")
        count = -1 if edit.get("replace_all") else 1
        text = text.replace(old, new, count) if old else text or new
    return text


def _write_decision(tool: str, tool_input: dict, target: Path) -> str | None:
    """Write tool on an ADR or on `.hih/config.yml`."""
    target = target.resolve()
    root = find_root(target.parent)
    before = target.read_text(encoding="utf-8") if target.is_file() else ""
    after = _text_after(tool, tool_input, before)
    if not _in_adl(target.parts):
        if _protection(root) != "locked":
            return None
        try:
            return None if adl_protection(yamlio.loads(after) or {}) == "locked" else CONFIG_REASON
        except yaml.YAMLError:
            return None  # unreadable counts as locked; post-edit reports it
    if _protection(root) == "locked":
        return LOCKED_REASON
    try:
        in_force = _adr_status(before) == "accepted"
    except yaml.YAMLError:
        in_force = False
    if in_force:
        return REVISE_REASON
    try:
        accepts = _adr_status(after) == "accepted"
    except yaml.YAMLError:
        return None  # post-edit reports the broken frontmatter
    return ACCEPTED_REASON if accepts else None


def _in_adl(parts: tuple[str, ...]) -> bool:
    return any(parts[i : i + 2] == ADL_PARTS for i in range(len(parts) - 1))


def targets_adl(file_path: str, cwd: Path) -> bool:
    """Path under `.hih/adl/`: relative to `cwd` or absolute, `..` normalized, symlinks resolved."""
    path = Path(file_path).expanduser()
    if not path.is_absolute():
        path = cwd / path
    normalized = Path(os.path.normpath(path))
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        resolved = normalized
    return _in_adl(normalized.parts) or _in_adl(resolved.parts)


def _is_config(path: Path) -> bool:
    return path.resolve().parts[-2:] == (".hih", "config.yml")


def _mentions(command: str, name: str) -> bool:
    return name in re.sub(r"/+", "/", command.replace("/./", "/"))


def _hih_adr_new(tokens: list[str]) -> bool:
    return len(tokens) >= 3 and Path(tokens[0]).name == "hih" and tokens[1:3] == ["adr", "new"]


def _sets_accepted(tokens: list[str]) -> bool:
    """`--status accepted`, `--status=accepted` and argparse abbreviations such as `--sta accepted`."""
    for i, tok in enumerate(tokens):
        name, eq, value = tok.partition("=")
        if len(name) < 4 or not "--status".startswith(name):
            continue
        if not eq:
            value = tokens[i + 1] if i + 1 < len(tokens) else ""
        if value == "accepted":
            return True
    return False


def _segments(command: str) -> list[list[str]]:
    """Tokens of each simple command. Raises ValueError on unbalanced quotes."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    out: list[list[str]] = [[]]
    for tok in lexer:
        if tok and all(c in "();<>|&" for c in tok):
            out.append([])
        else:
            out[-1].append(tok)
    return out


def _accepts_adr(command: str) -> bool:
    """`hih adr accept`, `hih adr reject` or `hih adr new … --status accepted` anywhere in the command,
    also inside a chain or `bash -c '…'`."""
    if "accept" not in command and "reject" not in command:
        return False
    try:
        segments = _segments(command)
    except ValueError:  # unbalanced quotes: decide conservatively
        return "hih" in command and re.search(r"\badr\b", command) is not None
    for seg in segments:
        for i in range(1, len(seg)):
            if seg[i : i + 2] in (["adr", "accept"], ["adr", "reject"]) and "hih" in seg[i - 1]:
                return True  # also `python -m hih_cli.main adr accept`
            if seg[i : i + 2] == ["adr", "new"] and "hih" in seg[i - 1] and _sets_accepted(seg[i + 2 :]):
                return True
        if any(Path(tok).name in SHELLS for tok in seg) and any(_accepts_adr(tok) for tok in seg if " " in tok):
            return True
    return False


def _simple_command(command: str) -> list[str]:
    """Tokens of a single command without shell operators and leading `VAR=value`, else []."""
    if any(op in command for op in SHELL_OPERATORS):
        return []
    try:
        tokens = shlex.split(command)
    except ValueError:
        return []
    while tokens and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", tokens[0]):
        tokens = tokens[1:]
    return tokens


def _git(tokens: list[str], subcommands: set[str]) -> bool:
    return len(tokens) > 1 and Path(tokens[0]).name == "git" and tokens[1] in subcommands


def _reads_only(tokens: list[str]) -> bool:
    return bool(tokens) and (Path(tokens[0]).name in READ_COMMANDS or _git(tokens, GIT_READ))


def bash_decision(command: str, root: Path | None) -> str | None:
    """Deny reason for a Bash command, or None.

    Deliberately simple and conservative, no full shell parsing. Accepting or rejecting an ADR is denied anywhere
    in the command. A command that names `.hih/adl` is denied, unless it is a single read-only command,
    `hih adr new` or, with `adl_protection: propose`, `git add`/`git commit`. Any shell operator (chaining, pipes,
    redirects, substitution) together with `.hih/adl` is denied, even inside quotes. Commands that reach the ADL
    without naming it (e.g. `cd .hih && rm -r adl`) are not caught here; HIH011 in the merge request catches ADL
    changes next to code.
    """
    if _accepts_adr(command):
        return ACCEPTED_REASON
    tokens = _simple_command(command)
    if _mentions(command, ".hih/config.yml") and not _reads_only(tokens) and _protection(root) == "locked":
        return CONFIG_REASON
    if not _mentions(command, ".hih/adl") or _reads_only(tokens) or _hih_adr_new(tokens):
        return None
    if _protection(root) == "locked":
        return LOCKED_REASON
    return None if _git(tokens, GIT_RECORD) else SHELL_REASON


def pre_tool_decision(data: dict) -> str | None:
    """Deny reason for a PreToolUse call, or None (allow)."""
    tool = data.get("tool_name") or ""
    tool_input = data.get("tool_input") or {}
    cwd = Path(data.get("cwd") or os.getcwd())
    if tool in WRITE_TOOLS:
        target = tool_input.get("file_path") or tool_input.get("notebook_path")
        if not isinstance(target, str) or not target:
            return None
        path = cwd / Path(target).expanduser()
        if targets_adl(target, cwd) or _is_config(path):
            return _write_decision(tool, tool_input, path)
        return None
    if tool == "Bash":
        command = tool_input.get("command")
        if isinstance(command, str):
            return bash_decision(command, find_root(cwd))
    return None


def pre_tool(data: dict) -> int:
    reason = pre_tool_decision(data)
    if reason:
        out = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
        print(json.dumps(out, ensure_ascii=False))
        print(reason, file=sys.stderr)
    return 0


def run(mode: str) -> int:
    try:
        data = _read_input()
    except json.JSONDecodeError as e:
        print(f"hih lint --hook: input is not JSON ({e})", file=sys.stderr)
        return 3
    if mode == "pre-tool":
        return pre_tool(data)
    try:
        return post_edit(data) if mode == "post-edit" else stop(data)
    except (StoreError, git.GitError) as e:
        print(f"hih lint --hook: {e}", file=sys.stderr)
        return 3
