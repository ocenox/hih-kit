"""login/logout/whoami, export, index --push and search (local and server mode)."""

from __future__ import annotations

import io
import json
import stat
import sys

import pytest
from conftest import git_commit_all, write

from hih_cli.main import main
from hih_core import credentials, spec, validate, yamlio
from hih_core.store import LocalStore

KEY = "key-human-0123456789"


def test_login_whoami_logout(remote_project, stub, monkeypatch, capsys, isolated_home):
    monkeypatch.delenv("HIH_API_KEY")
    assert main(["whoami"]) == 3
    assert "Not logged in" in capsys.readouterr().err

    monkeypatch.setattr(sys, "stdin", io.StringIO(KEY + "\n"))
    assert main(["login", "--key-stdin"]) == 0
    out = capsys.readouterr().out
    assert KEY not in out and "key-hu…" in out and "human:petra.po" in out
    path = isolated_home / ".config" / "hih" / "credentials.yaml"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    saved = yamlio.load(path)["servers"][stub.url]
    assert saved["api_key"] == KEY and saved["actor"] == "human:petra.po"

    assert main(["whoami"]) == 0
    out = capsys.readouterr().out
    assert KEY not in out and "Actor:    human:petra.po, role stakeholder" in out and "Project:  demo" in out
    assert main(["whoami", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["actor"]["kind"] == "human" and KEY not in json.dumps(data)

    # the environment variable wins over the file
    monkeypatch.setenv("HIH_API_KEY", "key-coding-0123456789")
    assert main(["whoami"]) == 0
    assert "coding_agent:hih-coding" in capsys.readouterr().out
    monkeypatch.delenv("HIH_API_KEY")

    assert main(["logout"]) == 0
    assert credentials.lookup(stub.url) == (None, None)
    assert main(["whoami"]) == 3


def test_login_rejects_bad_key(remote_project, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO("bad-key-0123456789abc\n"))
    assert main(["login", "--key-stdin"]) == 3
    err = capsys.readouterr().err
    assert "bad-key-0123456789abc" not in err and "hih login" in err


def test_login_needs_server(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["whoami"]) == 3
    assert "--server" in capsys.readouterr().err


def test_mask():
    assert credentials.mask("abcdefghijklmnopqrstuvwxyz") == "abcdef…(26 characters)"
    assert credentials.mask("short") == "****"
    assert credentials.mask(None) == "–"


def test_export_example_validates_with_adl(example, capsys):
    git_commit_all(example)
    assert main(["export", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert validate.errors("annotation-export", doc) == []
    assert doc["spec_version"] == spec.SPEC_VERSION and len(doc["commit"]) == 40
    assert {a["frontmatter"]["id"] for a in doc["adl"]} == {"ADR-0001", "ADR-0002", "ADR-0003"}
    assert all(a["path"].startswith(".hih/adl/") and a["body"].strip() for a in doc["adl"])
    assert any(r["key"] == "intent" and r["target"]["file"] == "src/todo/service.py" for r in doc["records"])
    assert all(r["commit"] == doc["commit"] for r in doc["records"])
    assert "base_commit" not in doc


def test_export_delta(example, capsys):
    base = git_commit_all(example)
    path = example / "src" / "todo" / "clock.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n# End\n", encoding="utf-8")
    git_commit_all(example, "clock")
    assert main(["export", "--json", "--base", base[:10], "--no-adl"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert validate.errors("annotation-export", doc) == []
    assert doc["base_commit"] == base and doc["files"] == ["src/todo/clock.py"]
    assert {r["target"]["file"] for r in doc["records"]} == {"src/todo/clock.py"}
    assert "adl" not in doc
    assert main(["export", "--base", "nichtda"]) == 3


def test_export_needs_git(example, capsys):
    assert main(["export"]) == 3
    assert "Git" in capsys.readouterr().err


def _server_example(example, stub, monkeypatch):
    cfg = yamlio.load(example / ".hih" / "config.yml")
    cfg.update({"spec": "0.3", "server": {"url": stub.url, "project": "demo"}})
    yamlio.dump(example / ".hih" / "config.yml", cfg)
    git_commit_all(example)


def test_index_push(example, stub, monkeypatch, capsys):
    _server_example(example, stub, monkeypatch)  # store stays local, the server only gets the index
    assert main(["index"]) == 0
    assert "Nothing sent" in capsys.readouterr().out and not stub.ingests
    assert main(["index", "--push"]) == 3  # no key
    monkeypatch.setenv("HIH_API_KEY", "key-ci-0123456789")
    assert main(["index", "--push"]) == 0
    out = capsys.readouterr().out
    assert "sent to" in out and "key-ci" not in out
    sent = stub.ingests[-1]
    assert validate.errors("annotation-export", sent) == [] and len(sent["adl"]) == 3
    req = [r for r in stub.requests if r["path"].endswith("/ingest")][-1]
    assert req["method"] == "POST" and req["headers"]["authorization"] == "Bearer key-ci-0123456789"


def test_index_push_sends_specification(example, stub, monkeypatch, capsys):
    hih_id = LocalStore.open(example).hih_ids()[0]
    main(["adr", "revise", "ADR-0002"])
    _server_example(example, stub, monkeypatch)
    monkeypatch.setenv("HIH_API_KEY", "key-ci-0123456789")
    assert main(["index", "--push"]) == 0 and "specification: sent" in capsys.readouterr().out
    assert [r["frontmatter"]["id"] for r in stub.ingests[-1]["adr_revisions"]] == ["ADR-0002"]
    sent = stub.docs[-1]
    assert sent["commit"] == stub.ingests[-1]["commit"] and f'id="{hih_id}"' in sent["html"]

    # HIHs on the server: the page leaves them out and links to them
    cfg = yamlio.load(example / ".hih" / "config.yml")
    yamlio.dump(example / ".hih" / "config.yml", {**cfg, "store": "server"})
    assert main(["index", "--push"]) == 0
    html = stub.docs[-1]["html"]
    assert f'href="{stub.url}/hih/HIH-' in html and 'id="hihs"' not in html and 'href="#hihs"' not in html
    assert "could not be read" not in html

    stub.docs = None  # an older server
    capsys.readouterr()
    assert main(["index", "--push"]) == 0 and "cannot show it yet" in capsys.readouterr().out


def test_index_push_without_server(example, capsys):
    git_commit_all(example)
    assert main(["index", "--push"]) == 3
    assert "server.url" in capsys.readouterr().err


def test_search_local(example, capsys):
    # non-ASCII search terms, case-insensitive: German on purpose
    write(example / "src" / "todo" / "de.py", '"""De.\n\nHIH:\n    intent: Prüft die Fälligkeit.\n"""\n')
    assert main(["search", "FÄLLIGKEIT"]) == 0
    assert "src/todo/de.py" in capsys.readouterr().out
    assert main(["search", "due", "UTC", "--limit", "3"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 3 and all("due" in line or "UTC" in line for line in out)
    assert main(["search", "UTC", "--key", "adr", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["source"] == "local" and all(h["key"] == "adr" for h in data["hits"])
    assert main(["search", "doesnotexist"]) == 0
    assert "No hits" in capsys.readouterr().out


def test_search_server_with_local_overlay(example, stub, monkeypatch, capsys):
    cfg = yamlio.load(example / ".hih" / "config.yml")
    cfg.update({"spec": "0.3", "store": "server", "server": {"url": stub.url, "project": "demo"}})
    yamlio.dump(example / ".hih" / "config.yml", cfg)
    git_commit_all(example)
    monkeypatch.setenv("HIH_API_KEY", "key-ci-0123456789")
    assert main(["index", "--push"]) == 0
    monkeypatch.setenv("HIH_API_KEY", "key-req-0123456789")
    capsys.readouterr()

    # change a file locally: its server hits are replaced by the local annotations
    path = example / "src" / "todo" / "clock.py"
    text = path.read_text(encoding="utf-8").replace("always with time zone UTC", "always with time zone UTC (locally)")
    path.write_text(text, encoding="utf-8")
    write(example / "src" / "todo" / "new.py", '"""New.\n\nHIH:\n    intent: New time zone UTC logic.\n"""\n')
    assert main(["search", "UTC", "--mode", "fts", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["source"] == "server" and data["overlay"]["base"] == "main"
    assert set(data["overlay"]["files"]) == {"src/todo/clock.py", "src/todo/new.py"}
    local = [h for h in data["hits"] if h["source"] == "local-changed"]
    assert any("(locally)" in h["value"] for h in local) and any(h["file"] == "src/todo/new.py" for h in local)
    server = [h for h in data["hits"] if h["source"] == "server"]
    assert server and all(h["file"] not in data["overlay"]["files"] for h in server)
    req = [r for r in stub.requests if r["path"].endswith("/search")][-1]
    assert req["query"]["mode"] == "fts" and req["query"]["q"] == "UTC"


@pytest.mark.parametrize("spec_value", ["0.2", "'0.2'", "'0.3'"])
def test_old_and_new_project_configs(project, spec_value, capsys):
    (project / ".hih" / "config.yml").write_text(f"spec: {spec_value}\nproject: demo\nstore: local\n")
    assert main(["validate"]) == 0
    assert main(["status"]) == 0


def test_invalid_store_mode(project, capsys):
    (project / ".hih" / "config.yml").write_text("spec: '0.3'\nproject: demo\nstore: cloud\n")
    assert main(["status"]) == 3
    assert "cloud" in capsys.readouterr().err
    (project / ".hih" / "config.yml").write_text("spec: '0.3'\nproject: demo\nstore: server\n")
    assert main(["status"]) == 3
    assert "server" in capsys.readouterr().err
