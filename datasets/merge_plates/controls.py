"""The Merge Plates page's controls as specs (``ui.controls``).

What each control is is written here once. ``view.MergePlatesPage`` builds each spec with ``ui.controls.build`` and
lays it out where the page's design puts it (the three folders in the shared ``dataset 1 + dataset 2 = destination``
row, the remap check box and its well beside each other, the Open button under the status), and one
:class:`ui.controls.binding.Binder` keeps them on :class:`~datasets.merge_plates.state.MergePlatesState`.
:class:`MergePlatesStore` is the only place that maps a state path onto that state.

Not here: the *Swap dataset 1 and 2* button, which the shared equation row builds, and the foot row's *Merge* and
*Add to queue* (``tool_page.foot_row``).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from datasets.core.dataset_fields import is_free_destination, is_whole_dataset
from datasets.merge_plates.merge_plates_compute import (
    destination_has_unrecognized_content,
    destination_is_complete_dataset,
)
from datasets.merge_plates.state import MergePlatesState
from ui.controls import spec as k
from ui.controls.spec import ControlSpec
from widgets.path_field import folder_picker

RUNNING = "A merge is running."
NEEDS_REMAP = "Tick “Place dataset 2 starting at well” to choose where dataset 2 starts."
CARD_FOLDERS = "Folders"
CARD_PLACEMENT = "Placement"


def is_destination(root: Path) -> str:
    """This page's destination rule: the shared one, bound to this tool's own in-progress marker through its
    compute module's predicates."""
    return is_free_destination(
        root,
        is_complete=destination_is_complete_dataset,
        has_unrecognized=destination_has_unrecognized_content,
    )


_PATHS = {"merge.dataset1": "dataset1", "merge.dataset2": "dataset2", "merge.destination": "destination",
          "merge.remap_enabled": "remap_enabled", "merge.remap_origin": "remap_origin",
          "merge.running": "running", "merge.dest_root": "dest_root"}
#: The paths whose change is a change of the merge's inputs, which the page answers (its hint, its preview).
_INPUTS = frozenset({"merge.remap_enabled", "merge.remap_origin"})


class MergePlatesStore:
    """The Merge Plates page's state as paths. *on_input_changed* is the page's answer to a changed remap setting
    (its hint, the run gate and the plate preview), called after the state holds the new value."""

    def __init__(self, state: MergePlatesState, *, on_input_changed: Callable[[], None] = lambda: None,
                 open_in_review: Callable[[str], object] = lambda _root: None) -> None:
        self.state = state
        self._on_input_changed = on_input_changed
        self._open_in_review = open_in_review

    def read(self, path: str) -> Any | None:
        return getattr(self.state, _PATHS[path])

    def write(self, path: str, value) -> None:
        name = _PATHS[path]
        is_flag = isinstance(getattr(self.state, name), bool)
        setattr(self.state, name, bool(value) if is_flag else str(value or ""))
        if path in _INPUTS:
            self._on_input_changed()

    def open_in_review(self) -> None:
        self._open_in_review(self.state.dest_root)


def _locked(store) -> str | None:
    return RUNNING if store.read("merge.running") else None


def _origin_reason(store) -> str | None:
    if store.read("merge.running"):
        return RUNNING
    return None if store.read("merge.remap_enabled") else NEEDS_REMAP


DATASET1 = ControlSpec(
    id="merge_dataset1", kind=k.PATH, label="Dataset 1", place=k.card(CARD_FOLDERS), bind="merge.dataset1",
    extra={"pick": folder_picker("Select dataset 1 folder"), "validator": is_whole_dataset})
DATASET2 = ControlSpec(
    id="merge_dataset2", kind=k.PATH, label="Dataset 2", place=k.card(CARD_FOLDERS), bind="merge.dataset2",
    extra={"pick": folder_picker("Select dataset 2 folder"), "validator": is_whole_dataset})
DESTINATION = ControlSpec(
    id="merge_destination", kind=k.PATH, label="Destination", place=k.card(CARD_FOLDERS), bind="merge.destination",
    extra={"pick": folder_picker("Select destination folder"), "validator": is_destination})
REMAP = ControlSpec(
    id="merge_remap", kind=k.CHECKBOX, label="Place dataset 2 starting at well", place=k.card(CARD_PLACEMENT),
    bind="merge.remap_enabled", disabled=_locked)
REMAP_ORIGIN = ControlSpec(
    id="merge_remap_origin", kind=k.TEXT, label="Starting well", place=k.card(CARD_PLACEMENT),
    bind="merge.remap_origin", commit="change", max_width=60, disabled=_origin_reason,
    label_hidden="the check box beside it names it: “Place dataset 2 starting at well”",
    tooltip="The well dataset 2's first well moves to, such as E01.", extra={"sample": "B02"})
OPEN = ControlSpec(
    id="merge_open", kind=k.ACTION, label="Open merged dataset in Review", button=k.DEFAULT,
    place=k.Placement(k.DIALOG_FOOT), visible=lambda store: bool(store.read("merge.dest_root")),
    on_press=lambda store: store.open_in_review())

SPECS: tuple[ControlSpec, ...] = (DATASET1, DATASET2, DESTINATION, REMAP, REMAP_ORIGIN, OPEN)
