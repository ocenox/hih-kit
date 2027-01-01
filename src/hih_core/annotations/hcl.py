"""HCL/Terraform binding: `#`, `//` and `/* */` comments, symbols as Terraform addresses (§5, spec 0.5).

Top-level blocks: `resource "<typ>" "<name>"` → `<typ>.<name>`, `data` → `data.<typ>.<name>`,
`module`/`provider` → `module.<name>`/`provider.<name>` (kind `resource`), `variable` → `var.<name>`,
`output` → `output.<name>` (kind `property`), each attribute in `locals` → `local.<name>` (kind
`constant`). A comment inside a block before an attribute belongs to the attribute if that is a
symbol (`locals`), else to the block. All declarations are public.
"""

from __future__ import annotations

from tree_sitter import Node

from . import treesitter as ts
from .parser import Declaration, ParseResult, associate, parse_canonical, target

# block type → (address prefix, number of labels, kind)
BLOCKS = {
    "resource": ("", 2, "resource"),
    "data": ("data.", 2, "resource"),
    "module": ("module.", 1, "resource"),
    "provider": ("provider.", 1, "resource"),
    "variable": ("var.", 1, "property"),
    "output": ("output.", 1, "property"),
}


def _label(node: Node) -> str:
    if node.type == "string_lit":
        return "".join(ts.text_of(c) for c in node.named_children if c.type == "template_literal")
    return ts.text_of(node)


def _blocks(src: ts.Source) -> list[Node]:
    body = next((c for c in src.root.named_children if c.type == "body"), None)
    return [c for c in body.named_children if c.type == "block"] if body is not None else []


def parse(path: str, text: str, language: str = "hcl") -> ParseResult:
    src = ts.parse("hcl", text)
    decls: list[Declaration] = []
    for block in _blocks(src):
        head = block.named_children[0] if block.named_children else None
        if head is None or head.type != "identifier":
            continue
        btype = ts.text_of(head)
        labels = [c for c in block.named_children[1:] if c.type in ("string_lit", "identifier")]
        if btype == "locals":
            body = next((c for c in block.named_children if c.type == "body"), None)
            for attr in body.named_children if body is not None else []:
                name = attr.named_children[0] if attr.type == "attribute" and attr.named_children else None
                if name is not None and name.type == "identifier":
                    decls.append(Declaration("constant", f"local.{ts.text_of(name)}", ts.line(name), ts.end_line(attr)))
            continue
        if btype not in BLOCKS:
            continue
        prefix, count, kind = BLOCKS[btype]
        if len(labels) < count:
            continue
        address = prefix + ".".join(_label(n) for n in labels[:count])
        decls.append(Declaration(kind, address, ts.line(labels[count - 1]), ts.end_line(block)))
    result = ParseResult(path, "hcl", declarations=decls, symbols=True)
    for comment, decl in associate(ts.comments(src), decls, src.lines, ts.code_lines(src)):
        tgt = target(decl.kind, path, decl.symbol) if decl is not None else target("file", path)
        recs, issues = parse_canonical(comment.lines, tgt)
        result.records += recs
        result.issues += issues
    return result.sort()
