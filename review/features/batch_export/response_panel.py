"""Response-curve batch export panel.

One dose-response figure and one CSV per export group, from the same collector
and the same renderer the Response Curves tab draws with
(``features/response/collect.collect_response`` and
``features/response/renderer.draw_response``). Reused rather than
re-implemented, for the reason the line mode reuses ``render_line_series``: a
batch twin that draws its own version of a figure drifts from the tab the first
time either is fixed, and the drift is invisible — both figures look like
response curves.

**A group is scoped, not filtered.** ``collect_response`` takes its members from
``plot_members.response_members``, which reads the application's live replicate
sets. ``BatchExportPanel._app_group_scope`` swaps those for the export group's
own members for the duration of one job, so each figure is the curve the tab
would draw if that group were the only thing selected — including the fallback
to one member per lit well, and including the crossing a *Group by* performs.

**What this mode does not carry, and why.** Fold change reaches a response curve
through ``domain.fold_change``'s shared state, read inside the collector, the
same state the Bar and Line tabs share; unlike the other batch modes there is no
panel-local copy to configure, so this panel offers no fold-change controls and
says where the setting lives instead. A control that does not reach the export
it appears to configure is worse than no control: the export is wrong and the
panel says it is right.
"""

from __future__ import annotations

import csv
import logging
import re
from pathlib import Path

from ui import metrics, theme

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QWidget,
)
from matplotlib.figure import Figure as _Figure

from review.core.lazy import lazy as _lazy
from review.core.threshold_note import cut_applies
from review.domain.baseline_reliability import unreliable_cell
from widgets.form_grid import FormGrid
from review.domain.fold_change_state import FoldChangeState
from review.features.batch_export._page import AttrRegistry, FormRows
from review.features.batch_export import _modes
from review.features.batch_export._page import form_row
from review.features.batch_export._common import (
    BarGroup,
    _groups_with_loaded_wells,
    _logger as _shared_logger,
    unique_export_stem,
)
from review.features.batch_export import controls
from review.features.batch_export._panels import Panel
from review.features.batch_export.state import ResponseOptions
from ui.controls.build import render_rows
from review.features.batch_export._run import SkippedJob, read_export_column
from review.features.batch_export.base_panel import BatchExportPanel
from review.core.timepoint_sync import plottable_timepoints
from review.domain.sample_variables import NUMBER
from review.data.metric_labels import FRACTION_METRIC_KEY
from review.domain.time_rescale import (
    figure_timepoints_label as _tp_label, rescale_for as _rescale_for,
)
from review.core.plot_style import DEFAULT_LOG_BASE
from review.features.batch_export import _axes_block
from review.features.batch_export import _output
from review.features.batch_export import _fold_change_row

# Response Curves is a removable feature, so every symbol comes through a lazy
# proxy — a call, not an ``import`` statement, so a build without the feature
# still imports this module. The Batch Export tab does not offer the mode at all
# in such a build (``tab_view._offered_modes``), so these are never resolved
# there.
_collect_response = _lazy("review.features.response.collect",
                          "collect_response")
_fit_curves = _lazy("review.features.response.collect", "fit_curves")
_draw_response = _lazy("review.features.response.renderer", "draw_response")
_measurement_title = _lazy("review.features.response.controller",
                           "response_measurement_title")
_y_label = _lazy("review.features.response.controller", "response_y_label")
_fit_rows = _lazy("review.features.response.controller",
                  "response_fit_rows")
_fit_model_labels = _lazy("review.features.response.controller",
                          "fit_model_labels")
_blank_if_undefined = _lazy("review.features.response.controller",
                            "blank_if_undefined")
_y_metric_for_key = _lazy("review.features.response.collect", "y_metric_for_key")

_logger = logging.getLogger("review")

#: Pixel geometry for this panel's controls, named rather than written inline
#: (ARCHITECTURE §8).
_VAR_COMBO_MIN_W = 180
#: The plateau fields hold this many digits' width.
_BOUND_EDIT_CHARS = 8

#: What the Series combo says when the figure is one curve per timepoint.

def _parse_bound(text: str) -> float | None:
    """A pinned plateau, or ``None`` for a blank or unreadable field.

    Unreadable frees the parameter rather than keeping a previous value, which
    is what ``controller.set_fit_bound`` does for the tab's own fields: a user
    who typed ``1OO`` and got a curve fitted to a top of 100 would have no way
    to tell the figure was not answering the question they asked.
    """
    text = (text or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


class ResponseBatchExportPanel(BatchExportPanel):
    """Batch exporter for Response Curves."""

    _SOURCE_TAB = "Response Curves"

    _PANELS = (Panel("plot", "Plot"),)
    _SHARE_X = ()
    #: One panel, so the X row governs it. ``None`` rather than naming the key,
    #: so a mode that renames its panel does not silently stop taking X.
    _X_PANELS = None
    _X_ROW_LABEL = "X (dose)"
    _CELL_SCOPE = "review.features.response.cell_scope_compute"

    #: The error band and the per-FOV replicate unit both reach the curves —
    #: ``collect_response`` reads ``use_sem`` and ``use_fov_replicates`` off the
    #: shared plot state and picks its stats producer from the second — so both
    #: controls belong here and both do something.
    _INCLUDES_SPREAD = True

    #: See the module docstring: fold change reaches this collector through the
    #: shared state, so a panel-local control would configure nothing.
    _INCLUDES_FOLD_CHANGE = False

    _CHANNEL_COMBO_ATTRS = ("_response_channel_cb",)

    def _mode_key(self) -> str:
        return "response"

    def _control_setting(self):
        """The Response mode's control is the Response Curves tab's own."""
        plot = self._ctx.state.plot
        return FoldChangeState(
            vs_control_on=bool(plot.fc_vs_control_on), control=plot.fc_control,
            control_mode=str(plot.fc_control_mode or "single"),
            control_map=tuple(sorted((plot.fc_control_map or {}).items())))

    def _fold_change_control_refs(self) -> list:
        """The **live** shared controls, not this panel's construction snapshot.

        ``collect_response`` normalises through ``fold_change.fold_change_state``,
        which reads ``ctx.state.plot`` at the moment of the call — so the
        control this export normalises by is whatever the plotting band holds
        when Run is pressed, not what it held when this panel was first built.
        The base class's snapshot is right for every mode that carries its own
        Control combo and wrong for this one, which carries none: a control set
        on the band *after* opening this mode would be absent from the group
        scope, ``resolve_control_wells`` would resolve it to no wells, and every
        point would drop out of a figure whose axis label still says it was
        normalised.

        Read at scope-entry time rather than snapshotted at the top of the run:
        one job's scope and the collector inside it must agree about the
        control, and they are microseconds apart. What a user changes mid-run is
        the same hazard the rest of this panel snapshots against — but the
        collector cannot be made to read a snapshot, so the honest answer is to
        make the scope read what the collector reads.
        """
        plot = self._ctx.state.plot
        return [plot.fc_control, *(plot.fc_control_map or {}).values()]

    # ── UI ───────────────────────────────────────────────────────────────
    def _mode_title(self) -> str:
        return _modes.label("response")

    def _build_output_panel(self, output: FormGrid, plot: FormGrid) -> None:
        _output.build_output_header_and_io(self, output)
        # ``include_fraction`` (which also offers the events count beside it):
        # the fraction above the ON cutoff is often the
        # readout a dose response is actually about, and an EC50 fitted to it is
        # well defined — which is why the tab offers it and why an export that
        # could not would be the tab's figure minus its point.
        self._build_channel_row(plot, attr="_response_channel_cb",
                                include_fraction=True)

        self._build_variable_rows(plot)
        self._build_fit_rows(plot)
        # After the variable rows, not before: "X (dose)" is a range on
        # whatever "X variable" was set to (``_build_output_tail``).
        self._build_output_tail(plot)

        _fold_change_row.build_timepoints_section(self, plot)
        self._init_timepoints()

    # ── the run summary ──────────────────────────────────────────────────
    _SUMMARY_FIGURE_LEAD = "One response figure"
    _SUMMARY_FIGURE_NOTE = ("a curve per timepoint (and per series value, when "
                            "one is chosen)")
    _SUMMARY_CSV_LINE = ("One CSV of the drawn points, the members that could "
                         "not be placed, and each curve's fit")

    def _summary_footnotes(self) -> list[str]:
        return [
            "A point is one member of the group at one dose; the x value is "
            "the one every well of that member shares.",
            "Fold change follows the shared plotting setting, not this panel "
            "\u2014 set it on the plotting band.",
        ]

    def _build_variable_rows(self, form: FormGrid) -> None:
        """The x variable and the series split, as specs (``controls.RESPONSE_SPECS``) bound to ``self._resp``.

        No "X scale:" row of its own. The Axes block already carries one control for this axis, and two controls for
        one setting is worse than either: ``_save_figure`` pins the AXES answer *after* the render, so the AXES combo
        silently won while this row went on showing whatever it was left on. Its vocabulary moved into that combo
        instead — see ``_scale_combo_labels``."""
        self._resp = ResponseOptions()
        specs = {spec.id: spec for spec in controls.RESPONSE_SPECS}
        rows = FormRows(form)
        rows.hugged = True
        registry = AttrRegistry(self)
        render_rows(rows, [specs["x_var"], specs["series"]], self._cmd_binder, registry=registry)
        for name in ("_x_var_cb", "_series_var_cb"):
            getattr(self, name).setMinimumWidth(_VAR_COMBO_MIN_W)
        self._refresh_variable_combos()

    def _build_fit_rows(self, form: FormGrid) -> None:
        """The fit model and its pinned plateaus, shared by every curve, as specs bound to ``self._resp``."""
        self._fit_models = [model for _label, model in self._fit_model_offer()]
        if not self._resp.fit_model and self._fit_models:
            self._resp.fit_model = self._fit_models[0]
        row = QHBoxLayout()

        class _Inline:
            def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
                if caption:
                    row.addWidget(QLabel(caption))
                for w in widgets:
                    row.addWidget(w)
                return widgets[0]

        specs = {spec.id: spec for spec in controls.RESPONSE_SPECS}
        registry = AttrRegistry(self)
        for spec_id in ("fit_model", "fit_top", "fit_bottom"):
            render_rows(_Inline(), [specs[spec_id]], self._cmd_binder, registry=registry)
        for bound in (self._fit_top_edit, self._fit_bottom_edit):
            metrics.hold_chars_width(bound, _BOUND_EDIT_CHARS)
        row.addStretch(1)
        form_row(form, "Fit", row)
        self._cmd_binder.refresh()

    def _fit_model_offer(self) -> list[tuple[str, str]]:
        """``(label, model)`` for each fit the tab offers, "no fit" first."""
        return list(_fit_model_labels())

    def _init_timepoints(self) -> None:
        """Fill the timepoint list from the dataset, everything selected.

        Everything, unlike the tab — which opens on the shared focus timepoint
        alone because twelve overlapping curves per condition is not a plot
        anyone can read. A batch run writes one *file* per group and the reader
        is choosing what to export rather than what to look at, so the default
        that loses least is all of them; the All / None buttons above the list
        are one click either way.
        """
        try:
            timepoints = [float(t) for t in plottable_timepoints(self._ctx)]
        except Exception:
            _logger.exception("Response batch export: reading timepoints failed")
            timepoints = []
        self._set_timepoints(f"{tp:g}" for tp in sorted(set(timepoints)))

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        # Variables and timepoints both arrive with a dataset, which is
        # routinely opened after this panel was built. Refreshed on the way in
        # for the same reason the channel combos are: a panel offering the
        # variables of the previous dataset exports against a variable this
        # plate does not have, and the empty figure blames the user's fill.
        self._refresh_variable_combos()
        if not self._tps.options:
            self._init_timepoints()

    # ── variables ────────────────────────────────────────────────────────
    def _variable_set(self):
        return self._ctx.state.selection.variables

    def _numeric_variables(self) -> list:
        """The plate's Number variables — the only ones with an axis."""
        vset = self._variable_set()
        return [v for v in (getattr(vset, "variables", ()) or [])
                if getattr(v, "kind", "") == NUMBER]

    def _all_variables(self) -> list:
        vset = self._variable_set()
        return list(getattr(vset, "variables", ()) or [])

    def _series_variables(self) -> list:
        """Every variable but the one on the x axis.

        Excluded because a series on the axis variable draws one curve per dose with a single point on each — every
        line one point long, which is not a curve. ``collect_response`` filters it out anyway; offering it would be a
        control whose only effect is to be ignored."""
        on_x = self._resp.x_var
        return [v for v in self._all_variables() if v.id != on_x]

    def _reconcile_variables(self) -> None:
        """Keep the pick where it survives, by **id**: a name is renamed and an index moves the moment another
        variable is defined, and either would silently re-point the export at a different variable. A lost x falls
        to the first Number variable; a lost series to *None*."""
        resp = self._resp
        numeric = [v.id for v in self._numeric_variables()]
        if resp.x_var not in numeric:
            resp.x_var = numeric[0] if numeric else ""
        if resp.series not in {v.id for v in self._series_variables()}:
            resp.series = ""

    def _set_response_option(self, name: str, value: str) -> None:
        """The state half of the Response rows; a new x variable also drops a series that is now the axis."""
        setattr(self._resp, name, value)
        if name == "x_var":
            self._reconcile_variables()

    def _refresh_variable_combos(self) -> None:
        """Re-read the X and Series lists (variables arrive with a dataset, often opened after this panel was built)."""
        if getattr(self, "_resp", None) is None:
            return
        self._reconcile_variables()
        self._cmd_binder.refresh()

    # ── the run ──────────────────────────────────────────────────────────
    @staticmethod
    def _scale_combo_labels() -> tuple[str, ...]:
        """"Auto" says what it derives from on this tab.

        The AXES combo's neutral entry means "leave the figure's own choice
        alone", and on this figure that choice is a real rule rather than a
        default: the dose axis goes logarithmic once the positive doses span
        two decades. Naming it is what the deleted ``X scale:`` row was for.
        """
        return ("Auto (from the doses)", "Linear", "Log")

    def _selected_log_x(self) -> bool | None:
        """The x scale this run asked for, from the AXES row."""
        return _axes_block.snapshot_axes(self).x_log

    def _selected_fit(self) -> tuple[str, float | None, float | None]:
        """``(model, fixed_top, fixed_bottom)`` from this panel's own controls.

        The out-of-range fallback is ``self._fit_models[0]`` rather than a
        ``FIT_NONE`` imported here: the roster comes from the tab's own
        ``fit_model_labels()``, which is offer-ordered with "no fit" first
        because a fitted line through points is an assertion the user should be
        the one making. ``test_the_fit_model_offer_matches_the_tab_s`` pins that
        ordering, so the assumption is held rather than trusted.
        """
        resp = self._resp
        model = resp.fit_model if resp.fit_model in self._fit_models else self._fit_models[0]
        return (model, _parse_bound(resp.top), _parse_bound(resp.bottom))

    def _run_batch(self) -> None:
        if self._run_is_refused():
            return
        groups_with_data = _groups_with_loaded_wells(
            self._groups_for_export(), self._ctx.state.dataset.well_paths,
        )
        if not groups_with_data:
            QMessageBox.warning(self, "No groups",
                                "Define at least one non-empty group.")
            return
        _axes_block.flush_text_fields(self)
        variable_id = self._resp.x_var
        if not variable_id:
            QMessageBox.warning(
                self, "No x variable",
                "A response curve needs a Number sample variable on its x "
                "axis. Define one on Home → Sample Map → Variables and "
                "fill it in for the wells you are exporting.")
            return
        timepoints: list[float] = []
        for text in self._selected_tps():
            try:
                timepoints.append(float(text))
            except ValueError:
                continue
        if not timepoints:
            QMessageBox.warning(self, "No timepoints",
                                "Select at least one timepoint.")
            return
        out_dir = self._resolve_out_dir()
        if out_dir is None:
            return
        self._log_sample_definitions_snapshot(groups_with_data)

        # Every control read once, here, before the first job — the export runs on a
        # worker thread while the window stays live, so anything read inside one is
        # whatever the user has left the panel on by the time it runs. A run
        # exports one configuration or, if the user moves a control, still one:
        # the one that was on screen when they pressed the button.
        fmt = self._out.fmt
        column = read_export_column(self, "_response_channel_cb")
        channel, metric_key, val_col = column.channel or "", column.metric, column.val_col
        metric_label = self._selected_metric_label()
        series_id = self._resp.series
        log_x = self._selected_log_x()
        fit_model, fit_top, fit_bottom = self._selected_fit()
        use_sem = bool(self._ctx.state.plot.use_sem)
        draws_fraction = self._draws_fraction(metric_key)
        # Read by ``_cell_scope_kwargs`` for each group's per-cell file, from
        # this snapshot rather than the live combo, so the notes describe the
        # quantity this run plotted even if the combo moves mid-run.
        self._run_metric_key = metric_key
        variable_name = self._variable_name(variable_id)
        used_stems: set = set()

        def _progress(grp: BarGroup, step: int, total: int) -> str:
            return f"Exporting '{grp.name}' ({step}/{total})…"

        def _run_group(grp: BarGroup, write_dir: Path) -> str | None:
            safe = re.sub(r"[^A-Za-z0-9_\-]", "_", grp.name)
            safe = unique_export_stem(f"response_{safe}", used_stems)
            csv_path = self._out_path(write_dir, f"{safe}.csv")
            fig_path = self._out_path(write_dir, f"{safe}.{fmt}")

            # The group's own members, and the panel's own column. Both scopes,
            # because ``collect_response`` reads the live replicate sets through
            # ``plot_members.response_members`` and its fold-change control
            # resolves against the same list.
            with self._app_group_scope(grp), self._app_val_col_scope(val_col):
                self._note_unresolved_control(grp)
                try:
                    data = _collect_response(
                        self._ctx, variable_id, timepoints,
                        series_id, self._y_metric(metric_key),
                        val_col=val_col)
                except Exception as exc:
                    return f"{grp.name} response data: {exc}"
                fits = _fit_curves(data, fit_model, fixed_top=fit_top,
                                   fixed_bottom=fit_bottom)
                try:
                    self._write_csv(csv_path, grp, data, fits)
                except OSError as exc:
                    return f"{grp.name} CSV: {exc}"
                if not data.has_points():
                    # Nothing drawn, so nothing is written — including the
                    # figure, which would otherwise save as empty axes under a
                    # title naming a group, beside a CSV of nothing, and be
                    # reported as a success. ``SkippedJob`` rather than an error
                    # string: the runner discards the whole staged export for
                    # any error, so reporting this as one would delete every
                    # other group's output too.
                    self._discard_empty_csv(csv_path)
                    return SkippedJob(
                        f"{grp.name}: no response points — nothing exported")
                try:
                    fig = self._render_group_figure(
                        grp, data, fits,
                        channel=channel, metric_label=metric_label, val_col=val_col,
                        draws_fraction=draws_fraction, use_sem=use_sem,
                        variable_name=variable_name, timepoints=timepoints,
                        log_x=log_x)
                    self._save_figure(fig, fig_path, fmt,
                                      group=grp, title=grp.name,
                                      val_col=val_col)
                except Exception as exc:
                    return f"{grp.name} figure: {exc}"

            self._write_cell_rows_for(grp, write_dir, safe, val_col=val_col,
                                      timepoints=timepoints)
            _shared_logger.info("Batch: finished %s", safe)
            return None

        self._run_batch_jobs(
            jobs=groups_with_data,
            progress_text_fn=_progress,
            run_job_fn=_run_group,
            success_text=f"Exported {len(groups_with_data)} group(s)",
            status_text=(f"Response batch export: {len(groups_with_data)} group(s)"),
            out_dir=out_dir,
        )

    # ── helpers ──────────────────────────────────────────────────────────
    @staticmethod
    def _discard_empty_csv(path) -> None:
        """Remove the file written for a job that turned out to have no points.

        A CSV of nothing left beside no figure is the shortfall wearing the
        shape of an export: the directory holds a file for the group, so a
        reader counting files finds the run complete. The skip note says what
        happened, and the folder should not contradict it.
        """
        if path is None:
            return
        try:
            Path(path).unlink()
        except OSError:
            _logger.warning(
                "Response batch export: could not remove the empty CSV %s", path)

    def _cell_scope_kwargs(self, *, val_col: str | None,
                           timepoints=None) -> dict:
        """The base overrides, plus the Property this run plotted.

        The per-cell file's notes name the drawn statistic, and a Response
        figure draws one of three — the mean, the fraction or the count — so
        the scope has to be told which, or it describes the tab's choice.
        """
        kwargs = super()._cell_scope_kwargs(val_col=val_col,
                                            timepoints=timepoints)
        metric_key = getattr(self, "_run_metric_key", None)
        if metric_key is not None:
            kwargs["metric_key"] = metric_key
        return kwargs

    def _selected_metric_label(self) -> str:
        pick = self._picks.get("_response_channel_cb")
        return (pick.metric if pick is not None else "") or "Mean Intensity"

    def _draws_fraction(self, metric_key: str) -> bool:
        return metric_key == FRACTION_METRIC_KEY

    def _y_metric(self, metric_key: str) -> str:
        return _y_metric_for_key(metric_key)

    def _variable_name(self, variable_id: str) -> str:
        vset = self._variable_set()
        variable = vset.by_id(variable_id) if vset is not None else None
        return str(getattr(variable, "name", "") or "")

    def _figure_title(self, grp: BarGroup, data, *, channel: str,
                      metric_label: str, val_col: str,
                      draws_fraction: bool, use_sem: bool,
                      variable_name: str, timepoints: list[float]) -> str:
        """The group, then the same three clauses the tab's title carries.

        The measurement with its spread, the timepoints, the x variable — in
        that order and in those words, assembled by the tab's own
        ``response_measurement_title`` rather than spelled again here. A reader
        comparing an exported figure with the tab's should not have to work out
        that two differently-worded titles describe the same plate.

        The group's name leads, because that is what distinguishes this figure
        from the others in the folder; on the tab there is only ever one.
        """
        parts = [grp.name, _measurement_title(
            data, channel=channel, metric_label=metric_label,
            draws_fraction=draws_fraction, use_sem=use_sem,
            above_threshold=cut_applies(self._ctx, val_col))]
        # The same clause the tab's title carries, from the same helper — an
        # exported figure that named a different hour from the tab it came from
        # would be the disagreement this correction exists to remove.
        when = _tp_label(timepoints, _rescale_for(self._ctx.state.plot))
        if when:
            parts.append(when)
        if variable_name:
            parts.append(f"vs {variable_name}")
        return " — ".join(part for part in parts if part)

    def _render_group_figure(self, grp: BarGroup, data, fits, *,
                             channel: str, metric_label: str, val_col: str,
                             draws_fraction: bool, use_sem: bool,
                             variable_name: str, timepoints: list[float],
                             log_x: bool | None):
        """The tab's own renderer over this group's data.

        ``draw_response`` puts the omission caption, the fit refusals and the
        empty state on the axes itself — which is the point of reusing it: a
        saved figure outlives the session that drew it, and a batch figure is
        *only* ever read later, so it is exactly the figure that must carry what
        it left out rather than leaving it in a status line.
        """
        fig = _Figure(figsize=(8, 6), dpi=300, facecolor=theme.CPub.bg)
        ax = fig.add_subplot(1, 1, 1)
        _draw_response(
            self._ctx, ax, data,
            log_x=log_x, log_base=DEFAULT_LOG_BASE,
            title=self._figure_title(
                grp, data, channel=channel, val_col=val_col,
                metric_label=metric_label, draws_fraction=draws_fraction,
                use_sem=use_sem, variable_name=variable_name,
                timepoints=timepoints),
            ylabel=_y_label(data, channel=channel, metric_label=metric_label),
            variable_chosen=True, timepoints_chosen=bool(timepoints),
            fits=fits)
        return fig

    def _write_csv(self, csv_path, grp: BarGroup, data, fits) -> None:
        """The drawn points, **the members that were left out**, and the fits.

        The omissions are rows, not a footnote. A CSV of eight groups that lists
        five is the same silent substitution as a figure of eight that draws
        five, and a spreadsheet is exactly where someone counts rows and
        believes the total. Same columns as the tab's own Export CSV, with
        ``group`` in front: one file shape for one kind of figure, so a folder
        of batch CSVs concatenates and a tab export drops straight in.
        """
        header = ["group", "member", "series", "timepoint", "x", "x_label",
                  "y", "err", "n", "spread_unit", "reason", "unreliable"]
        unit = data.replicate_unit
        rows = [
            [grp.name, p.member, c.series_label, f"{c.timepoint:g}", f"{p.x:g}",
             p.label, f"{p.y:g}", _blank_if_undefined(p.err), str(p.n), unit, "",
             unreliable_cell(p.weak)]
            for c in data.curves for p in c.points
        ]
        rows += [[grp.name, member, "", "", "", "", "", "", "", "", reason]
                 for member, reason in data.omitted]
        rows += [[grp.name, member, "", "", "", "", "", "", "", "",
                  "value is not a number"]
                 for member in data.non_numeric]
        # The fit rows come from the tab's own builder, so an EC50 lands in the
        # same column here as it does there — then take the group in front like
        # every other row in the file.
        rows += [[grp.name, *row] for row in _fit_rows(data, fits)]
        if csv_path is None:
            # A run whose destinations are the gallery and/or a deck. The rows
            # were still built, because building them is also how the omissions
            # and the fits get counted — only the file is skipped.
            return
        with open(csv_path, "w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(header)
            writer.writerows(row + [""] * (len(header) - len(row)) for row in rows)


def build_response_batch_panel(ctx, parent: QWidget | None = None):
    """Construct the panel. A function so the tab builder needs no import."""
    return ResponseBatchExportPanel(ctx, parent, use_sidebar_groups=False)
