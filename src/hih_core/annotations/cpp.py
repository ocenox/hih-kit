"""C++ binding (§4 group A, §5, spec 0.5) via tree-sitter-cpp; declaration walk shared with `c.py`.

Symbols: namespaces and classes with `::`; an out-of-class definition (`void Foo::bar()`) is the same
symbol as the declaration; templates without parameters; overloads share a symbol. Public: free
declarations except `static` and those in anonymous namespaces; class members in the `public` section
(default: `class` private, `struct` public) of a public class.
"""

from __future__ import annotations

from .c import parse_unit
from .parser import ParseResult


def parse(path: str, text: str, language: str = "cpp") -> ParseResult:
    return parse_unit(path, text, language, cpp=True)
