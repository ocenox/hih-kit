"""HIHs and ADRs do not block each other, revisions of ADRs, HIH011 (hih-spec docs/method.md)."""

from __future__ import annotations

import pytest
from conftest import git_commit_all, write

from hih_cli.main import main
from hih_core import adl, inbox, lint
from hih_core.store import LocalStore, RuleError, StoreError, open_store

REQ = {"kind": "requirements_agent", "name": "req"}
HUMAN = {"kind": "human", "name": "petra", "role": "stakeholder"}
CODER = {"kind": "coding_agent", "name": "hih-coding"}
ADR = "---\nid: ADR-0001\ntitle: Repository layer\nstatus: accepted\ndate: '2026-09-01'\n---\n\n# ADR-0001\n\nText.\n"
SECTIONS = {
    "acceptance_criteria": [{"id": "AC-1", "pattern": "event_driven", "text": "When x, the system shall y."}],
    "falsification_criteria": [{"id": "F-1", "text": "y does not happen."}],
    "applied_decisions": [{"adr": "ADR-0001", "reason": "Persistence"}],
}
FAKE = "sha256:" + "f" * 64


def _report(digest: str | None = None) -> dict:
    report: dict = {"commits": ["abc1234"], "lint": {"errors": 0, "warnings": 0}}
    if digest:
        report["adl_digest"] = digest
    return {"type": "implementation_report", "author": CODER, "body": "done", "report": report}


def _verified(project) -> tuple[LocalStore, str]:
    write(project / ".hih/adl/ADR-0001-repository.md", ADR)
    store = LocalStore.open(project)
    doc = store.new_hih("T", "W", "Y", REQ, base_commit="abc1234", fields=SECTIONS)
    store.transition(doc["id"], "submit", REQ)
    res = store.transition(doc["id"], "verify", HUMAN, reason="fits")
    assert res["status_after"] == "verified"
    return store, doc["id"]


def test_digest_ignores_path_order_and_line_endings():
    a = {"path": "a.md", "frontmatter": {"id": "ADR-0002", "title": "B"}, "body": "\r\n# B\r\n\r\n"}
    b = {"path": "x.md", "frontmatter": {"title": "A", "id": "ADR-0001"}, "body": "  A\n"}
    same = [{"frontmatter": {"id": "ADR-0001", "title": "A"}, "body": "A"}, {**a, "body": "# B"}]
    assert adl.digest([a, b]) == adl.digest(same)
    assert adl.digest([a, b]) != adl.digest([a, {**b, "body": "A2"}])
    assert adl.digest([]).startswith("sha256:")


def test_adrs_do_not_block_hihs(project, capsys):
    store, hih_id = _verified(project)
    assert "adl_digest" not in store.load_hih(hih_id)
    assert main(["adr", "new", "--title", "New component"]) == 0
    assert main(["adr", "accept", "ADR-0002"]) == 0
    assert "/hih-decide check ADR-0002" in capsys.readouterr().out
    store.create_adr("Still a proposal")
    applied = [{"adr": a, "reason": "x"} for a in ("ADR-0003", "ADR-0099")]
    fields = {**SECTIONS, "applied_decisions": applied}
    other = store.new_hih("T", "W", "Y", REQ, base_commit="abc1234", fields=fields)["id"]
    store.transition(other, "submit", REQ)
    assert store.transition(other, "verify", HUMAN)["status_after"] == "verified"
    for i in (hih_id, other):
        assert store.message(i, _report())["status_after"] == "implemented"
    assert store.validate_all() == []


def test_accepted_version_stays_in_force_until_the_revision_is_accepted(project, monkeypatch, capsys):
    store, _ = _verified(project)
    path = project / ".hih/adl/ADR-0001-repository.md"
    assert main(["adr", "revise", "ADR-0001"]) == 0
    revision = project / capsys.readouterr().out.strip()
    assert revision == project / ".hih/adr-revisions" / path.name and "status: proposed" in revision.read_text("utf-8")
    revision.write_text(revision.read_text("utf-8").replace("Text.", "New text."), "utf-8")
    assert store.revise_adr("ADR-0001") == revision and "New text." in revision.read_text("utf-8")  # kept
    assert path.read_text("utf-8") == ADR and store.adl()[0]["status"] == "accepted"
    assert [(i["kind"], i["id"]) for i in inbox.items(store)] == [("adr", "ADR-0001")]
    monkeypatch.setenv("HIH_ACTOR", "coding_agent:x")
    assert main(["adr", "reject", "ADR-0001"]) == 3 and revision.is_file()
    monkeypatch.delenv("HIH_ACTOR")
    assert main(["adr", "reject", "ADR-0001"]) == 0
    assert not revision.exists() and path.read_text("utf-8") == ADR and store.pending_checks() == []
    assert main(["adr", "reject", "ADR-0001"]) == 3

    store.write_adr("ADR-0001", body="Better text.")  # a human in hih-gui: also a revision
    assert path.read_text("utf-8") == ADR and store.validate_all() == []
    good = revision.read_text("utf-8")
    revision.write_text(good.replace("ADR-0001", "ADR-0007", 1), "utf-8")
    assert store.validate_all() != []
    with pytest.raises(StoreError, match="revision is invalid"):
        store.accept_adrs(["ADR-0001"])
    revision.write_text(good, "utf-8")
    assert store.accept_adrs(["ADR-0001"]) == [("ADR-0001", True)]
    assert "Better text." in path.read_text("utf-8") and store.adl()[0]["status"] == "accepted"
    assert not revision.exists() and store.pending_checks() == ["ADR-0001"]
    assert [i["kind"] for i in inbox.items(store)] == ["check"]
    assert main(["adr", "checked", "ADR-0009"]) == 3
    assert main(["adr", "checked", "ADR-0001"]) == 0 and store.pending_checks() == []
    store.create_adr("Proposal")
    with pytest.raises(StoreError, match="only an accepted ADR"):
        store.revise_adr("ADR-0002")


def test_reason_is_optional_for_approvals_only(project):
    store, hih_id = _verified(project)
    assert store.load_thread(hih_id)[0]["verification"]["reason"] == "fits"
    other = store.new_hih("T", "W", "Y", REQ, base_commit="abc1234", fields=SECTIONS)["id"]
    store.transition(other, "submit", REQ)
    for reason in (None, "", "  "):
        with pytest.raises(StoreError, match="reason"):
            store.transition(other, "reject", HUMAN, reason=reason)
    store.transition(other, "verify", HUMAN, reason="")
    assert store.load_thread(other)[-1]["verification"] == {"phase": 2, "outcome": "approved"}
    store.message(other, _report())
    for name in ("falsify", "rework"):
        with pytest.raises(StoreError, match="reason"):
            store.transition(other, name, HUMAN)
    assert store.transition(other, "accept", HUMAN)["status_after"] == "confirmed"
    assert store.load_thread(other)[-1]["verification"] == {"phase": 4, "outcome": "confirmed"}
    assert store.validate_all() == []


def test_remote_store_sends_local_digest(remote_project, stub, capsys):
    write(remote_project / ".hih/adl/ADR-0001-repository.md", ADR)
    store = open_store(remote_project)
    doc = store.new_hih("T", "W", "Y", None, base_commit="abc1234", fields={"work_item": {"key": "23"}})
    with pytest.raises(RuleError):
        store.message(doc["id"], _report(FAKE))  # draft: rejected by the server, but sent
    sent = [r for r in stub.requests if r["method"] == "POST" and r["path"].endswith("/messages")][-1]["body"]
    assert sent["report"]["adl_digest"] == adl.digest(adl.entries(store)) != FAKE


# -- HIH011 -----------------------------------------------------------------------------------------


def _git_project(project):
    write(project / ".hih/adl/ADR-0001-repository.md", ADR)
    write(project / "src/app.py", '"""Module."""\n')
    git_commit_all(project)
    return LocalStore.open(project)


def _codes(result) -> list[tuple[str, str]]:
    return [(f.code, f.file) for f in result.findings]


def test_hih011_mixed_diff(project):
    store = _git_project(project)
    write(project / "src/app.py", '"""Module, changed: naïve."""\n')
    (project / ".hih/adl/ADR-0001-repository.md").unlink()  # deleted ADRs count as well
    write(project / ".hih/adl/ADR-0002-new.md", ADR.replace("ADR-0001", "ADR-0002"))
    result = lint.run(store, diff_base="HEAD")
    assert ("HIH011", ".hih/adl/ADR-0001-repository.md") in _codes(result)
    assert ("HIH011", ".hih/adl/ADR-0002-new.md") in _codes(result)
    assert all(f.line == 1 and f.severity == "error" for f in result.findings if f.code == "HIH011")


def test_hih011_adl_only_diff_and_without_diff(project):
    store = _git_project(project)
    write(project / ".hih/adl/ADR-0002-new.md", ADR.replace("ADR-0001", "ADR-0002"))
    assert "HIH011" not in {c for c, _ in _codes(lint.run(store, diff_base="HEAD"))}
    write(project / "src/app.py", '"""Module, changed: naïve."""\n')
    result = lint.run(store)
    assert "HIH011" in result.skipped_rules and "HIH011" not in {c for c, _ in _codes(result)}
