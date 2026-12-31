"""The MCP server: what an agent's client starts, in an environment of its own, to reach All-Well.

``python -m agent.mcp_server --app-python <All-Well's python> --allow <folder>`` from the repository root. It imports the
standard library, ``mcp``, ``pydantic`` and ``agent.protocol``, and nothing else of All-Well's (``installing`` alone also
takes ``util`` modules, which only a copy of the source has), because the packages the rest needs cannot be installed
beside ``mcp`` (``requirements-agent.txt``).

``server`` and the modules of ``tools`` import ``mcp`` and ``pydantic``, and ``schemas`` imports ``pydantic``. The others
import neither, so they can be tested in All-Well's own environment:

====================  =================================================================================================
``__main__``          the flags, starting the worker, serving, and ending the worker however serving ends
``approval_windows``  the person's approval asked in a window of All-Well's own, where their client has no form
``detach``            the keywords of a process of the agent half that is left to run (not of one waited for)
``installed``         an installed All-Well: where it is found, what it is, and the command that starts its worker
``installing``        what a copy of the source needs to run on this computer: looking for it, and installing it
``manual``            the user manual cut into sections a model can read
``paths``             which folders a tool may be pointed at
``picture_view``      the page on which a client with MCP Apps shows a tool's pictures in the chat
``plain_question``    a question to the person in the system's own message box, where Qt may be what is missing
``questions``         the words the person reads before they approve something, made from All-Well's own plan
``schemas``           the pydantic models and type aliases of the tools' arguments
``server``            the full server (tools, resources, prompts) and the server that installs what All-Well lacks
``supervisor``        the one worker process: a request at a time, limits, restarts, what became of each
``tools``             the full server's tools, a module for each kind, and ``tools.kit``, which they are built with
====================  =================================================================================================
"""
