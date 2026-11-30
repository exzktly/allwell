"""The Heat Map page's controls as specs (``ui.controls``): Timepoint on the band; Aggregation and Rep-set avg on its
Statistics page (Data); Scale, vmin, vmax, Transpose, Log scale, Show ± error and Label ticks from sample map on its
Display page (Appearance), with the Colour map; the grid size, Auto-populate from selection, Clear and Empty cell on its
Layout page (Data).

What each control is is written here once; ``tab_view.build_heatmap_tab`` renders the specs into their homes and one
:class:`ui.controls.binding.Binder` keeps them on the state. :class:`HeatmapStore` is the only place that knows how a
path maps onto ``HeatmapState`` and the shared focus timepoint, and the controller, the export, the cell export scope
and the saved view read the same state — never a widget.

The Colour map is a spec too, though its widget is the page's own: a ``LutSelector`` (gradient strip, searchable list,
reverse toggle and its own *Reset* to the default map) paints swatches no option label carries, so it is built by the
page and bound with ``adopt`` through the selector's ``bindingAdapter()``; its value is the map's name, with ``_r`` for a
reversed one, on ``HeatmapState.cmap_name``. Its three buttons (the trigger, the reverse toggle and *Reset*) are parts of
that one control, not controls of the page: *Reset* sets the map back through the same change signal, so it reaches the
state like a pick.

The Labels page (Appearance, ``labels_view.py``) is specs generated from the grid: :func:`label_specs` makes one text
field per row and one per column of the grid as it stands when the page is built, each bound to
``heatmap.label.<row|col>.<i>``, which :class:`HeatmapStore` reads as the user's name for that tick (nothing for an
unnamed one) and writes through ``labels_view.rename_label``. The page is the inspector's own, built when its row is
pressed and deleted when it leaves (``inspector_panels.make_spec_panel``).

Not specs: the Layout page's grid (a plate-shaped table of wells that are dragged and dropped, whose corner button is the
table's own select-all).

The colour-map selector's *Reset* is kept as part of the shared ``LutSelector`` (declined as a page action: the Cell
Browser and the Playground use the same widget); it reaches the state through ``lutChanged``.
"""

from __future__ import annotations

import math
from typing import Any

from review.core import statistics_specs
from review.domain.heatmap_metrics import METRIC_MEAN, METRIC_OPTIONS, METRICS_NEEDING_CUTOFF
from ui import theme
from review.features.heatmap import controller as hc
from review.features.heatmap import layout_view as lv
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option
from widgets.lut_selector import LutSelector

#: How the colour range is chosen: fitted to the data each draw, or typed.
SCALES = ("Auto", "Fixed")

NO_TIMEPOINT = "No timepoint is loaded."
NO_SELECTED_WELL = "Select a cell that holds a well in the grid below."
NO_CUTOFF = ("The active property has no cutoff of its own, so this aggregation has nothing to cut with. Pick "
             "Mean (all cells), a count, or a property that has a cutoff.")


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and not math.isnan(float(v))


def _is_finite(v) -> bool:
    return _is_number(v) and math.isfinite(float(v))


def limit_text(v) -> str:
    """A fixed colour limit as its field shows it: blank when there is none."""
    return f"{float(v):g}" if _is_number(v) else ""


def limit_from_text(text: str) -> float:
    """What a limit field holds as a number: ``nan`` while it is blank or not a number."""
    try:
        return float((text or "").strip() or "nan")
    except ValueError:
        return float("nan")


#: The state path of the Labels page's fields: ``heatmap.label.row.0`` is the user's name for the first row.
LABEL_PATH = "heatmap.label"


def label_specs(kind: str, count: int) -> tuple[ControlSpec, ...]:
    """The Labels page's fields for one axis (*kind* ``"row"`` or ``"col"``) of a grid *count* ticks long: one text
    field per tick, captioned and filled underneath with the tick's number, which an empty field restores."""
    return tuple(ControlSpec(id=f"hm_label_{kind}_{i}", kind=k.TEXT, label=str(i + 1), place=k.appearance("Labels"),
                             bind=f"{LABEL_PATH}.{kind}.{i}", placeholder=str(i + 1))
                 for i in range(count))


def _label_path(path: str) -> tuple[str, int] | None:
    """``("row", 0)`` for ``heatmap.label.row.0``; ``None`` for any other path."""
    if not path.startswith(LABEL_PATH + "."):
        return None
    kind, idx = path[len(LABEL_PATH) + 1:].split(".")
    return kind, int(idx)


class HeatmapStore:
    """The Heat Map page's state as paths."""

    #: The paths that are a plain field of ``HeatmapState`` and what writing one sets off: all of them save the page's
    #: display settings and redraw, except the aggregation, which is a session choice and saves nothing.
    _FIELDS = ("aggregation", "scale_mode", "vmin", "vmax", "repset_avg", "log_scale", "show_error",
               "label_from_sample_map")

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return self.ctx.state.heatmap

    def read(self, path: str) -> Any | None:
        if path in statistics_specs.PATHS:
            return statistics_specs.read(self.ctx, path)
        if path == "heatmap.timepoint":
            return hc.shown_timepoint(self.ctx)
        label = _label_path(path)
        if label is not None:
            from review.features.heatmap import labels_view
            return labels_view.field_text(self.ctx, *label)
        if path in ("heatmap.grid_rows", "heatmap.grid_cols"):
            # Read, never made: ``_ensure_sidebar_layout`` creates the Sidebar layout and makes it the active one, so a
            # read through it switched the page off the layout the user had chosen on every refresh.
            layout = next((lay for lay in (self.ctx.runtime.heatmap.layouts or [])
                           if lay.name == lv.SIDEBAR_LAYOUT_NAME), None)
            if layout is None:
                return lv.DEFAULT_GRID[0] if path.endswith("rows") else lv.DEFAULT_GRID[1]
            return layout.rows if path.endswith("rows") else layout.cols
        if path == "heatmap.cmap":
            return hc.selected_cmap(self.ctx)
        field = path.split(".", 1)[1]
        if path.startswith("heatmap.") and field in self._FIELDS:
            value = getattr(self.st, field)
            if field == "aggregation":
                return str(value or METRIC_MEAN)
            if field == "scale_mode":
                return str(value or "Auto")
            if field in ("vmin", "vmax"):
                return value
            return bool(value)
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        ctx, st = self.ctx, self.st
        if path in statistics_specs.PATHS:
            statistics_specs.write(ctx, path, value)
            return
        if path == "heatmap.timepoint":
            hc.set_timepoint(ctx, value)
            return
        label = _label_path(path)
        if label is not None:
            from review.features.heatmap import labels_view
            labels_view.commit_field(ctx, *label, value)
            return
        if path in ("heatmap.grid_rows", "heatmap.grid_cols"):
            layout = lv._ensure_sidebar_layout(ctx)
            lv.resize_grid(ctx, int(value) if path.endswith("rows") else layout.rows,
                           int(value) if path.endswith("cols") else layout.cols)
            return
        if path == "heatmap.cmap":
            st.cmap_name = str(value or "")
            hc.persist_settings(ctx)
            hc.redraw_heatmap(ctx)
            return
        field = path.split(".", 1)[1]
        if not path.startswith("heatmap.") or field not in self._FIELDS:
            raise KeyError(path)
        if field == "aggregation":
            st.aggregation = str(value or METRIC_MEAN)
            hc.redraw_heatmap(ctx)
            return
        if field == "scale_mode":
            st.scale_mode = str(value or "Auto")
            if st.scale_mode == "Fixed":
                self._seed_blank_limits()
        elif field in ("vmin", "vmax"):
            setattr(st, field, float(value) if value is not None else float("nan"))
            # A usable number typed is an instruction: the range takes effect only in Fixed, so the mode follows,
            # rather than the limits being ignored while Scale stays on Auto.
            if _is_finite(st.vmin) or _is_finite(st.vmax):
                st.scale_mode = "Fixed"
        else:
            setattr(st, field, bool(value))
        hc.persist_settings(ctx)
        hc.redraw_heatmap(ctx)

    def _seed_blank_limits(self) -> None:
        """Choosing Fixed with a blank limit puts the data's current range in it, so there is a concrete number to
        tweak."""
        st, rt = self.st, self.ctx.runtime.heatmap
        for field, drawn in (("vmin", rt.global_vmin), ("vmax", rt.global_vmax)):
            if not _is_number(getattr(st, field)) and drawn is not None and math.isfinite(float(drawn)):
                setattr(st, field, float(drawn))

    def transpose(self) -> None:
        hc.transpose_layout(self.ctx)

    # The Layout page's three commands: what they do is the layout editor's (``layout_view``).
    def autopopulate(self) -> None:
        lv._on_autopopulate(self.ctx)

    def clear_all(self) -> None:
        lv._on_clear_all(self.ctx)

    def empty_selected_cell(self) -> None:
        lv._empty_selected_cell(self.ctx)

    def has_selected_well(self) -> bool:
        return lv._selected_cell(self.ctx) is not None


def _timepoint_options(s: HeatmapStore) -> list[Option]:
    tps = [float(t) for t in (s.st.tp_values or [])]
    if not tps:
        return [Option(None, "—")]
    return [Option(tp, f"{tp:g} h") for tp in tps]


def _timepoint_disabled(s: HeatmapStore) -> str | None:
    return NO_TIMEPOINT if _timepoint_options(s)[0].value is None else None


def _aggregation_options(s: HeatmapStore) -> list[Option]:
    """Every aggregation; the ones that cut at the active Property's ON cutoff are offered only while it has one
    (``metric_registry.metric_has_own_cutoff`` — a total's or a maximum's scale is not the mean intensity the
    cutoff is in)."""
    from review.domain.metric_registry import metric_has_own_cutoff

    has_cutoff = metric_has_own_cutoff(s.ctx.state.channel.active_metric)
    return [Option(m, m, enabled=has_cutoff or m not in METRICS_NEEDING_CUTOFF,
                   tip="" if has_cutoff or m not in METRICS_NEEDING_CUTOFF else NO_CUTOFF)
            for m in METRIC_OPTIONS]


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="timepoint", kind=k.CHOICE, label="Timepoint", place=k.band(), bind="heatmap.timepoint",
                options=_timepoint_options, disabled=_timepoint_disabled, compact=True,
                registry="_heatmap_tp_cb"),
    # What each cell's number is: both change what is computed, so they are Data (the Statistics page), not Display.
    ControlSpec(id="aggregation", kind=k.CHOICE, label="Aggregation", place=k.data("Statistics"),
                bind="heatmap.aggregation", options=_aggregation_options, registry="_heatmap_metric_cb"),
    ControlSpec(id="repset_avg", kind=k.SWITCH, label="Rep-set avg", place=k.data("Statistics"),
                bind="heatmap.repset_avg", registry="_heatmap_repset_avg_cb",
                tooltip="When on, cells whose well belongs to a rep-set show the average of the whole rep-set "
                        "instead of the single well."),
    ControlSpec(id="scale", kind=k.CHOICE, label="Scale", place=k.appearance("Colour"), bind="heatmap.scale_mode",
                options=tuple(Option(m, m) for m in SCALES), registry="_heatmap_scale_cb"),
    # The colour-map picker (a ``LutSelector``: gradient strip, searchable list, reverse toggle and its own reset to the
    # default map) paints swatches no option label carries, so the page builds it and ``adopt`` binds it through its
    # ``bindingAdapter()``; the value is the map's name, ``_r`` for a reversed one.
    ControlSpec(id="cmap", kind=k.CHOICE, label="Color map", place=k.appearance("Colour"), bind="heatmap.cmap",
                options=lambda s: [Option(name, name) for names in LutSelector.availableLuts().values()
                                   for name in names],
                registry="_heatmap_cmap_cb"),
    ControlSpec(id="vmin", kind=k.TEXT, label="vmin", place=k.appearance("Colour"), bind="heatmap.vmin",
                to_text=limit_text, from_text=limit_from_text, max_width=theme.Metrics.num_field_w,
                registry="_heatmap_vmin_edit", extra={"sample": 1.0}),
    ControlSpec(id="vmax", kind=k.TEXT, label="vmax", place=k.appearance("Colour"), bind="heatmap.vmax",
                to_text=limit_text, from_text=limit_from_text, max_width=theme.Metrics.num_field_w,
                registry="_heatmap_vmax_edit", extra={"sample": 1000.0}),
    # The Layout page (the editor beside the figure): the grid's size, then the bulk commands. The grid itself (a
    # plate-shaped table of wells, dragged and dropped) is hand-built.
    ControlSpec(id="grid_rows", kind=k.NUMBER, label="Rows", place=k.data("Layout", "grid"), bind="heatmap.grid_rows",
                minimum=1, maximum=lv._MAX_GRID, registry="_heatmap_layout_rows_spin",
                tooltip="Rows in the heat-map grid",
                label_hidden="one of the two boxes of the Grid row, named by the row and its unit"),
    ControlSpec(id="grid_cols", kind=k.NUMBER, label="Columns", place=k.data("Layout", "grid"),
                bind="heatmap.grid_cols", minimum=1, maximum=lv._MAX_GRID, registry="_heatmap_layout_cols_spin",
                tooltip="Columns in the heat-map grid",
                label_hidden="one of the two boxes of the Grid row, named by the row and its unit"),
    ControlSpec(id="autopopulate", kind=k.ACTION, label="Auto-populate from selection",
                place=k.data("Layout", "bulk"), button=k.DEFAULT, on_press=lambda s: s.autopopulate(),
                registry="_heatmap_layout_autopop_btn",
                tooltip="Place the wells the plate shows as selected into this grid in plate order. The grid grows "
                        "if it needs more cells to hold them."),
    ControlSpec(id="clear", kind=k.ACTION, label="Clear", place=k.data("Layout", "bulk"), button=k.DEFAULT,
                on_press=lambda s: s.clear_all(), registry="_heatmap_layout_clear_btn",
                tooltip="Empty every cell of the grid; its size and labels stay"),
    ControlSpec(id="empty_cell", kind=k.ACTION, label="Empty cell", place=k.data("Layout"), button=k.DEFAULT,
                on_press=lambda s: s.empty_selected_cell(), registry="_heatmap_layout_empty_cell_btn",
                disabled=lambda s: None if s.has_selected_well() else NO_SELECTED_WELL,
                tooltip="Take the well out of the cell selected in the grid below"),
    ControlSpec(id="transpose", kind=k.ACTION, label="Transpose", place=k.appearance("Colour"), button=k.DEFAULT,
                tooltip="Swap rows and columns of the heatmap layout", on_press=lambda s: s.transpose()),
    # Switches, not checkboxes: rows of the inspector that take effect at once (design language, choosing a control).
    ControlSpec(id="log_scale", kind=k.SWITCH, label="Log scale", place=k.appearance("Cells"),
                bind="heatmap.log_scale", registry="_heatmap_log_scale_cb",
                tooltip="Color the heatmap on a log scale (values ≤ 0 are masked)."),
    ControlSpec(id="show_error", kind=k.SWITCH, label="Show ± error", place=k.appearance("Cells"),
                bind="heatmap.show_error", registry="_heatmap_show_error_cb",
                tooltip="Print each cell's spread across replicates under its value — the same replicates and the "
                        "same SD/SEM choice the bar and line plots use, so the per-FOV toggle governs it here too. "
                        "Cells with a single replicate have no spread and print none; the Cell count metric is a "
                        "total rather than an average and never prints one."),
    ControlSpec(id="sample_labels", kind=k.SWITCH, label="Label ticks from sample map",
                place=k.appearance("Cells"), bind="heatmap.label_from_sample_map",
                registry="_heatmap_sample_labels_cb",
                tooltip="Name each row and column by the sample-map values every well on it shares — the dose that "
                        "changes across the columns, the cell line that changes down the rows. A variable that is "
                        "the same everywhere names nothing, and a row or column whose wells disagree keeps its "
                        "grid label."),
)
