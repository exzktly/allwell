"""The Convert OME-TIFF page's controls as specs (``ui.controls``).

What each control is is written here once. ``view.OmeImportPage`` builds each spec with ``ui.controls.build`` and lays it
out where the page's design puts it (the grid row and the sweep row, a form of sampling settings, the mirror row, the
Workers box beside the foot row), and one :class:`ui.controls.binding.Binder` keeps them on
:class:`~datasets.ome_import.state.OmeImportState`. The two paths' pickers and the destination's rule belong to the
page, which knows the file it is reading, so :func:`build_specs` takes them.

Not here, and why: the timepoint picker (its entries are the file's own tokens), the acquisition plate, the stage path,
the well picker and the channel roles (all follow the file), and the buttons that act on them (*Apply again*, *Generate
path from grid*, *Clear path*, *Fit whole path*).
"""

from __future__ import annotations

from collections.abc import Callable

from datasets.core.packed_form import Z_IMPORT_TIP, Z_STRIDE_TIP
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

RUNNING = "A conversion is running."
PATH_CLICKED = "Ignored while the acquisition path is hand-drawn — press “Clear path” to go back to the grid."


def _locked(store) -> str | None:
    return RUNNING if store.read("ome.running") else None


def _grid_locked(store) -> str | None:
    if store.read("ome.running"):
        return RUNNING
    return PATH_CLICKED if store.read("ome.path_clicked") else None


DIRECTIONS = (Option("row", "By row"), Option("col", "By column"))
FRAME_ORDERS = (Option("single", "Single timepoint"), Option("pos_in_time", "Positions within timepoint"),
                Option("time_in_pos", "Timepoints within position"))


def build_specs(*, pick_source: Callable, pick_dest: Callable, dest_rule: Callable) -> dict[str, ControlSpec]:
    """Every control of the page by id, with the page's own pickers and destination rule."""
    folders, plate, how = k.card("Folders"), k.card("Plate"), k.card("Plate")
    specs = (
        ControlSpec(id="ome_source", kind=k.PATH, label="OME-TIFF source", place=folders, bind="ome.source",
                    extra={"pick": pick_source}),
        ControlSpec(id="ome_destination", kind=k.PATH, label="Destination folder", place=folders,
                    bind="ome.destination", extra={"pick": pick_dest, "validator": dest_rule}),
        ControlSpec(id="ome_rows", kind=k.TEXT, label="Rows", place=plate, bind="ome.rows", disabled=_grid_locked,
                    label_hidden="the row's own caption reads “Grid (rows × cols)”", extra={"sample": "2"}),
        ControlSpec(id="ome_cols", kind=k.TEXT, label="Columns", place=plate, bind="ome.cols", disabled=_grid_locked,
                    label_hidden="the row's own caption reads “Grid (rows × cols)”", extra={"sample": "3"}),
        ControlSpec(id="ome_origin", kind=k.TEXT, label="Origin", place=plate, bind="ome.origin",
                    placeholder="A01", disabled=_grid_locked,
                    label_hidden="the row's own caption names it", extra={"sample": "B02"}),
        ControlSpec(id="ome_direction", kind=k.CHOICE, label="Sweep", place=plate, bind="ome.direction",
                    options=DIRECTIONS, disabled=_grid_locked, label_hidden="the row's own caption names it"),
        ControlSpec(id="ome_snake", kind=k.CHECKBOX, label="Snake (alternate lines run backwards)", place=plate,
                    bind="ome.snake", disabled=_locked),
        ControlSpec(id="ome_fovs", kind=k.TEXT, label="FOVs/well", place=how, bind="ome.fovs", placeholder="auto",
                    disabled=_locked,
                    tooltip="Fields of view per well (blank = derive it from the file's position count and the "
                            "wells above).", extra={"sample": "4"}),
        ControlSpec(id="ome_stride", kind=k.TEXT, label="Keep every nth timepoint", place=how, bind="ome.stride",
                    placeholder="all", disabled=_locked,
                    tooltip=("Leave blank to convert every timepoint. Set 3 to convert the first and then every "
                             "third one after it, which is how a densely-sampled timelapse is converted at a coarser "
                             "resolution without re-exporting it. The kept timepoints keep their own names, so a "
                             "four-hourly run gives 0h, 12h, 24h."), extra={"sample": "2"}),
        ControlSpec(id="ome_z_import", kind=k.CHOICE, label="Z stacks", place=how, bind="ome.z_import",
                    options=(Option("kept", "Keep all planes"), Option("max_projection", "Max projection only")),
                    disabled=_locked, visible=lambda store: bool(store.read("ome.z_offered")),
                    tooltip=Z_IMPORT_TIP),
        ControlSpec(id="ome_z_stride", kind=k.TEXT, label="Keep every nth Z-plane", place=how, bind="ome.z_stride",
                    placeholder="all", disabled=_locked,
                    visible=lambda store: bool(store.read("ome.z_offered")), tooltip=Z_STRIDE_TIP,
                    extra={"sample": "2"}),
        ControlSpec(id="ome_frame_order", kind=k.CHOICE, label="Frame order", place=how, bind="ome.frame_order",
                    options=FRAME_ORDERS, disabled=_locked,
                    visible=lambda store: bool(store.read("ome.frame_order_offered")),
                    tooltip=("How a single packed image's frame sequence is ordered: every frame a distinct "
                             "position, or positions looped inside each timepoint, or timepoints inside each "
                             "position.")),
        ControlSpec(id="ome_flip_x", kind=k.CHECKBOX, label="Left ↔ right (reflect X about the Y axis)", place=plate,
                    bind="ome.flip_x", disabled=_locked),
        ControlSpec(id="ome_flip_y", kind=k.CHECKBOX, label="Top ↔ bottom (reflect Y about the X axis)", place=plate,
                    bind="ome.flip_y", disabled=_locked),
        ControlSpec(id="ome_workers", kind=k.TEXT, label="Workers", place=k.Placement(k.DIALOG_FOOT),
                    bind="ome.workers", placeholder="auto", disabled=_locked,
                    label_hidden="the foot row's own caption reads “Workers”",
                    tooltip=("Parallel conversion threads (blank = auto). Wells are converted in parallel, so this "
                             "is capped at the number of wells; lower it if a single spinning disk thrashes."), extra={"sample": "2"}),
        ControlSpec(id="ome_open", kind=k.ACTION, label="Open dataset in Analyze", button=k.DEFAULT,
                    place=k.Placement(k.DIALOG_FOOT), visible=lambda store: bool(store.read("ome.dest_root")),
                    on_press=lambda store: store.press("open")),
    )
    return {s.id: s for s in specs}
