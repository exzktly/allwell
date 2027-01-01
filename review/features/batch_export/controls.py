"""Batch Export's shared controls as specs (``ui.controls``), kept on the panel by one binder.

*Page and Groups commands* — *Sync from app* in the page's title, and *Clear all* and *Add group* in the Groups card's
heading; Clear all is greyed, saying why, while there is no group to clear.

*The Output form* — where this run's files go: **Write to** (Image files, PowerPoint deck, Saved Plots gallery),
**Folder** with Browse, **Format**, **Style preset** and **Also write** (the raw per-cell CSV). Each is bound to the
panel's :class:`state.OutputState`, which the runner reads (``base_panel._resolve_out_dir``, ``_output.ticked_destinations``,
the run's format), never a widget. What a destination makes unnecessary is greyed, with the reason: Format describes
the image files alone, the folder is needed by those and by the deck but not by the gallery, and the per-cell CSV is a
file beside the image files. While a run is in flight the destination boxes and the per-cell box are locked, saying so.

The widgets keep the registry names the panel has always given them (``_to_files_cb``, ``_to_deck_cb``,
``_to_gallery_cb``, ``_out_dir_edit``, ``_out_dir_browse_btn``, ``_fmt_cb``, ``_profile_combo``, ``_cell_rows_cb``).

*Export* is the title's one primary, built and attached by the panel since ``render_actions`` leaves a primary to its
caller. *The Plot form* is specs too, on the typed state beside ``OutputState`` in ``state.py``: each mode's Channel and
Property (``channel_specs``), Fold change (``FOLD_CHANGE_SPECS``), Axes (``axes_row_specs``), Timepoints
(``TIMEPOINTS_SPEC``) and its own rows (``BAR_SPECS``, ``SCATTER_*``, ``RESPONSE_SPECS``, ``NANOWELL_SPECS``).

What stays hand-built: **Quick setup**, the Groups heading's menu button (declined: it is a menu of commands — one
group per row, per column, per value of each variable, the last filled when the menu opens — which is what a hand-built
command menu is for, and the specs have no menu kind).

*The Error band and Points rows* are the shared Statistics specs (``review.core.statistics_specs``) over the app's
plot state, not batch state: the panel's binder resolves their ``stat.*`` paths through :class:`PanelStore` and is
refreshed whenever either setting changes on any page (``statistics_specs.follow``), so the rows always show what the
plots show and a run reads ``ctx.state.plot`` as it always has.
"""

from __future__ import annotations

from util.timepoint import label as timepoint_label
from typing import Any

from review.core import statistics_specs
from review.domain.column_histogram import BINS_MAX, BINS_MIN
from review.features.export._text_checks import limit_problem
from review.features.batch_export.state import AXES, FORMATS, VIEWS
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option
from review.core.channel_state_controller import NO_COLUMN_TIPS
from review.data.dataset_dims import dataset_is_volume
from review.data.metric_labels import metric_display_label, METRIC_LABEL_TO_KEY
from review.features.batch_export import _group_editor
from review.features.batch_export import _axes_block
from review.features.batch_export import _output
from review.features.batch_export import _fold_change_row

NO_GROUPS = "There are no export groups to clear."
RUNNING = "An export is running."
NOT_RUNNING = "No export is running."
NO_FILES_FOR_FORMAT = "Format describes the image files, and this run writes none."
NO_FILES_FOR_CELLS = "The raw per-cell CSV is a file beside the image files, and this run writes none."
NO_SMFISH = "This channel has no smFISH spot count."
NO_FOLDER = "Nothing this run writes goes in a folder: the gallery's records stay with the dataset."

_PATHS = {"batch.out_dir": "out_dir", "batch.fmt": "fmt", "batch.profile": "profile", "batch.to_files": "to_files",
          "batch.to_deck": "to_deck", "batch.to_gallery": "to_gallery", "batch.cell_rows": "cell_rows"}


class PanelStore:
    """The panel seen as a store: its Output state as paths, and what the commands do to it."""

    def __init__(self, panel) -> None:
        self.panel = panel

    @property
    def out(self):
        return self.panel._out

    def has_groups(self) -> bool:
        return bool(self.panel._groups)

    # ── paths ───────────────────────────────────────────────────────────────
    def read(self, path: str) -> Any | None:
        if path in statistics_specs.PATHS:
            return statistics_specs.read(self.panel._ctx, path)
        if path.startswith("pick."):
            _, attr, field = path.split(".")
            return getattr(self.panel._picks[attr], field)
        if path.startswith("axes."):
            _, key, name = path.split(".")
            return getattr(_axes_block.axes_fields(self.panel, key), name)
        if path.startswith("nanowell.threshold."):
            return self.panel._nw.thresholds.get(path.rsplit(".", 1)[1], "")
        if path.startswith("nanowell."):
            return getattr(self.panel._nw, path.split(".", 1)[1])
        if path.startswith("response."):
            return getattr(self.panel._resp, path.split(".", 1)[1])
        if path.startswith("bar."):
            return getattr(self.panel._bar, path.split(".", 1)[1])
        if path.startswith("scatter."):
            return getattr(self.panel._scat, path.split(".", 1)[1])
        if path == "tp.chosen":
            return self.panel._tps.chosen
        if path == "fc.control":
            return _fold_change_row.fc_control_value(self.panel)
        if path == "fc.baseline_t0":
            return bool(self.panel._fc_vs_t0_on)
        field = _PATHS.get(path)
        if field is None:
            raise KeyError(path)
        return getattr(self.out, field)

    def write(self, path: str, value) -> None:
        if path in statistics_specs.PATHS:
            statistics_specs.write(self.panel._ctx, path, value)
            return
        if path.startswith("pick."):
            _, attr, field = path.split(".")
            self.panel._set_pick(attr, field, str(value or ""))
            return
        if path.startswith("axes."):
            _, key, name = path.split(".")
            setattr(_axes_block.axes_fields(self.panel, key), name, value if name in ("included", "scale") else str(value or ""))
            return
        if path.startswith("nanowell."):
            self.panel._set_nanowell_option(path.split(".", 1)[1], value)
            return
        if path.startswith("response."):
            self.panel._set_response_option(path.split(".", 1)[1], str(value or ""))
            return
        if path.startswith("scatter."):
            name = path.split(".", 1)[1]
            setattr(self.panel._scat, name, type(getattr(self.panel._scat, name))(value))
            return
        if path.startswith("bar."):
            name = path.split(".", 1)[1]
            current = getattr(self.panel._bar, name)
            setattr(self.panel._bar, name, type(current)(value))
            return
        if path == "tp.chosen":
            self.panel._tps.chosen = frozenset(value or ())
            return
        if path == "fc.control":
            _fold_change_row.set_fc_control(self.panel, value)
            return
        if path == "fc.baseline_t0":
            self.panel._fc_vs_t0_on = bool(value)
            return
        field = _PATHS.get(path)
        if field is None:
            raise KeyError(path)
        if field == "profile":
            _output.on_export_profile_selected(self.panel, str(value))     # sets the preset, and the format it implies
        elif field in ("out_dir", "fmt"):
            setattr(self.out, field, str(value or ""))
        else:
            setattr(self.out, field, bool(value))

    # ── what a destination makes unnecessary ────────────────────────────────
    def writes_files(self) -> bool:
        return bool(self.out.to_files)

    def writes_to_a_folder(self) -> bool:
        return bool(self.out.to_files or self.out.to_deck)


def _locked(s: PanelStore) -> str | None:
    return RUNNING if s.out.running else None


def _cell_rows_disabled(s: PanelStore) -> str | None:
    if s.out.running:
        return RUNNING
    return None if s.writes_files() else NO_FILES_FOR_CELLS


def _fmt_disabled(s: PanelStore) -> str | None:
    return None if s.writes_files() else NO_FILES_FOR_FORMAT


def _folder_disabled(s: PanelStore) -> str | None:
    return None if s.writes_to_a_folder() else NO_FOLDER


def _profile_options(s: PanelStore) -> list[Option]:
    return [Option(name, name) for name in _output.export_profile_names(s.panel)]


_SPECS_COMMANDS: tuple[ControlSpec, ...] = (
    ControlSpec(id="export", kind=k.ACTION, label="Export", place=k.card("Title"), button=k.PRIMARY,
                on_press=lambda s: s.panel._run_batch(), disabled=_locked, registry="_run_btn",
                tooltip="Write this mode's figures for every export group, to the destinations ticked under Output."),
    ControlSpec(id="sync", kind=k.ACTION, label="Sync from app", place=k.card("Title"), button=k.QUIET,
                on_press=lambda s: s.panel._sync_from_app(),
                tooltip="Replace the export groups with the app's replicate sets."),
    ControlSpec(id="cancel_export", kind=k.ACTION, label="Cancel export", place=k.card("Title"), button=k.QUIET,
                on_press=lambda s: s.panel._cancel_run(), disabled=lambda s: None if s.out.running else NOT_RUNNING,
                registry="_cancel_btn",
                tooltip="Stop the export before its next figure. Nothing is kept: the output folder is left as it was."),
    ControlSpec(id="clear_all", kind=k.ACTION, label="Clear all", place=k.card("Groups"), button=k.QUIET,
                on_press=lambda s: _group_editor.clear_all_groups(s.panel),
                disabled=lambda s: None if s.has_groups() else NO_GROUPS),
    ControlSpec(id="add_group", kind=k.ACTION, label="Add group", place=k.card("Groups"), button=k.DEFAULT,
                on_press=lambda s: _group_editor.add_group(s.panel)),
)

_SPECS_OUTPUT: tuple[ControlSpec, ...] = (
    ControlSpec(id="to_files", kind=k.CHECKBOX, label="Image files", place=k.card("Output", "write_to"),
                bind="batch.to_files", disabled=_locked, registry="_to_files_cb",
                tooltip="One figure per export group in the folder below, in the chosen "
                        "format, with the summary CSV of its plotted numbers beside it.\n"
                        "Untick for a run that produces only a deck or only gallery "
                        "records — no images, and no CSVs."),
    ControlSpec(id="to_deck", kind=k.CHECKBOX, label="PowerPoint deck", place=k.card("Output", "write_to"),
                bind="batch.to_deck", disabled=_locked, registry="_to_deck_cb",
                tooltip="One deck in the folder below — a slide per group, each "
                        "figure as editable PowerPoint shapes rather than a "
                        "picture.\n"
                        "Named per mode (batch_export_line.pptx and so on), not per "
                        "run, so a later run into the same folder replaces it.\n"
                        "A figure whose vector capture fails is placed as a picture "
                        "and the slide says so."),
    ControlSpec(id="to_gallery", kind=k.CHECKBOX, label="Saved Plots gallery", place=k.card("Output", "write_to"),
                bind="batch.to_gallery", disabled=_locked, registry="_to_gallery_cb",
                tooltip="File each exported figure in the Saved Plots gallery, with "
                        "the export group's own settings, so it can be restored, "
                        "reordered and included in the gallery's PDF report.\n"
                        "A record, not a file: it stays with the dataset rather than "
                        "with the output folder, so a gallery-only run writes nothing "
                        "to disk at all.\n"
                        "Records are added only if the whole run succeeds."),
    ControlSpec(id="out_dir", kind=k.TEXT, label="Folder", place=k.card("Output", "folder"), bind="batch.out_dir",
                disabled=_folder_disabled, registry="_out_dir_edit"),
    ControlSpec(id="out_dir_browse", kind=k.ACTION, label="Browse…", place=k.card("Output", "folder"),
                button=k.DEFAULT, on_press=lambda s: _output.browse_out_dir(s.panel), disabled=_folder_disabled,
                registry="_out_dir_browse_btn"),
    ControlSpec(id="fmt", kind=k.CHOICE, label="Format", place=k.card("Output"), bind="batch.fmt",
                options=tuple(Option(f, f) for f in FORMATS), disabled=_fmt_disabled, registry="_fmt_cb"),
    ControlSpec(id="profile", kind=k.CHOICE, label="Style preset", place=k.card("Output"), bind="batch.profile",
                options=_profile_options, disabled=_locked, registry="_profile_combo"),
    ControlSpec(id="cell_rows", kind=k.CHECKBOX, label="Raw per-cell CSV", place=k.card("Output"),
                bind="batch.cell_rows", disabled=_cell_rows_disabled, registry="_cell_rows_cb",
                tooltip="Beside each group's figure, write every cell row the figure was "
                        "computed from — the same file the plot tabs' “Save cell data…” "
                        "produces, with its scope block and marker columns.\n"
                        "Large: one row per cell per well, not one per group."),
)

def _channel_options(attr: str):
    """The Channel list of the pair kept under *attr*: each channel's token as the value, written as every other page
    writes a channel ("GFP", not the token "gfp"); a ratio's label is already written that way."""
    def options(s: PanelStore) -> list[Option]:
        raw = {str(c) for c in (s.panel._ctx.state.channel.fluor_channels or ())} or {"gfp"}
        return [Option(name, name.upper() if name in raw else name) for name in s.panel._channel_options_for(attr)]
    return options


def _property_options(attr: str):
    def options(s: PanelStore) -> list[Option]:
        volume = dataset_is_volume(s.panel._ctx)
        return [Option(label, metric_display_label(METRIC_LABEL_TO_KEY.get(label, ""), volume=volume) or label, enabled,
                       "" if enabled else NO_COLUMN_TIPS.get(METRIC_LABEL_TO_KEY.get(label, ""), NO_SMFISH))
                for label, enabled in s.panel._property_items(attr)]
    return options


def _control_options(s: PanelStore) -> list[Option]:
    panel = s.panel
    options = [Option(None, panel._FC_NO_CONTROL_LABEL)]
    if _fold_change_row.fc_per_sample_in_force(panel):
        options.append(Option(panel._FC_PER_SAMPLE, panel._FC_PER_SAMPLE_LABEL))
    return options + [Option(ref, text) for text, ref in _fold_change_row.fc_control_entries(panel)]


#: The Fold change row of the line, bar and scatter modes (Response normalises inside its collector and has none).
FOLD_CHANGE_SPECS: tuple[ControlSpec, ControlSpec] = (
    ControlSpec(id="fc_control", kind=k.CHOICE, label="Control", place=k.card("Plot"), bind="fc.control",
                options=_control_options, registry="_fc_ctrl_combo",
                tooltip="Divide each bar / curve by the picked well or replicate set's mean at the same timepoint. "
                        "No control turns this axis off. \"Per-sample\" means the panel inherited a different control "
                        "per member from the plot tab; picking any single entry here replaces that mapping for this "
                        "export."),
    ControlSpec(id="fc_baseline", kind=k.CHOICE, label="Baseline", place=k.card("Plot"), bind="fc.baseline_t0",
                options=(Option(False, "No baseline"), Option(True, "t0 (first timepoint)")),
                registry="_fc_baseline_combo",
                tooltip="Divide each bar / curve by its own value at the reference timepoint. "
                        "No baseline turns this axis off."),
)


#: The Timepoints list of the modes that export per timepoint (Bar, Scatter, Response): check rows under All / None.
TIMEPOINTS_SPEC = ControlSpec(
    id="timepoints", kind=k.MULTI, label="Timepoints", place=k.card("Timepoints"), bind="tp.chosen",
    options=lambda s: [Option(t, timepoint_label(t)) for t in s.panel._tps.options], registry="_tp_lb",
    tooltip="One figure (or one file) per ticked timepoint, per export group.",
    label_hidden="the eyebrow across the form above the list names it: a label beside a list this tall would sit at its middle")

def _variable_options(attr: str):
    def options(s: PanelStore) -> list[Option]:
        return [Option(v.id, v.name) for v in getattr(s.panel, attr)()]
    return options


def _series_options(s: PanelStore) -> list[Option]:
    return [Option("", NO_SERIES)] + [Option(v.id, v.name) for v in s.panel._series_variables()]


NO_SERIES = "None"
_FREE_TIP = "Leave blank to leave this plateau free."


def _plateau_problem(text: str) -> str:
    return limit_problem(text) and "a plateau is a number, or empty for a free one."


#: The Response mode's variable, series and fit rows (``state.ResponseOptions``).
RESPONSE_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="x_var", kind=k.CHOICE, label="X variable", place=k.card("Plot"), bind="response.x_var",
                options=_variable_options("_numeric_variables"), registry="_x_var_cb",
                tooltip="The Number sample variable the curves are plotted against.\nText variables group and color "
                        "perfectly well but have nowhere to sit on a numeric axis, so they are not offered here."),
    ControlSpec(id="series", kind=k.CHOICE, label="Series", place=k.card("Plot"), bind="response.series",
                options=_series_options, registry="_series_var_cb",
                tooltip="A second variable whose values split each timepoint into separate curves — one line per "
                        "(timepoint, value).\nWithout it, two conditions dosed on one plate are drawn as a single "
                        "line doubling back at every dose."),
    ControlSpec(id="fit_model", kind=k.CHOICE, label="Fit", place=k.card("Plot", "fit"), bind="response.fit_model",
                options=lambda s: [Option(model, label) for label, model in s.panel._fit_model_offer()],
                registry="_fit_model_cb",
                label_hidden="the row's own label, Fit, names it",
                tooltip="Off by default: a fitted line through points is an assertion about the shape of the "
                        "response, and it should be the user who makes it.\nA curve that cannot be fitted draws no "
                        "line and says why, on the figure and in the CSV."),
    ControlSpec(id="fit_top", kind=k.TEXT, label="Top", place=k.card("Plot", "fit"), bind="response.top",
                placeholder="free", extra={"problem": _plateau_problem}, registry="_fit_top_edit", tooltip=_FREE_TIP),
    ControlSpec(id="fit_bottom", kind=k.TEXT, label="Bottom", place=k.card("Plot", "fit"), bind="response.bottom",
                placeholder="free", extra={"problem": _plateau_problem}, registry="_fit_bottom_edit", tooltip=_FREE_TIP),
)


NOT_THIS_VIEW = "This view does not use it."
_MOVING_VIEWS = ("distribution", "trajectories")


def _only(views: tuple[str, ...]):
    return lambda s: None if s.panel._nw.view in views else NOT_THIS_VIEW


def _tp_options(s: PanelStore) -> list[Option]:
    return [Option(value, label) for value, label in s.panel._timepoint_offer()]


def _baseline_options(s: PanelStore) -> list[Option]:
    return [Option(value, label) for value, label in s.panel._baseline_offer()]


def _metric_options(s: PanelStore) -> list[Option]:
    return [Option(key, label) for key, label in s.panel._metric_offer().items()]


_MOVING_TIP = ("Distribution and Trajectories: each nanowell's value as the mean over this many timepoints ending at "
               "it, as the page's Moving average control. The summary CSV's moving_average column says the window "
               "each row used.")

#: The Nanowells mode's rows (``state.NanowellOptions``): the view and what it draws along, the baseline and timepoint,
#: the fixed cohort, the two moving averages, the page's subset and the metric list. The per-metric "responding above"
#: cuts are one text spec each (:func:`threshold_spec`), since the metrics are the page's own.
NANOWELL_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="nw_view", kind=k.CHOICE, label="View", place=k.card("Plot"), bind="nanowell.view",
                options=tuple(Option(key, text) for key, text in VIEWS), registry="_view_cb",
                tooltip="The Nanowells view each figure draws, as the page draws it."),
    ControlSpec(id="nw_axis", kind=k.CHOICE, label="Along x", place=k.card("Plot"), bind="nanowell.axis",
                options=tuple(Option(key, text) for key, text in AXES), registry="_axis_cb",
                disabled=_only(("distribution",)),
                tooltip="Distribution only: timepoints along the axis, or wells at one timepoint."),
    ControlSpec(id="nw_baseline", kind=k.CHOICE, label="Baseline", place=k.card("Plot"), bind="nanowell.baseline",
                options=_baseline_options, registry="_baseline_cb",
                tooltip="What a fold change is measured from: the well's earliest timepoint, each nanowell's first "
                        "measurable one, or one timepoint of the dataset for every nanowell (a well without it has no "
                        "fold change)."),
    ControlSpec(id="nw_timepoint", kind=k.CHOICE, label="Timepoint", place=k.card("Plot"), bind="nanowell.timepoint",
                options=_tp_options, registry="_tp_cb", disabled=_only(("distribution", "array", "position")),
                tooltip="Position, Along x: Wells and the Array map draw one timepoint. Latest and Earliest are each "
                        "well's."),
    ControlSpec(id="nw_cohort", kind=k.CHECKBOX, label="Fixed cohort", place=k.card("Plot"), bind="nanowell.cohort",
                registry="_cohort_box", disabled=_only(_MOVING_VIEWS),
                tooltip="Distribution and Trajectories: only the nanowells with a value at every timepoint of their "
                        "well, as the page's Fixed cohort box."),
    ControlSpec(id="nw_moving", kind=k.NUMBER, label="Moving average", place=k.card("Plot", "nw_moving"),
                bind="nanowell.moving", minimum=1, maximum=99, step=lambda s: 2 if s.panel._nw.centred else 1,
                registry="_moving_spin", disabled=_only(_MOVING_VIEWS), tooltip=_MOVING_TIP),
    ControlSpec(id="nw_moving_kind", kind=k.CHOICE, label="Window", place=k.card("Plot", "nw_moving"),
                bind="nanowell.centred", options=(Option(False, "Trailing"), Option(True, "Centred")),
                registry="_moving_kind_cb", disabled=_only(_MOVING_VIEWS),
                label_hidden="a choice beside the moving average's number, named by its entries",
                tooltip="The moving average's window ending at each timepoint (Trailing) or centred on it (Centred: "
                        "an odd window, as many timepoints after it as before), as the page's Window control. The "
                        "summary CSV's moving_average_window column says which each row used."),
    ControlSpec(id="nw_baseline_moving", kind=k.NUMBER, label="Baseline average", place=k.card("Plot"),
                bind="nanowell.baseline_moving", minimum=1, maximum=99, registry="_baseline_moving_spin",
                disabled=_only(_MOVING_VIEWS),
                tooltip="With the moving average on, a fold change's baseline as the mean over this many timepoints "
                        "ending at the baseline timepoint, as the page's Baseline average control. Not used with the "
                        "Earliest or First measurable baseline, which have no measured timepoint before them. The "
                        "summary CSV's baseline_moving_average column says the window each row used."),
    ControlSpec(id="nw_subset", kind=k.CHECKBOX, label="Use the page's subset", place=k.card("Plot"),
                bind="nanowell.subset", registry="_subset_box",
                tooltip="Draw and summarise only the nanowells in the Nanowells page's Subset — its starting cells, "
                        "metric, position and imaging-field conditions — as the page does. Off: every nanowell. "
                        "Build the subset on the page."),
    ControlSpec(id="nw_metrics", kind=k.MULTI, label="Metrics", place=k.card("Metrics"), bind="nanowell.metrics",
                options=_metric_options, registry="_metric_list",
                label_hidden="the eyebrow across the form above the list names it: a label beside a list this tall would sit at its middle",
                tooltip="One figure per ticked metric. Cell fluorescence and nanowell fluorescence use the channel "
                        "chosen in the app's channel selector; each figure's axis names the background they were "
                        "measured above."),
)


def threshold_spec(key: str) -> ControlSpec:
    """The "responding above" cut of the metric *key*: shown only while the metric is ticked, and required then."""
    return ControlSpec(
        id=f"nw_cut_{key}", kind=k.TEXT, label=lambda s: s.panel._metric_offer().get(key, key),
        place=k.card("Responding above"), bind=f"nanowell.threshold.{key}", placeholder="required",
        visible=lambda s: key in s.panel._nw.metrics,
        tooltip=lambda s: f"A nanowell counts as responding on {s.panel._metric_offer().get(key, key)} when its value "
                          "is above this.")


def _scatter_box(field_: str, label: str) -> ControlSpec:
    return ControlSpec(id=f"sc_{field_}", kind=k.CHECKBOX, label=label, place=k.card("Display", "sc_display"),
                       bind=f"scatter.{field_}", registry=f"_sc_{field_}_cb")


#: The Scatter modes' split toggle (a row of its own) and the Display row of each: the cells figure's five boxes and
#: its Layout, the aggregate figure's two log boxes. Registered under the names the panel has always given them.
SCATTER_SPLIT_SPEC = ControlSpec(
    id="sc_split_tp", kind=k.CHECKBOX,
    label="Separate file per selected timepoint (otherwise combine all selected timepoints per group)",
    place=k.card("Display"), bind="scatter.split_tp", registry="_scatter_split_tp_cb")
SCATTER_CELLS_DISPLAY_SPECS: tuple[ControlSpec, ...] = (
    _scatter_box("density", "Color by density"),
    _scatter_box("xlog", "X log"),
    _scatter_box("ylog", "Y log"),
    ControlSpec(id="sc_color_tp", kind=k.CHECKBOX, label="Color by time", place=k.card("Display", "sc_display"),
                bind="scatter.color_tp", registry="_sc_color_tp_cb"),
    ControlSpec(id="sc_gates", kind=k.CHECKBOX, label="Show gates", place=k.card("Display", "sc_display"),
                bind="scatter.gates", registry="_sc_gates_cb"),
    ControlSpec(id="sc_layout", kind=k.CHOICE, label="Layout", place=k.card("Display", "sc_display"),
                bind="scatter.layout", options=(Option("overlay", "Overlay"), Option("separate", "Separate axes")),
                registry="_sc_layout_cb",
                tooltip="Overlay draws every group on one axis; Separate axes stacks one panel per group (also forced "
                        "when Color by time is on)."),
)
SCATTER_AGG_DISPLAY_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="sc_agg_xlog", kind=k.CHECKBOX, label="X log", place=k.card("Display", "sc_display"),
                bind="scatter.agg_xlog", registry="_sc_agg_xlog_cb"),
    ControlSpec(id="sc_agg_ylog", kind=k.CHECKBOX, label="Y log", place=k.card("Display", "sc_display"),
                bind="scatter.agg_ylog", registry="_sc_agg_ylog_cb"),
)

NOT_SPANNING = "Cluster by applies when one figure spans the timepoints."
NOT_VIOLIN = "Smoothing applies to the Violin display."
NOT_HISTOGRAM = "Bins apply to the Histogram display."


#: The Bar mode's Layout and Mean-panel-display rows (``state.BarOptions``).
BAR_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="multi_tp", kind=k.CHECKBOX, label="Single figure spans selected timepoints",
                place=k.card("Layout"), bind="bar.multi_tp", registry="_multi_tp_cb"),
    ControlSpec(id="cluster", kind=k.CHOICE, label="Cluster by", place=k.card("Layout"), bind="bar.cluster",
                options=(Option("well", "Well"), Option("timepoint", "Timepoint")),
                disabled=lambda s: None if s.panel._bar.multi_tp else NOT_SPANNING, registry="_group_mode_cb",
                tooltip="When one figure spans the timepoints."),
    ControlSpec(id="pool_reps", kind=k.CHECKBOX, label="Pool replicate-set wells into one bar",
                place=k.card("Layout"), bind="bar.pool_reps", registry="_pool_reps_cb"),
    ControlSpec(id="display", kind=k.SEGMENTED, label="Mean panel display", place=k.card("Display"),
                bind="bar.display",
                options=(Option("bar", "Bars"), Option("beeswarm", "Beeswarm"), Option("violin", "Violin"),
                         Option("histogram", "Histogram", tip=(
                             "Each column's cells binned, mirrored about the column. Every column's bars sum to 1 "
                             "and all columns share one set of bins and one width scale, so widths compare across "
                             "columns."))),
                registry="_display_mode_seg"),
    # A slider, which the specs have no kind for: the panel builds it (with its readout) and ``adopt`` binds it.
    ControlSpec(id="violin_smooth", kind=k.NUMBER, label="Violin smoothing", place=k.card("Display"),
                bind="bar.violin_smooth", minimum=5, maximum=200,
                disabled=lambda s: None if s.panel._bar.display == "violin" else NOT_VIOLIN,
                registry="_violin_smooth_slider"),
    ControlSpec(id="hist_bins", kind=k.NUMBER, label="Histogram bins", place=k.card("Display"),
                bind="bar.hist_bins", minimum=BINS_MIN, maximum=BINS_MAX,
                disabled=lambda s: None if s.panel._bar.display == "histogram" else NOT_HISTOGRAM,
                tooltip="How many bins each figure's range is split into. A count metric bins on whole numbers, one "
                        "bin per value when the range fits.",
                registry="_hist_bins_spin"),
)

NOT_DRAWN = "This panel is unticked, so it is not drawn."
_LIMIT_TIP = "Leave blank to autoscale this bound."
_SCALE_TIP = ("Auto leaves the scale to the figure — which for a dose axis means the one it derives from the doses, "
              "and elsewhere the app-wide Export Style setting.")


def axes_row_specs(key: str, *, label: str, ticked: bool, scale_labels: tuple[str, ...] | None,
                   limit_width: int) -> list[ControlSpec]:
    """One row of the Axes block: (a tick for a panel,) min, max and (where the mode offers it) a scale.

    *key* is ``x`` or a panel's key; the controls are bound to ``axes.<key>.<field>`` and registered as
    ``_axes_<key>_<field>``. A panel's three fields are greyed, saying why, while the panel is unticked."""
    group = f"axes_{key}"
    place = k.card("Axes", group)

    def off(store: PanelStore) -> str | None:
        return None if key == "x" or _axes_block.axes_fields(store.panel, key).included else NOT_DRAWN

    specs = []
    if ticked:
        specs.append(ControlSpec(
            id=f"axes_{key}_included", kind=k.CHECKBOX, label=label, place=place, bind=f"axes.{key}.included",
            registry=f"_axes_{key}_included",
            tooltip=f"Draw the {label} panel, and set its y range.\nUnticked, the figure comes out with one fewer row "
                    "rather than with an empty frame where it was."))
    for field_, name in (("low", "min"), ("high", "max")):
        specs.append(ControlSpec(
            id=f"axes_{key}_{field_}", kind=k.TEXT, label=f"{label} {name}", place=place,
            bind=f"axes.{key}.{field_}", placeholder=name, max_width=limit_width, disabled=off,
            tooltip=_LIMIT_TIP, registry=f"_axes_{key}_{field_}", extra={"problem": limit_problem},
            label_hidden="a field in the Axes table, named by its column heading and its placeholder"))
    if scale_labels:
        specs.append(ControlSpec(
            id=f"axes_{key}_scale", kind=k.CHOICE, label=f"{label} scale", place=place, bind=f"axes.{key}.scale",
            options=tuple(Option(i, text) for i, text in enumerate(scale_labels)), disabled=off, tooltip=_SCALE_TIP,
            registry=f"_axes_{key}_scale",
            label_hidden="a column of the Axes table, named by its heading"))
    return specs


def channel_specs(attr: str, metric_attr: str = "") -> tuple[ControlSpec, ControlSpec]:
    """The Channel and Property rows of a Plot form, for the pair kept under *attr* (``_line_channel_cb``, ...).

    The widgets are registered under *attr* and *metric_attr* (``<attr>_metric`` unless the mode names its Property list
    otherwise), the names the panel has always given them."""
    metric_attr = metric_attr or f"{attr}_metric"
    return (
        ControlSpec(id=attr, kind=k.CHOICE, label="Channel", place=k.card("Plot"), bind=f"pick.{attr}.channel",
                    options=_channel_options(attr), registry=attr),
        ControlSpec(id=metric_attr, kind=k.CHOICE, label="Property", place=k.card("Plot"),
                    bind=f"pick.{attr}.metric", options=_property_options(attr), registry=metric_attr),
    )


SPECS: tuple[ControlSpec, ...] = _SPECS_COMMANDS + _SPECS_OUTPUT
