"""ADL digest `adl_digest` of hih-spec 0.6 to 0.7.10, only for servers that still require it in the report.

Since 0.7.11 neither the kit nor the spec evaluates it: HIHs and ADRs do not block each other.
"""

from __future__ import annotations

import hashlib
import json

from . import validate


def _normalize_body(body: str | None) -> str:
    body = (body or "").replace("\r\n", "\n").replace("\r", "\n")
    return body.strip(" \t\n")


def canonical_json(value) -> str:
    """Keys sorted by code point, no whitespace, UTF-8; only `"`, `\\` and control characters escaped."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(entries: list[dict]) -> str:
    """`sha256:<hex>` over `[{body, frontmatter}]`, sorted by `frontmatter.id`."""
    items = [{"frontmatter": e["frontmatter"], "body": _normalize_body(e.get("body"))} for e in entries]
    items.sort(key=lambda e: str(e["frontmatter"].get("id", "")))
    return "sha256:" + hashlib.sha256(canonical_json(items).encode("utf-8")).hexdigest()


def entries(store) -> list[dict]:
    """ADRs of the working tree (`.hih/adl/`) as export items. Invalid ADRs are left out, exactly as
    in the export, so the digest equals the one the server forms from its mirror."""
    out = []
    for path, front, body in store.adr_files():
        if not isinstance(front, dict) or validate.errors("adr", front):
            continue
        out.append({"path": store.rel(path), "frontmatter": front, "body": body})
    return out


def report_digest(items: list[dict], recorded: str | None) -> str:
    """Digest for an `implementation_report`: leaves out ADRs added after the verification.

    ADR numbers only increase, so new ADRs are at the end of the sorted list. `recorded` is the
    `adl_digest` of the HIH; if no shortened list matches it, an ADR of the verified state has changed.
    """
    items = sorted(items, key=lambda e: str(e["frontmatter"].get("id", "")))
    if recorded and any(digest(items[:n]) == recorded for n in range(len(items), -1, -1)):
        return recorded
    return digest(items)
