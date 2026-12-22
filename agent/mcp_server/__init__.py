"""The MCP server: what an agent's client starts, in an environment of its own, to reach All-Well.

``python -m agent.mcp_server --app-python <All-Well's python> --allow <folder>`` from the repository root. It imports the
standard library, ``mcp``, ``pydantic`` and ``agent.protocol``, and nothing else of All-Well's, because the packages the
rest needs cannot be installed beside ``mcp`` (``requirements-agent.txt``).

Only ``server`` imports ``mcp``. The rest is standard library, so it is tested in All-Well's own environment:

=================  ====================================================================================
``__main__``       the flags, starting the worker, serving, and ending the worker however serving ends
``supervisor``     the one worker process: a request at a time, limits, restarts, what became of each
``paths``          which folders a tool may be pointed at
``manual``         the user manual cut into sections a model can read
``server``         the tools, resources and prompts
=================  ====================================================================================
"""
