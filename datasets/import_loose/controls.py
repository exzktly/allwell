"""The Zip Loose Folder page's controls as specs (``ui.controls``), on :class:`~datasets.import_loose.state.ImportLooseState`.

``view.ImportLoosePage`` renders the folders, *Group in place* and *Open dataset in Analyze* from these into its layout
and keeps them on one binder. Hand-built, and why: the filename schema picker (``widgets.schema_picker.SchemaPicker``,
the seven-row control the Analyze form shares, which offers no binding of its own) and *Detect from filenames*.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ui.controls import spec as k
from ui.controls.spec import ControlSpec

RUNNING = "A zip is running."
IN_PLACE = "Not used: the originals are grouped where they sit."


def _folder_picker(prompt: str) -> Callable[..., str]:
    """The window that asks for a folder. An agent's worker reads these controls and has no Qt, so it is found when pressed."""
    def pick(current: str, parent=None) -> str:
        # heavy: would load PySide6
        from widgets.path_field import folder_picker

        return folder_picker(prompt)(current, parent)

    return pick


def build_specs(*, destination_rule: Callable[[Path], str]) -> dict[str, ControlSpec]:
    """Every control of the page by id; *destination_rule* is the page's own (its in-progress marker)."""
    folders = k.card("Folders")

    def locked(store) -> str | None:
        return RUNNING if store.read("loose.running") else None

    def destination_reason(store) -> str | None:
        return IN_PLACE if store.read("loose.in_place") else None

    specs = (
        ControlSpec(id="loose_source", kind=k.PATH, label="Loose-TIF folder", place=folders, bind="loose.source",
                    extra={"pick": _folder_picker("Select folder of loose TIFs")}),
        ControlSpec(id="loose_destination", kind=k.PATH, label="Destination folder", place=folders,
                    bind="loose.destination", disabled=destination_reason,
                    extra={"pick": _folder_picker("Select destination folder"), "validator": destination_rule}),
        ControlSpec(id="loose_in_place", kind=k.CHECKBOX, label="Group in place (delete loose TIFs on success)",
                    place=k.card("Filenames"), bind="loose.in_place", disabled=locked),
        ControlSpec(id="loose_open", kind=k.ACTION, label="Open dataset in Analyze", button=k.DEFAULT,
                    place=k.Placement(k.DIALOG_FOOT), visible=lambda store: bool(store.read("loose.dest_root")),
                    on_press=lambda store: store.press("open")),
    )
    return {s.id: s for s in specs}

