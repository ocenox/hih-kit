"""OpenAPI documents of the project (`openapi` in `.hih/config.yml`) as a section of the specification.

The project generates these files from its code; `hih docs` only reads them. OpenAPI 3.0 and 3.1 as
JSON or YAML. The documents are not validated: what does not have the expected form is left out.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
LIMITS = {
    "minimum": "at least",
    "exclusiveMinimum": "more than",
    "maximum": "at most",
    "exclusiveMaximum": "less than",
    "multipleOf": "multiple of",
    "minLength": "minimum length",
    "maxLength": "maximum length",
    "minItems": "minimum number",
    "maxItems": "maximum number",
    "pattern": "pattern",
}
MAX_DEPTH = 6  # of nested schemas without a name
OTHER = "Other"

esc = html.escape


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _str(value) -> str:
    return value if isinstance(value, str) else ""


@dataclass
class Operation:
    method: str
    path: str
    data: dict
    parameters: list[dict]


@dataclass
class Api:
    path: str  # file, relative to the project
    doc: dict
    title: str
    tags: dict[str, list[Operation]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        declared = [_str(_dict(t).get("name")) for t in _list(self.doc.get("tags"))]
        groups: dict[str, list[Operation]] = {t: [] for t in declared if t}
        for source, prefix in (("paths", ""), ("webhooks", "webhook ")):
            for path, item in _dict(self.doc.get(source)).items():
                item = self.resolve(item)
                shared = [self.resolve(p) for p in _list(item.get("parameters"))]
                for method in METHODS:
                    data = item.get(method)
                    if not isinstance(data, dict):
                        continue
                    own = [self.resolve(p) for p in _list(data.get("parameters"))]
                    names = {(p.get("in"), p.get("name")) for p in own}
                    params = [p for p in shared if (p.get("in"), p.get("name")) not in names] + own
                    tag = next(filter(None, map(_str, _list(data.get("tags")))), OTHER)
                    groups.setdefault(tag, []).append(Operation(method, f"{prefix}{path}", data, params))
        self.tags = {t: ops for t, ops in groups.items() if ops}

    @property
    def info(self) -> dict:
        return _dict(self.doc.get("info"))

    @property
    def schemas(self) -> dict:
        return _dict(_dict(self.doc.get("components")).get("schemas"))

    def resolve(self, node) -> dict:
        """Follows `$ref` inside the document; an unknown target gives an empty object."""
        for _ in range(MAX_DEPTH):
            node = _dict(node)
            ref = node.get("$ref")
            if not isinstance(ref, str):
                return node
            target = self.doc if ref.startswith("#/") else None
            for part in ref[2:].split("/"):
                target = _dict(target).get(part.replace("~1", "/").replace("~0", "~"))
            node = target
        return {}


def load(root: Path, path: str) -> Api:
    """Raises ValueError with a message for the user."""
    try:
        text = (root / path).read_text(encoding="utf-8")
        doc = json.loads(text) if path.endswith(".json") else yaml.safe_load(text)
    except FileNotFoundError:
        raise ValueError(f"{path} does not exist (`openapi` in .hih/config.yml)") from None
    except (OSError, ValueError, RecursionError, yaml.YAMLError) as e:
        raise ValueError(f"{path} cannot be read: {' '.join(str(e).split())}") from None
    if not isinstance(doc, dict) or not re.match(r"3\.\d", str(doc.get("openapi", ""))):
        raise ValueError(f"{path} is not an OpenAPI 3 document")
    title = _str(_dict(doc.get("info")).get("title")).strip()
    return Api(path, doc, " ".join(title.split()) or path)


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------


@dataclass
class Page:
    id: str
    title: str
    body: str
    nav: str  # text in the menu


class Renderer:
    """`markdown(text, path)` and `href(id)` come from the page that contains the section."""

    def __init__(self, api: Api, markdown: Callable[[str, str], str], href: Callable[[str], str], source: str):
        self.api = api
        self.markdown = markdown
        self.href = href
        self.source = source

    def id(self, *parts: str) -> str:
        return re.sub(r"\s+", "-", ":".join(["api", self.api.path, *parts]))

    def link(self, ident: str, text: str) -> str:
        return f'<a class="mono" href="{esc(self.href(ident))}">{esc(text)}</a>'

    def text(self, value) -> str:
        text = _str(value).strip()
        return f'<div class="prose">{self.markdown(text, self.api.path)}</div>' if text else ""

    def pages(self) -> list[Page]:
        out = [Page(self.id(), esc(self.api.title), self.overview(), "Overview")]
        about = {_dict(t).get("name"): _dict(t).get("description") for t in _list(self.api.doc.get("tags"))}
        for tag, operations in self.api.tags.items():
            body = self.up() + self.text(about.get(tag)) + "".join(map(self.operation, operations))
            out.append(Page(self.id("tag", tag), esc(tag), body, esc(tag)))
        if self.api.schemas:
            body = self.up() + "".join(self.named_schema(str(n), s) for n, s in self.api.schemas.items())
            out.append(Page(self.id("schemas"), "Types", body, "Types"))
        return out

    def up(self) -> str:
        return f'<p><a href="{esc(self.href(self.id()))}">{esc(self.api.title)}</a></p>'

    def overview(self) -> str:
        info, doc = self.api.info, self.api.doc
        facts = [("Version", esc(str(info["version"])))] if info.get("version") else []
        servers = [_dict(s) for s in _list(doc.get("servers"))]
        addresses = [
            f'<span class="mono">{esc(_str(s.get("url")))}</span> {esc(_str(s.get("description")))}' for s in servers
        ]
        facts += [("Address", "<br>".join(addresses))] if addresses else []
        out = [self.text(info.get("description")), _facts(facts)]
        schemes = _dict(_dict(doc.get("components")).get("securitySchemes"))
        if schemes:
            rows = []
            for name, value in schemes.items():
                s = self.api.resolve(value)
                kind = " ".join(_str(s.get(k)) for k in ("type", "scheme", "in", "name") if s.get(k))
                rows.append(f"<b>{esc(str(name))}</b> {esc(kind)}{self.text(s.get('description'))}")
            out.append("<h2>Sign-in</h2>" + _rows(rows))
        for tag, operations in self.api.tags.items():
            rows = [
                self.link(self.operation_id(o), f"{o.method.upper()} {o.path}") + f" {esc(_str(o.data.get('summary')))}"
                for o in operations
            ]
            out.append(f"<h2>{esc(tag)}</h2>{_rows(rows)}")
        if not self.api.tags:
            out.append("<p>No operations.</p>")
        return "".join(out) + self.source

    def operation_id(self, o: Operation) -> str:
        return self.id(o.method, o.path)

    def operation(self, o: Operation) -> str:
        d, ident = o.data, self.operation_id(o)
        out = [f"<p>{esc(_str(d['summary']))}</p>" if _str(d.get("summary")) else "", self.text(d.get("description"))]
        if d.get("deprecated") is True:
            out.insert(0, '<p class="gap">Deprecated</p>')
        security = d.get("security", self.api.doc.get("security"))
        if isinstance(security, list):
            out.append(_facts([("Sign-in", self.security(security))]))
        if o.parameters:
            rows = [
                [
                    self.name(_str(p.get("name")), p.get("required") is True),
                    esc(_str(p.get("in"))),
                    self.parameter_type(p),
                    self.about(p, p.get("schema")),
                ]
                for p in o.parameters
            ]
            out.append("<h3>Parameters</h3>" + _table(["Name", "In", "Type", "Description"], rows))
        if d.get("requestBody"):
            body = self.api.resolve(d["requestBody"])
            required = "" if body.get("required") is True else " (optional)"
            out.append(f"<h3>Input{required}</h3>{self.text(body.get('description'))}{self.content(body)}")
        responses = _dict(d.get("responses"))
        if responses:
            rows = []
            for status, value in responses.items():
                r = self.api.resolve(value)
                headers = ", ".join(f"<code>{esc(str(h))}</code>" for h in _dict(r.get("headers")))
                rows.append(
                    [
                        f"<b>{esc(str(status))}</b>",
                        self.text(r.get("description")) + (f"<p>Headers: {headers}</p>" if headers else ""),
                        self.content(r),
                    ]
                )
            out.append("<h3>Answers</h3>" + _table(["Status", "Meaning", "Content"], rows))
        title = f"{o.method.upper()} {o.path}"
        return _entry(
            ident, title, f'<b class="method">{o.method.upper()}</b> ', o.path, self.href(ident), "".join(out)
        )

    def security(self, options: list) -> str:
        names = [" and ".join(map(str, _dict(o))) if o else "none" for o in options]
        return esc(" or ".join(names) or "none")

    def content(self, holder: dict) -> str:
        rows = []
        for media, value in _dict(holder.get("content")).items():
            schema = _dict(value).get("schema")
            shown = self.schema(schema) if schema is not None else ""
            rows.append(f'<div><span class="kind">{esc(str(media))}</span> {shown}</div>')
        return "".join(rows)

    def parameter_type(self, p: dict) -> str:
        if "schema" in p:
            return self.type(p["schema"])
        return self.content(p)

    @staticmethod
    def name(name: str, required: bool) -> str:
        return f"<code>{esc(name)}</code>" + ('<br><span class="kind">required</span>' if required else "")

    def about(self, owner, schema=None) -> str:
        """Description and limits of a parameter or property."""
        owner = _dict(owner)
        return self.text(owner.get("description") or _dict(schema).get("description")) + self.limits(schema or owner)

    def limits(self, schema) -> str:
        s = _dict(schema)
        rows = [f"{label} {_value(s[k])}" for k, label in LIMITS.items() if k in s and not isinstance(s[k], bool)]
        rows += [f"default {_value(s['default'])}"] if "default" in s else []
        rows += ["deprecated"] if s.get("deprecated") is True else []
        rows += ["read only"] if s.get("readOnly") is True else []
        rows += ["write only"] if s.get("writeOnly") is True else []
        return f'<p class="kind">{", ".join(rows)}</p>' if rows else ""

    def type(self, schema, depth: int = 0) -> str:
        """Short name of a type: `string`, `array of Image`, `string or null`."""
        if schema is False:
            return "nothing"
        s = _dict(schema)
        ref = _str(s.get("$ref"))
        if ref:
            name = ref.removeprefix("#/components/schemas/").replace("~1", "/").replace("~0", "~")
            known = ref.startswith("#/components/schemas/") and name in self.api.schemas
            return self.link(self.id("schema", name), name) if known else f"<code>{esc(ref)}</code>"
        if depth > MAX_DEPTH:
            return "…"
        if "const" in s:
            return _value(s["const"])
        if _list(s.get("enum")):
            return " | ".join(map(_value, s["enum"]))
        for key, word in (("oneOf", " or "), ("anyOf", " or "), ("allOf", " and ")):
            if parts := _list(s.get(key)):
                return word.join(self.type(p, depth + 1) for p in parts)
        kinds = s.get("type")
        kinds = [k for k in (kinds if isinstance(kinds, list) else [kinds]) if isinstance(k, str)]
        if s.get("nullable") is True and "null" not in kinds:  # OpenAPI 3.0
            kinds.append("null")
        if not kinds:
            kinds = ["object"] if "properties" in s else ["any"]
        return " or ".join(self.kind(k, s, depth) for k in kinds)

    def kind(self, kind: str, s: dict, depth: int) -> str:
        if kind == "array" and "items" in s:
            return f"array of {self.type(s['items'], depth + 1)}"
        if kind == "object" and isinstance(s.get("additionalProperties"), dict) and not s.get("properties"):
            return f"object with values {self.type(s['additionalProperties'], depth + 1)}"
        known = _str(s.get("format")) if kind != "null" else ""
        return esc(kind) + (f" ({esc(known)})" if known else "")

    def schema(self, schema, depth: int = 0) -> str:
        """Type with its properties; types with a name are only linked."""
        s = _dict(schema)
        out = self.type(schema)
        if "$ref" in s or depth > MAX_DEPTH:
            return out
        inner = [s, *(p for k in ("oneOf", "anyOf", "allOf") for p in _list(s.get(k)))]
        inner += [s[k] for k in ("items", "additionalProperties") if isinstance(s.get(k), dict)]
        return out + "".join(self.properties(_dict(p), depth) for p in inner if "$ref" not in _dict(p))

    def properties(self, s: dict, depth: int) -> str:
        required = _list(s.get("required"))
        rows = [
            [self.name(str(name), name in required), self.schema(p, depth + 1), self.about(p)]
            for name, p in _dict(s.get("properties")).items()
        ]
        return _table(["Name", "Type", "Description"], rows) if rows else ""

    def named_schema(self, name: str, schema) -> str:
        ident = self.id("schema", name)
        s = _dict(schema)
        return _entry(ident, name, "", name, self.href(ident), self.about(s) + self.schema(schema))


def _value(value) -> str:
    return f"<code>{esc(json.dumps(value, ensure_ascii=False, default=str))}</code>"


def _entry(ident: str, title: str, before: str, name: str, href: str, body: str) -> str:
    return (
        f'<section class="entry" id="{esc(ident)}" data-title="{esc(title)}">'
        f'<h2>{before}<a class="mono" href="{esc(href)}">{esc(name)}</a></h2>{body}</section>'
    )


def _facts(facts: list[tuple[str, str]]) -> str:
    return '<dl class="facts">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts) + "</dl>" if facts else ""


def _rows(rows: list[str]) -> str:
    return '<ul class="rows">' + "".join(f"<li>{r}</li>" for r in rows) + "</ul>"


def _table(head: list[str], rows: list[list[str]]) -> str:
    # focusable, so that a wide table can be scrolled with the keyboard
    return (
        '<div class="scroll" tabindex="0" role="group" aria-label="Table"><table><thead><tr>'
        + "".join(f"<th>{h}</th>" for h in head)
        + "</tr></thead><tbody>"
        + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
        + "</tbody></table></div>"
    )
