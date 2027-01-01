"""Parser for `@hih` annotations (docs/annotations.md).

Every language with a binding is read through tree-sitter (§9). Files of other languages
are not read inline; their knowledge lives in the sidecar file `<file>.hih.md` (§4 group D).
"""

from __future__ import annotations

import importlib
import posixpath

from .parser import Declaration, Issue, ParseResult

__all__ = [
    "INLINE_LANGUAGES",
    "SYMBOL_LANGUAGES",
    "Declaration",
    "Issue",
    "ParseResult",
    "language_for",
    "parse_file",
]

# language → module in this package with `parse(path, text, language)`
PARSERS = {
    "php": "php",
    "typescript": "typescript",
    "javascript": "typescript",
    "python": "python",
    "java": "java",
    "csharp": "csharp",
    "c": "c",
    "cpp": "cpp",
    "go": "go",
    "rust": "rust",
    "bash": "bash",
    "sql": "sql",
    "hcl": "hcl",
    "html": "filelevel",
    "css": "filelevel",
    "markdown": "filelevel",
    "yaml": "filelevel",
}
# Languages with an inline binding (§4) and those of them with symbol rules (§5)
INLINE_LANGUAGES = frozenset(PARSERS)
SYMBOL_LANGUAGES = INLINE_LANGUAGES - {"html", "css", "markdown", "yaml"}

EXTENSIONS = {
    ".php": "php",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".py": "python",
    ".java": "java",
    ".cs": "csharp",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".hh": "cpp",
    ".hpp": "cpp",
    ".hxx": "cpp",
    ".go": "go",
    ".rs": "rust",
    ".sh": "bash",
    ".bash": "bash",
    ".sql": "sql",
    ".tf": "hcl",
    ".tfvars": "hcl",
    ".hcl": "hcl",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".md": "markdown",
    ".markdown": "markdown",
    ".yml": "yaml",
    ".yaml": "yaml",
}

ALIASES = {
    "ts": "typescript",
    "js": "javascript",
    "py": "python",
    "cs": "csharp",
    "c#": "csharp",
    "c++": "cpp",
    "golang": "go",
    "rs": "rust",
    "sh": "bash",
    "shell": "bash",
    "terraform": "hcl",
    "tf": "hcl",
    "md": "markdown",
    "yml": "yaml",
}


def canonical_language(name: str) -> str:
    name = name.lower()
    return ALIASES.get(name, name)


def language_for(path: str) -> str | None:
    """Language of a file with an inline binding, else None (such files use a sidecar)."""
    if path.endswith(".hih.md"):
        return None
    return EXTENSIONS.get(posixpath.splitext(path)[1].lower())


def parse_file(path: str, text: str, language: str | None = None) -> ParseResult:
    """Parse one file. `path` is relative to the repository root with `/` separators.

    Languages without a binding yield an empty result: they are not read inline.
    """
    lang = canonical_language(language) if language else language_for(path) or "text"
    module = PARSERS.get(lang)
    if module is None:
        return ParseResult(path, lang)
    return importlib.import_module(f".{module}", __name__).parse(path, text, lang)
