"""The server's tools, by what they are about. ``server.build_tools`` makes a :class:`~agent.mcp_server.tools.kit.Kit`
and hands it to each module here.

| module    | holds                                                                                                    |
|-----------|----------------------------------------------------------------------------------------------------------|
| ``kit``     | no tool: what tools are built with (the annotations, ``said``, ``with_its_pictures``, asking the worker) |
| ``reading`` | ``open_dataset``, ``describe_dataset``, ``plate_briefing``, ``explain_value``, ``show_pictures``, ``lab_notes``, |
|             | ``save_lab_note``, ``validate_dataset``, ``run_errors``, ``inspect_input``                                |

The tools not named here are still in ``server.py``.

**How a tool module is written.** It has one function, ``add(kit: Kit)``, which registers its tools:

* a tool that only reads is decorated ``@tool`` (``tool = kit.tool``), and takes ``READ_ONLY``;
* any other is defined first and registered after it, ``tool(save_lab_note, CHANGES_SAVED)``, with the annotation
  from ``kit``;
* ``add`` begins by taking from the kit what its tools use (``ask, tool = kit.ask, kit.tool``), so that a tool's
  body reads the same wherever it is;
* a tool's docstring is its description and its arguments' ``Field`` descriptions are what a model reads;
* every name an annotation uses is imported at the module's top level, because the SDK reads annotations there
  (``from __future__ import annotations`` makes each one a string);
* what changes at run time is read as ``kit.WINDOWS`` through the module (see ``kit``'s docstring), never imported
  by name;
* a tool module imports ``kit``, ``schemas``, ``questions`` and ``agent.protocol``, and never ``server``.
"""
