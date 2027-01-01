"""RemoteStore and the CLI in server mode against the stub server (tests/stub_server.py)."""

from __future__ import annotations

import socket

import pytest
from conftest import write

from hih_cli.main import main
from hih_core import yamlio
from hih_core.http import ApiError, Client
from hih_core.store import RuleError, ServerUnreachable, StoreError, open_store
from hih_core.store.remote import RemoteStore

HUMAN = "key-human-0123456789"
CODING = "key-coding-0123456789"
CI = "key-ci-0123456789"

SECTIONS = """
acceptance_criteria:
  - {id: AC-1, pattern: event_driven, text: "When a todo is completed, the system shall mark it."}
falsification_criteria:
  - {id: F-1, text: "Completed todos still appear as open."}
"""


def _new(capsys, *extra) -> str:
    args = ["new", "--title", "Complete a todo", "--what", "Mark todos", "--why", "Overview: naïve"]
    assert main([*args, "--base-commit", "abc1234", *extra]) == 0
    return capsys.readouterr().out.strip()


def test_open_store_selects_remote(remote_project):
    store = open_store(remote_project)
    assert isinstance(store, RemoteStore) and store.mode == "server"
    cfg = yamlio.load(remote_project / ".hih" / "config.yml")
    assert cfg["store"] == "server" and cfg["spec"] == "0.7" and cfg["server"]["url"].startswith("http://127.0.0.1")
    assert not (remote_project / "hih").exists()


def test_new_requires_work_item(remote_project, capsys):
    assert main(["new", "--title", "x", "--what", "y", "--why", "z"]) == 3
    assert "--work-item" in capsys.readouterr().err


def test_full_flow_against_server(remote_project, stub, capsys, monkeypatch):
    hih_id = _new(capsys, "--work-item", "23")
    assert hih_id.startswith("HIH-")
    create = next(r for r in stub.requests if r["method"] == "POST" and r["path"].endswith("/work-items/23/hih"))
    assert create["body"]["requirement"] == {"what": "Mark todos", "why": "Overview: naïve"}
    assert create["body"]["base_commit"] == "abc1234"
    assert create["headers"]["authorization"] == "Bearer key-req-0123456789"

    # overlap is reported with the conflicting HIH
    assert main(["new", "--title", "b", "--what", "w", "--why", "y", "--work-item", "hih-server:23"]) == 1
    err = capsys.readouterr().err
    assert "overlap" in err and hih_id in err

    write(remote_project / "s.yaml", SECTIONS)
    assert main(["update", hih_id, "--file", "s.yaml"]) == 0
    patch = next(r for r in stub.requests if r["method"] == "PATCH")
    assert patch["headers"]["if-match"] == '"v1"'
    assert set(patch["body"]["sections"]) == {"acceptance_criteria", "falsification_criteria"}
    assert main(["transition", hih_id, "submit"]) == 0
    assert "draft → in_review" in capsys.readouterr().out

    # rejecting only with a reason (checked before the request), approving only by humans (server)
    sent = len(stub.requests)
    for name in ("reject", "falsify", "rework"):
        assert main(["transition", hih_id, name]) == 3
    assert not [r for r in stub.requests[sent:] if r["method"] == "POST"]
    assert main(["transition", hih_id, "verify", "--reason", "ok"]) == 1
    assert "_not_allowed" in capsys.readouterr().err  # server: actor_not_allowed (stub: author_not_allowed)
    monkeypatch.setenv("HIH_API_KEY", HUMAN)
    assert main(["transition", hih_id, "verify"]) == 0
    assert [r["body"] for r in stub.requests if r["path"].endswith("/transitions/verify")][-1] == {}
    out = capsys.readouterr().out
    assert "message M-1" in out and "in_review → verified" in out

    # the coding agent cannot edit the HIH (policy, 403) but can message it
    monkeypatch.setenv("HIH_API_KEY", CODING)
    assert main(["update", hih_id, "--file", "s.yaml"]) == 1
    assert main(["transition", hih_id, "rework", "--reason", "x"]) == 1
    write(remote_project / "q.yaml", "type: question\nbody: Time zone?\n")
    assert main(["message", hih_id, "--file", "q.yaml"]) == 0
    assert "blocked" in capsys.readouterr().out
    thread = open_store(remote_project).load_thread(hih_id)
    assert thread[-1]["author"]["kind"] == "coding_agent"

    assert main(["show", hih_id, "--thread", "--format", "json"]) == 0
    assert '"status": "verified"' in capsys.readouterr().out
    assert main(["status"]) == 0
    assert hih_id in capsys.readouterr().out


def test_revision_is_sent_with_content(remote_project, stub, capsys, monkeypatch):
    hih_id = _new(capsys, "--work-item", "23")
    store = open_store(remote_project)
    store.update_hih(hih_id, yamlio.loads(SECTIONS), None)
    store.transition(hih_id, "submit", None)
    revised = store.load_hih(hih_id)
    revised["assumptions"] = ["A user has a time zone."]
    res = store.message(hih_id, {"type": "hih_revision", "revision": {"reason": "Assumption"}}, revised=revised)
    assert res["accepted"] and res["version_after"] == 3
    sent = [r for r in stub.requests if r["method"] == "POST" and r["path"].endswith("/messages")][-1]["body"]
    assert sent["revision"]["content"] == {"assumptions": ["A user has a time zone."]}
    assert sent["revision"]["changed_sections"] == ["assumptions"]
    assert store.load_hih(hih_id)["assumptions"] == ["A user has a time zone."]


def test_if_match_and_error_mapping(remote_project, stub, capsys):
    hih_id = _new(capsys, "--work-item", "23")
    store = open_store(remote_project)
    doc = store.load_hih(hih_id)
    # someone else changed the HIH in between → 409 stale_version
    stub.store.update_hih(hih_id, {"assumptions": ["x"]}, {"kind": "human", "name": "x"})
    with pytest.raises(RuleError) as exc:
        store.client.patch(f"/hihs/{hih_id}", {"sections": {}}, if_match=f'"v{doc["version"]}"')
    assert exc.value.result["error"] == "stale_version"
    # missing If-Match → 412
    with pytest.raises(ApiError) as exc:
        store.client.patch(f"/hihs/{hih_id}", {"sections": {}})
    assert exc.value.status == 412
    # unknown HIH → 404 as StoreError
    with pytest.raises(StoreError, match="not found"):
        store.load_hih("HIH-zzzzzz")
    assert store.exists("HIH-zzzzzz") is False
    # rule violation with guard
    with pytest.raises(RuleError) as exc:
        store.transition(hih_id, "submit", None)
    assert exc.value.result == {"error": "guard_failed", "guard": "acceptance_criteria_present"}
    # frozen / not editable
    with pytest.raises(RuleError) as exc:
        store.client.post(f"/projects/{store.project}/work-items/99/hih", {"title": "x", "requirement": {}})
    assert exc.value.result["error"] == "unknown_work_item"


def test_scope_and_auth_errors(remote_project, stub, monkeypatch):
    monkeypatch.setenv("HIH_API_KEY", CI)
    store = open_store(remote_project)
    with pytest.raises(RuleError) as exc:
        store.list_hihs()
    assert exc.value.result["error"] == "forbidden"
    assert "No permission" in str(exc.value)
    secret = "wrong-key-abcdefghijkl"
    client = Client(stub.url, secret)
    with pytest.raises(ApiError) as exc:
        client.get("/me")
    assert exc.value.status == 401 and secret not in str(exc.value) and "hih login" in str(exc.value)
    with pytest.raises(StoreError, match="hih login"):
        Client(stub.url, None).get("/me")


def _closed_port_url() -> str:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


def test_offline_writes_fail_and_lint_skips(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HIH_API_KEY", "key-req-0123456789")
    args = ["init", "--name", "demo", "--level", "2", "--languages", "python", "--include", "src/**"]
    assert main([*args, "--server", _closed_port_url()]) == 0
    capsys.readouterr()
    with pytest.raises(ServerUnreachable):
        open_store(tmp_path).list_hihs()
    assert main(["new", "--title", "x", "--what", "y", "--why", "z", "--work-item", "23"]) == 3
    assert "not reachable" in capsys.readouterr().err

    write(
        tmp_path / "src" / "app.py",
        '"""App.\n\nHIH:\n    intent: Starts the app.\n    hih: HIH-zzzzzz\n"""\n',
    )
    assert main(["lint", "--format", "json"]) == 0
    captured = capsys.readouterr()
    assert "not reachable" in captured.err and "skipped" in captured.err
    report = yamlio.loads(captured.out)
    assert "HIH004" in report["skipped_rules"]
    # local data (ADL, configuration) is still validated offline
    assert main(["validate"]) == 0


def test_lint_uses_server_hih_list(remote_project, capsys):
    write(
        remote_project / "src" / "app.py",
        '"""App.\n\nHIH:\n    intent: Starts the app.\n    hih: HIH-zzzzzz\n"""\n',
    )
    assert main(["lint", "--format", "json"]) == 1
    report = yamlio.loads(capsys.readouterr().out)
    assert "HIH004" not in report["skipped_rules"]
    assert any(f["code"] == "HIH004" for f in report["findings"])


LESSON = """
title: Façade, due date compared with local server time
observation:
  text: Comparison without a time zone.
mechanism:
  kind: assumption_propagation
root_cause:
  category: spec_too_vague
  text: Time zone left open.
conflict_with: none
affected_agent: requirements_agent
affected_source: adl
correction: ADR on UTC.
"""


def test_lessons_in_server(remote_project, stub, capsys):
    write(remote_project / "lesson.yaml", LESSON)
    assert main(["lesson", "new", "--file", "lesson.yaml"]) == 0
    assert capsys.readouterr().out.strip().startswith("LL-")
    assert stub.lessons[0]["title"].startswith("Façade")
    assert open_store(remote_project).lessons()[0]["id"] == stub.lessons[0]["id"]
    write(remote_project / "bad.yaml", "title: x\n")
    assert main(["lesson", "new", "--file", "bad.yaml"]) == 3
    assert "Lesson is invalid" in capsys.readouterr().err


def test_response_shapes_are_tolerated():
    from hih_core.store.remote import _hih_from, _items, _message_id

    doc = {"id": "HIH-7k3f2q", "status": "draft", "version": 1}
    for shape in (doc, {"data": doc}, {"data": {"document": doc}}, {"hih": doc}, {"data": {"hih": {"document": doc}}}):
        assert _hih_from(shape) == doc
    assert _hih_from({"data": []}) is None
    for shape in ([doc], {"data": [doc]}, {"data": [{"document": doc}]}, {"items": [doc]}):
        assert _items(shape) == [doc]
    assert _message_id({"message": "M-3"}) == "M-3"
    assert _message_id({"message": {"id": "M-4"}}) == "M-4"
    assert _message_id({"id": "M-5"}) == "M-5"
    assert _message_id({"id": "HIH-7k3f2q"}) is None


def test_hooks_in_server_mode(remote_project, monkeypatch, capsys):
    import io
    import json
    import sys

    bad = write(remote_project / "src" / "bad.py", '"""Module.\n\n@hih owner: team\n"""\n')
    payload = {"tool_input": {"file_path": str(bad)}, "cwd": str(remote_project)}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert main(["lint", "--hook", "post-edit"]) == 2
    assert "HIH001" in json.loads(capsys.readouterr().out)["reason"]
    bad.unlink()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"cwd": str(remote_project)})))
    assert main(["lint", "--hook", "stop"]) == 0
