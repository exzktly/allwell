"""The Subset page's controls as specs (``ui.controls``).

What each control is is written here once. ``view.SubsetPage`` builds each spec with ``ui.controls.build`` and lays
it out where the page's design puts it (the two folders in the Folders card, the schema row and Edit in place under
the source), and one :class:`ui.controls.binding.Binder` keeps them on :class:`~datasets.subset.state.SubsetState`.
:class:`SubsetStore` is the only place that maps a state path onto that state.

Not here, and why: the plate selector and the timepoint, FOV and channel check boxes, whose entries are the source
dataset's own and are rebuilt whenever it changes (the ``multi`` kind is a menu button, a different control).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from datasets.core.dataset_fields import is_free_destination
from datasets.core.raw_dataset import unusable_reason
from datasets.subset.state import SubsetState
from datasets.subset.subset_compute import destination_has_unrecognized_content, destination_is_complete_dataset
from ui.controls import spec as k
from ui.controls.spec import ControlSpec
from widgets.path_field import folder_picker

RUNNING = "A subset is running."
FINISHING = "An interrupted edit is waiting to be finished; its recorded choices are used."


def is_dataset(root: Path) -> str:
    """The source rule: an analysed dataset, or one holding only ``in/``."""
    return unusable_reason(root, tool="Subset")


def is_destination(root: Path) -> str:
    """This page's destination rule: the shared one, bound to this tool's own in-progress marker through its
    compute module's predicates."""
    return is_free_destination(
        root,
        is_complete=destination_is_complete_dataset,
        has_unrecognized=destination_has_unrecognized_content,
    )


_PATHS = {"subset.source": "source", "subset.destination": "destination", "subset.schema": "schema",
          "subset.separator": "separator", "subset.in_place": "in_place", "subset.raw": "raw",
          "subset.running": "running", "subset.dest_root": "dest_root",
          "subset.finishing": "finishing", "subset.editing_in_place": "editing_in_place"}


class SubsetStore:
    """The Subset page's state as paths. *on_schema_edited* and *on_in_place* are the page's answers to a changed
    schema (or separator) and a changed Edit in place, called after the state holds the new value."""

    def __init__(self, state: SubsetState, *, on_schema_edited: Callable[[], None] = lambda: None,
                 on_in_place: Callable[[bool], None] = lambda _on: None,
                 open_in_review: Callable[[str], object] = lambda _root: None) -> None:
        self.state = state
        self._on_schema_edited = on_schema_edited
        self._on_in_place = on_in_place
        self._open_in_review = open_in_review

    def read(self, path: str) -> Any | None:
        return getattr(self.state, _PATHS[path])

    def write(self, path: str, value) -> None:
        name = _PATHS[path]
        if path == "subset.in_place":
            changed = self.state.in_place != bool(value)
            self.state.in_place = bool(value)
            if changed:
                self._on_in_place(self.state.in_place)
            return
        setattr(self.state, name, str(value or ""))
        if path in ("subset.schema", "subset.separator"):
            self._on_schema_edited()

    def open_in_review(self) -> None:
        self._open_in_review(self.state.dest_root)


def _locked(store) -> str | None:
    if store.read("subset.running"):
        return RUNNING
    return FINISHING if store.read("subset.finishing") else None


SOURCE = ControlSpec(
    id="subset_source", kind=k.PATH, label="Source dataset", place=k.card("Folders"), bind="subset.source",
    extra={"pick": folder_picker("Select source dataset folder"), "validator": is_dataset})
SCHEMA = ControlSpec(
    id="subset_schema", kind=k.TEXT, label="Filename schema", place=k.card("Folders"), bind="subset.schema",
    disabled=_locked, label_hidden="the schema row's own label is drawn beside it",
    placeholder="from the acquisition record, or e.g. experiment:channel:well:fov:timepoint",
    tooltip=("Which part of each image name is which field, colon-separated. Leave empty to use the dataset's "
             "acquisition record (in/acquisition.json), or a reading of the names when it has none."), extra={"sample": "plate_well_fov"})
SEPARATOR = ControlSpec(
    id="subset_separator", kind=k.TEXT, label="Separator", place=k.card("Folders"), bind="subset.separator",
    disabled=_locked, label_hidden="the schema row's own label is drawn beside it", extra={"sample": "-"})
IN_PLACE = ControlSpec(
    id="subset_in_place", kind=k.CHECKBOX, label="Edit in place — remove what is unticked from this dataset",
    place=k.card("Folders"), bind="subset.in_place", disabled=_locked)
DESTINATION = ControlSpec(
    id="subset_destination", kind=k.PATH, label="Destination folder", place=k.card("Folders"),
    bind="subset.destination", visible=lambda store: not store.read("subset.editing_in_place"),
    extra={"pick": folder_picker("Select destination folder"), "validator": is_destination})
OPEN = ControlSpec(
    id="subset_open", kind=k.ACTION, label="Open subset in Review", button=k.DEFAULT,
    place=k.Placement(k.DIALOG_FOOT),
    # An unanalysed plate has nothing for Review to show until Analyze runs on it.
    visible=lambda store: bool(store.read("subset.dest_root")) and not store.read("subset.raw"),
    on_press=lambda store: store.open_in_review())

SPECS: tuple[ControlSpec, ...] = (SOURCE, SCHEMA, SEPARATOR, IN_PLACE, DESTINATION, OPEN)
