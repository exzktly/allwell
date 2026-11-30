"""The Concatenate Datasets page's controls as specs (``ui.controls``).

What each control is is written here once. ``view.ConcatenatePage`` builds each spec with ``ui.controls.build`` and
lays it out where the page's design puts it (the three folders in the shared ``dataset 1 + dataset 2 = destination``
row, the gap in its sentence, the undo button beside its note, the Open button under the status), and one
:class:`ui.controls.binding.Binder` keeps them on :class:`~datasets.concatenate.state.ConcatenateState`.
:class:`ConcatenateStore` is the only place that maps a state path onto that state.

Not here, and why: the two mode radio buttons (*Create a new dataset…* / *Add dataset 2 to dataset 1 in place*), for
which the spec kinds have no radio pair; they write ``ConcatenateState.in_place`` themselves.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from datasets.concatenate.concatenate_compute import (
    destination_has_unrecognized_content,
    destination_is_complete_dataset,
)
from datasets.concatenate.state import ConcatenateState
from datasets.core.dataset_fields import is_free_destination
from datasets.core.raw_dataset import unusable_reason
from ui.controls import spec as k
from ui.controls.spec import ControlSpec
from widgets.path_field import folder_picker

RUNNING = "A concatenation is running."
UNDO_RUNNING = "An undo is running."
NO_DESTINATION = "Not needed: dataset 1 is where the result goes when dataset 2 is added in place."

#: Wide enough for "1d 6h 30m"; the gap is a short duration, not a path.
GAP_FIELD_W = 140


def is_dataset(root: Path) -> str:
    """This page's dataset rule: an analysed dataset or a raw one (``in/`` only), with a reason that names whichever
    is closest, rather than the shared rule's "needs an 'in' and an 'out' folder", which reads as if raw sets were
    refused."""
    return unusable_reason(root)


def is_destination(root: Path) -> str:
    """This page's destination rule: the shared one, bound to this tool's own in-progress marker through its
    compute module's predicates."""
    return is_free_destination(
        root,
        is_complete=destination_is_complete_dataset,
        has_unrecognized=destination_has_unrecognized_content,
    )


_PATHS = {"concat.dataset1": "dataset1", "concat.dataset2": "dataset2", "concat.destination": "destination",
          "concat.gap_text": "gap_text", "concat.in_place": "in_place", "concat.undo_root": "undo_root",
          "concat.undo_busy": "undo_busy", "concat.running": "running", "concat.dest_root": "dest_root"}


class ConcatenateStore:
    """The Concatenate page's state as paths, and the two intents its actions raise."""

    def __init__(self, state: ConcatenateState, *, open_in_review: Callable[[str], object] = lambda _root: None,
                 undo_append: Callable[[str], object] = lambda _root: None) -> None:
        self.state = state
        self._open_in_review = open_in_review
        self._undo_append = undo_append

    def read(self, path: str) -> Any | None:
        return getattr(self.state, _PATHS[path])

    def write(self, path: str, value) -> None:
        name = _PATHS[path]
        flag = isinstance(getattr(self.state, name), bool)
        setattr(self.state, name, bool(value) if flag else str(value or ""))

    def open_in_review(self) -> None:
        self._open_in_review(self.state.dest_root)

    def undo_append(self) -> None:
        self._undo_append(self.state.undo_root)


def _locked(store) -> str | None:
    return RUNNING if store.read("concat.running") else None


def _destination_reason(store) -> str | None:
    return NO_DESTINATION if store.read("concat.in_place") else None


DATASET1 = ControlSpec(
    id="concat_dataset1", kind=k.PATH, label="Dataset 1 (base)", place=k.card("Folders"), bind="concat.dataset1",
    extra={"pick": folder_picker("Select dataset 1 folder"), "validator": is_dataset})
DATASET2 = ControlSpec(
    id="concat_dataset2", kind=k.PATH, label="Dataset 2 (appended)", place=k.card("Folders"), bind="concat.dataset2",
    extra={"pick": folder_picker("Select dataset 2 folder"), "validator": is_dataset})
DESTINATION = ControlSpec(
    id="concat_destination", kind=k.PATH, label="Destination", place=k.card("Folders"), bind="concat.destination",
    disabled=_destination_reason,
    extra={"pick": folder_picker("Select destination folder"), "validator": is_destination})
GAP = ControlSpec(
    id="concat_gap", kind=k.TEXT, label="Gap after dataset 1's last timepoint", place=k.card("How to combine"),
    bind="concat.gap_text", commit="change", max_width=GAP_FIELD_W, placeholder="e.g. 24h", disabled=_locked,
    label_hidden="the sentence around it names it: “Dataset 2's first timepoint comes … after dataset 1's last”",
    tooltip=("The time from dataset 1's last timepoint to dataset 2's first, as 6, 24h, 1d or 1d2h30m. Pre-filled "
             "from the two datasets' recorded acquisition times, else from dataset 1's usual interval; type your "
             "own to override it."), extra={"sample": "24h"})
UNDO = ControlSpec(
    id="concat_undo_append", kind=k.ACTION, label="Undo the unfinished addition", button=k.DEFAULT,
    place=k.Placement(k.DIALOG_FOOT),
    visible=lambda store: bool(store.read("concat.undo_root")) and not store.read("concat.running"),
    disabled=lambda store: UNDO_RUNNING if store.read("concat.undo_busy") else None,
    on_press=lambda store: store.undo_append())
OPEN = ControlSpec(
    id="concat_open", kind=k.ACTION, label="Open merged dataset in Review", button=k.DEFAULT,
    place=k.Placement(k.DIALOG_FOOT), visible=lambda store: bool(store.read("concat.dest_root")),
    on_press=lambda store: store.open_in_review())

SPECS: tuple[ControlSpec, ...] = (DATASET1, DATASET2, DESTINATION, GAP, UNDO, OPEN)
