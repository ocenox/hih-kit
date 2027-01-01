"""`hih export --json`: annotation export per schema/annotation-export.schema.json, with the ADL.

This is the payload of the CI ingest (`hih index --push`). The server never sees source code,
only these records and the ADL frontmatter and text.
"""

from __future__ import annotations

from . import git, lint, spec, validate
from .annotations import sidecar
from .store.common import StoreError, now


def repository_name(store) -> str:
    url = git.remote_url(store.root)
    if url:
        return git.strip_credentials(url)
    return str(store.config().get("project") or store.root.name)


def _adr_entries(store, files) -> list[dict]:
    """ADR files as export items; invalid ones are left out."""
    return [
        {"path": store.rel(path), "frontmatter": front, "body": body}
        for path, front, body in files
        if isinstance(front, dict) and not validate.errors("adr", front)
    ]


def delta_files(root, changed: list[str], config: dict) -> list[str]:
    """Files whose records the receiver replaces (`target.file`).

    A changed or deleted sidecar `<file>.hih.md` stands for its referent `<file>`, whose sidecar
    records are re-exported; a changed file without a binding counts if it has a sidecar.
    """
    out: set[str] = set()
    for f in changed:
        if sidecar.is_sidecar(f):
            if lint.lintable(f, config):
                out.add(sidecar.referent_of(f))
        elif lint.lintable(f, config) or (root / sidecar.sidecar_of(f)).is_file():
            out.add(f)
    return sorted(out)


def build(store, base: str | None = None, include_adl: bool = True) -> dict:
    """Full export, or a delta against `base` (only files changed between `base` and HEAD)."""
    root = store.root
    if not git.is_repo(root):
        raise StoreError("Export needs a Git repository (commit of the exported state)")
    commit = git.head(root, short=False)
    if not commit:
        raise StoreError("Export needs at least one commit")
    config = store.knowledge_config()
    doc: dict = {"spec_version": spec.SPEC_VERSION, "repository": repository_name(store)}
    branch = git.branch(root)
    if branch:
        doc["branch"] = branch
    doc["commit"] = commit
    if base:
        base_commit = git.rev_parse(root, base)
        if not base_commit:
            raise StoreError(f"Base `{base}` is not a commit")
        files = delta_files(root, git.changed_files(root, base_commit, commit), config)
        doc["base_commit"] = base_commit
        doc["files"] = files
        # each file plus its sidecar; records at the wrong place are dropped by `effective_records`
        candidates = [p for f in files for p in (f, sidecar.sidecar_of(f))]
        parse = [p for p in candidates if (root / p).is_file() and lint.lintable(p, config)]
    else:
        parse = lint.project_files(root, config)
    doc["generated_at"] = now()
    results = lint.parse_paths(root, parse)
    records = [{**rec, "commit": commit} for rec in lint.effective_records(results, config, lint.exists_in(root))]
    doc["records"] = records
    if include_adl and store.has_adl():
        doc["adl"] = _adr_entries(store, store.adr_files())
        if revisions := _adr_entries(store, store.revisions().values()):
            doc["adr_revisions"] = revisions
    problems = validate.errors("annotation-export", doc)
    if problems:
        raise StoreError("Export violates annotation-export.schema.json: " + "; ".join(problems[:5]))
    return doc
