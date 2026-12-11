"""The form the Convert CZI and Convert ND2 pages share, as a typed state and as control specs.

Both pages ask the same questions of a packed plate scan — which wells (the file's own names, or a grid laid over the
plate), how the grid is walked, which experiment name, how many fields, which timepoints, how many workers — in the same
boxes. Their values are fields of :class:`PackedFormState`; their controls are specs made by :func:`packed_specs`, which
each page renders into its own layout (``datasets/czi_import/view.py``, ``datasets/nd2_import/view.py``) and keeps on one
binder over a :class:`datasets.core.import_form.FormStore`. What differs between the two (the source's name and rule, the
two tooltips that say *tiles* or *positions*) are arguments.

The *Z stacks* row follows the file too, but only to appear: ``z_offered`` is set by the page's scan and the row is
hidden for a source of one plane.

Not here: the timepoint picker and the well picker (they follow the file), and CZI's *Convert the whole folder* box,
whose label and visibility follow what the source turned out to be.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

RUNNING = "A conversion is running."
#: The tooltip of the *Z stacks* row, which the OME-TIFF page shows too (``datasets.ome_import.controls``).
Z_IMPORT_TIP = ("Keep all planes stores the whole stack, so Analyze can choose how to combine it. Max projection only "
                "keeps one image per stack and cannot be undone.")
#: The tooltip of the *Keep every nth Z-plane* row, shared with the OME-TIFF page.
Z_STRIDE_TIP = ("Leave blank to keep every plane. Set 2 to keep the first and every second plane after it; "
                "the planes keep their own numbers.")


@dataclass
class PackedFormState:
    """A packed-scan converter page's form, as typed (strings for the boxes, as ``RawFields`` reads them)."""

    source: str = ""
    destination: str = ""
    #: ``"file"`` (the wells come out of the file's own names) or ``"grid"`` (a plate grid is laid over it).
    well_source: str = "file"
    rows: str = ""
    cols: str = ""
    origin: str = "A01"
    direction: str = "row"
    serpentine: bool = True
    experiment: str = ""
    fovs: str = ""
    stride: str = ""
    #: What the page does with a Z stack: ``"kept"`` (every plane) or ``"max_projection"``. Only read while
    #: ``z_offered`` is set; a source of one plane has no such choice and its run carries none.
    z_import: str = "kept"
    #: Whether the last scan found a stack (more than one plane), which is when the *Z stacks* row is shown.
    z_offered: bool = False
    #: "Keep every nth Z-plane" as typed; blank keeps every plane. Read only while ``z_offered`` is set.
    z_stride: str = ""
    workers: str = ""
    running: bool = False
    #: The destination of the last successful conversion, which *Open dataset in Analyze* opens.
    dest_root: str = ""


def _locked(store) -> str | None:
    return RUNNING if store.read("packed.running") else None


def packed_specs(*, source_label: str, pick_source: Callable, source_rule: Callable, pick_dest: Callable,
                 dest_rule: Callable, well_source_labels: dict[str, str], fovs_tip: str, stride_tip: str,
                 folders: str = "Folders") -> dict[str, ControlSpec]:
    """Every control of a packed-scan converter page by id."""
    plate = k.card("Plate")
    options = k.card("Conversion options")
    grid_note = "the row's own caption names it"
    serpentine_tip = ("Ticked, the stage snakes: each line is swept the opposite way to the last. Unticked, it "
                      "rasters: every line is swept the same way. A raster read as a snake labels every second line "
                      "backwards, with the well count still correct.")
    specs = (
        ControlSpec(id="packed_source", kind=k.PATH, label=source_label, place=k.card(folders), bind="packed.source",
                    extra={"pick": pick_source, "validator": source_rule}),
        ControlSpec(id="packed_destination", kind=k.PATH, label="Destination folder", place=k.card(folders),
                    bind="packed.destination", extra={"pick": pick_dest, "validator": dest_rule}),
        ControlSpec(id="packed_well_source", kind=k.CHOICE, label="Well labels from", place=plate,
                    bind="packed.well_source",
                    options=tuple(Option(value, label) for value, label in well_source_labels.items()),
                    disabled=_locked, label_hidden="the row's own caption names it"),
        ControlSpec(id="packed_rows", kind=k.TEXT, label="Rows", place=plate, bind="packed.rows",
                    disabled=_locked, label_hidden=grid_note, extra={"sample": "2"}),
        ControlSpec(id="packed_cols", kind=k.TEXT, label="Columns", place=plate, bind="packed.cols",
                    disabled=_locked, label_hidden=grid_note, extra={"sample": "3"}),
        ControlSpec(id="packed_origin", kind=k.TEXT, label="Origin well", place=plate, bind="packed.origin",
                    placeholder="A01", disabled=_locked, label_hidden=grid_note, extra={"sample": "B02"}),
        ControlSpec(id="packed_direction", kind=k.CHOICE, label="Order", place=plate, bind="packed.direction",
                    options=(Option("row", "Along rows"), Option("col", "Down columns")), disabled=_locked,
                    label_hidden=grid_note),
        ControlSpec(id="packed_serpentine", kind=k.CHECKBOX, label="Serpentine", place=plate,
                    bind="packed.serpentine", disabled=_locked, tooltip=serpentine_tip),
        ControlSpec(id="packed_experiment", kind=k.TEXT, label="Experiment name", place=options,
                    bind="packed.experiment", placeholder="from the filename", disabled=_locked, extra={"sample": "1"}),
        ControlSpec(id="packed_fovs", kind=k.TEXT, label="FOVs per well", place=options, bind="packed.fovs",
                    placeholder="auto", disabled=_locked, tooltip=fovs_tip, extra={"sample": "4"}),
        ControlSpec(id="packed_stride", kind=k.TEXT, label="Keep every nth timepoint", place=options,
                    bind="packed.stride", placeholder="all", disabled=_locked, tooltip=stride_tip, extra={"sample": "2"}),
        ControlSpec(id="packed_z_import", kind=k.CHOICE, label="Z stacks", place=options, bind="packed.z_import",
                    options=(Option("kept", "Keep all planes"), Option("max_projection", "Max projection only")),
                    disabled=_locked, visible=lambda store: bool(store.read("packed.z_offered")),
                    tooltip=Z_IMPORT_TIP),
        ControlSpec(id="packed_z_stride", kind=k.TEXT, label="Keep every nth Z-plane", place=options,
                    bind="packed.z_stride", placeholder="all", disabled=_locked,
                    visible=lambda store: bool(store.read("packed.z_offered")), tooltip=Z_STRIDE_TIP,
                    extra={"sample": "2"}),
        ControlSpec(id="packed_workers", kind=k.TEXT, label="Worker threads", place=options, bind="packed.workers",
                    placeholder="auto", disabled=_locked, extra={"sample": "2"}),
        ControlSpec(id="packed_open", kind=k.ACTION, label="Open dataset in Analyze", button=k.DEFAULT,
                    place=k.Placement(k.DIALOG_FOOT), visible=lambda store: bool(store.read("packed.dest_root")),
                    on_press=lambda store: store.press("open")),
    )
    return {s.id: s for s in specs}
