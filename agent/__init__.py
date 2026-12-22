"""All-Well for an AI agent: the wire contract, the worker's requests and the MCP server.

Two processes in two environments. The **worker** (``allwell_agent.py`` at the root, All-Well's own environment) holds one
headless Review window and answers one request at a time. The **MCP server** (``agent/mcp_server/``, an environment of its
own, because the MCP SDK needs a newer ``typing-extensions`` than TensorFlow 2.13 allows) talks to the agent's client and
starts the worker. ``agent.protocol`` is what they share, so it and this file import nothing but the standard library.
"""
