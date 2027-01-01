"""YAML reading and writing for the local store.

Dates stay strings (the schemas expect `YYYY-MM-DD`, not `datetime.date`); multi-line
strings are written as literal blocks so that YAML files stay readable in reviews.
"""

from __future__ import annotations

from pathlib import Path

import yaml


class _Loader(yaml.SafeLoader):
    pass


_Loader.yaml_implicit_resolvers = {
    key: [r for r in resolvers if r[0] != "tag:yaml.org,2002:timestamp"]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


class _Dumper(yaml.SafeDumper):
    pass


def _str_representer(dumper: yaml.SafeDumper, data: str):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _str_representer)


def loads(text: str):
    return yaml.load(text, Loader=_Loader)


def load(path: Path):
    return loads(path.read_text(encoding="utf-8"))


def dumps(data) -> str:
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100, default_flow_style=False)


def dump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(dumps(data), encoding="utf-8")
    tmp.replace(path)


def split_frontmatter(text: str) -> tuple[dict | None, str]:
    """Markdown with YAML frontmatter (`---` … `---`) into (frontmatter, body)."""
    if not text.startswith("---"):
        return None, text
    lines = text.split("\n")
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            front = loads("\n".join(lines[1:i])) or {}
            return front, "\n".join(lines[i + 1 :])
    return None, text


def set_frontmatter_status(text: str, status: str) -> str:
    """`text` with top-level `status` set in the frontmatter; everything else stays byte for byte.

    Unusual notations (quoted key, flow mapping, missing key) fall back to a rewritten frontmatter.
    """
    front, body = split_frontmatter(text)
    if not isinstance(front, dict):
        raise ValueError("YAML frontmatter is missing")
    if front.get("status") == status:
        return text
    lines = text.split("\n")
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    for i in range(1, end):
        if lines[i].startswith("status:"):
            lines[i] = f"status: {status}" + ("\r" if lines[i].endswith("\r") else "")
    out = "\n".join(lines)
    try:
        if split_frontmatter(out)[0] == {**front, "status": status}:
            return out
    except yaml.YAMLError:
        pass
    return join_frontmatter({**front, "status": status}, body)


def join_frontmatter(front: dict, body: str) -> str:
    return f"---\n{dumps(front)}---\n{body}"
