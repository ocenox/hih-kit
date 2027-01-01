from __future__ import annotations

import re

import pytest
from conftest import write

from hih_core import ids, spec
from hih_core.store import LocalStore, RuleError, StoreError, parse_actor
from hih_core.yamlio import dumps, loads, split_frontmatter

ACTOR = {"kind": "requirements_agent", "name": "req"}


def test_round_trip(project):
    store = LocalStore.open(project)
    doc = store.new_hih(
        "Title",
        "What",
        "Why",
        ACTOR,
        base_commit="0012345",
        fields={"assumptions": ["multi-line: naïve\nsecond line"], "id": "HIH-ignored"},
    )
    again = LocalStore.open(project / "hih").load_hih(doc["id"])
    assert again == doc
    assert again["base_commit"] == "0012345"  # stays a string, no octal/int
    assert again["id"] != "HIH-ignored"
    assert list(again)[:5] == ["spec_version", "id", "title", "status", "version"]
    assert store.load_thread(doc["id"]) == []
    assert store.validate_all() == []


def test_ids_random_and_valid():
    seen = {ids.new_hih_id() for _ in range(200)}
    assert len(seen) == 200
    assert all(re.fullmatch(spec.pattern("hihId"), i) for i in seen)
    assert re.fullmatch(spec.pattern("lessonId"), ids.new_lesson_id())
    assert not set("ilou") & set(ids.ALPHABET)


def test_new_id_avoids_taken(monkeypatch):
    values = iter(["HIH-aaaaaa", "HIH-bbbbbb"])
    monkeypatch.setattr(ids, "_random_suffix", lambda: next(values)[4:])
    assert ids.new_hih_id({"HIH-aaaaaa"}) == "HIH-bbbbbb"


def test_dates_stay_strings():
    front, body = split_frontmatter("---\nid: ADR-0001\ndate: 2026-10-01\n---\nText\n")
    assert front["date"] == "2026-10-01"
    assert body == "Text\n"
    assert loads(dumps({"at": "2026-10-20T09:15:00Z"}))["at"] == "2026-10-20T09:15:00Z"


def test_validate_reports_problems(project):
    store = LocalStore.open(project)
    doc = store.new_hih("Title", "What", "Why", ACTOR)
    write(
        project / ".hih/adl/ADR-0001-a.md", "---\nid: ADR-0002\ntitle: A\nstatus: superseded\ndate: '2026-01-01'\n---\n"
    )
    write(project / f"hih/{doc['id']}/thread.yaml", "- {id: M-1, hih: HIH-zzzzzz, hih_version: 9, type: comment}\n")
    problems = [m for _, m in store.validate_all()]
    assert any("file name" in m for m in problems)
    assert any("superseded_by" in m for m in problems)
    assert any("belongs to HIH-zzzzzz" in m for m in problems)
    assert any("hih_version 9" in m for m in problems)


def test_unquoted_spec_version_in_knowledge_config(project):
    write(project / ".hih/knowledge/config.yml", "spec: 0.2\nlevel: 1\n")
    assert LocalStore.open(project).knowledge_config()["spec"] == "0.2"


def test_rule_error_carries_code(project):
    store = LocalStore.open(project)
    doc = store.new_hih("Title", "What", "Why", ACTOR)
    with pytest.raises(RuleError) as exc:
        store.transition(doc["id"], "submit", ACTOR)
    assert exc.value.result == {"allowed": False, "error": "guard_failed", "guard": "acceptance_criteria_present"}
    with pytest.raises(RuleError) as exc:
        store.transition(doc["id"], "teleport", ACTOR)
    assert exc.value.result["error"] == "unknown_transition"


def test_stale_message_rejected(project):
    store = LocalStore.open(project)
    doc = store.new_hih("Title", "What", "Why", ACTOR)
    with pytest.raises(RuleError) as exc:
        store.message(doc["id"], {"type": "comment", "body": "x", "author": ACTOR, "hih_version": 7})
    assert exc.value.result["error"] == "stale_version"
    res = store.message(doc["id"], {"type": "comment", "body": "x", "author": ACTOR})
    assert res["accepted"] and res["transition"] is None


def test_parse_actor():
    assert parse_actor("human:petra.po", "stakeholder") == {"kind": "human", "name": "petra.po", "role": "stakeholder"}
    with pytest.raises(StoreError):
        parse_actor("robot:x")
    with pytest.raises(StoreError):
        parse_actor("human")
