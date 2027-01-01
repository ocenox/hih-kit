"""MCP tools called directly (local and server mode) and a stdio smoke test of `hih-mcp`."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO, git_commit_all

from hih_mcp import tools

SECTIONS = {
    "acceptance_criteria": [
        {"id": "AC-1", "pattern": "event_driven", "text": "When a todo is completed, the system shall mark it."}
    ],
    "falsification_criteria": [{"id": "F-1", "text": "Completed todos still appear as open."}],
}
REQ = "requirements_agent:hih-requirements"
TOOL_NAMES = {
    "hih_get",
    "hih_list",
    "hih_update_section",
    "hih_transition",
    "hih_message",
    "adl_query",
    "lesson_create",
    "knowledge_search",
}


def test_tool_list():
    assert {fn.__name__ for fn in tools.TOOLS} == TOOL_NAMES


def test_read_tools_local(example, monkeypatch):
    monkeypatch.setenv("HIH_PROJECT_DIR", str(example))
    monkeypatch.chdir("/")
    listed = tools.hih_list()
    assert listed["mode"] == "local" and {h["id"] for h in listed["hihs"]} == {"HIH-119ha0", "HIH-sg5g2f"}
    assert [h["id"] for h in tools.hih_list(status="confirmed")["hihs"]] == ["HIH-119ha0"]
    with pytest.raises(tools.ToolError, match="Unknown status"):
        tools.hih_list(status="broken")
    got = tools.hih_get("HIH-119ha0", thread=True)
    assert got["hih"]["id"] == "HIH-119ha0" and got["thread"]
    with pytest.raises(tools.ToolError, match="not found"):
        tools.hih_get("HIH-zzzzzz")

    adl = tools.adl_query()
    assert adl["source"] == "git" and len(adl["adrs"]) == 3 and "body" not in adl["adrs"][0]
    one = tools.adl_query(id="ADR-0002")["adrs"]
    assert len(one) == 1 and "UTC" in one[0]["body"]
    assert [a["frontmatter"]["id"] for a in tools.adl_query(status="superseded")["adrs"]] == ["ADR-0001"]
    assert tools.adl_query(text="utc")["adrs"]

    found = tools.knowledge_search("due UTC", limit=3)
    assert found["source"] == "local" and len(found["hits"]) == 3
    with pytest.raises(tools.ToolError, match="mode"):
        tools.knowledge_search("x", mode="magic")


def test_write_tools_local(project, monkeypatch):
    from hih_cli.main import main

    assert main(["new", "--title", "T", "--what", "W", "--why", "Y", "--actor", REQ, "--no-base-commit"]) == 0
    hih_id = next(p.name for p in (project / "hih").iterdir() if p.name.startswith("HIH-"))
    with pytest.raises(tools.ToolError, match="Actor is missing"):
        tools.hih_update_section(hih_id, SECTIONS)
    assert tools.hih_update_section(hih_id, SECTIONS, actor=REQ) == {"id": hih_id, "status": "draft", "version": 2}
    res = tools.hih_transition(hih_id, "submit", actor=REQ)
    assert res["to"] == "in_review"
    with pytest.raises(tools.ToolError, match=r"guard_failed.*base_commit_present"):
        tools.hih_transition(hih_id, "verify", reason="ok", actor="human:petra")
    tools.hih_update_section(hih_id, {"base_commit": "abc1234"}, actor=REQ)
    with pytest.raises(tools.ToolError, match=r"rejected: (actor|author)_not_allowed"):
        tools.hih_transition(hih_id, "verify", reason="ok", actor="coding_agent:c")
    res = tools.hih_transition(hih_id, "verify", reason="clear", actor="human:petra", role="stakeholder")
    assert res["status_after"] == "verified"

    # revision with content applies the new sections in one step (spec 0.3)
    doc = tools.hih_get(hih_id)["hih"]
    msg = {
        "type": "hih_revision",
        "revision": {
            "from_version": doc["version"],
            "to_version": doc["version"] + 1,
            "changed_sections": ["assumptions"],
            "change_kind": "editorial",
            "content": {"assumptions": ["Only one user: naïve."]},
        },
    }
    res = tools.hih_message(hih_id, msg, actor=REQ)
    assert res["accepted"] and res["transition"] is None
    assert tools.hih_get(hih_id)["hih"]["assumptions"] == ["Only one user: naïve."]
    bad = json.loads(json.dumps(msg))
    bad["revision"]["from_version"] += 1
    bad["revision"]["to_version"] += 1
    bad["revision"]["content"]["falsification_criteria"] = None
    with pytest.raises(tools.ToolError, match="revision_content_matches_sections"):
        tools.hih_message(hih_id, bad, actor=REQ)

    lesson = {
        "title": "Time zone",
        "observation": {"text": "Compared without a time zone."},
        "mechanism": {"kind": "assumption_propagation"},
        "root_cause": {"category": "spec_too_vague", "text": "open"},
        "conflict_with": "none",
        "affected_agent": "requirements_agent",
        "affected_source": "adl",
        "correction": "ADR",
    }
    created = tools.lesson_create(lesson)
    assert created["id"].startswith("LL-") and (project / ".hih" / "lessons" / f"{created['id']}.yaml").exists()


def test_tools_server_mode(remote_project, stub, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(remote_project))
    from hih_core.store import open_store

    store = open_store(remote_project)
    doc = store.new_hih("T", "W", "Y", None, base_commit="abc1234", fields={"work_item": {"key": "23"}})
    hih_id = doc["id"]
    assert [h["id"] for h in tools.hih_list()["hihs"]] == [hih_id]
    assert tools.hih_list()["mode"] == "server"
    # no actor needed: the server takes it from the key
    assert tools.hih_update_section(hih_id, SECTIONS)["version"] == 2
    assert tools.hih_transition(hih_id, "submit")["to"] == "in_review"
    monkeypatch.setenv("HIH_API_KEY", "key-coding-0123456789")
    with pytest.raises(tools.ToolError, match="rejected: forbidden"):
        tools.hih_update_section(hih_id, {"assumptions": ["x"]})
    res = tools.hih_message(hih_id, {"type": "comment", "body": "Note"})
    assert res["accepted"] and res["message"].startswith("M-")
    assert tools.hih_get(hih_id, thread=True)["thread"][-1]["author"]["kind"] == "coding_agent"
    # ADL from Git, server mirror only without a local ADL
    assert tools.adl_query()["source"] == "git"


def test_knowledge_search_server_mode(example, stub, monkeypatch):
    from hih_core import yamlio

    cfg = yamlio.load(example / ".hih" / "config.yml")
    cfg.update({"spec": "0.3", "store": "server", "server": {"url": stub.url, "project": "demo"}})
    yamlio.dump(example / ".hih" / "config.yml", cfg)
    git_commit_all(example)
    from hih_core import export
    from hih_core.store import open_store

    monkeypatch.setenv("HIH_API_KEY", "key-req-0123456789")
    stub.ingests.append(export.build(open_store(example)))
    monkeypatch.setenv("HIH_PROJECT_DIR", str(example))
    res = tools.knowledge_search("UTC", mode="hybrid")
    assert res["source"] == "server" and res["hits"] and res["overlay"]["files"] == []


def test_server_lists_tools_over_stdio(example):
    """`hih-mcp` starts and an MCP client session lists the tools (needs the [mcp] extra)."""
    if importlib.util.find_spec("mcp") is None:
        pytest.skip("Extra [mcp] is not installed")
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def run() -> tuple[set[str], str]:
        env = {**os.environ, "HIH_PROJECT_DIR": str(example)}
        params = StdioServerParameters(command=sys.executable, args=["-m", "hih_mcp.server"], env=env)
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            result = await session.call_tool("hih_list", {"status": "confirmed"})
            text = result.content[0].text
            return {t.name for t in listed.tools}, text

    names, text = anyio.run(run)
    assert names == TOOL_NAMES
    assert "HIH-119ha0" in text


def test_wrapper_hint_without_installation(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "CLAUDE_PROJECT_DIR": str(tmp_path), "HOME": str(tmp_path)}
    proc = subprocess.run(
        [str(REPO / "plugin" / "bin" / "hih-mcp")], env=env, cwd=tmp_path, capture_output=True, text=True
    )
    assert proc.returncode != 0 and "hih-mcp" in proc.stderr and "[mcp]" in proc.stderr


def test_plugin_mcp_json():
    cfg = json.loads((REPO / "plugin" / ".mcp.json").read_text(encoding="utf-8"))
    assert cfg["mcpServers"]["hih"]["command"] == "${CLAUDE_PLUGIN_ROOT}/bin/hih-mcp"
    assert os.access(REPO / "plugin" / "bin" / "hih-mcp", os.X_OK)


def test_ci_template():
    import yaml

    ci = yaml.safe_load((REPO / "ci" / "hih.gitlab-ci.yml").read_text(encoding="utf-8"))
    assert "tags" not in ci[".hih-kit"]  # set by the project
    lint = ci["hih-lint"]
    assert lint["artifacts"]["reports"]["codequality"] == "gl-code-quality-report.json"
    assert "--format codeclimate" in "\n".join(lint["script"])
    index = ci["hih-index"]
    assert "hih index --push" in "\n".join(index["script"])
    assert index["rules"][0]["if"].startswith("$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH")
    assert any("pip" in line and "HIH_KIT_PIP" in line for line in ci[".hih-kit"]["before_script"])


def test_skills_mention_mcp():
    for skill in (REPO / "plugin" / "skills").glob("*/SKILL.md"):
        assert "MCP" in skill.read_text(encoding="utf-8"), skill
    assert Path(REPO / "plugin" / "bin" / "hih-mcp").read_text(encoding="utf-8").startswith("#!/usr/bin/env bash")
