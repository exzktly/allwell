"""What the MCP window holds and shows."""

from __future__ import annotations

from dataclasses import dataclass, field

from agent.from_the_app import AgentJob
from agent.preferences import CHANGE


@dataclass
class McpState:
    """One MCP window. Everything here is read from files again whenever the window is shown; none of it is saved by the window itself."""

    #: What is being done with Claude's settings just now, in words, or nothing.
    doing: str = ""
    #: Whether Claude Desktop's settings have All-Well in them.
    connected: bool = False
    #: Why this All-Well cannot be connected from here, or nothing.
    cannot_connect: str = ""
    problems: tuple[str, ...] = ()
    #: The folders Claude may use, or will once connected.
    folders: list[str] = field(default_factory=list)
    folder: str = ""

    #: ``agent.preferences.LOOK`` or ``CHANGE``; ``None`` when the file does not say.
    may: str | None = CHANGE
    #: A connection's name, "this computer", or "" for the first saved connection.
    run_on: str = ""
    #: The saved connections, in their order.
    connections: list[str] = field(default_factory=list)
    #: ``{name: why}`` for those remotes.toml holds and that cannot be used.
    left_out: dict[str, str] = field(default_factory=dict)
    #: Whether the place for runs is a connection that can keep a node, and whether it is set to.
    can_keep_node: bool = False
    keep_node: bool = True

    jobs: list[AgentJob] = field(default_factory=list)
    job: AgentJob | None = None
    #: A job that is being asked to stop.
    stopping: str = ""

    notes: list[dict] = field(default_factory=list)
    #: Why the notes cannot be shown or changed, or nothing.
    notes_problem: str = ""
    #: The id of the note that is picked, or nothing for a new one.
    note: str = ""
    note_topic: str = "other"
    note_text: str = ""
