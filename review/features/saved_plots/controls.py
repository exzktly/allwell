"""The Saved Plots page's one page-level command as a spec (``ui.controls``): *Clear all*, greyed — saying why — while
nothing is saved.

What stays hand-built, and why: the Share menu (``make_action_menu_button``, the one click-and-close menu every page
uses), and each saved plot's own buttons (Move up and down, Restore settings, Rename, Export…, Delete). Those belong to
a card built for each record of the store and rebuilt with the gallery, and one spec is one control of the page, not one
control per record.
"""

from __future__ import annotations

from collections.abc import Callable

from ui.controls import spec as k
from ui.controls.spec import ControlSpec

NOTHING_SAVED = "No plots are saved yet."


class SavedPlotsStore:
    """The gallery's count, and what Clear all does."""

    def __init__(self) -> None:
        #: How many plots the gallery holds (set when it is rebuilt).
        self.count = 0
        #: Asks, then clears (set by the tab).
        self.on_clear: Callable[[], None] = lambda: None

    def read(self, path: str):
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        raise KeyError(path)


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="clear_all", kind=k.ACTION, label="Clear all", place=k.band(), button=k.DEFAULT,
                on_press=lambda s: s.on_clear(), disabled=lambda s: None if s.count else NOTHING_SAVED),
)
