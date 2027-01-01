"""Bar-mode batch export panel."""

from __future__ import annotations

from review.data.metric_labels import (
    events_per_fov_title, events_total_title, fraction_title, METRIC_KEY_TO_LABEL as _MLB,
    spread_label, threshold_qualifier,
)

import csv
import re

from ui import theme

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QWidget,
)
from matplotlib.figure import Figure as _Figure

from review.features.batch_export._page import AttrRegistry
from review.features.batch_export import _modes
from review.features.batch_export._common import (
    BarGroup,
    _bar_render_items,
    apply_ax_style,
    _groups_with_loaded_wells,
    unique_export_stem,
    _CLR_PLACEHOLDER,
    _CLR_DISABLED_WELL,
    _CLR_ERR_BAR,
)
from review.features.batch_export._panels import Panel
from review.features.batch_export._run import ExportColumn, SkippedJob, read_export_column
from review.features.batch_export.base_panel import BatchExportPanel
from core.safe import swallow
# ── ctx-native god-method forms (A8 / Epic-A14 panel conversion) ─────────────
from review.core.lazy import lazy as _lazy
from widgets.form_grid import FormGrid
from review.features.batch_export._page import form_row, form_wide, hug
from ui.controls.build import adopt, render_rows
from review.features.batch_export import controls
from review.features.batch_export.state import BarOptions
from widgets.styled_slider import StyledSlider
from review.domain.column_histogram import BINS_DEFAULT, clamp_bins
from review.core.plot_annotations import (
    value_label_settings as _value_label_settings,
)
from review.core.plot_style import mark_time_rescale, y_axis_is_log
from review.core.channel_state_controller import on_cut_not_set
from review.domain.cutoffs import (
    get_all_fluor_gates as _get_all_fluor_gates,
    on_cutoff_for_column as _on_cutoff_for_column,
)
from review.domain.selections_model import (
    well_display_label as _well_display_label,
    replicate_display_label as _replicate_display_label,
)
from review.domain.bar_colors import mono_bar_color as _mono_bar_color
from review.domain.fold_change import parse_fc_op_ctrl as _parse_fc_op_ctrl
from util.timepoint import label as timepoint_label
from review.domain import fold_change
from review.domain.time_rescale import (
    format_scaled as _rescale_tp, rescale_for as _tr_for,
)
from review.core.threshold_note import cut_applies
from review.domain.fold_change_pairing import build_per_member_controls
from review.core.observation_band import finish_cell_figure
from review.domain.plate_layout import WELL_COLORS as _WELL_COLORS
from review.features.batch_export import _axes_block
from review.features.batch_export import _output
from review.features.batch_export import _fold_change_row


def _tps_text(tps) -> str:
    """Timepoints as the interface writes them (``util.timepoint``): ``24 h``, or ``0 h, 24 h`` for several."""
    return ", ".join(timepoint_label(t) for t in tps)

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_VIOLIN_SMOOTH_SLIDER_W = 120
_update_bar_tp_menu = _lazy("review.features.barplot.controller", "update_bar_tp_menu")


def _figure_record_title(grp, tp_strs) -> str:
    """What one bar job's figure is called in the gallery and on its slide.

    The group **and** its timepoints, because a bar run writes one figure per
    (group, timepoint) by default: a gallery of records all titled ``Drug A``
    names four different figures the same, and neither the thumbnail nor the
    slide badge distinguishes them. The file names already carry the timepoint,
    for exactly this reason.
    """
    name = str(getattr(grp, "name", "") or "")
    if not tp_strs:
        return name
    return f"{name} — {', '.join(timepoint_label(t) for t in tp_strs)}"


class BarBatchExportPanel(BatchExportPanel):
    """Bar-plot batch export — same group editor + timepoint multi-select."""

    _SOURCE_TAB = "Bar Plots"
    _CHANNEL_COMBO_ATTRS = ("_bar_channel_cb",)

    #: Three panels rather than the line mode's four: a bar figure has no CDF.
    _PANELS = (
        Panel("mean", "Value"),
        Panel("frac", "Fraction above cutoff"),
        Panel("n", "N above cutoff"),
    )
    #: The three bar panels are drawn over one categorical axis rather than
    #: linked by matplotlib, so nothing is shared in ``_SHARE_X`` — but the X
    #: row does govern all three, which is what ``_X_PANELS`` says.
    _SHARE_X = ()
    _X_PANELS = ("mean", "frac", "n")
    #: A bar figure's x is one position per group member, so there is nothing
    #: numeric to bound: ``xlim(0, 48)`` over three bars crushes them into the
    #: left of every frame in the run, and a log scale on it means nothing.
    _X_IS_NUMERIC = False
    _CELL_SCOPE = "review.features.barplot.cell_scope_compute"

    def _mode_key(self) -> str:
        return "bar"

    def __init__(
        self,
        ctx,
        parent: QWidget | None = None,
        *,
        use_sidebar_groups: bool = False,
    ) -> None:
        super().__init__(ctx, parent, use_sidebar_groups=use_sidebar_groups)

    def _mode_title(self) -> str:
        return _modes.label("bar")

    def _build_output_panel(self, output: FormGrid, plot: FormGrid) -> None:
        _output.build_output_header_and_io(self, output)
        self._build_channel_row(plot, attr="_bar_channel_cb")
        self._build_output_tail(plot)

        _fold_change_row.build_timepoints_section(self, plot)

        _update_bar_tp_menu(self._ctx)
        _tp_cb = self._ctx.runtime.barplot.tp_cb
        # ``None`` until the Bar tab is built (a shell without it): no timepoint to list yet.
        tp_vals = [] if _tp_cb is None else [_tp_cb.itemText(i) for i in range(_tp_cb.count())]
        self._set_timepoints(tp for tp in tp_vals if tp and tp != "\u2014")

        # Layout options (multi-tp figure, group-by, pool-replicates) mirror the on-tab toggles, and the mean panel's
        # display mode with its violin smoothing and histogram bins: all of them are specs (``controls.BAR_SPECS``)
        # bound to ``self._bar``, which a run reads once. Defaults preserve the legacy batch behaviour (one figure per
        # (group, tp), rsets pooled, bars).
        self._bar = BarOptions(hist_bins=BINS_DEFAULT)
        specs = {spec.id: spec for spec in controls.BAR_SPECS}
        binder, registry = self._cmd_binder, AttrRegistry(self)

        class _Rows:
            """Each control on the form: a checkbox across both columns, anything else beside its label."""

            def add_row(self, caption: str, *widgets) -> QWidget:
                if isinstance(widgets[0], QCheckBox):
                    form_wide(plot, hug(*widgets))
                else:
                    form_row(plot, caption, hug(*widgets))
                return widgets[0]

        render_rows(_Rows(), [specs["multi_tp"], specs["cluster"], specs["pool_reps"], specs["display"]],
                    binder, registry=registry)
        self._build_violin_smoothing_row(plot, specs["violin_smooth"])
        render_rows(_Rows(), [specs["hist_bins"]], binder, registry=registry)
        binder.refresh()

    def _build_violin_smoothing_row(self, plot: FormGrid, spec) -> None:
        """The Violin smoothing slider and its readout, the slider bound to its spec (the specs have no slider kind,
        so the panel builds it and ``adopt`` binds it)."""
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        slider = StyledSlider(Qt.Horizontal, holder)
        slider.setRange(int(spec.minimum), int(spec.maximum))
        slider.setFixedWidth(_VIOLIN_SMOOTH_SLIDER_W)
        readout = QLabel("1.00", holder)
        slider.valueChanged.connect(lambda v: readout.setText(f"{v / 100.0:.2f}"))
        row.addWidget(slider)
        row.addWidget(readout)
        form_row(plot, spec.label_for(self._cmd_binder.store), hug(holder))
        adopt(spec, slider, self._cmd_binder, registry=AttrRegistry(self))
        self._violin_smooth_label = readout
        self._cmd_binder.after_refresh(lambda: readout.setEnabled(slider.isEnabled()))

    # \u2500\u2500 the run summary \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
    _SUMMARY_CSV_LINE = "One CSV row per member at each timepoint"
    _SUMMARY_FIGURE_NOTE = ""

    def _summary_figure_lead(self) -> str:
        """Bars are the one mode whose figure *count* is a control.

        With the span toggle off a group of four timepoints comes out as four
        files, and the block said "One bar figure per timepoint" whichever way
        the toggle was set.
        """
        if self._bar.multi_tp:
            return "One figure spanning every selected timepoint"
        return "One figure per selected timepoint"

    def _extra_summary_signals(self) -> list:
        return [self._multi_tp_cb.toggled]

    def _summary_footnotes(self) -> list[str]:
        return [
            ("Groups come from Home \u2192 Sample Map \u2192 Replicates."
             if self._use_sidebar_groups
             else "Groups are defined in the Groups card."),
            "SD/SEM is computed within each ReplicateSet only.",
        ]

    def _run_batch(self) -> None:
        if self._run_is_refused():
            return
        groups_with_data = _groups_with_loaded_wells(
            self._groups_for_export(), self._ctx.state.dataset.well_paths,
        )
        if not groups_with_data:
            msg = (
                "Define at least one non-empty group on Home → Sample Map → Replicates."
                if self._use_sidebar_groups
                else "Define at least one non-empty group."
            )
            QMessageBox.warning(self, "No groups", msg)
            return
        self._log_sample_definitions_snapshot(groups_with_data)

        selected_tps = self._selected_tps()
        if not selected_tps:
            QMessageBox.warning(self, "No timepoints", "Select at least one timepoint.")
            return

        out_dir = self._resolve_out_dir()
        if out_dir is None:
            return

        # Read the (Channel, Property) selection ONCE, here, so every job in the
        # run shares it. ``_run_batch_jobs`` runs the export on a worker thread while the
        # window stays live, so these combos can move mid-export; snapshotting the channel but
        # re-reading the column and the metric per job split the pair, and a
        # figure then carried one channel's name over another channel's numbers.
        _column = read_export_column(self, "_bar_channel_cb")
        _ch_selected, _val_col_selected, _metric_selected = _column.channel, _column.val_col, _column.metric
        # The cutoff lookup keys by the canonical channel/ratio key, not by the
        # dropdown's display label — translate ratio labels first so the bar
        # plot draws against the user-configured cutoff instead of the default
        # that empties the plot. Which cutoff (intensity or spot count) follows
        # the column the panel's own Property combo selected.
        threshold = _on_cutoff_for_column(
            self._ctx,
            _val_col_selected,
            channel=self._resolved_channel_key(_ch_selected),
        )
        cut_set = not on_cut_not_set(self._ctx, _val_col_selected, channel=self._resolved_channel_key(_ch_selected))
        use_sem = self._ctx.state.plot.use_sem
        band_lbl = spread_label(use_sem)
        fmt = self._out.fmt
        _panel_fc = self._fc_state()
        fc_vs_ctrl = _panel_fc.vs_control_on
        fc_vs_t0 = _panel_fc.vs_t0_on
        fc_active = fc_vs_ctrl or fc_vs_t0
        # Layout options collected once here so each job sees a stable
        # snapshot of the panel state.
        multi_tp_figure = bool(self._bar.multi_tp)
        group_mode = "well" if self._bar.cluster == "well" else "timepoint"
        pool_replicates = bool(self._bar.pool_reps)
        display_mode, violin_bw, hist_bins = self._display_choice()

        # Each job is either (group, [tp_str]) for a single-tp figure (the
        # legacy path) or (group, [tp1, tp2, ...]) for a multi-tp figure.
        if multi_tp_figure and len(selected_tps) > 1:
            jobs = [(grp, list(selected_tps)) for grp in groups_with_data]
        else:
            jobs = [(grp, [tp_str]) for grp in groups_with_data for tp_str in selected_tps]

        def _progress(job, step: int, total: int) -> str:
            grp, tp_strs = job
            tp_lbl = ", ".join(timepoint_label(s) for s in tp_strs)
            return f"'{grp.name}' @ {tp_lbl}  ({step}/{total})"

        used_stems: set = set()

        def _run_job(job, write_dir) -> str | None:
            grp, tp_strs = job
            self._note_unresolved_control_for(grp)
            safe_grp = re.sub(r"[^A-Za-z0-9_\-]", "_", grp.name)
            try:
                target_ts = [float(s) for s in tp_strs]
            except ValueError:
                return f"{grp.name} {_tps_text(tp_strs)}: invalid timepoint"

            if len(tp_strs) == 1:
                safe_tp = tp_strs[0].replace(".", "_").replace("-", "m")
                stem = f"bar_{safe_grp}_t{safe_tp}"
            else:
                stem = f"bar_{safe_grp}_t_multi"
            # Uniquify so same-after-sanitise group names don't overwrite.
            # Stage into write_dir (audit X3); committed to out_dir on success.
            base = unique_export_stem(stem, used_stems)
            csv_path = self._out_path(write_dir, f"{base}.csv")
            fig_path = self._out_path(write_dir, f"{base}.{fmt}")

            try:
                # the feature can be removed: a build profile may leave it out
                from review.features.barplot.collect import (
                    FC_STATE_OFF,
                    collect_bar_items_for_group,
                )
                from review.features.export.service import (
                    _control_cell, figure_names_map,
                    attach_bar_fold_change_columns,
                    bar_fold_change_fieldnames,
                    _replicate_unit_for,
                    bar_metric_fieldnames, bar_metric_row,
                    well_name_for, well_names_joined,
                )
                _val_col = _val_col_selected
                _ch = _ch_selected
                _metric = _metric_selected
                _well_labels = figure_names_map(self._ctx)
                _fluor_gates = _get_all_fluor_gates(self._ctx)
                _per_fov_spread = bool(self._ctx.state.plot.use_fov_replicates)

                # The panel's own request object, passed through rather than
                # rebuilt as a tuple — rebuilding it drops any field the
                # three legacy names do not cover.
                panel_fc_state = _panel_fc
                # ``collect_bar_items_for_group`` now aggregates pooled rep-set
                # members with the tab's ``compute_rep_stats`` (which reads
                # ``active_val_col``), so swap the column for the duration —
                # the figure path is already inside ``_app_val_col_scope``.
                with self._app_val_col_scope(_val_col):
                    items_raw = collect_bar_items_for_group(
                        self._ctx, grp, target_ts,
                        val_col=_val_col, threshold=threshold,
                        use_sem=use_sem, per_fov_spread=_per_fov_spread,
                        fc_state=FC_STATE_OFF,
                        fluor_gates=_fluor_gates,
                        pool_replicates=pool_replicates,
                        group_mode=group_mode,
                    )
                    if fc_active:
                        items_fc = collect_bar_items_for_group(
                            self._ctx, grp, target_ts,
                            val_col=_val_col, threshold=threshold,
                            use_sem=use_sem, per_fov_spread=_per_fov_spread,
                            fc_state=panel_fc_state,
                            fluor_gates=_fluor_gates,
                            pool_replicates=pool_replicates,
                            group_mode=group_mode,
                        )
                        fc_by_key_tp = {(it.key, it.tp): it for it in items_fc}
                    else:
                        fc_by_key_tp = {}

                # Build a (key → member metadata) map keyed by either rset
                # name (pooled) or individual well (expanded).
                _meta_by_key: dict[str, tuple] = {}
                for rset in grp.members:
                    valid = [w for w in rset.wells if w in self._ctx.state.dataset.well_paths]
                    if not valid:
                        continue
                    if pool_replicates:
                        _meta_by_key[rset.name] = (
                            "replicate_set", ";".join(valid), len(valid),
                        )
                    else:
                        for w in valid:
                            _meta_by_key[w] = (
                                f"replicate_set_member:{rset.name}", w, 1,
                            )
                for w in grp.solo_wells:
                    if w in self._ctx.state.dataset.well_paths and w not in _meta_by_key:
                        _meta_by_key[w] = ("solo_well", w, 1)

                rows_csv: list[dict] = []
                for item in items_raw:
                    meta = _meta_by_key.get(item.key)
                    if meta is None:
                        continue
                    member_type, wells_str, n_wells = meta
                    if member_type == "replicate_set":
                        well_names_str = well_names_joined(wells_str, _well_labels)
                    else:
                        well_names_str = well_name_for(wells_str, _well_labels)
                    item_tp_str = f"{item.tp:.4g}"
                    row = {
                        "group": grp.name,
                        "member": item.key,
                        "member_type": member_type,
                        "wells": wells_str,
                        "well_names": well_names_str,
                        "n_wells": n_wells,
                    }
                    row.update(bar_metric_row(
                        mean=item.mean, spread=item.spread,
                        frac=item.frac, frac_spread=item.frac_spread,
                        has=item.has_mean,
                        n_above=float(item.n_above),
                        n_above_spread=float(item.n_above_spread),
                        n_above_total=item.n_above_total,
                        replicate_unit=_replicate_unit_for(item, per_fov=_per_fov_spread),
                        ch=_ch, metric=_metric, tp_str=item_tp_str,
                        threshold=threshold, band_lbl=band_lbl, cut_set=cut_set,
                    ))
                    fc_match = fc_by_key_tp.get((item.key, item.tp)) if fc_active else None
                    if fc_match is not None:
                        attach_bar_fold_change_columns(
                            row, fc_mean=fc_match.mean, fc_spread=fc_match.spread,
                            fc_has=fc_match.has_mean, band_lbl=band_lbl,
                            vs_control=fc_vs_ctrl, vs_t0=fc_vs_t0,
                            control_label=_control_cell(fc_match.fc_control),
                            outcome=fc_match.fc_outcome, weak=fc_match.weak[0],
                        )
                    rows_csv.append(row)
                if rows_csv:
                    fnames = (
                        ["group", "member", "member_type",
                         "wells", "well_names", "n_wells"]
                        + bar_metric_fieldnames(_ch, _metric, band_lbl)
                    )
                    if fc_active:
                        fnames += bar_fold_change_fieldnames(band_lbl)
                    if csv_path is not None:
                        with open(csv_path, "w", newline="") as fh:
                            wrt = csv.DictWriter(fh, fieldnames=fnames)
                            wrt.writeheader()
                            wrt.writerows(rows_csv)
            except Exception as exc:
                return f"{grp.name} {_tps_text(tp_strs)} CSV: {exc}"

            if not rows_csv:
                # Nothing to draw and nothing written. The figure would still
                # save — axes, title, legend, tick labels, no bars — and the
                # job would report success, so a group that produced no data
                # was indistinguishable in the output directory from one that
                # did, minus a CSV nobody counts. It is returned as a
                # ``SkippedJob`` rather than an error string because the runner
                # treats any error as grounds to discard the entire staged
                # export.
                return SkippedJob(f"{grp.name} {_tps_text(tp_strs)}: no data for this "
                                  f"group — nothing exported")

            try:
                with self._app_val_col_scope(_val_col):
                    fig = self._render_bar_group_figure(
                        grp, target_ts, tp_strs, threshold, use_sem, band_lbl,
                        column=_column,
                        fc_state=panel_fc_state,
                        pool_replicates=pool_replicates,
                        group_mode=group_mode,
                        display_mode=display_mode,
                        violin_bw=violin_bw,
                        hist_bins=hist_bins,
                    )
                self._save_figure(
                    fig, fig_path, fmt,
                    group=grp, title=_figure_record_title(grp, tp_strs),
                    val_col=_val_col)
            except Exception as exc:
                return f"{grp.name} {_tps_text(tp_strs)} figure: {exc}"
            self._write_cell_rows_for(grp, write_dir, base,
                                      val_col=_val_col, timepoints=target_ts,
                                      run_scope={"per_cell_overlay": display_mode != "bar"})
            return None

        self._run_batch_jobs(
            jobs=jobs,
            progress_text_fn=_progress,
            run_job_fn=_run_job,
            success_text=f"\u2713 {len(groups_with_data)}g \u00d7 {len(selected_tps)}t",
            status_text="Bar batch export complete",
            out_dir=out_dir,
        )

    def _render_bar_group_figure(
        self, grp: BarGroup, target_t, tp_str,
        threshold: float, use_sem: bool, band_lbl: str,
        *,
        column: ExportColumn,
        fc_state=None,
        pool_replicates: bool = True,
        group_mode: str = "well",
        display_mode: str = "bar",
        violin_bw: float = 1.0,
        hist_bins: int = BINS_DEFAULT,
    ):
        # Two deferred imports, one per owning module. Bar Plots is a removable
        # feature, so batch_export may not reach it at module scope — and the
        # deferred-feature-import budget is a down-only ratchet, so every bar
        # helper this method needs rides in through these two doors rather
        # than opening one per name.
        # the feature can be removed: a build profile may leave it out
        from review.features.barplot._annotations import (
            annotate_decorations,
            cluster_header_pad,
        )
        from review.features.barplot.collect import (
            bar_geometry_settings,
            batch_members,
            batch_wells_by_key,
            collect_bar_items_for_group,
        )

        fc = fold_change.coerce_fc_state(fc_state)
        fc_vs_ctrl = fc.vs_control_on
        fc_ctrl_lbl = fc.control
        fc_vs_t0 = fc.vs_t0_on
        fc_active = fc_vs_ctrl or fc_vs_t0
        # Normalise the (target_t, tp_str) inputs into the multi-shape the
        # collector expects. Both legacy single-tp calls (float, str) and
        # the new multi-tp calls (list, list) work.
        if isinstance(target_t, (list, tuple)):
            target_ts = [float(t) for t in target_t]
            tp_strs = list(tp_str) if isinstance(tp_str, (list, tuple)) else [str(tp_str)]
        else:
            target_ts = [float(target_t)]
            tp_strs = [str(tp_str)] if not isinstance(tp_str, (list, tuple)) else list(tp_str)
        # The suptitle names the same timepoints the bar tick labels do, so it
        # follows the Properties sidebar's rescale factor. Built from the
        # numeric targets rather than the incoming strings, which are selection
        # keys and stay in the hours the pipeline parsed.
        _tp_rescale = _tr_for(self._ctx.state.plot)
        _tp_titles = [_rescale_tp(t, _tp_rescale) for t in target_ts]
        tp_title = _tps_text(_tp_titles)
        spec = _axes_block.axes_spec(self)
        drawn = spec.drawn_keys() or tuple(p.key for p in self._PANELS)
        fig = _Figure(figsize=_axes_block.panel_figsize(self, 8, 10, len(drawn)),
                      dpi=300, facecolor=theme.CPub.bg)
        laid = _axes_block.panel_figure(self, fig)
        ax_mean = laid.axes["mean"]
        ax_frac = laid.axes["frac"]
        ax_n = laid.axes["n"]
        fig.subplots_adjust(hspace=0.55, top=0.94, bottom=0.10,
                            left=0.13, right=0.97)
        fig.suptitle(f"{grp.name}  \u2014  {tp_title}",
                     fontsize=theme.PlotType.emph, fontweight="bold", color=theme.CPub.text, y=0.97)
        _ch_key = column.channel
        _ch = _ch_key.upper()
        _metric_key = column.metric
        _metric_label = _MLB.get(_metric_key, "Mean Intensity")
        _thr_q = threshold_qualifier(cut_applies(
            self._ctx, column.val_col, channel=self._resolved_channel_key(_ch_key)))
        # The plain token, and the controls the *exported* figure used. Passing
        # the reference itself printed its dataclass repr into the title; its
        # sibling in ``base_panel`` was converted and this one was not.
        _fc_controls = None
        if fc_vs_ctrl and fc.per_member:
            _fc_controls = build_per_member_controls(
                self._ctx,
                [r.name for r in grp.members] + list(grp.solo_wells),
                fc.control_map_dict,
                member_wells=({r.name: list(r.wells) for r in grp.members}
                              | {w: [w] for w in grp.solo_wells}),
                render=fc.control_render,
            )
        def _fc_words(fallback=None, count=True) -> str:
            return fold_change.fold_change_suffix(
                fc_vs_ctrl, fc_vs_t0,
                fc_ctrl_lbl.display_name if fc_ctrl_lbl is not None else "",
                op_ctrl=fold_change.parse_fc_op_ctrl(self._ctx), op_t0=fold_change.parse_fc_op_t0(self._ctx),
                baseline_label=fold_change.baseline_words(self._ctx, fallback, count=count), controls=_fc_controls,
            ) if fc_active else ""

        _fc_suffix = _fc_words()
        # The mean panel's title varies by display mode; the bar path
        # below preserves the legacy "\u00b1 SD/SEM" suffix, beeswarm /
        # violin paths describe the distribution instead.
        if display_mode == "violin":
            apply_ax_style(
                ax_mean,
                f"{_ch} {_metric_label} distribution (violin, bw={violin_bw:.2f}){_fc_suffix}",
                f"{_ch} {_metric_label}{_fc_suffix}",
            )
        elif display_mode == "histogram":
            apply_ax_style(
                ax_mean,
                f"{_ch} {_metric_label} distribution (histogram, {hist_bins} bins){_fc_suffix}",
                f"{_ch} {_metric_label}{_fc_suffix}",
            )
        elif display_mode == "beeswarm":
            apply_ax_style(
                ax_mean,
                f"{_ch} {_metric_label} per cell{_thr_q}{_fc_suffix}",
                f"{_ch} {_metric_label}{_fc_suffix}",
            )
        else:
            apply_ax_style(ax_mean,
                           f"{_ch} {_metric_label}{_thr_q} \u00b1 {band_lbl}{_fc_suffix}",
                           f"{_ch} {_metric_label}{_fc_suffix}")
        # All three panels are normalized in the grouped bar mode, so all three
        # say so. The Fraction panel has been fold-changed on this path all
        # along and carried no suffix — a normalized number under a title that
        # names a raw one is the same defect as a raw number under a
        # fold-change title, and the tab and the batch line figure already
        # suffix all three. In the violin / beeswarm modes below the Events
        # panel is drawn by ``draw_per_well_n_bars``, which is not fold-changed
        # and rewrites this title without the suffix.
        apply_ax_style(ax_frac, f"{fraction_title(_metric_key)}{_fc_suffix}",
                       "Fraction" + _fc_suffix)
        if bool(self._ctx.state.plot.use_fov_replicates):
            apply_ax_style(
                ax_n, f"{events_per_fov_title(_metric_key, band_lbl)}{_fc_suffix}",
                "N(above)/FOV" + _fc_suffix,
            )
        else:
            apply_ax_style(
                ax_n, f"{events_total_title(_metric_key)}{_fc_suffix}",
                "N(above)" + _fc_suffix,
            )
        # Same rule as the on-tab figures (``barplot.renderer.clamp_fraction_axis``,
        # ``lineplot.controller``): a raw fraction is bounded so the clamp is a
        # good default, but under fold change the field is a ratio or a
        # difference and the clamp silently clips the effect out of the panel.
        # The batch twin of a fixed on-tab figure is exactly where a half-swept
        # rule hides — the exported PNG kept clipping after the tab stopped.
        if not fc_active:
            ax_frac.set_ylim(-0.05, 1.05)

        if display_mode in ("violin", "beeswarm", "histogram"):
            self._render_per_cell_panels(
                fig=fig, ax_mean=ax_mean, ax_frac=ax_frac, ax_n=ax_n,
                grp=grp, target_ts=target_ts, tp_strs=tp_strs,
                threshold=threshold, use_sem=use_sem, band_lbl=band_lbl,
                fc_state=fc_state,
                pool_replicates=pool_replicates,
                group_mode=group_mode,
                display_mode=display_mode,
                violin_bw=violin_bw,
                hist_bins=hist_bins,
                fc_words=_fc_words,
            )
            self._finish_cell_figure(fig, ax_frac, ax_n, grp, column.val_col)
            return fig

        draw_items = collect_bar_items_for_group(
            self._ctx, grp, target_ts,
            val_col=column.val_col,
            threshold=threshold, use_sem=use_sem,
            per_fov_spread=bool(self._ctx.state.plot.use_fov_replicates),
            fc_state=fc_state,
            pool_replicates=pool_replicates,
            group_mode=group_mode,
        )
        if not draw_items:
            return fig
        # The titles and labels were written before the bars were collected; each panel counts its own members.
        for ax, panel in ((ax_mean, fold_change.PANEL_MEAN), (ax_frac, fold_change.PANEL_FRAC), (ax_n, fold_change.PANEL_EVENTS)):
            if ax is None or not _fc_suffix:
                continue
            counted = fold_change.baseline_fallbacks(self._ctx, fold_change.bar_baselines_used(draw_items, panel))
            for text, count in ((ax.title, True), (ax.yaxis.label, False)):
                text.set_text(text.get_text().replace(_fc_suffix, _fc_words(counted, count)))

        _bar_render_items(
            ax_mean=ax_mean,
            ax_frac=ax_frac,
            ax_n=ax_n,
            use_groups=pool_replicates and len(target_ts) == 1,
            items=draw_items,
            threshold=threshold,
            warn_color=theme.Colors.warn,
            border_color="#333",
            placeholder_color=_CLR_PLACEHOLDER,
            disabled_well_color=_CLR_DISABLED_WELL,
            err_bar_color=_CLR_ERR_BAR,
            n_axis_integer=not bool(self._ctx.state.plot.use_fov_replicates),
            # Properties → Colours, the same mode the on-tab bars draw. This
            # call passes ``ctx=None`` deliberately (it does not want the
            # tab's live error-bar / threshold-line state), so the mode is
            # resolved here and handed over explicitly.
            bar_color=_mono_bar_color(self._ctx.state.plot),
            # Properties → Overlays, resolved here for the same reason the
            # colour mode is: this call passes no ctx, and an exported figure
            # missing the value labels the on-tab plot carries is a different
            # figure of the same data.
            value_labels=_value_label_settings(self._ctx),
            # Properties → Bars (width, timepoint-group spacing), for the same
            # reason: ctx=None here, and a batch figure laid out differently
            # from the tab it mirrors is a different figure of the same data.
            bar_geometry=bar_geometry_settings(self._ctx),
            # The fold change's operator, for the ``÷`` / ``−`` under each bar, for the same reason.
            fc_op=_parse_fc_op_ctrl(self._ctx),
        )
        # Room for the cluster header rows. ``apply_ax_style`` above set the
        # standard 6 pt title pad, which the on-tab renderer raises past its
        # headers and this path never did — so the header rows were printed over
        # the panel title and, with *Then by*'s second row, up into the
        # suptitle. The same pad the tab uses, and the axes top lowered by what
        # the pad added so the title keeps its distance from the suptitle.
        _pad = cluster_header_pad(draw_items)
        if _pad > 6:
            # Every panel carries the band headers (``render_bar_items``), so
            # every panel's title clears them.
            for _ax in (ax_mean, ax_frac, ax_n):
                if _ax is not None:
                    _ax.set_title(_ax.get_title(), color=_ax.title.get_color(),
                                  fontsize=theme.PlotType.body, fontweight="bold", pad=_pad)
            fig.subplots_adjust(
                top=0.94 - (_pad - 6) / 72.0 / fig.get_figheight())
        # Colour by / Split by, said on the exported figure as well as inked
        # into it. ``collect_bar_items_for_group`` already decorated these
        # items, so the bars come out re-inked and re-banded — but the legend
        # explaining the inks and the notice saying the split replaced this
        # group's own bands were drawn only by the on-tab renderer. An exported
        # figure carrying a colouring with no key, and a re-ordering with
        # nothing saying so, is the half-decorated figure ``_decorate``'s own
        # comment calls worse than none.
        #
        # ``wells_by_key`` is passed rather than looked up, for the reason the
        # collector passes it: a batch member is this group's replicate set or
        # solo well, so the legend has to be labelled in that key space and not
        # the tab's. ``headers=False`` because this panel draws its own cluster
        # headers above.
        with swallow("annotate an exported bar panel's decorations"):
            annotate_decorations(
                self._ctx, draw_items, [], ax_mean, headers=False,
                wells_by_key=batch_wells_by_key(
                    batch_members(self._ctx, grp,
                                  pool_replicates=pool_replicates)),
            )
        # This figure is built here rather than by the on-tab renderer, so the
        # marker that renderer adds has to be added here too: the tick labels and
        # the suptitle above already follow the rescale factor, and without this
        # a saved PNG reads t=4, t=8 with nothing on it saying those are not the
        # hours the run recorded. No-op while the factor is off.
        mark_time_rescale(ax_mean, ax_frac, ax_n,
                          rescale=_tr_for(self._ctx.state.plot))
        self._finish_cell_figure(fig, ax_frac, ax_n, grp, column.val_col)
        return fig

    def _mean_axis_is_log(self, fig, ax_mean) -> bool:
        """Whether this run puts the mean panel's y axis on a log scale: its Axes row's Scale when the run pinned one
        (``pin_scales`` stamps it after drawing), else what the style pass will make of the batch style."""
        pinned = _axes_block.axes_spec(self).for_panel("mean").y_log
        if pinned is not None:
            return bool(pinned)

        idx = fig.axes.index(ax_mean) + 1 if ax_mean in fig.axes else 1
        return y_axis_is_log(self._figure_style(), idx)

    def _note_unresolved_control_for(self, grp: BarGroup) -> None:
        """The bar figure's job has no group scope of its own around it; the check needs one."""
        with self._app_group_scope(grp):
            self._note_unresolved_control(grp)

    def _display_choice(self) -> tuple[str, float, int]:
        """The mean panel's display as the panel's controls set it: ``(mode, violin bandwidth, histogram bins)``, the
        mode one of ``bar`` / ``beeswarm`` / ``violin`` / ``histogram``. Read once per run, so every job of it draws
        the same way whatever is clicked while it runs."""
        bar = self._bar
        return bar.display, float(bar.violin_smooth) / 100.0, clamp_bins(bar.hist_bins)

    def _finish_cell_figure(self, fig, ax_frac, ax_n, grp, val_col: str) -> None:
        """The unset-cutoff sentence and the nanowell plate's cells footer, as the Bar Plots tab draws them."""
        finish_cell_figure(self._ctx, fig, ax_frac, ax_n, val_col, grp.wells)

    def _cell_fold_change(self, grp: BarGroup, columns: list[str], target_ts: list[float], threshold: float,
                          fc_state, column_scaling, *, member_wells: dict, member_rsets: dict) -> tuple:
        """``(cell_scale, hidden)`` for a group's per-cell panels: the Bar Plots tab's resolver
        (*column_scaling*, passed in by the caller's one deferred import) and the columns *Controls: hide* drops.

        The scaling is resolved inside the group's scope, where the group's sets are the replicate sets and the
        control's set comes along hidden.
        """
        fc = fold_change.coerce_fc_state(fc_state)
        if not fc.active:
            return None, ()
        hidden: tuple = ()
        if fc.vs_control_on and fc.per_member:
            hidden = build_per_member_controls(
                self._ctx, columns, fc.control_map_dict, member_wells=member_wells,
                member_rsets=member_rsets, render=fc.control_render).hidden_members()
        with self._app_group_scope(grp):
            resolve = column_scaling(self._ctx, columns, fc_state=fc, threshold=threshold,
                                     member_wells=member_wells, member_rsets=member_rsets)
            specs = {(w, t): resolve(w, t) for w in columns for t in target_ts}
        return (lambda column, t: specs[column, float(t)]), hidden

    def _render_per_cell_panels(
        self, *, fig, ax_mean, ax_frac, ax_n,
        grp: BarGroup, target_ts: list[float], tp_strs: list[str],
        threshold: float, use_sem: bool, band_lbl: str,
        fc_state,
        pool_replicates: bool,
        group_mode: str,
        display_mode: str,
        violin_bw: float,
        hist_bins: int = BINS_DEFAULT,
        fc_words=None,
    ) -> None:
        """Draw the violin / beeswarm distribution panels for a batch group.

        Reuses the on-tab ``draw_violin`` / ``draw_beeswarm`` /
        ``draw_per_well_n_bars`` renderers so the batch output matches
        what the tab would produce. Constructs the per-column
        ``(well, color, label, tp)`` arrays from the group's rsets /
        solo wells, honouring the same pool-replicates and group-mode
        layout used by ``collect_bar_items_for_group``.

        With a fold change on, each cell is scaled by the Bar Plots tab's own
        resolver (``column_scaling``) under this panel's *fc_state*, and a
        member *Controls: hide* takes off the bars is left out here too.
        *fc_words* writes the clause the titles and labels carry.
        """
        # the feature can be removed: a build profile may leave it out
        from review.features.barplot.collect import batch_members, batch_wells_by_key, cluster_x_for_group_keys
        from review.features.barplot._per_cell_draw import (
            column_scaling,
            draw_beeswarm,
            draw_histogram,
            draw_per_well_n_bars,
            draw_violin,
        )

        # Build the per-column "base" (well + colour + cluster + per-bar label).
        # When pooling, each rset becomes ONE column whose cells are pooled
        # across its wells via ``pool_groups`` (the rset *name* is the column
        # key; ``draw_violin`` / ``draw_beeswarm`` route the row-fetch through
        # it), matching the on-tab behaviour. Solo wells stay their own columns.
        base_wells: list[str] = []
        base_colors: list[str] = []
        base_full: list[str] = []  # disambiguating identity (cluster header)
        pool_groups: dict[str, list[str]] | None = None
        if pool_replicates:
            pool_groups = {}
            for ri, rset in enumerate(grp.members):
                color = _WELL_COLORS[ri % len(_WELL_COLORS)]
                valid = [w for w in rset.wells if w in self._ctx.state.dataset.well_paths]
                if not valid:
                    continue
                base_wells.append(rset.name)
                base_colors.append(color)
                base_full.append(_replicate_display_label(self._ctx, rset))
                pool_groups[rset.name] = valid
            for w in grp.solo_wells:
                if w not in self._ctx.state.dataset.well_paths:
                    continue
                color = _WELL_COLORS[len(base_wells) % len(_WELL_COLORS)]
                base_wells.append(w)
                base_colors.append(color)
                base_full.append(_well_display_label(self._ctx, w))
        else:
            seen: set = set()
            for ri, rset in enumerate(grp.members):
                color = _WELL_COLORS[ri % len(_WELL_COLORS)]
                for w in rset.wells:
                    if w in seen or w not in self._ctx.state.dataset.well_paths:
                        continue
                    seen.add(w)
                    base_wells.append(w)
                    base_colors.append(color)
                    base_full.append(f"{_well_display_label(self._ctx, w)} [{rset.name}]")
            for w in grp.solo_wells:
                if w in seen or w not in self._ctx.state.dataset.well_paths:
                    continue
                seen.add(w)
                color = _WELL_COLORS[len(base_wells) % len(_WELL_COLORS)]
                base_wells.append(w)
                base_colors.append(color)
                base_full.append(_well_display_label(self._ctx, w))

        # What each column holds, as the bar collector tells the per-sample pairing.
        members = batch_members(self._ctx, grp, pool_replicates=pool_replicates)
        cell_scale, hidden = self._cell_fold_change(
            grp, base_wells, target_ts, threshold, fc_state, column_scaling,
            member_wells=batch_wells_by_key(members),
            member_rsets={w: rset for (_k, _d, wells, rset, _c) in members if rset for w in wells})
        if hidden:
            keep = [i for i, w in enumerate(base_wells) if w not in hidden]
            base_wells = [base_wells[i] for i in keep]
            base_colors = [base_colors[i] for i in keep]
            base_full = [base_full[i] for i in keep]

        if not base_wells:
            return

        # Materialise the (well \u00d7 tp) columns + cluster keys (single-line
        # labels: the cluster header carries the disambiguating identity).
        plot_wells: list[str] = []
        plot_colors: list[str] = []
        plot_labels: list[str] = []
        plot_tps: list[float] = []
        group_keys: list[str] = []
        multi_tp = len(target_ts) > 1
        # Everything below this line is figure *text* — cluster headers, tick
        # labels, the panel-title suffix — so it follows the rescale factor, the
        # way the on-tab twin's ``redraw_bars`` does. ``tp_strs`` are the job's
        # selection keys and stay in the hours the pipeline parsed; reading the
        # labels off them left this figure printing "t=1" under a suptitle
        # reading "t = 4 h", with the rescale marker beneath both.
        _tp_rescale = _tr_for(self._ctx.state.plot)
        tp_labels = [_rescale_tp(t, _tp_rescale) for t in target_ts]
        if group_mode == "timepoint":
            for t, t_str in zip(target_ts, tp_labels):
                for w, c, full in zip(base_wells, base_colors, base_full):
                    plot_wells.append(w)
                    plot_colors.append(c)
                    plot_labels.append(full)
                    plot_tps.append(float(t))
                    group_keys.append(t_str if multi_tp else "")
        else:
            for w, c, full in zip(base_wells, base_colors, base_full):
                for t, t_str in zip(target_ts, tp_labels):
                    plot_wells.append(w)
                    plot_colors.append(c)
                    plot_labels.append(timepoint_label(t_str) if multi_tp else full)
                    plot_tps.append(float(t))
                    group_keys.append(full if multi_tp else "")

        xs = cluster_x_for_group_keys(group_keys)
        tp_str_combined = ", ".join(tp_labels)
        if display_mode == "violin":
            draw_violin(
                self._ctx, ax_mean, ax_frac,
                plot_wells, plot_colors, plot_labels,
                plot_tps, tp_str_combined, threshold,
                xs=xs, group_keys=group_keys,
                bw=violin_bw,
                pool_groups=pool_groups,
                cell_scale=cell_scale, fc_words=fc_words,
            )
        elif display_mode == "histogram":
            draw_histogram(
                self._ctx, ax_mean, ax_frac,
                plot_wells, plot_colors, plot_labels,
                plot_tps, tp_str_combined, threshold,
                xs=xs, group_keys=group_keys,
                bins=hist_bins,
                log=self._mean_axis_is_log(fig, ax_mean),
                pool_groups=pool_groups,
                cell_scale=cell_scale, fc_words=fc_words,
            )
        else:
            draw_beeswarm(
                self._ctx, ax_mean, ax_frac,
                plot_wells, plot_colors, plot_labels,
                plot_tps, tp_str_combined, threshold,
                xs=xs, group_keys=group_keys,
                pool_groups=pool_groups,
                cell_scale=cell_scale, fc_words=fc_words,
            )
        if ax_n is not None:
            draw_per_well_n_bars(
                self._ctx, ax_n,
                plot_wells, plot_colors, plot_labels,
                plot_tps, threshold,
                xs=xs, group_keys=group_keys,
                pool_groups=pool_groups,
            )
        # Re-mark across all three panels. ``draw_violin`` / ``draw_beeswarm``
        # only ever see the two they draw, so left to them the marker lands on
        # the middle panel of a three-panel figure; naming the whole stack here
        # moves it to the bottom one, where this figure's on-tab twin puts it.
        mark_time_rescale(ax_mean, ax_frac, ax_n, rescale=_tp_rescale)

