"""The Overview's two quiet commands as specs (``ui.controls``): *Reload* in the page's header and *Check this dataset
now* in the Health card.

The Overview is a report — its title, its notice, its stat tiles, its rows of values, its recent folders and saved
plots are read, not set — so these two are its only controls of its own. (The notice's button is the notice's;
a recent folder's tile is a row of a list built from the data, not a control.) They hold no value, so
:class:`HomeStore` has no state paths: it runs the same ``controller.run_home_action`` the buttons always did.
"""

from __future__ import annotations

from ui.controls import spec as k
from ui.controls.spec import ControlSpec


#: The masthead's actions, in the order they appear. Each is handled by
#: :func:`run_home_action`, which is also what the next-step row calls — one
#: place decides what an action means.
#:
#: Deliberately almost empty. Reveal-folder and open-dataset are carried by the
#: shell's own action cluster a few pixels above this page, and Analyze and
#: Datasets are two of the three mode segments in the title bar, permanently on
#: screen. Repeating a control that is already visible does not make it easier
#: to find; it makes two of them to keep working, and teaches that this page is
#: where you go to leave it. Reload stays because nothing else offers it and the
#: page reports a record that another process can replace underneath it.
HOME_ACTIONS = (
    ("reload", "Reload"),
)


class HomeStore:
    """What the Overview's commands do."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    def read(self, path: str):
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        raise KeyError(path)

    def run(self, key: str) -> None:
        # Imported when pressed: the controller imports the tab that renders these specs.
        # heavy: would load PySide6, numpy, pandas
        from .controller import run_home_action

        run_home_action(self.ctx, key)


#: The header's actions, one per ``HOME_ACTIONS`` entry, then the Health card's re-check.
SPECS: tuple[ControlSpec, ...] = tuple(
    ControlSpec(id=key, kind=k.ACTION, label=label, place=k.card("Header"), button=k.QUIET,
                on_press=lambda s, key=key: s.run(key), registry=f"_home_action_{key}")
    for key, label in HOME_ACTIONS
) + (
    # Quiet: the page's one button for this is the notice's, while the record is missing; this one re-checks at any
    # time.
    ControlSpec(id="validate", kind=k.ACTION, label="Check this dataset now", place=k.card("Health"),
                button=k.QUIET, on_press=lambda s: s.run("validate"), registry="_home_validate_btn"),
)
