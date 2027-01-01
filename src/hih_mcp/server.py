"""`hih-mcp`: local MCP server over stdio (official `mcp` SDK, extra `[mcp]`).

Proxy for the store layer: in local mode it works on the files, in server mode against hih-server
with the user's API key.
"""

from __future__ import annotations

import functools
import sys

from . import tools

DESCRIPTIONS = {
    "hih_get": "Read a HIH (document according to hih.schema.json), with thread=true also its messages.",
    "hih_list": "List the HIHs of the project, optionally by status (draft, in_review, verified, implemented, …).",
    "hih_update_section": "Replace sections of a HIH in draft/in_review (null removes a section), version +1. "
    "Only the Requirements Agent or a human; frozen HIHs only through hih_message with hih_revision.",
    "hih_transition": "Status transition (submit, verify, reject, accept, falsify, rework, …). Approvals only by "
    "humans; `reason` is required for reject, falsify and rework, optional for verify and accept (do not ask for it). "
    "In server mode the API key determines the actor.",
    "hih_message": "Typed message to a HIH: question, answer, deviation, hih_revision (new content in "
    "revision.content), implementation_report, verification_result, comment.",
    "adl_query": "Search ADRs in the Architecture Decision Log (text, status) or read one ADR with its text (id).",
    "lesson_create": "Create a lesson learned (AI error ticket); the kit or the server assigns the ID.",
    "knowledge_search": "Search project knowledge from @hih annotations. Server mode: index of the server "
    "(fts|semantic|hybrid) plus files changed locally against the default branch.",
}

INSTRUCTIONS = (
    "Tools for the Hybrid Implementation Hypothesis (HIH) according to hih-spec. The Coding Agent changes neither "
    "the HIH nor the ADL; it writes messages (question, deviation, implementation_report). Approvals "
    "(verify, accept, falsify, reject, rework) only after explicit confirmation by a human."
)


def _sdk():
    """(server class, ToolError class) of the installed SDK."""
    try:
        from mcp.server.mcpserver import MCPServer  # mcp >= 2
        from mcp.server.mcpserver.exceptions import ToolError

        return MCPServer, ToolError
    except ImportError:
        from mcp.server.fastmcp import FastMCP  # mcp 1.x
        from mcp.server.fastmcp.exceptions import ToolError

        return FastMCP, ToolError


def _wrap(fn, error_cls):
    """Expected failures (tools.ToolError) reach the agent with their message, not as a crash."""

    @functools.wraps(fn)
    def tool(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except tools.ToolError as e:
            raise error_cls(str(e)) from None

    return tool


def build_server():
    cls, error_cls = _sdk()
    server = cls(name="hih", instructions=INSTRUCTIONS)
    for fn in tools.TOOLS:
        server.tool(name=fn.__name__, description=DESCRIPTIONS[fn.__name__])(_wrap(fn, error_cls))
    return server


def main() -> int:
    try:
        server = build_server()
    except ImportError:
        print(
            "hih-mcp: The MCP SDK is missing. Install it with: .venv/bin/pip install -e '<path-to-hih-kit>[mcp]' "
            "(or pip install 'hih-kit[mcp]').",
            file=sys.stderr,
        )
        return 3
    server.run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
