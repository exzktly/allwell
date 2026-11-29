"""The Watch folder page's controls as specs (``ui.controls``).

What each control is is written here once; ``view.WatchFolderPage`` renders the specs into the
*When the folder has settled* card and one :class:`ui.controls.binding.Binder` keeps them on the page's
:class:`~datasets.watch_folder.state.WatchFolderState`. :class:`WatchFolderStore` is the only place that maps a state
path onto that state.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from datasets.watch_folder.state import GIVE_UP_RANGE, QUIET_RANGE, WatchFolderState
from ui.controls import spec as k
from ui.controls.spec import ControlSpec
from widgets.path_field import folder_picker

FOLDER_CARD = "Folder"
CARD = "When the folder has settled"
RUNNING_REASON = "A watch is running; stop it to change its settings."

QUIET_TIP = ("How long the folder must go with no file added, removed, growing or being modified before the watch "
             "counts it as finished. Make it longer than the longest pause the acquisition takes between writes — "
             "between timepoints, for example.")
GIVE_UP_TIP = ("Fail the watch, and block the jobs after it, if the folder has not settled in this many hours. 0 "
               "waits indefinitely.")


def folder_problem(path: Path) -> str:
    """A red hint only for a path that can never be watched."""
    if path.exists() and not path.is_dir():
        return "This is a file, not a folder."
    return ""


class WatchFolderStore:
    """The Watch folder page's state as paths."""

    def __init__(self, state: WatchFolderState) -> None:
        self.state = state

    def read(self, path: str) -> Any | None:
        if path == "watch.folder":
            return self.state.folder
        if path == "watch.quiet_minutes":
            return self.state.quiet_minutes
        if path == "watch.require_change":
            return self.state.require_change
        if path == "watch.give_up_hours":
            return self.state.give_up_hours
        if path == "watch.running":
            return self.state.running
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        if path == "watch.folder":
            self.state.folder = str(value or "")
        elif path == "watch.quiet_minutes":
            self.state.set_quiet_minutes(value)
        elif path == "watch.give_up_hours":
            self.state.set_give_up_hours(value)
        elif path == "watch.require_change":
            self.state.require_change = bool(value)
        else:
            raise KeyError(path)


def _locked_while_running(store) -> str | None:
    return RUNNING_REASON if store.read("watch.running") else None


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(
        id="watch_folder", kind=k.PATH, label="Folder to watch", place=k.card(FOLDER_CARD), bind="watch.folder",
        extra={"pick": folder_picker("Select a folder to watch"), "validator": folder_problem}),
    ControlSpec(
        id="watch_quiet_minutes", kind=k.NUMBER, label="Settled after no change for (minutes)", place=k.card(CARD),
        bind="watch.quiet_minutes", decimals=1, minimum=QUIET_RANGE[0], maximum=QUIET_RANGE[1], step=1,
        disabled=_locked_while_running, tooltip=QUIET_TIP),
    ControlSpec(
        id="watch_require_change", kind=k.CHECKBOX, label="Wait for new files before counting",
        place=k.card(CARD), bind="watch.require_change", disabled=_locked_while_running,
        tooltip=("On: the countdown starts only once something in the folder changes, so a watch set up before an "
                 "acquisition does not fire on what is already there. Off: a folder that is already complete "
                 "settles after one quiet period.")),
    ControlSpec(
        id="watch_give_up_hours", kind=k.NUMBER, label="Give up after (hours, 0 = never)", place=k.card(CARD),
        bind="watch.give_up_hours", decimals=1, minimum=GIVE_UP_RANGE[0], maximum=GIVE_UP_RANGE[1], step=1,
        disabled=_locked_while_running, tooltip=GIVE_UP_TIP),
)
