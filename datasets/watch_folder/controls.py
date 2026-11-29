"""The Watch folder page's controls as specs (``ui.controls``).

What each control is is written here once; ``view.WatchFolderPage`` renders the specs into the
*When the folder has settled* card and one :class:`ui.controls.binding.Binder` keeps them on the page's
:class:`~datasets.watch_folder.state.WatchFolderState`. :class:`WatchFolderStore` is the only place that maps a state
path onto that state.

Not here, and why: the folder is a ``widgets.path_field.PathField`` (its validity hint, its pending note and the
foot row's reason all read the field, which the spec kind ``path`` does not offer), and the two decimal-valued
settings, *Settled after no change for (minutes)* and *Give up after (hours, 0 = never)*, are ``DoubleSpinBox``es
because ``ui.controls``' ``number`` kind holds whole numbers only. Both write the same state through the same store.
"""

from __future__ import annotations

from typing import Any

from datasets.watch_folder.state import WatchFolderState
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

CARD = "When the folder has settled"
RUNNING_REASON = "A watch is running; stop it to change its settings."

#: Tooltips of the two decimal boxes the page builds by hand.
QUIET_TIP = ("How long the folder must go with no file added, removed, growing or being modified before the watch "
             "counts it as finished. Make it longer than the longest pause the acquisition takes between writes — "
             "between timepoints, for example.")
GIVE_UP_TIP = ("Fail the watch, and block the jobs after it, if the folder has not settled in this many hours. 0 "
               "waits indefinitely.")


class WatchFolderStore:
    """The Watch folder page's state as paths."""

    def __init__(self, state: WatchFolderState) -> None:
        self.state = state

    def read(self, path: str) -> Any | None:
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
        if path == "watch.quiet_minutes":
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
        id="watch_require_change", kind=k.CHECKBOX, label="Wait for new files before counting",
        place=k.card(CARD), bind="watch.require_change", disabled=_locked_while_running,
        tooltip=("On: the countdown starts only once something in the folder changes, so a watch set up before an "
                 "acquisition does not fire on what is already there. Off: a folder that is already complete "
                 "settles after one quiet period.")),
)
