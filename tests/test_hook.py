"""Hook output for Claude Code (`hih lint --hook`) and the plugin wrapper `bin/hih-hook`."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys

import pytest
from conftest import REPO, write

from hih_cli.main import main
from hih_core import yamlio
from hih_core.store import LocalStore

BAD = '"""Module.\n\n@hih owner: team\n"""\n'
WARN_ONLY = '"""Module.\n\nHIH:\n    intent: Demo.\n"""\n\n\ndef f():\n    """@hih hih: HIH-zzzzzz"""\n'


def _hook(monkeypatch, capsys, mode: str, payload: dict) -> tuple[int, dict | None, str]:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    code = main(["lint", "--hook", mode])
    out, err = capsys.readouterr()
    return code, json.loads(out) if out.strip() else None, err


def test_post_edit_blocks_on_error(example, monkeypatch, capsys):
    bad = write(example / "src/todo/bad.py", BAD)
    code, out, err = _hook(
        monkeypatch, capsys, "post-edit", {"tool_name": "Edit", "tool_input": {"file_path": str(bad)}}
    )
    assert code == 2
    assert out["decision"] == "block"
    assert "HIH001" in out["reason"] and "src/todo/bad.py:3" in out["reason"]
    assert "HIH001" in err


def test_post_edit_clean_file_passes(example, monkeypatch, capsys):
    path = example / "src/todo/service.py"
    code, out, _ = _hook(monkeypatch, capsys, "post-edit", {"tool_input": {"file_path": str(path)}})
    assert (code, out) == (0, None)


def test_post_edit_ignores_unrelated_files(example, monkeypatch, capsys):
    path = write(example / "README.md", "@hih owner: x\n")
    code, out, _ = _hook(monkeypatch, capsys, "post-edit", {"tool_input": {"file_path": str(path)}})
    assert (code, out) == (0, None)


def test_post_edit_warnings_become_context(example, monkeypatch, capsys):
    write(example / ".hih/knowledge/config.yml", "spec: '0.2'\nlevel: 0\nlanguages: [python]\n")
    path = write(example / "src/todo/warn.py", WARN_ONLY)
    code, out, _ = _hook(monkeypatch, capsys, "post-edit", {"tool_input": {"file_path": str(path)}})
    assert code == 0
    assert "HIH004" in out["hookSpecificOutput"]["additionalContext"]
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"


def test_post_edit_validates_hih_files(example, monkeypatch, capsys):
    path = example / "hih/HIH-119ha0/hih.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("status: confirmed", "status: done"), encoding="utf-8")
    code, out, _ = _hook(monkeypatch, capsys, "post-edit", {"tool_input": {"file_path": str(path)}})
    assert code == 2 and "status" in out["reason"]


def test_stop_blocks_and_passes(example, monkeypatch, capsys):
    code, out, _ = _hook(monkeypatch, capsys, "stop", {"cwd": str(example), "stop_hook_active": False})
    assert (code, out) == (0, None)
    write(example / "src/todo/bad.py", BAD)
    code, out, _ = _hook(monkeypatch, capsys, "stop", {"cwd": str(example)})
    assert code == 2 and out["decision"] == "block"


def test_hook_outside_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    code, out, _ = _hook(monkeypatch, capsys, "stop", {"cwd": str(tmp_path)})
    assert (code, out) == (0, None)


def test_wrapper_script(example):
    bad = write(example / "src/todo/bad.py", BAD)
    env = {**os.environ, "HIH_VENV": sys.prefix}
    payload = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(bad)}})
    proc = subprocess.run(
        [str(REPO / "plugin/bin/hih-hook"), "post-edit"],
        input=payload,
        capture_output=True,
        text=True,
        env=env,
        cwd=example,
        check=False,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["decision"] == "block"


def test_wrapper_without_cli(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    proc = subprocess.run(
        [str(REPO / "plugin/bin/hih-hook"), "stop"],
        input="{}",
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )
    assert proc.returncode == 0 and proc.stdout == ""
    assert "not found" in proc.stderr


def test_plugin_files():
    plugin = json.loads((REPO / "plugin/.claude-plugin/plugin.json").read_text(encoding="utf-8"))
    assert (plugin["name"], plugin["version"]) == ("hih", "0.12.0")
    hooks = json.loads((REPO / "plugin/hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert hooks["PreToolUse"][0]["matcher"] == "Edit|Write|MultiEdit|NotebookEdit|Bash"
    assert hooks["PreToolUse"][0]["hooks"][0]["command"] == "${CLAUDE_PLUGIN_ROOT}/bin/hih-hook pre-tool"
    assert hooks["PostToolUse"][0]["matcher"] == "Edit|Write|MultiEdit"
    assert hooks["PostToolUse"][0]["hooks"][0]["command"] == "${CLAUDE_PLUGIN_ROOT}/bin/hih-hook post-edit"
    assert hooks["Stop"][0]["hooks"][0]["command"] == "${CLAUDE_PLUGIN_ROOT}/bin/hih-hook stop"
    market = json.loads((REPO / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    assert market["plugins"][0]["source"] == "./plugin"
    for name in [
        "hih-init",
        "hih-require",
        "hih-verify",
        "hih-implement",
        "hih-accept",
        "hih-learn",
        "hih-decide",
        "hih-status",
    ]:
        text = (REPO / f"plugin/skills/{name}/SKILL.md").read_text(encoding="utf-8")
        assert text.startswith(f"---\nname: {name}\ndescription: ")
    req = (REPO / "plugin/agents/hih-requirements.md").read_text(encoding="utf-8")
    assert "tools: Read, Grep, Glob, Write, Edit, mcp__plugin_hih_hih__hih_get" in req
    assert "hih_transition" not in req.split("---")[1]  # no approvals, no transitions for the agent


# -- ADL protection (hih-spec 0.6.1, docs/annotations.md §8.7) -------------------------------------


def _lock(root) -> None:
    path = root / ".hih/config.yml"
    path.write_text(path.read_text(encoding="utf-8") + "adl_protection: locked\n", encoding="utf-8")


def _accepted_adr(root):
    return next(p for p in sorted((root / ".hih/adl").glob("*.md")) if "status: accepted" in p.read_text("utf-8"))


def _pre(monkeypatch, capsys, cwd, tool: str, tool_input: dict) -> dict | None:
    code, out, _ = _hook(
        monkeypatch, capsys, "pre-tool", {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}
    )
    assert code == 0
    return out


def _denied(out: dict | None) -> bool:
    if out is None:
        return False
    hso = out["hookSpecificOutput"]
    assert hso["hookEventName"] == "PreToolUse" and hso["permissionDecision"] == "deny"
    assert "human" in hso["permissionDecisionReason"]
    return True


def test_pre_tool_write_tools_locked(example, monkeypatch, capsys):
    _lock(example)

    def denied(tool, **kw):
        return _denied(_pre(monkeypatch, capsys, example, tool, kw))

    assert denied("Edit", file_path=".hih/adl/ADR-0001-x.md")
    assert denied("Write", file_path=".hih/adl/ADR-0099-new.md")
    assert denied("MultiEdit", file_path="src/../.hih/adl/ADR-0001-x.md")
    assert denied("NotebookEdit", notebook_path=".hih/adl/n.ipynb")
    assert denied("Edit", file_path=str(example / ".hih/adl/ADR-0001-x.md"))  # absolute
    assert denied("Edit", file_path=str(example / "src/../.hih//adl/ADR-0001-x.md"))
    assert not denied("Edit", file_path="src/a.py")
    assert not denied("Write", file_path=str(example / ".hih/lessons/LL-x.yaml"))
    assert not denied("Edit", file_path=".hih/adl-notes.md")
    assert not denied("Read", file_path=".hih/adl/ADR-0001-x.md")


def test_pre_tool_symlink_into_adl(example, monkeypatch, capsys):
    _lock(example)
    (example / "link").symlink_to(example / ".hih/adl")
    assert _denied(_pre(monkeypatch, capsys, example, "Write", {"file_path": "link/ADR-0001-x.md"}))


@pytest.mark.parametrize("locked", [False, True])
def test_pre_tool_bash(example, monkeypatch, capsys, locked):
    if locked:
        _lock(example)

    def denied(command):
        return _denied(_pre(monkeypatch, capsys, example, "Bash", {"command": command}))

    assert denied("sed -i s/a/b/ .hih/adl/ADR-0001.md")
    assert denied("echo x > .hih/adl/a.md")
    assert denied("echo x >> .hih/adl/a.md")
    assert denied("cat .hih/adl/ADR-0001.md | tee .hih/adl/b.md")
    assert denied("cat .hih/adl/ADR-0001.md; rm .hih/adl/ADR-0001.md")
    assert denied("ls && rm -rf .hih/adl")
    assert denied("rm .hih/adl/ADR-0001.md")
    assert denied(f"mv x.md {example}/.hih/adl/ADR-0002.md")
    assert denied("python3 -c \"open('.hih/adl/a.md', 'w')\"")
    assert denied("git checkout -- .hih/adl/ADR-0001.md")
    assert denied("cat .hih/adl/ADR-0001.md 'unbalanced")
    assert not denied("cat .hih/adl/ADR-0001.md")
    assert not denied("ls -la .hih/adl/")
    assert not denied("grep -n status .hih/adl/*.md")
    assert not denied("git log --oneline -- .hih/adl")
    assert not denied("git diff HEAD -- .hih/adl/ADR-0001.md")
    assert not denied("hih adr new --title X")
    assert not denied("hih adr new --title X --scope src/** --status proposed")
    assert not denied(".venv/bin/hih adr new --title 'New decision'")
    assert not denied("pytest -q && ruff check .")
    assert denied("git add .hih/adl/ADR-0001.md") is locked
    assert denied("git commit -m x -- .hih/adl") is locked
    assert denied("git add .hih/adl && rm x")


def test_pre_tool_adr_new_accepted(example, monkeypatch, capsys):
    def reason(command):
        out = _pre(monkeypatch, capsys, example, "Bash", {"command": command})
        return out and out["hookSpecificOutput"]["permissionDecisionReason"]

    for command in [
        "hih adr new --title X --status accepted",
        "hih adr new --status=accepted --title X",
        "hih adr new --title X --sta accepted",
        ".venv/bin/hih adr new --title X --status 'accepted'",
        "cd /tmp && hih adr new --title X --status accepted",
        "hih adr accept ADR-0001",
        "/x/.venv/bin/hih adr accept ADR-0001 ADR-0002",
        "cd /tmp && HIH_ACTOR=human:x hih adr accept ADR-0001",
        "bash -c 'hih adr accept ADR-0001'",
        "python -m hih_cli.main adr accept ADR-0001",
    ]:
        assert "only humans accept ADRs" in (reason(command) or ""), command
    assert reason("hih adr new --title accepted") is None
    assert reason("hih adr new --title X --slug accepted") is None
    assert reason("git commit -m 'feat: hih adr accept'") is None


def test_pre_tool_wrapper(example):
    _lock(example)
    env = {**os.environ, "HIH_VENV": sys.prefix}
    for path, denied in ((".hih/adl/ADR-0001-x.md", True), ("src/a.py", False)):
        payload = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": path}, "cwd": str(example)})
        proc = subprocess.run(
            [str(REPO / "plugin/bin/hih-hook"), "pre-tool"],
            input=payload,
            capture_output=True,
            text=True,
            env=env,
            cwd=example,
            check=False,
        )
        assert proc.returncode == 0
        if denied:
            assert json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
        else:
            assert proc.stdout == ""


def _reason(out: dict | None) -> str:
    return out["hookSpecificOutput"]["permissionDecisionReason"] if out else ""


def test_propose_allows_edits_but_not_accepting(example, monkeypatch, capsys):
    adr = _accepted_adr(example)
    text = adr.read_text(encoding="utf-8")
    proposal = write(example / ".hih/adl/ADR-0004-new.md", text.replace("status: accepted", "status: proposed"))

    def reason(tool, path, **kw):
        return _reason(_pre(monkeypatch, capsys, example, tool, {"file_path": str(path), **kw}))

    swap = {"old_string": "status: proposed", "new_string": "status: accepted"}
    assert "hih adr revise" in reason("Edit", adr, old_string="UTC", new_string="GMT")
    assert "hih adr revise" in reason("Write", adr, content=text + "More.\n")
    revision = example / ".hih/adr-revisions" / adr.name
    assert reason("Write", revision, content=text + "More.\n") == ""
    assert reason("Edit", proposal, old_string="UTC", new_string="GMT") == ""
    assert reason("Write", proposal, content="no frontmatter") == ""
    assert "only humans accept" in reason("Edit", proposal, **swap)
    assert "only humans accept" in reason(
        "Edit", proposal, old_string="proposed", new_string="'accepted'", replace_all=True
    )
    assert "only humans accept" in reason(
        "MultiEdit", proposal, edits=[{"old_string": "UTC", "new_string": "GMT"}, swap]
    )
    assert "only humans accept" in reason("Write", example / ".hih/adl/ADR-0005-x.md", content=text)


def test_post_edit_sets_proposed(example, monkeypatch, capsys):
    adr = _accepted_adr(example)
    before = adr.read_text(encoding="utf-8")
    payload = {"tool_name": "Edit", "tool_input": {"file_path": str(adr)}, "cwd": str(example)}
    code, out, _ = _hook(monkeypatch, capsys, "post-edit", payload)
    assert code == 0
    assert "hih adr accept" in out["hookSpecificOutput"]["additionalContext"]
    assert adr.read_text(encoding="utf-8") == before.replace("status: accepted", "status: proposed")
    assert _hook(monkeypatch, capsys, "post-edit", payload)[:2] == (0, None)  # already proposed: silent
    adr.write_text("---\nid: [\n---\n", encoding="utf-8")
    code, out, _ = _hook(monkeypatch, capsys, "post-edit", payload)
    assert (code, out["decision"]) == (2, "block")


def _verified_hih(root, hih_id="HIH-119ha0", **extra) -> None:
    path = root / "hih" / hih_id / "hih.yaml"
    yamlio.dump(path, {**yamlio.load(path), "status": "verified", **extra})


def test_coding_agent_may_propose_during_implementation(example, monkeypatch, capsys):
    _verified_hih(example)
    name = _accepted_adr(example).name

    def denied(tool, **tool_input):
        payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(example), "agent_type": "hih:hih-coding"}
        return _denied(_hook(monkeypatch, capsys, "pre-tool", payload)[1])

    for command in ("hih adr new --title X", "hih adr revise ADR-0001"):
        assert not denied("Bash", command=command)
    for command in ("hih adr accept ADR-0001", "hih adr reject ADR-0001"):
        assert denied("Bash", command=command)
    assert not denied("Edit", file_path=f".hih/adr-revisions/{name}", old_string="a", new_string="b")
    assert denied("Edit", file_path=f".hih/adl/{name}", old_string="UTC", new_string="GMT")


def test_agent_cannot_unlock(example, monkeypatch, capsys):
    path = example / ".hih/config.yml"
    base = path.read_text(encoding="utf-8")

    def denied(tool, **kw):
        return _denied(_pre(monkeypatch, capsys, example, tool, kw))

    assert not denied("Write", file_path=str(path), content=base + "adl_protection: locked\n")
    _lock(example)
    assert denied("Edit", file_path=str(path), old_string="locked", new_string="propose")
    assert denied("Write", file_path=str(path), content=base)
    assert denied("Bash", command="sed -i s/locked/propose/ .hih/config.yml")
    assert not denied("Bash", command="cat .hih/config.yml")
    assert not denied("Edit", file_path=str(path), old_string="adl_prot", new_string="active_hih: HIH-119ha0\nadl_prot")
    # typo or broken file: fail safe
    adr = str(_accepted_adr(example))
    for text in (base + "adl_protection: lockd\n", "a: [\n"):
        path.write_text(text, encoding="utf-8")
        assert denied("Edit", file_path=adr, old_string="UTC", new_string="GMT")


def test_stop_asks_once_for_the_check_of_accepted_adrs(example, monkeypatch, capsys):
    store = LocalStore(example)
    store.adr_checked(store.pending_checks())
    adr_id = store.create_adr("N").name[:8]
    assert _hook(monkeypatch, capsys, "stop", {"cwd": str(example)})[0] == 0
    store.accept_adrs([adr_id])
    code, out, _ = _hook(monkeypatch, capsys, "stop", {"cwd": str(example)})
    assert code == 2 and adr_id in out["reason"] and "HIH011" not in out["reason"]
    assert _hook(monkeypatch, capsys, "stop", {"cwd": str(example), "stop_hook_active": True})[0] == 0
    store.adr_checked([adr_id])
    assert _hook(monkeypatch, capsys, "stop", {"cwd": str(example)})[0] == 0
