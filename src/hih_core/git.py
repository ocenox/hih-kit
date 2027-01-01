"""Small git helpers: HEAD, changed files and added lines for `hih lint --diff`."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def _git(root: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return None
    return proc.stdout if proc.returncode == 0 else None


def is_repo(root: Path) -> bool:
    return _git(root, "rev-parse", "--is-inside-work-tree") is not None


def head(root: Path, short: bool = True) -> str | None:
    out = _git(root, "rev-parse", *(["--short"] if short else []), "HEAD")
    return out.strip() if out else None


def toplevel(root: Path) -> Path | None:
    out = _git(root, "rev-parse", "--show-toplevel")
    return Path(out.strip()) if out else None


class GitError(RuntimeError):
    pass


def added_lines(root: Path, base: str) -> dict[str, set[int]]:
    """Added/changed lines per file (relative to `root`) between `base` and the working tree.

    Untracked files count as entirely added.
    """
    top = toplevel(root)
    if top is None:
        raise GitError(f"{root} is not a Git repository")
    out = _git(root, "diff", "-U0", "--no-color", "--no-ext-diff", base, "--", ".")
    if out is None:
        raise GitError(f"git diff against `{base}` failed")
    root = root.resolve()
    result: dict[str, set[int]] = {}
    current: set[int] | None = None
    for line in out.splitlines():
        if line.startswith("+++ "):
            name = line[4:]
            current = None
            if name != "/dev/null":
                rel = _relative(top, root, name[2:] if name.startswith("b/") else name)
                if rel is not None:
                    current = result.setdefault(rel, set())
        elif current is not None and (m := HUNK.match(line)):
            start, count = int(m.group(1)), int(m.group(2) or 1)
            current.update(range(start, start + count))
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "--", ".") or ""
    for name in untracked.splitlines():
        path = root / name
        if path.is_file():
            try:
                n = len(path.read_text(encoding="utf-8").split("\n"))
            except (UnicodeDecodeError, OSError):
                continue
            result[path.relative_to(root).as_posix()] = set(range(1, n + 1))
    return result


def _relative(top: Path, root: Path, name: str) -> str | None:
    try:
        return (top / name).resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def rev_parse(root: Path, rev: str) -> str | None:
    out = _git(root, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    return out.strip() if out else None


def branch(root: Path) -> str | None:
    out = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    name = out.strip() if out else None
    return name if name and name != "HEAD" else None


def remote_url(root: Path, remote: str = "origin") -> str | None:
    out = _git(root, "remote", "get-url", remote)
    return out.strip() if out else None


def strip_credentials(url: str) -> str:
    """Clone URL without user/token (`https://user:token@host/x.git` → `https://host/x.git`)."""
    return re.sub(r"^(\w+://)[^/@]+@", r"\1", url)


def default_branch(root: Path) -> str | None:
    """`origin/HEAD` target, else `origin/main`, `main`, `origin/master`, `master` (first that exists)."""
    out = _git(root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if out and out.strip():
        return out.strip()
    for candidate in ("origin/main", "main", "origin/master", "master"):
        if rev_parse(root, candidate):
            return candidate
    return None


def changed_files(root: Path, base: str, head: str | None = None) -> list[str]:
    """Files (relative to `root`) changed between `base` and `head` (or the working tree incl. untracked),
    deleted files included."""
    top = toplevel(root)
    if top is None:
        raise GitError(f"{root} is not a Git repository")
    args = ["diff", "--name-only", "--no-color", "--no-ext-diff", base]
    if head:
        args.append(head)
    out = _git(root, *args, "--", ".")
    if out is None:
        raise GitError(f"git diff against `{base}` failed")
    root = root.resolve()
    names = {rel for line in out.splitlines() if line and (rel := _relative(top, root, line)) is not None}
    if head is None:
        untracked = _git(root, "ls-files", "--others", "--exclude-standard", "--", ".") or ""
        names |= {line for line in untracked.splitlines() if line}
    return sorted(names)
