"""Bindings for Python (tree-sitter), C, C++, Go and Rust beyond the conformance cases (Spec 0.5)."""

from __future__ import annotations

from hih_core.annotations import parse_file
from hih_core.lint import LintInput, lint


def _targets(result) -> list[tuple[str, str | None, int]]:
    return [(r["target"]["kind"], r["target"].get("symbol"), r["target"]["line"]) for r in result.records]


def _decls(result) -> dict[str, tuple[str, bool]]:
    return {d.symbol: (d.kind, d.public) for d in result.declarations}


def _codes(files, level: int = 2) -> list[tuple[str, str, int]]:
    res = lint(LintInput(files=files, config={"spec": "0.2", "level": level}, adl=[], hihs=[]))
    return [(f.code, f.file, f.line) for f in res.findings]


# --- Python ---------------------------------------------------------------

PY = '''"""File: naïve.

@hih intent: Module.
"""

LIMIT = 3
_hidden: int = 1


@app.route("/x")
@hih(intent="native")
def handler():
    """@hih intent: Doc."""
    s = "# @hih intent: no comment"
    # @hih invariant: in the body

    def inner():
        pass


class _Private:
    attr = 1

    def public_name(self):
        r"""Raw.

        HIH:
            intent: Section in the r-string.
        """
'''


def test_python_symbols_visibility_and_docstrings():
    result = parse_file("src/demo/mod.py", PY)
    assert result.issues == []
    assert _targets(result) == [
        ("file", None, 3),
        ("function", "demo.mod.handler", 13),
        ("function", "demo.mod.handler", 15),
        ("method", "demo.mod._Private.public_name", 28),
    ]
    assert _decls(result) == {
        "demo.mod.LIMIT": ("constant", True),
        "demo.mod._hidden": ("constant", False),
        "demo.mod.handler": ("function", True),
        "demo.mod.handler.inner": ("function", False),
        "demo.mod._Private": ("class", False),
        "demo.mod._Private.attr": ("property", False),
        "demo.mod._Private.public_name": ("method", False),
    }
    handler = next(d for d in result.declarations if d.symbol == "demo.mod.handler")
    assert (handler.line, handler.native_lines) == (12, [11])


def test_python_decorator_between_comment_and_def_and_native_hih009():
    text = '# @hih intent: Before the decorator.\n@hih(intent="x")\ndef f():\n    """@hih adr: ADR-0001"""\n'
    result = parse_file("src/a.py", text)
    assert _targets(result) == [("function", "a.f", 1), ("function", "a.f", 4)]
    assert ("HIH009", "src/a.py", 2) in _codes([result], level=1)


def test_python_init_module_docstring_and_syntax_error():
    init = parse_file("src/demo/__init__.py", '"""@hih intent: Package."""\n')
    assert _targets(init) == [("module", "demo", 1)]
    broken = parse_file("src/demo/b.py", 'class A:\n    """@hih intent: A."""\n    x = foo(1,\n\n\ndef g(:\n')
    assert broken.issues == [] and _targets(broken) == [("class", "demo.b.A", 2)]


# --- C ---------------------------------------------------------------------

C = """#ifndef BILLING_H
#define BILLING_H

/// @hih intent: Global counter: naïve.
int counter;

/** @hih intent: Only in the file. */
static const int limit = 3;

typedef struct point {
    int x;
} point_t;

long calc(long c)
{
    const char *s = "// @hih intent: no comment";
    // @hih invariant: in the body
    return c;
}

int broken( {
// @hih intent: After the error.
int after(void);
#endif
"""


def test_c_symbols_visibility_strings_and_errors():
    result = parse_file("src/billing.h", C)
    assert result.language == "c"
    assert _targets(result) == [
        ("property", "counter", 4),
        ("constant", "src/billing:limit", 7),
        ("function", "calc", 17),
        ("function", "after", 22),
    ]
    decls = _decls(result)
    assert decls["src/billing:limit"] == ("constant", False)
    assert decls["point"] == ("class", True) and decls["point_t"] == ("interface", True)
    assert decls["BILLING_H"] == ("constant", True)


def test_c_function_pointer_and_pointer_to_const_are_variables():
    result = parse_file("a.c", "int (*fp)(int);\nconst char *name;\nchar *const fixed = 0;\nchar **get(void);\n")
    assert _decls(result) == {
        "fp": ("property", True),
        "name": ("property", True),
        "fixed": ("constant", True),
        "get": ("function", True),
    }


# --- C++ -------------------------------------------------------------------

CPP = """namespace billing::core {

namespace {
/// @hih intent: Helper function.
int helper() { return 0; }
}

/// @hih intent: Container, façade.
template <typename T>
class Box {
    T value_;
public:
    /// @hih intent: Puts it in.
    template <typename U> void put(U u) {
        auto s = "/* @hih intent: no comment */";
        // @hih invariant: in the body
    }
    Box();
};

struct Plain { int open; };

static int internal_count = 0;
constexpr int LIMIT = 5;

template <typename T>
Box<T>::Box() {}

}
"""


def test_cpp_template_anonymous_namespace_and_visibility():
    result = parse_file("src/box.cpp", CPP)
    assert _targets(result) == [
        ("function", "billing::core::helper", 4),
        ("class", "billing::core::Box", 8),
        ("method", "billing::core::Box::put", 13),
        ("method", "billing::core::Box::put", 16),
    ]
    decls = _decls(result)
    assert decls["billing::core::helper"] == ("function", False)
    assert decls["billing::core::Box::value_"] == ("property", False)
    assert decls["billing::core::Box::Box"] == ("method", True)
    assert decls["billing::core::Plain::open"] == ("property", True)
    assert decls["billing::core::internal_count"] == ("property", False)
    assert decls["billing::core::LIMIT"] == ("constant", True)
    assert [d.line for d in result.declarations if d.symbol == "billing::core::Box::Box"] == [18, 27]


def test_cpp_out_of_line_without_class_in_file_is_not_required():
    result = parse_file("src/s.cpp", "void Service::run() {}\nvoid ns_free() {}\n")
    assert _decls(result) == {"Service::run": ("method", False), "ns_free": ("function", True)}
    assert _codes([result]) == [("HIH005", "src/s.cpp", 2)]


def test_cpp_error_tolerance():
    text = "class A {\npublic:\n  void f(;\n};\n\n/// @hih intent: Afterwards.\nvoid g();\n"
    result = parse_file("a.cpp", text)
    assert ("function", "g", 6) in _targets(result)


# --- Go --------------------------------------------------------------------

GO = """// Header of the file: naïve.
//
// @hih intent: File.

package billing

const (
	// @hih intent: Public, façade.
	Max = 30
	min = 0
)

// @hih intent: Generic map.
type Map[K comparable, V any] struct {
	m map[K]V
}

type reader interface{ Read() int }

// @hih intent: Gets.
func (m *Map[K, V]) Get(k K) V {
	s := "// @hih intent: no comment"
	_ = s
	// @hih invariant: in the body
	var z V
	return z
}

func (r reader) Exported() {}
"""


def test_go_group_generic_receiver_visibility():
    result = parse_file("internal/billing/map.go", GO)
    assert _targets(result) == [
        ("file", None, 3),
        ("constant", "internal/billing.Max", 8),
        ("class", "internal/billing.Map", 13),
        ("method", "internal/billing.Map.Get", 20),
        ("method", "internal/billing.Map.Get", 24),
    ]
    decls = _decls(result)
    assert decls["internal/billing.min"] == ("constant", False)
    assert decls["internal/billing.reader"] == ("interface", False)
    assert decls["internal/billing.reader.Exported"] == ("method", False)
    assert result.module is None


def test_go_root_directory_doc_go_and_errors():
    doc = parse_file("doc.go", "// Package x.\n// @hih intent: Root.\npackage x\n")
    assert _targets(doc) == [("module", "x", 2)] and doc.module == "x"
    broken = parse_file(
        "a.go", "package x\n\nfunc broken() { return ) }\n\n// @hih intent: Afterwards.\nfunc After() {}\n"
    )
    assert ("function", "x.After", 5) in _targets(broken)


# --- Rust ------------------------------------------------------------------

RUST = """//! @hih intent: Crate.

/// @hih intent: Inline module: naïve.
pub mod pricing {
    //! @hih adr: ADR-0007

    /// @hih intent: Only in the crate.
    #[inline]
    #[must_use]
    pub(crate) fn round(v: f64) -> u64 {
        let s = "/// @hih intent: no comment";
        // @hih invariant: in the body
        v as u64
    }

    pub trait Priced {
        /// @hih intent: Price.
        fn price(&self) -> u64;
    }
}

struct Hidden {
    pub value: u32,
}

impl pricing::Priced for Hidden {
    fn price(&self) -> u64 { 0 }
}
"""


def test_rust_inline_mod_visibility_attributes_and_inner_doc():
    result = parse_file("src/lib.rs", RUST)
    assert _targets(result) == [
        ("module", "crate", 1),
        ("module", "crate::pricing", 3),
        ("module", "crate::pricing", 5),
        ("function", "crate::pricing::round", 7),
        ("function", "crate::pricing::round", 12),
        ("method", "crate::pricing::Priced::price", 17),
    ]
    assert result.module == "crate"
    decls = _decls(result)
    assert decls["crate::pricing::round"] == ("function", False)
    assert decls["crate::pricing::Priced::price"] == ("method", True)
    assert decls["crate::Hidden::value"] == ("property", False)
    assert decls["crate::Hidden::price"] == ("method", False)


def test_rust_module_paths_and_errors():
    mod = parse_file("crates/shop/src/cart/mod.rs", "//! @hih intent: Shopping cart.\npub fn add() {}\n")
    assert _targets(mod) == [("module", "shop::cart", 1)] and mod.module == "shop::cart"
    nested = parse_file("src/cart/item.rs", "/// @hih intent: X.\npub struct Item;\n")
    assert _targets(nested) == [("class", "crate::cart::item::Item", 1)] and nested.module is None
    broken = parse_file("src/a.rs", "fn broken( {\n}\n\n/// @hih intent: Afterwards.\npub fn after() {}\n")
    assert ("function", "crate::a::after", 4) in _targets(broken)
