"""What Claude Desktop starts in All-Well's extension, and what the README's Claude Code command starts.

A file at the top of the bundle rather than ``-m agent.mcp_server``, so that a client that runs the manifest's
``entry_point`` by itself starts the same thing. ``scripts/build_mcpb.py`` puts it there, beside ``agent/``."""

from __future__ import annotations

from agent.mcp_server.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
