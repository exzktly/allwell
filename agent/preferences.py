"""What the person has set for an AI agent in the app's MCP window: whether it may change anything, and where a run goes.

One small file in the agent's own folder, written by that window (``ui/mcp_window/``) and read again at every request, so a change holds
from the next one on. No tool writes it and none offers to: an agent that could would be setting its own bounds.

*Look only* is enforced in the worker, which refuses every method that is not known to only look (:func:`refuse_a_change`). No form
asks the person to approve what would then be refused: the MCP server makes a form from the worker's answer to the same method. A file
that cannot be read counts as *look only*, since nobody can say what the person had chosen.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from agent.protocol import CHANGES_SOMETHING, METHODS, Refused
from util.json_write import write_json_atomic
from util.state_dir import AGENT_SUBDIR, gui_state_dir, state_dir_is

NAME = "preferences.json"
LOOK, CHANGE = "look", "change"
#: What the place for runs is called when it is no connection.
HERE = "this computer"


class Unreadable(Exception):
    """The file is there and does not say what the person chose."""


@dataclass(frozen=True)
class Preferences:
    #: :data:`LOOK` or :data:`CHANGE`.
    may: str = CHANGE
    #: Where a run that names no place goes: a saved connection's name, "this computer", or ``None`` for the first connection.
    run_on: str | None = None


def path() -> Path:
    return gui_state_dir() / NAME


def held() -> Preferences:
    """What the person chose, or the defaults where they chose nothing. :class:`Unreadable` when the file does not say."""
    try:
        found = json.loads(path().read_text(encoding="utf-8"))
        chosen = Preferences(may=found["may"], run_on=found["run_on"])
    except FileNotFoundError:
        return Preferences()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Unreadable(f"{path()} could not be read ({type(exc).__name__}: {exc})") from exc
    if chosen.may not in (LOOK, CHANGE) or not (chosen.run_on is None or isinstance(chosen.run_on, str)):
        raise Unreadable(f"{path()} holds something that is no choice of the MCP window's")
    return chosen


def save(chosen: Preferences) -> None:
    write_json_atomic(path(), asdict(chosen))


def refuse_a_change(method: str) -> None:
    """:class:`Refused` for a method that changes or starts something, while the person has set *look only*."""
    if method in METHODS and method not in CHANGES_SOMETHING:
        return
    try:
        if held().may == CHANGE:
            return
        why = "The person has set All-Well's MCP window to Look only, so nothing can be started, saved or changed."
    except Unreadable as exc:
        why = f"All-Well cannot tell whether the person allows changes: {exc}. Until they choose again, nothing can be changed."
    raise Refused(f"{why} Only they can change that, in All-Well: the MCP button (a terminal icon) at the top right of its window, What it may do. Say so, and go on with what can be "
                  "read; do not look for another way.")


def run_on() -> str | None:
    """Where a run that names no place goes, by that window. An unreadable file has no say here: nothing can be started then."""
    with contextlib.suppress(Unreadable):
        return held().run_on
    return None


def in_the_agents_folder():
    """For the app: the agent's records, these preferences among them, are in a folder of the agent's own."""
    return state_dir_is(gui_state_dir() / AGENT_SUBDIR)
