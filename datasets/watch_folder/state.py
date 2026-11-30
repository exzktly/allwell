"""What the Watch folder page's settings are, as one typed object.

The page used to keep these in its widgets (a spin box, a check box, a spin box), and its controller read them back
by asking the widgets. They are fields here, so the controller, the queue's job spec and the controls that show them
all read the same values (``datasets.watch_folder.controls`` renders the controls from specs and maps them onto
this). The folder is a field too, kept equal to the page's ``widgets.path_field.PathField`` (which also owns what the field
says about the path: its hint, and its pending state while a queued job has still to create the folder).
"""

from __future__ import annotations

from dataclasses import dataclass

from datasets.watch_folder.watch_folder_compute import DEFAULT_QUIET_MINUTES

#: The bounds and precision the page's two number boxes have always had (minutes; hours), one decimal each.
QUIET_RANGE = (0.1, 24 * 60.0)
GIVE_UP_RANGE = (0.0, 24 * 14.0)
DECIMALS = 1


def _held(value: float, lo: float, hi: float) -> float:
    """*value* as the page's number boxes hold it: rounded to the box's decimals and kept inside its range, so a
    queued job's settings read back the same as they did when the box held them."""
    return min(max(round(float(value), DECIMALS), lo), hi)


@dataclass
class WatchFolderState:
    """The Watch folder page's settings."""

    folder: str = ""
    quiet_minutes: float = DEFAULT_QUIET_MINUTES
    require_change: bool = True
    give_up_hours: float = 0.0
    #: A watch is running: its settings are locked until it ends.
    running: bool = False

    def set_quiet_minutes(self, minutes: float) -> None:
        self.quiet_minutes = _held(minutes, *QUIET_RANGE)

    def set_give_up_hours(self, hours: float) -> None:
        self.give_up_hours = _held(hours, *GIVE_UP_RANGE)
