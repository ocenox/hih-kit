"""Shared pieces of both stores: errors, project root, actors, project configuration."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

from .. import spec, statemachine, validate, yamlio

META = ".hih"
HIH_DIR = "hih"
CONFIG = "config.yml"
ADL_PROTECTION = ("propose", "locked")  # project-config.schema.json `adl_protection`; the first is the default
MANAGED = ("spec_version", "id", "status", "version", "blocked", "status_log")


def build_dir(meta: Path) -> Path:
    """`.hih/build/`: local files that Git ignores."""
    path = meta / "build"
    path.mkdir(parents=True, exist_ok=True)
    (path / ".gitignore").write_text("*\n", encoding="utf-8")
    return path


class StoreError(Exception):
    """Usage or data problem (CLI exit code 3)."""


class ServerUnreachable(StoreError):
    """The hih-server could not be reached (network error, timeout)."""


# Codes the server may send that are not spec error codes (policy, scope).
SERVER_ERRORS = {
    "forbidden": "No permission for this action (project role, scope of the key or actor kind).",
    "http_403": "No permission for this action.",
    "http_409": "Conflict with the current state on the server.",
    "http_412": "Version check (If-Match) failed.",
    "http_422": "Rejected by the server.",
}


class RuleError(Exception):
    """Rejected by the rules (CLI exit code 1)."""

    def __init__(self, result: dict):
        code = result.get("error", "")
        if spec.error_text(code) == code and code in SERVER_ERRORS:
            text = f"{code}: {SERVER_ERRORS[code]}"
        else:
            text = statemachine.describe_error(result)
        if result.get("conflicting_hih"):
            text += f" (overlaps with {result['conflicting_hih']})"
        if result.get("details"):
            text += f" ({result['details']})"
        super().__init__(text)
        self.result = result


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def find_root(start: Path) -> Path | None:
    start = Path(start).resolve()
    for p in [start, *start.parents]:
        if (p / META).is_dir():
            return p
    return None


def parse_actor(value: str, role: str | None = None) -> dict:
    kind, sep, name = value.partition(":")
    kinds = spec.schemas()["common"]["$defs"]["actorKind"]["enum"]
    if not sep or kind not in kinds or not name:
        raise StoreError(f"Actor `{value}` is invalid, expected `<kind>:<name>` with kind from {', '.join(kinds)}")
    actor = {"kind": kind, "name": name}
    if role:
        actor["role"] = role
    return actor


def sections() -> list[str]:
    return spec.schemas()["ticket-message"]["$defs"]["section"]["enum"]


def ordered(doc: dict, schema_name: str) -> dict:
    order = list(spec.schemas()[schema_name]["properties"])
    return {k: doc[k] for k in sorted(doc, key=lambda k: order.index(k) if k in order else len(order))}


def slugify(name: str) -> str:
    """Project slug as required by project-config.schema.json."""
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    return slug or "project"


def config_path(root: Path) -> Path:
    return Path(root) / META / CONFIG


def read_config(root: Path) -> dict:
    """`.hih/config.yml` (schema/project-config.schema.json); an unquoted `spec: 0.2` is accepted."""
    path = config_path(root)
    if not path.exists():
        return {}
    cfg = yamlio.load(path) or {}
    if not isinstance(cfg, dict):
        raise StoreError(f"{META}/{CONFIG} does not contain a YAML object")
    if isinstance(cfg.get("spec"), (int, float)):
        cfg["spec"] = str(cfg["spec"])
    return cfg


def adl_protection(cfg) -> str:
    """`adl_protection` of a project configuration; anything unknown counts as `locked`."""
    value = cfg.get("adl_protection", ADL_PROTECTION[0]) if isinstance(cfg, dict) else None
    return value if value in ADL_PROTECTION else "locked"


def config_problems(cfg: dict) -> list[str]:
    return validate.errors("project-config", cfg)


def server_settings(cfg: dict) -> tuple[str, str] | None:
    """(base URL without trailing slash, project slug) or None if no server is configured."""
    server = cfg.get("server") or {}
    if not server.get("url"):
        return None
    return str(server["url"]).rstrip("/"), str(server.get("project") or cfg.get("project") or "")
