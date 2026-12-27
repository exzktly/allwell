"""The texts of :mod:`agent.mcp_server.questions`, which need no MCP and so are tested in the app's own environment.

What makes a form of them is in ``server.py``, and so are its tests, in ``test_agent_mcp_server.py``."""

from __future__ import annotations

from agent.mcp_server.questions import _runs


def test_wells_are_written_as_runs_of_one_row_and_nothing_else_is():
    assert _runs(["B04", "A03", "A02", "A01", "C05", "AA06", "D01", "D02", "in/A01.zip"]) == [
        "A01 to A03", "B04", "C05", "D01", "D02", "AA06", "in/A01.zip"]
