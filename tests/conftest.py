from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from hih_cli.main import main

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "greenfield-todo"


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Empty HIH project (level 2, python, src/**) as cwd."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HIH_ACTIVE", raising=False)
    monkeypatch.delenv("HIH_ACTOR", raising=False)
    assert main(["init", "--name", "demo", "--level", "2", "--languages", "python", "--include", "src/**"]) == 0
    return tmp_path


@pytest.fixture
def example(tmp_path, monkeypatch):
    """Copy of examples/greenfield-todo as cwd."""
    dst = tmp_path / "greenfield-todo"
    shutil.copytree(EXAMPLE, dst)
    monkeypatch.chdir(dst)
    monkeypatch.delenv("HIH_ACTIVE", raising=False)
    return dst


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


os.environ.setdefault("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory, monkeypatch):
    """Temporary HOME: credentials never touch the real ~/.config/hih."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("HIH_API_KEY", raising=False)
    monkeypatch.delenv("HIH_PROJECT_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    return home


@pytest.fixture
def stub(tmp_path_factory):
    from stub_server import StubServer

    with StubServer(tmp_path_factory.mktemp("server")) as server:
        yield server


@pytest.fixture
def remote_project(tmp_path, monkeypatch, stub):
    """Server-mode project (`store: server`) against the stub, logged in as requirements agent via HIH_API_KEY."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HIH_ACTIVE", raising=False)
    monkeypatch.delenv("HIH_ACTOR", raising=False)
    monkeypatch.setenv("HIH_API_KEY", "key-req-0123456789")
    args = ["init", "--name", "demo", "--level", "2", "--languages", "python", "--include", "src/**"]
    assert main([*args, "--server", stub.url]) == 0
    return tmp_path


def git_commit_all(root: Path, message: str = "stand") -> str:
    import subprocess

    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.org",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.org",
    }
    if not (root / ".git").exists():
        subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", message, "--allow-empty"], check=True, env=env)
    out = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True, env=env, capture_output=True)
    return out.stdout.decode().strip()
