"""End to end through the CLI: init → new → submit → verify → implement (message file) → falsify."""

from __future__ import annotations

import json

from conftest import write

from hih_cli.main import main
from hih_core import validate, yamlio

REQ = "requirements_agent:hih-requirements"


def _new(capsys) -> str:
    assert (
        main(
            [
                "new",
                "--title",
                "Complete a todo",
                "--what",
                "Mark todos as completed",
                "--why",
                "Keep the overview: naïve, ≥ 1",
                "--actor",
                REQ,
                "--base-commit",
                "abc1234",
            ]
        )
        == 0
    )
    return capsys.readouterr().out.strip()


def test_full_flow(project, capsys):
    hih_id = _new(capsys)
    assert validate.is_valid("hih", yamlio.load(project / "hih" / hih_id / "hih.yaml"))

    # submit without acceptance criteria is rejected by the guard
    assert main(["transition", hih_id, "submit", "--actor", REQ]) == 1
    assert "acceptance_criteria_present" in capsys.readouterr().err

    write(
        project / "sections.yaml",
        """
acceptance_criteria:
  - {id: AC-1, pattern: event_driven, text: "When a todo is completed, the system shall mark it."}
falsification_criteria:
  - {id: F-1, text: "Completed todos still appear as open."}
""",
    )
    assert main(["update", hih_id, "--file", "sections.yaml", "--actor", REQ]) == 0
    assert main(["transition", hih_id, "submit", "--actor", REQ]) == 0

    # approvals only by humans, rejecting only with a reason
    assert main(["transition", hih_id, "verify", "--actor", REQ, "--reason", "ok"]) == 1
    assert main(["transition", hih_id, "reject", "--actor", "human:petra"]) == 3
    assert (
        main(
            [
                "transition",
                hih_id,
                "verify",
                "--actor",
                "human:petra",
                "--role",
                "stakeholder",
                "--reason",
                "Clear and testable.",
            ]
        )
        == 0
    )

    # implement is triggered by a message, not directly
    assert main(["transition", hih_id, "implement", "--actor", "coding_agent:c"]) == 3
    write(project / "q.yaml", "type: question\nbody: Does this also apply to archived todos?\n")
    assert main(["message", hih_id, "--file", "q.yaml", "--actor", "coding_agent:hih-coding"]) == 0
    write(
        project / "report.yaml",
        "type: implementation_report\nreport: {commits: [abc1234], lint: {errors: 0, warnings: 0}}\n",
    )
    assert main(["message", hih_id, "--file", "report.yaml", "--actor", "coding_agent:hih-coding"]) == 1
    assert "blocked" in capsys.readouterr().err
    write(project / "a.yaml", "type: answer\nin_reply_to: M-2\nbody: No.\n")
    assert main(["message", hih_id, "--file", "a.yaml", "--actor", REQ]) == 0
    assert main(["message", hih_id, "--file", "report.yaml", "--actor", "coding_agent:hih-coding"]) == 0

    assert main(["transition", hih_id, "falsify", "--actor", "human:petra", "--reason", "F-1 occurs."]) == 0
    capsys.readouterr()

    doc = yamlio.load(project / "hih" / hih_id / "hih.yaml")
    thread = yamlio.load(project / "hih" / hih_id / "thread.yaml")
    assert doc["status"] == "falsified"
    assert doc["version"] == 2
    assert "blocked" not in doc
    assert [e["transition"] for e in doc["status_log"]] == ["create", "submit", "verify", "implement", "falsify"]
    assert all(e["at"].endswith("Z") for e in doc["status_log"])
    assert [m["type"] for m in thread] == [
        "verification_result",
        "question",
        "answer",
        "implementation_report",
        "verification_result",
    ]
    assert [m["id"] for m in thread] == ["M-1", "M-2", "M-3", "M-4", "M-5"]
    assert thread[-1]["verification"] == {"phase": 4, "outcome": "falsified", "reason": "F-1 occurs."}
    assert all(validate.is_valid("ticket-message", m) for m in thread)

    # terminal: no more edits, no more transitions
    assert main(["update", hih_id, "--file", "sections.yaml", "--actor", REQ]) == 1  # state_not_editable
    assert main(["transition", hih_id, "rework", "--actor", "human:petra", "--reason", "x"]) == 1

    assert main(["validate"]) == 0
    capsys.readouterr()
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Released (1)" in out and hih_id in out and "falsified" in out


def test_status_columns(project, capsys):
    hih_id = _new(capsys)
    assert main(["status", "--format", "json"]) == 0
    board = json.loads(capsys.readouterr().out)
    assert [h["id"] for h in board["columns"]["requirement"]] == [hih_id]
    assert list(board["columns"]) == [
        "requirement",
        "verification_hih",
        "implementation",
        "verification_implementation",
        "released",
    ]


def test_revision_with_revised_file(project, capsys):
    hih_id = _new(capsys)
    write(
        project / "s.yaml",
        """
acceptance_criteria: [{id: AC-1, pattern: ubiquitous, text: "The system shall mark todos."}]
falsification_criteria: [{id: F-1, text: "The mark is missing."}]
""",
    )
    main(["update", hih_id, "--file", "s.yaml", "--actor", REQ])
    main(["transition", hih_id, "submit", "--actor", REQ])
    main(["transition", hih_id, "verify", "--actor", "human:p", "--reason", "ok"])
    capsys.readouterr()
    doc = yamlio.load(project / "hih" / hih_id / "hih.yaml")
    doc["assumptions"] = ["A user has at most 1000 todos."]
    yamlio.dump(project / "rev.yaml", doc)
    write(project / "m.yaml", "type: hih_revision\nrevision: {reason: Assumption added}\n")
    assert main(["message", hih_id, "--file", "m.yaml", "--actor", REQ, "--revised", "rev.yaml"]) == 0
    after = yamlio.load(project / "hih" / hih_id / "hih.yaml")
    assert (after["status"], after["version"], after["assumptions"]) == ("verified", 3, doc["assumptions"])
    thread = yamlio.load(project / "hih" / hih_id / "thread.yaml")
    assert thread[-1]["revision"]["change_kind"] == "editorial"
    assert thread[-1]["revision"]["changed_sections"] == ["assumptions"]

    doc = after
    doc["acceptance_criteria"].append({"id": "AC-2", "pattern": "ubiquitous", "text": "The system shall count."})
    yamlio.dump(project / "rev.yaml", doc)
    assert main(["message", hih_id, "--file", "m.yaml", "--actor", REQ, "--revised", "rev.yaml"]) == 0
    after = yamlio.load(project / "hih" / hih_id / "hih.yaml")
    assert (after["status"], after["version"]) == ("in_review", 4)
    assert after["status_log"][-1]["transition"] == "revise_content"


def test_adr_and_lesson(project, capsys):
    assert main(["adr", "new", "--title", "Times in UTC", "--scope", "backend"]) == 0
    assert capsys.readouterr().out.strip() == ".hih/adl/ADR-0001-times-in-utc.md"
    assert main(["adr", "new", "--title", "Repository", "--supersedes", "ADR-0001"]) == 0
    assert "ADR-0002" in capsys.readouterr().out
    write(
        project / "l.yaml",
        """
title: Time zone assumed
observation: {text: Local time used.}
mechanism: {kind: assumption_propagation}
root_cause: {category: spec_too_vague, text: Time zone left open.}
conflict_with: none
affected_agent: requirements_agent
affected_source: adl
correction: Apply ADR-0001.
""",
    )
    assert main(["lesson", "new", "--file", "l.yaml"]) == 0
    lesson_id = capsys.readouterr().out.strip()
    assert (project / ".hih" / "lessons" / f"{lesson_id}.yaml").is_file()
    assert main(["validate"]) == 0


def test_adr_body_from_stdin(project, capsys, monkeypatch):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("## Decision\n\nAll points in time in UTC.\n"))
    assert main(["adr", "new", "--title", "Times in UTC", "--body-file", "-"]) == 0
    path = project / capsys.readouterr().out.strip()
    text = path.read_text(encoding="utf-8")
    assert "All points in time in UTC." in text and text.startswith("---")
    assert main(["validate"]) == 0


def test_init_is_idempotent_and_writes_claude_md(project, capsys):
    assert main(["init", "--claude-md"]) == 0
    assert main(["init", "--claude-md"]) == 0
    text = (project / "CLAUDE.md").read_text(encoding="utf-8")
    assert text.count("<!-- hih-kit -->") == 1


def test_errors_without_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["status"]) == 3
    assert main(["lint"]) == 3
    assert "hih init" in capsys.readouterr().err


def test_usage_error_exit_code(project):
    try:
        main(["lint", "--format", "sarif"])
    except SystemExit as e:
        assert e.code == 3
    else:
        raise AssertionError("expected SystemExit")


def test_conformance_command(capsys):
    assert main(["conformance"]) == 0
    assert "159/159" in capsys.readouterr().out


def test_init_ci(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["init", "--ci"]) == 0
    out = capsys.readouterr().out
    assert "created: .gitlab-ci.yml" in out and "GitLab CE" in out
    assert "hih-kit/main/ci/hih.gitlab-ci.yml" in (tmp_path / ".gitlab-ci.yml").read_text(encoding="utf-8")
    owners = (tmp_path / ".gitlab/CODEOWNERS").read_text(encoding="utf-8")
    assert "\n/.hih/adl/ @architects\n" in owners and "GitLab CE" in owners
    # second run changes nothing
    assert main(["init", "--ci"]) == 0
    out = capsys.readouterr().out
    assert "created" not in out and "please add" not in out


def test_init_ci_keeps_existing_files(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".gitlab-ci.yml").write_text("stages: [test]\n", encoding="utf-8")
    (tmp_path / "CODEOWNERS").write_text("* @team\n", encoding="utf-8")
    assert main(["init", "--ci"]) == 0
    out = capsys.readouterr().out
    assert ".gitlab-ci.yml exists; please add" in out and "CODEOWNERS exists" in out
    assert (tmp_path / ".gitlab-ci.yml").read_text(encoding="utf-8") == "stages: [test]\n"
    assert not (tmp_path / ".gitlab").exists()


def test_adr_accept(project, capsys, monkeypatch):
    for title in ("One", "Two", "Three"):
        assert main(["adr", "new", "--title", title]) == 0
    one, two, three = sorted((project / ".hih/adl").glob("*.md"))
    two.write_bytes(two.read_bytes().replace(b"\n", b"\r\n"))
    three.write_text(three.read_text("utf-8").replace("status: proposed", "status: deprecated"), "utf-8")
    before = one.read_text("utf-8")
    # all or nothing
    assert main(["adr", "accept", "ADR-0001", "ADR-0003"]) == 3
    assert main(["adr", "accept", "ADR-0001", "ADR-0099"]) == 3
    assert one.read_text("utf-8") == before
    monkeypatch.setenv("HIH_ACTOR", "coding_agent:x")
    assert main(["adr", "accept", "ADR-0001"]) == 3
    monkeypatch.delenv("HIH_ACTOR")
    capsys.readouterr()
    assert main(["adr", "accept", "ADR-0001", "ADR-0002"]) == 0
    assert "ADR-0001: accepted" in capsys.readouterr().out
    assert one.read_text("utf-8") == before.replace("status: proposed", "status: accepted")
    assert b"status: accepted\r\n" in two.read_bytes()
    assert main(["adr", "accept", "ADR-0001"]) == 0
    assert "was already accepted" in capsys.readouterr().out


def test_init_adl_protection(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["init", "--name", "demo", "--adl-protection", "locked"]) == 0
    assert "adl_protection: locked" in (tmp_path / ".hih/config.yml").read_text("utf-8")
    assert main(["validate"]) == 0


def test_set_frontmatter_status_unusual_notation():
    text = '---\n{"id": ADR-0001, "status": accepted}\n---\nText\n'
    front, body = yamlio.split_frontmatter(yamlio.set_frontmatter_status(text, "proposed"))
    assert (front, body) == ({"id": "ADR-0001", "status": "proposed"}, "Text\n")
