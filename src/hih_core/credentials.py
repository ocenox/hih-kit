"""API keys for hih-server.

Lookup order: environment variable `HIH_API_KEY`, then `~/.config/hih/credentials.yaml`
(`$XDG_CONFIG_HOME/hih/credentials.yaml` if set), keyed by server URL. The file is written
with mode 0600. Keys are never printed; use `mask()` for display.
"""

from __future__ import annotations

import contextlib
import os
from datetime import UTC, datetime
from pathlib import Path

from . import yamlio

ENV = "HIH_API_KEY"


def normalize_url(url: str) -> str:
    return url.strip().rstrip("/")


def credentials_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "hih" / "credentials.yaml"


def _load() -> dict:
    path = credentials_path()
    if not path.is_file():
        return {}
    data = yamlio.load(path) or {}
    return data if isinstance(data, dict) else {}


def _save(data: dict) -> None:
    path = credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        path.parent.chmod(0o700)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(yamlio.dumps(data))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def lookup(url: str) -> tuple[str | None, str | None]:
    """(key, source) with source `env` or the credentials file path; (None, None) if missing."""
    env = os.environ.get(ENV, "").strip()
    if env:
        return env, ENV
    entry = (_load().get("servers") or {}).get(normalize_url(url)) or {}
    key = entry.get("api_key") if isinstance(entry, dict) else None
    return (key, str(credentials_path())) if key else (None, None)


def store(url: str, key: str, info: dict | None = None) -> Path:
    data = _load()
    servers = data.setdefault("servers", {})
    entry = {"api_key": key, "saved_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if info:
        entry.update(info)
    servers[normalize_url(url)] = entry
    _save(data)
    return credentials_path()


def remove(url: str) -> bool:
    data = _load()
    servers = data.get("servers") or {}
    if normalize_url(url) not in servers:
        return False
    del servers[normalize_url(url)]
    _save(data)
    return True


def mask(key: str | None) -> str:
    """Display form of a key: only a short prefix, never the secret part."""
    if not key:
        return "–"
    if len(key) <= 12:
        return "****"
    return f"{key[:6]}…({len(key)} characters)"
