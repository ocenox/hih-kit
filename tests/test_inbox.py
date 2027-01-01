"""`hih inbox`, the human's options per HIH and `write_adr` (used by hih-gui)."""

from __future__ import annotations

import json
import sys

import pytest

from hih_cli.main import main
from hih_core import inbox
from hih_core.store import LocalStore, StoreError

HUMAN = {"kind": "human", "name": "t"}
AGENT = {"kind": "coding_agent", "name": "c"}
SECTIONS = {
    "base_commit": "abc1234",
    "acceptance_criteria": [{"id": "AC-1", "pattern": "ubiquitous", "text": "The system shall greet the café."}],
    "falsification_criteria": [{"id": "F-1", "text": "No greeting."}],
}


@pytest.fixture
def store(project):
    s = LocalStore(project)
    for title in ("One", "Two"):
        s.create_adr(title)
    return s


def _kinds(store):
    return [(i["kind"], i["id"]) for i in inbox.items(store)]


def test_order_and_life_cycle(store):
    fields = {
        **SECTIONS,
        "applied_decisions": [{"adr": "ADR-0002", "reason": "x"}],
        "open_questions": [{"id": "Q-1", "text": "How to greet the café?", "resolved": False}],
    }
    hid = store.new_hih("Café greeting", "W", "Y", HUMAN, fields=fields)["id"]
    # ADRs come first, the ones a HIH refers to before the others
    assert _kinds(store) == [("adr", "ADR-0002"), ("adr", "ADR-0001"), ("question", hid)]
    assert inbox.items(store)[0]["needed_by"] == [hid]
    store.transition(hid, "submit", HUMAN)
    verify = next(o for o in inbox.options(store.load_hih(hid), store.adl()) if o["name"] == "verify")
    assert verify["blockers"] == ["Open questions: Q-1"]
    assert verify["takes_reason"] and not verify["needs_reason"]
    questions = [{"id": "Q-1", "text": "How to greet the café?", "resolved": True, "answer": "Hello"}]
    store.update_hih(hid, {"open_questions": questions}, HUMAN)
    store.accept_adrs(["ADR-0001", "ADR-0002"])
    assert _kinds(store) == [("check", "ADR-0001"), ("check", "ADR-0002"), ("verify", hid)]
    store.adr_checked(["ADR-0001", "ADR-0002"])
    assert _kinds(store) == [("verify", hid)]
    store.transition(hid, "verify", HUMAN, reason="fits")
    assert _kinds(store) == []
    store.message(hid, {"type": "deviation", "author": AGENT, "body": "Does not work", "proposal": "Differently"})
    (item,) = inbox.items(store)
    assert (item["kind"], item["ref"], item["text"]) == ("message", "M-2", "Does not work\nDifferently")


def test_human_approves_a_draft_directly(store):
    fields = {**SECTIONS, "open_questions": [{"id": "Q-1", "text": "?", "resolved": False}]}
    hid = store.new_hih("T", "W", "Y", HUMAN, fields=fields)["id"]
    verify, submit = inbox.options(store.load_hih(hid), store.adl())
    assert (verify["name"], verify["via"], submit["name"], submit["via"]) == ("verify", ["submit"], "submit", [])
    with pytest.raises(StoreError, match="Open questions: Q-1"):
        inbox.decide(store, hid, "verify", HUMAN)
    assert store.load_hih(hid)["status"] == "draft"  # nothing half done
    store.update_hih(hid, {"open_questions": None}, HUMAN)
    task = inbox.items(store)[-1]
    assert (task["kind"], task["text"]) == ("verify", "")
    inbox.decide(store, hid, "verify", HUMAN)
    doc = store.load_hih(hid)
    assert doc["status"] == "verified"
    assert [e["transition"] for e in doc["status_log"]] == ["create", "submit", "verify"]
    with pytest.raises(StoreError, match="not possible in status `verified`"):
        inbox.decide(store, hid, "verify", HUMAN)
    empty = store.new_hih("Empty", "W", "Y", HUMAN)["id"]
    assert (("verify", empty) not in _kinds(store)) and store.validate_all() == []


def test_open_question_does_not_make_an_adr_needed(store):
    question = {"id": "Q-1", "text": "Which option instead of ADR-0002?", "resolved": False}
    store.new_hih("T", "W", "Y", HUMAN, fields={**SECTIONS, "open_questions": [question]})
    assert [(i["id"], i["needed_by"]) for i in inbox.items(store)[:2]] == [("ADR-0001", []), ("ADR-0002", [])]


def test_reason_only_where_something_has_to_change(store):
    expected = {
        "draft": {"verify": (True, False), "submit": (False, False)},
        "in_review": {"verify": (True, False), "reject": (True, True)},
        "implemented": {"accept": (True, False), "falsify": (True, True), "rework": (True, True)},
    }
    for status, names in expected.items():
        options = inbox.options({"status": status}, [])
        assert {o["name"]: (o["takes_reason"], o["needs_reason"]) for o in options} == names


def test_labels_cover_the_status_machine(store):
    from hih_core import spec

    human = {n for n, t in spec.status_machine()["transitions"].items() if "human" in t["actors"]}
    assert human - set(inbox.LABELS) == {"implement", "revise_content"}


def test_cli(store, capsys):
    capsys.readouterr()
    assert main(["inbox"]) == 0
    out = capsys.readouterr().out
    assert "demo  (2 open)" in out and "→ hih adr accept ADR-0001" in out
    assert main(["inbox", "--all", str(store.root), "--format", "json"]) == 0
    assert [len(p["items"]) for p in json.loads(capsys.readouterr().out)] == [2]
    broken = store.root / "sub/.hih/config.yml"
    broken.parent.mkdir(parents=True)
    broken.write_text("a: [\n", "utf-8")
    assert main(["inbox", "--all", str(store.root)]) == 0
    out = capsys.readouterr().out
    assert "not readable" in out and "demo  (2 open)" in out
    store.accept_adrs(["ADR-0001", "ADR-0002"])
    store.adr_checked(["ADR-0001", "ADR-0002"])
    assert main(["inbox"]) == 0
    assert "Nothing open" in capsys.readouterr().out
    assert main(["inbox", "--all", "/does/not/exist"]) == 3


def test_write_adr(store):
    path = store.adr_files()[0][0]
    before = path.read_text("utf-8")
    store.write_adr("ADR-0001", body="New text\n\n")
    assert path.read_text("utf-8") == before.split("---\n")[0] + "---\n" + before.split("---\n")[1] + "---\nNew text\n"
    store.write_adr("ADR-0001", status="superseded", superseded_by="ADR-0002")
    assert store.adl()[0]["superseded_by"] == "ADR-0002"
    store.write_adr("ADR-0001", status="accepted", title="New")
    assert store.adl()[0]["title"] == "New" and "superseded_by" not in store.adl()[0]
    assert store.adr_files()[0][2] == "New text\n"
    for kw in ({"status": "superseded"}, {"status": "superseded", "superseded_by": "ADR-0001"}, {"title": " "}):
        with pytest.raises(StoreError):
            store.write_adr("ADR-0001", **kw)
    assert store.validate_all() == []


def test_gui_missing(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "hih_gui", None)
    assert main(["gui", "--port", "1"]) == 3
    assert "not installed" in capsys.readouterr().err
