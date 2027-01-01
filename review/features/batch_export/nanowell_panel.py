"""Nanowells batch export panel (tracker I4).

For every export group, the chosen Nanowells view for each chosen metric — one image file each — and one CSV of
the per-well summary behind them. The figures are drawn by the page's own composition
(``features/nanowell/controller.draw_view``), and the summary is the page's own
(``distribution_compute.wells_summary``), reused rather than re-implemented for the reason the Response mode
gives: a batch twin that draws its own version of a figure drifts from the page the first time either is
fixed, and the drift is invisible.

**What a group is here.** An export group's replicate sets stay replicate sets and its solo wells stand as
their own groups — the grouping the page itself draws (``controller.replicate_groups``). Only wells with a
nanowell table are drawn; a group's other wells are named on the figure (the page's "selected without a
nanowell table" note) and in the CSV, never silently dropped. The **Array map** draws one well, so it writes
one figure per well of the group.

**What is read once, for the whole run.** The dataset's nanowell tables and the metrics at the chosen baseline
are computed once, before the first job; every control is read once too (the runner pumps events between
jobs). The fold change of a nanowell metric is against its own baseline, chosen here, not the plotting band's
control, so the panel offers no fold-change or spread controls.
"""

from __future__ import annotations

import copy
import logging
import re
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QLabel,
    QHBoxLayout,
    QMessageBox,
    QWidget,
)
from matplotlib.figure import Figure
import pandas as pd

from review.core.lazy import lazy as _lazy
from review.data.dataset_dims import dataset_is_volume
from review.features.batch_export._page import AttrRegistry
from review.features.batch_export import _modes
from review.features.batch_export._common import (
    BarGroup,
    _logger as _shared_logger,
    unique_export_stem,
)
from review.features.batch_export._panels import Panel
from review.features.batch_export._run import Refusal
from review.features.batch_export import controls
from review.features.batch_export._run import SkippedJob
from review.features.batch_export.base_panel import BatchExportPanel
from review.features.batch_export.state import (
    BASELINES, EARLIEST, LATEST, NanowellOptions,
)
from ui.controls import build as ui_build
from ui.controls.build import render_rows
from ui import theme
from widgets.form_grid import FormGrid
from review.features.batch_export._page import form_row, form_wide, hug
from review.features.batch_export import _axes_block
from review.features.batch_export import _output

# Nanowells is a removable feature: every symbol comes through a lazy proxy, so a build without it still imports
# this module (the tab does not offer the mode there — ``tab_view._offered_modes``).
_draw_view = _lazy("review.features.nanowell.controller", "draw_view")
_swarm_spacing_of = _lazy("review.features.nanowell.controller", "swarm_spacing_of")
_distribution_style_of = _lazy("review.features.nanowell.controller", "distribution_style_of")
_y_axis_is_log = _lazy("review.core.plot_style", "y_axis_is_log")
_resolve_metric = _lazy("review.features.nanowell.controller", "resolve_metric")
_batch_array_layers = _lazy("review.features.nanowell.controller", "batch_array_layers")
_named_groups = _lazy("review.features.nanowell.controller", "named_groups")
_well_names = _lazy("review.features.nanowell.controller", "well_names")
_wells_summary = _lazy("review.features.nanowell.distribution_compute", "wells_summary")
_metric_labels = _lazy("review.features.nanowell.distribution_compute", "metric_labels")
_site_volume_column = _lazy("review.features.nanowell.collect", "site_volume_column")
_volume_of = _lazy("review.features.nanowell.distribution_compute", "volume_of")
_metric_column = _lazy("review.features.nanowell.distribution_compute", "metric_column")
_match_channel = _lazy("review.features.nanowell.distribution_compute", "match_channel")
_moving_window_for = _lazy("review.features.nanowell.distribution_compute", "moving_window_for")
_moving_max = _lazy("review.features.nanowell.moving_compute", "max_window")
_clamp_window = _lazy("review.features.nanowell.moving_compute", "clamp_window")
_baseline_window_for = _lazy("review.features.nanowell.moving_compute", "baseline_window_for")
_base_value = _lazy("review.features.nanowell.moving_compute", "base_value")
_format_cut = _lazy("review.features.nanowell.distribution_compute", "format_cut")
_parse_threshold = _lazy("review.features.nanowell.controller", "parse_threshold")
_load_nanowell_data = _lazy("review.features.nanowell.collect", "load_nanowell_data")
_site_metrics = _lazy("review.features.nanowell.series_compute", "site_metrics")
_gate_tally = _lazy("review.features.nanowell.controller", "gate_tally")
_gate_note = _lazy("review.features.nanowell.cell_gate_compute", "note")
_focus_note = _lazy("review.domain.nanowell_rim_focus", "note")
_focus_rule = _lazy("review.features.nanowell.controller", "focus_rule")
_size_rule = _lazy("review.features.nanowell.controller", "size_rule")
_baseline_at = _lazy("review.features.nanowell.series_compute", "baseline_at")
_render_message = _lazy("review.features.nanowell.renderer", "render_message")
_apply_subset = _lazy("review.features.nanowell.subset_compute", "apply")
_subset_note = _lazy("review.features.nanowell.subset_compute", "note")
_no_subset = _lazy("review.features.nanowell.subset_compute", "Subset")
_saved_name_of = _lazy("review.features.nanowell.subset_compute", "saved_name_of")
_subset_figure_label = _lazy("review.features.nanowell.subset_compute", "figure_label")

_logger = logging.getLogger("review")

#: Rows of the metric list shown before it scrolls; the list holds every page metric (eleven).
_METRIC_ROWS = 6
#: The list's frame is drawn above its first row and below its last.
_FRAME_EDGES = 2

# The views a batch run can draw, as the page names them — the Array view as its lattice map (``ArrayLayers.preset
# ("map")``): its image layers read a montage or the raw tiles per (well, timepoint) and are a check of one
# acquisition, not a figure for a folder. The page's Extremes and Identity views are not offered. Identity draws no
# metric — every figure here is one per ticked metric — and it is one figure per (well, timepoint) against that
# well's reference; two of its four modes (Blink, Side by side) exist only as interaction.
# ``draw_view(view="identity")`` draws its Distance map from the sidecar on disk when asked without the page's inputs,
# so offering it later is a roster entry and a per-timepoint loop, not a second implementation. The rosters
# (``VIEWS``, ``AXES``, ``BASELINES``, ``LATEST``, ``EARLIEST``) are in ``state``.



def _label_volume(ctx) -> str:
    """The *volume* argument of the metric labels for the open dataset: the column its cells' volume is read from (whose
    unit the label names), ``""`` when it is not a whole-volume run. Read from the cell tables' header rows, so it needs
    no data loaded."""
    data_dir = ctx.state.dataset.data_dir
    return _site_volume_column(data_dir) if data_dir and dataset_is_volume(ctx) else ""

class NanowellBatchExportPanel(BatchExportPanel):
    """Batch exporter for the Nanowells page."""

    _SOURCE_TAB = "Nanowells"
    _PANELS = (Panel("plot", "Plot"),)
    _SHARE_X = ()
    _X_PANELS = None
    _WRITES_CELL_ROWS = False
    _INCLUDES_SPREAD = False
    _INCLUDES_FOLD_CHANGE = False
    _CHANNEL_COMBO_ATTRS = ()

    def _mode_key(self) -> str:
        return "nanowell"

    # ── UI ───────────────────────────────────────────────────────────────
    def _mode_title(self) -> str:
        return _modes.label("nanowell")

    def _build_output_panel(self, output: FormGrid, plot: FormGrid) -> None:
        # No Axes block: a Nanowells figure is several panels the page lays out itself, and a limit typed for "the"
        # axis would govern whichever one came first. The base class reads these as "no axis control". No raw
        # per-cell CSV either (``_WRITES_CELL_ROWS``).
        self._x_min_edit = self._x_max_edit = self._x_scale_cb = None
        _output.build_output_header_and_io(self, output)

        # The rows are specs (``controls.NANOWELL_SPECS``) bound to ``self._nw``, which a run reads once at its start.
        self._nw = NanowellOptions()
        specs = {spec.id: spec for spec in controls.NANOWELL_SPECS}
        binder, registry = self._cmd_binder, AttrRegistry(self)

        class _Rows:
            """Each control on the form: a checkbox across both columns, anything else beside its label."""

            help = ""

            def add_row(self, caption: str, *widgets) -> QWidget:
                if isinstance(widgets[0], QCheckBox):
                    form_wide(plot, hug(*widgets))
                else:
                    form_row(plot, caption, hug(*widgets), help=self.help)
                return widgets[0]

        rows = _Rows()
        render_rows(rows, [specs[i] for i in ("nw_view", "nw_axis", "nw_baseline", "nw_timepoint", "nw_cohort")],
                    binder, registry=registry)
        # The fields hold the bare number; the label beside each says what it counts (no text inside the box, which
        # Qt's spin box refuses to type over).
        rows.help = "Timepoints; 1 is off."
        render_rows(rows, [specs["nw_moving"], specs["nw_moving_kind"], specs["nw_baseline_moving"]], binder,
                    registry=registry)
        rows.help = ""
        self._moving_spin.setRange(1, _moving_max())       # 1 is off, as on the page
        self._baseline_moving_spin.setRange(1, _moving_max())
        self._build_subset_row(plot, specs["nw_subset"])

        self._metric_list_box(plot, specs["nw_metrics"])
        self._build_threshold_rows(plot)
        binder.refresh()

    def _build_subset_row(self, plot: FormGrid, spec) -> None:
        """The Subset row: the box, and the sentence saying which subset a run will use."""
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        box = ui_build.build_control(spec, holder, store=self._cmd_binder.store)
        widget, adapter = box
        self._subset_label = QLabel("")
        self._subset_label.setProperty("textRole", "help")
        self._subset_label.setWordWrap(True)
        row.addWidget(widget)
        row.addWidget(self._subset_label, 1)
        form_row(plot, "Subset", holder)
        self._cmd_binder.attach(spec, widget, adapter, home="card")
        AttrRegistry(self).register(spec.registry, widget)
        # The sentence follows the box, closing over what it reads rather than over the panel.
        ctx, nw, label = self._ctx, self._nw, self._subset_label
        self._cmd_binder.after_refresh(lambda: _say_subset(ctx, nw, label))

    def _metric_list_box(self, plot: FormGrid, spec) -> None:
        """The Metrics list under an eyebrow across the form, as the Timepoints list is: a label beside a list sits at
        its middle."""
        plot.add_eyebrow("Metrics")

        class _Wide:
            def add_row(self, _caption: str, *widgets: QWidget) -> QWidget:
                return form_wide(plot, *widgets)

        render_rows(_Wide(), [spec], self._cmd_binder, registry=AttrRegistry(self))

    def _build_threshold_rows(self, plot: FormGrid) -> None:
        """One "responding above" cut per metric, shown while its metric is ticked, and every ticked metric must have
        one (tracker I9): the summary CSV's fraction responding is computed at it, and there is no default cut to
        fall back on. A field left empty is seeded from the page's cut for it on the shared channel — again each time
        the panel is shown, since the page's cut may be set after the panel is built — and what was typed survives its
        metric being unticked."""
        host = QWidget()
        form = QFormLayout(host)
        form.setContentsMargins(0, 0, 0, 0)
        form_row(plot, "Responding above", host)
        self._threshold_edits = {}

        class _CutRows:
            def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
                label = QLabel(caption)
                form.addRow(label, widgets[0])
                widgets[0]._cut_label = label
                return widgets[0]

        for key in self._metric_offer():
            spec = controls.threshold_spec(key)
            render_rows(_CutRows(), [spec], self._cmd_binder)
            self._threshold_edits[key] = self._cmd_binder.widget(spec.id)
        edits = dict(self._threshold_edits)
        ctx = self._ctx

        def follow() -> None:
            """The labels follow the page's size-class names, and a row hides with its metric."""
            labels = _metric_labels(_size_rule(ctx), _label_volume(ctx))
            for key, edit in edits.items():
                label = edit._cut_label
                label.setText(labels.get(key, key))
                label.setVisible(not edit.isHidden())

        self._cmd_binder.after_refresh(follow)
        self._seed_thresholds()

    def _metric_offer(self) -> dict:
        """``{metric key: label}`` for every metric the page offers, the size classes named by the rule in force on
        Cell Gating (the rule may have been set or renamed since the panel was built)."""
        return dict(_metric_labels(_size_rule(self._ctx), _label_volume(self._ctx)))

    def _timepoint_offer(self) -> list[tuple[str, str]]:
        """Latest and Earliest, then the dataset's own timepoints when the Nanowells page has read them."""
        out = [(LATEST, "Latest"), (EARLIEST, "Earliest")]
        data = getattr(self._ctx.state.feature_slice("nanowell"), "data", None)
        return out + [(str(tp), str(tp)) for tp in (data.timepoints() if data is not None else [])]

    def _baseline_offer(self) -> list[tuple[str, str]]:
        """The two rules, then one timepoint of the dataset for every nanowell, after the page's own timepoints."""
        data = getattr(self._ctx.state.feature_slice("nanowell"), "data", None)
        return list(BASELINES) + [(_baseline_at(tp), f"Timepoint {tp}")
                                  for tp in (data.timepoints() if data is not None else [])]

    def _set_nanowell_option(self, name: str, value) -> None:
        """The state half of the Nanowells rows. Ticking a metric seeds its cut, once, from the page's."""
        nw = self._nw
        if name.startswith("threshold."):
            nw.thresholds[name.split(".", 1)[1]] = str(value or "")
            return
        current = getattr(nw, name)
        setattr(nw, name, frozenset(value or ()) if name == "metrics" else type(current)(value))
        if name == "metrics":
            self._seed_thresholds()

    def _seed_thresholds(self) -> None:
        """A cut left empty for a ticked metric takes the page's cut for it on the shared channel."""
        for key in self._nw.metrics:
            if not self._nw.thresholds.get(key):
                self._nw.thresholds[key] = self._page_threshold(key)

    def _page_threshold(self, metric: str) -> str:
        """The Nanowells page's cut for *metric* on the shared channel, as text, or ``""``."""
        st = self._ctx.state.feature_slice("nanowell")
        data = getattr(st, "data", None)
        try:
            channel = _match_channel(self._ctx.state.channel.active_channel, data.channels) if data else None
            cut = getattr(st, "thresholds", {}).get(_metric_column(metric, channel))
        except ValueError:                               # a channel metric with no channel to resolve
            return ""
        return "" if cut is None else _format_cut(cut)

    def _thresholds(self) -> tuple[dict, list]:
        """``(metric -> cut, the ticked metrics without a readable cut)``."""
        _axes_block.flush_text_fields(self)
        cuts, missing = {}, []
        for key in self._selected_metrics():
            value = _parse_threshold(self._nw.thresholds.get(key, ""))
            if value is None:
                missing.append(key)
            else:
                cuts[key] = value
        return cuts, missing

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._seed_thresholds()
        self._cmd_binder.refresh()

    def _subset(self):
        """The subset the run draws with: the page's while the box is ticked, otherwise none."""
        st = self._ctx.state.feature_slice("nanowell")
        subset = getattr(st, "subset", None)
        return subset if self._nw.subset and subset is not None else _no_subset()

    def _subset_name(self, subset) -> str:
        """What a figure drawn under *subset* writes at its top left: the name the page saved it under, else its
        conditions (``subset_compute.figure_label``), so a batch figure names the subset as the page's does."""
        st = self._ctx.state.feature_slice("nanowell")
        return _subset_figure_label(subset, getattr(st, "saved_subsets", None))

    # ── the run summary ──────────────────────────────────────────────────
    _SUMMARY_FIGURE_LEAD = "One figure per ticked metric"
    _SUMMARY_FIGURE_NOTE = "the chosen view, as the Nanowells page draws it (the Array map: one per well)"
    _SUMMARY_CSV_LINE = ("One CSV of each well's summary per timepoint and metric — median (the mean for a size "
                         "class, as its statistic column says), quartiles, the "
                         "fraction responding above each metric's cut, nanowells used and excluded by reason")

    def _extra_summary_signals(self) -> list:
        return [self._view_cb.currentIndexChanged, self._metric_list.changed]

    def _summary_footnotes(self) -> list[str]:
        return ["Wells are the replicate unit: a replicate set's wells are drawn side by side, as on the page.",
                "Cell fluorescence and nanowell fluorescence use the channel chosen in the app's channel selector; "
                "each figure's axis names the background they were measured above."]

    # ── the run ──────────────────────────────────────────────────────────
    def _selected_metrics(self) -> list[str]:
        """The ticked metrics, in the list's own order."""
        return [key for key in self._metric_offer() if key in self._nw.metrics]

    def _run_settings(self) -> dict:
        """Every control, read once."""
        nw = self._nw
        return {"view": nw.view, "axis": nw.axis, "baseline": nw.baseline, "timepoint": nw.timepoint,
                "cohort": nw.cohort, "metrics": self._selected_metrics(),
                # Centred, an even window has no middle and is taken one down, as on the page.
                "moving": _clamp_window(nw.moving, nw.centred), "moving_centred": nw.centred,
                "baseline_moving": nw.baseline_moving if nw.baseline_moving >= 2 else 0,
                "fmt": self._out.fmt, "channel": self._ctx.state.channel.active_channel,
                "thresholds": self._thresholds()[0], "subset": (subset := self._subset()),
                "subset_label": self._subset_name(subset),
                # The page's settings a figure is drawn with, read here with the rest so that an edit made on the page
                # (or in Cell Gating) while the run draws reaches none of its figures.
                "sizes": copy.deepcopy(_size_rule(self._ctx)), "drawing": _distribution_style_of(self._ctx),
                "swarm_spacing": _swarm_spacing_of(self._ctx)}

    def _read(self, baseline: str, wells) -> tuple | Refusal:
        """``(data, metrics, gate_note)`` for the open dataset's *wells* at *baseline*, or the :class:`Refusal` saying why
        there is nothing to export. Reads the tables, so it runs on the run's worker thread (``_run_batch``'s prepare
        step) and touches no widget; :meth:`_load` is the same read with the refusal shown.

        The Nanowells page reads only the wells it draws, so its tables are used only when they hold every one of
        *wells* that has a table; otherwise exactly *wells* are read here. The cells Home's Cell Gating leaves out
        are taken out of the counts and brightness exactly as on the page (``cell_gate_compute``), and
        *gate_note* is the sentence saying so (``""`` when it leaves nothing out), followed by the rim focus rule's
        sentence: the nanowells left out as out of focus are left out under the page's own rule
        (``review.domain.nanowell_rim_focus``, the QC layer's switch), so an export never counts a nanowell the page
        shows as soft."""
        data_dir = self._ctx.state.dataset.data_dir
        st = self._ctx.state.feature_slice("nanowell")
        data = getattr(st, "data", None)
        loaded_for = getattr(st, "loaded_for", None) or (None,)      # None until the page has loaded (X16)
        covers = data is not None and set(wells) & set(data.available) <= set(data.wells)
        if not covers or loaded_for[0] != str(data_dir or ""):
            try:
                data = _load_nanowell_data(Path(data_dir), wells=sorted(set(wells))) if data_dir else None
            except (ValueError, OSError) as exc:            # NanowellSchemeError is a ValueError
                return Refusal("Nanowell tables unreadable",
                               f"The nanowell tables could not be read, so nothing was exported:\n\n{exc}")
        if data is None:
            return Refusal("No nanowell tables",
                           "This dataset has no nanowell tables (out/nanowells/), so there is nothing to "
                           "export in this mode.")
        if not len(data.sites):
            # Only the batch's wells are read, so none of them having a table leaves no site at all, and the
            # metrics cannot be computed over nothing (they raised KeyError: 'state').
            return Refusal("No nanowell tables",
                           "None of the groups' wells has a nanowell table (out/nanowells/), so there is "
                           "nothing to export in this mode.")
        gate = _gate_tally(self._ctx, data)
        rule = _focus_rule(self._ctx)
        metrics = _site_metrics(data, baseline, gate, rule)
        note = " ".join(filter(None, [_gate_note(gate), _focus_note(metrics, rule, wells)]))
        return data, metrics, note

    def _load(self, baseline: str, wells) -> tuple | None:
        """:meth:`_read` with a refusal shown to the user, and ``None`` returned for it."""
        loaded = self._read(baseline, wells)
        if isinstance(loaded, Refusal):
            QMessageBox.warning(self, loaded.title, loaded.text)
            return None
        return loaded

    def _run_batch(self) -> None:
        if self._run_is_refused():
            return
        settings = self._run_settings()
        if not settings["metrics"]:
            QMessageBox.warning(self, "No metrics", "Tick at least one metric.")
            return
        _cuts, missing = self._thresholds()
        if missing:
            labels = _metric_labels(_size_rule(self._ctx), _label_volume(self._ctx))
            QMessageBox.warning(self, "Responding above not set",
                                "Set a number in Responding above for each ticked metric — the summary's fraction "
                                "responding is computed at it, and there is no default:\n\n"
                                + "\n".join(labels[m] for m in missing))
            return
        groups = [g for g in self._groups_for_export() if g.wells]
        if not groups:
            QMessageBox.warning(self, "No groups", "Define at least one non-empty group.")
            return
        self._log_sample_definitions_snapshot(groups)
        used_stems: set = set()
        #: What the prepare step read, for the jobs: the tables, the per-site metrics and the settings with the gate's
        #: note. Read on the worker, because reading the tables is the slow part of this mode.
        held: dict = {}
        wells = {w for g in groups for w in g.wells}

        def _prepare(ctl) -> Refusal | None:
            loaded = self._read(settings["baseline"], wells)
            if isinstance(loaded, Refusal):
                return loaded
            data, metrics, gate_note = loaded
            held.update(data=data, metrics=metrics, settings={**settings, "gate_note": gate_note})
            return None

        def _progress(grp: BarGroup, step: int, total: int) -> str:
            return f"Exporting '{grp.name}' ({step}/{total})…"

        def _run_group(grp: BarGroup, write_dir: Path) -> str | None:
            return self._export_group(grp, write_dir, held["data"], held["metrics"], held["settings"], used_stems)

        # ``out_dir=None``: the folder is chosen after the tables have read, so a dataset with none of them leaves no
        # empty folder behind.
        self._run_batch_jobs(jobs=groups, progress_text_fn=_progress, run_job_fn=_run_group,
                             success_text=f"Exported {len(groups)} group(s)",
                             status_text=f"Nanowells batch export: {len(groups)} group(s)", out_dir=None,
                             prepare_fn=_prepare)

    def _figure_groups(self, grp: BarGroup, have: set) -> dict:
        """``group -> wells`` for the figure: the export group's replicate sets and solo wells, as the page draws
        a selection, kept to the wells with a nanowell table. The page's *Exclude* list is not applied: it is the
        page's own choice of wells and leaves the well in the rest of Review (the manual says so), and a batch group
        is the wells the user put in it (tracker L16, declined).

        Named as the page names its groups (``controller.named_groups``): a set by its display label, a well by its
        label beside the well, so a batch figure's ticks read as the page's do."""
        sets = [(rset, [w for w in rset.wells if w in have]) for rset in grp.members]
        sets = [(rset, members) for rset, members in sets if members]
        placed = {w for _rset, members in sets for w in members}
        solo = [w for w in grp.solo_wells if w in have and w not in placed]
        return _named_groups(self._ctx, sets, solo)

    def _export_group(self, grp: BarGroup, write_dir: Path, data, metrics, settings: dict,
                      used_stems: set) -> str | None:
        have = set(data.wells)
        groups = self._figure_groups(grp, have)
        tableless = [w for w in grp.wells if w not in have]
        if not groups:
            return SkippedJob(f"{grp.name}: none of its wells has a nanowell table — nothing exported")
        safe = unique_export_stem("nanowell_" + re.sub(r"[^A-Za-z0-9_\-]", "_", grp.name), used_stems)
        view, fmt = settings["view"], settings["fmt"]
        wells = [w for members in groups.values() for w in members]
        filtered = None                                        # what the Subset did, for the wells it emptied
        tables, labels = [], _metric_labels(settings["sizes"], _volume_of(data))   # the loaded data names the unit
        for metric in settings["metrics"]:
            drawn, channel, note = _resolve_metric(view, metric, settings["channel"], data.channels, dataset_is_volume(self._ctx))
            note = " ".join(filter(None, [note, settings.get("gate_note", "")]))
            # The cut was set for the ticked metric. When another is drawn in its place (a channel metric with no
            # channel), applying it there would count against a number chosen for something else.
            cut = settings["thresholds"].get(metric) if drawn == metric else None
            targets = wells if view == "array" else [None]
            for well in targets:
                stem = f"{safe}_{metric}" + (f"_{well}" if well else "")
                fig = self._new_figure()
                shown = self._timepoint_for(data, [well] if well else wells, settings)
                try:
                    if well and shown not in data.timepoints(well):
                        # The page's map falls back to the well's first timepoint; a batch run was asked for this
                        # one, so the figure says the well was not imaged then rather than drawing another, or
                        # the map's "no addressed nanowells" placeholder, which would be a different claim.
                        _render_message(fig, f"{well} has no timepoint {shown}: it was not imaged then, so there "
                                             "is no map to draw.", gid="nw-array-missing")
                    else:
                        drawing = settings["drawing"]
                        _draw_view(fig, view, metrics, data, groups=groups, metric=drawn, channel=channel,
                                   axis=settings["axis"], timepoint=self._timepoint_for(data, wells, settings),
                                   control="", baseline=settings["baseline"], cohort=settings["cohort"],
                                   moving=settings["moving"], baseline_moving=settings["baseline_moving"],
                                   moving_centred=settings["moving_centred"],
                                   well=well or "", well_timepoint=shown if well else "",
                                   note=note, tableless=tableless, responding_above=cut,
                                   subset=settings["subset"], subset_label=settings.get("subset_label", ""),
                                   names=_well_names(self._ctx, wells),
                                   swarm_spacing=settings["swarm_spacing"], sizes=settings["sizes"],
                                   dist_style=drawing.style, violin_smooth=drawing.smooth,
                                   hist_bins=drawing.bins, hist_log=_y_axis_is_log(self._figure_style(), 1))
                    self._figure_view = {"view": view, "metric": drawn, "axis": settings["axis"],
                                         "baseline": settings["baseline"], "cohort": settings["cohort"],
                                         "moving": settings["moving"],
                                         "moving_centred": settings["moving_centred"],
                                         "baseline_moving": settings["baseline_moving"],
                                         "well": well or "", "timepoint": shown,
                                         "subset": settings["subset"]}
                    if view == "array":                  # a gallery record restores the layers it was drawn with
                        self._figure_view["layers"] = _batch_array_layers()
                    self._save_figure(fig, self._out_path(write_dir, f"{stem}.{fmt}"), fmt, group=grp,
                                      title=f"{grp.name} — {labels[drawn]}" + (f" — {well}" if well else ""))
                except Exception as exc:
                    return f"{grp.name} {metric} figure: {exc}"
            # The summary is of the nanowells the figure drew: the Subset first, as on the page.
            kept, filtered = _apply_subset(metrics, settings["subset"], settings["baseline"], wells, data)
            said = " ".join(filter(None, [_subset_note(filtered) if filtered is not None else "", note]))
            over_time = view in ("distribution", "trajectories")
            moving = _moving_window_for(drawn, settings["moving"]) if over_time else 0
            column = _metric_column(drawn, channel)
            base_moving = (_baseline_window_for(moving, settings["baseline_moving"], settings["baseline"],
                                                settings["moving_centred"])
                           if _base_value(column) is not None else 0)
            table = (_wells_summary(kept, wells, drawn, channels=data.channels, channel=channel,
                                    cohort=settings["cohort"] and over_time, responding_above=cut, moving=moving,
                                    baseline_moving=base_moving, moving_centred=settings["moving_centred"])
                     if filtered is None or filtered.kept else None)
            if table is not None:
                tables.append(table.assign(metric=drawn, channel=channel or "", requested_metric=metric,
                                           group=grp.name, note=said, responding_above=cut,
                                           moving_average=moving or None,
                                           moving_average_window=(("centred" if settings["moving_centred"]
                                                                   else "trailing") if moving else None),
                                           baseline_moving_average=base_moving or None))
        try:
            emptied = [w for w, kept in filtered.per_well.items() if not kept] if filtered is not None else []
            self._write_summary(self._out_path(write_dir, f"{safe}_summary.csv"), tables, grp, tableless,
                                settings, emptied)
        except OSError as exc:
            return f"{grp.name} CSV: {exc}"
        _shared_logger.info("Batch: finished %s", safe)
        return None

    def _capture_group_params(self, grp, val_col):
        """The base capture, taken with the Nanowells page's choices set to this figure's.

        ``capture_params`` snapshots the page's live state (``view_state``), which holds whatever view and metric
        the page was left on; captured as-is, every record in the gallery would restore to the page's figure
        rather than to the one beside it. Set for the capture and put back, so the page is not moved by a run.
        """
        st = self._ctx.state.feature_slice("nanowell")
        chosen = getattr(self, "_figure_view", None)
        if st is None or not chosen:
            return super()._capture_group_params(grp, val_col)
        saved = {key: getattr(st, key) for key in chosen}
        try:
            for key, value in chosen.items():
                setattr(st, key, value)
            return super()._capture_group_params(grp, val_col)
        finally:
            for key, value in saved.items():
                setattr(st, key, value)

    @staticmethod
    def _timepoint_for(data, wells, settings: dict) -> str:
        """The timepoint drawn: the one chosen, or the latest / earliest any of *wells* has."""
        chosen = settings["timepoint"]
        if chosen not in (LATEST, EARLIEST):
            return str(chosen)
        tps = [tp for tp in data.timepoints() if any(tp in data.timepoints(w) for w in wells)]
        if not tps:
            return ""
        return tps[0] if chosen == EARLIEST else tps[-1]

    def _new_figure(self):
        return Figure(figsize=(10, 6.5), dpi=300, facecolor=theme.CPub.bg)

    def _write_summary(self, path, tables, grp: BarGroup, tableless, settings: dict,
                       emptied=()) -> None:
        """One row per (metric, well, timepoint), the exclusions spelled out per reason, and a row per well of the
        group with no nanowell table or with none of its nanowells in the Subset (*emptied*) — the omission is a row,
        not an absence."""
        if path is None:
            return
        frame = pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()
        if len(frame):
            frame["excluded"] = ["; ".join(f"{reason}: {n}" for reason, n in sorted(d.items())) for d in
                                 frame["excluded"]]
        frame["baseline"] = settings["baseline"]
        frame["subset"] = settings["subset"].label() if settings["subset"].is_active() else ""
        rows = [frame] + [pd.DataFrame([{"group": grp.name, "well": w, "note": "no nanowell table"}])
                          for w in tableless]
        summarised = set(frame["well"]) if "well" in frame.columns else set()
        rows += [pd.DataFrame([{"group": grp.name, "well": w, "note": "no nanowell in the subset",
                                "subset": settings["subset"].label()}]) for w in emptied if w not in summarised]
        out = pd.concat(rows, ignore_index=True)
        for column in ("n_sites", "n_used", "tp_order", "moving_average",
                       "baseline_moving_average"):                                # counts stay counts
            if column in out.columns:
                out[column] = out[column].astype("Int64")
        lead = ["group", "metric", "channel", "well", "timepoint", "time_h", "baseline"]
        out = out[[c for c in lead if c in out.columns] + [c for c in out.columns if c not in lead]]
        tmp = Path(str(path) + ".part")
        out.to_csv(tmp, index=False)
        tmp.replace(path)


def build_nanowell_batch_panel(ctx, parent: QWidget | None = None):
    """Construct the panel. A function so the tab builder needs no import."""
    return NanowellBatchExportPanel(ctx, parent, use_sidebar_groups=False)


def _say_subset(ctx, nw, label) -> None:
    """Say which subset a run will use: the page's, read each time the controls refresh and again at the run."""
    st = ctx.state.feature_slice("nanowell")
    subset = getattr(st, "subset", None) if nw.subset else None
    subset = subset if subset is not None else _no_subset()
    name = _saved_name_of(getattr(st, "saved_subsets", None) or {}, subset)
    label.setText(f"\u201c{name}\u201d: {subset.label()}" if name else
                  subset.label() if subset.is_active() else
                  "every nanowell" if nw.subset else
                  "every nanowell (the page's subset is not used)")
