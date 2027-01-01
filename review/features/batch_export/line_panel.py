"""The Line Graphs mode of Batch Export."""

from __future__ import annotations

from pathlib import Path

from matplotlib.figure import Figure as _Figure
from PySide6.QtWidgets import QMessageBox

from review.core.lazy import lazy as _lazy
from review.core.observation_band import finish_cell_figure
from review.core.plot_annotations import LABEL_FRAC_CAP as _LABEL_FRAC_CAP, value_label_settings
from review.core.plot_style import apply_time_rescale
from review.core.threshold_note import cut_applies
from review.data.metric_labels import (
    events_per_fov_title, events_total_title, fraction_title, METRIC_KEY_TO_LABEL, threshold_qualifier,
)
from review.domain import fold_change as _fc
from review.domain.cutoffs import get_all_fluor_gates as _get_all_fluor_gates
from review.domain.fold_change_pairing import build_per_member_controls
from review.domain.line_colors import line_color_mode as _line_color_mode
from review.domain.size_classes import class_ratio_not_per_cell, is_class_ratio_column
from review.domain.time_rescale import axis_label as _time_axis_label, rescale_for as _time_rescale_for
from review.features.batch_export import _modes
from review.features.batch_export._common import BarGroup, apply_ax_style
from review.features.batch_export._line_series_runner import collect_line_series_for_group
from review.features.batch_export._panels import Panel
from review.features.batch_export._run import export_line_group, read_line_request
from review.features.batch_export.base_panel import BatchExportPanel
from ui import theme
from widgets.form_grid import FormGrid
from review.features.batch_export import _axes_block
from review.features.batch_export import _output

# Sibling-feature forms reached through core.lazy proxies — a call, not an import statement. The Line-Graphs tab's
# shared renderer, reused by the batch line figure (the proxy is callable, so ``_LineAxes(...)`` constructs the
# dataclass).
_render_line_series = _lazy("review.features.lineplot.controller", "render_line_series")
_LineAxes = _lazy("review.features.lineplot.controller", "LineAxes")


class LineBatchExportPanel(BatchExportPanel):
    """The Line Graphs mode: per group, one CSV of the series and one figure of the tab's four panels."""

    _SOURCE_TAB = "Line Graphs"

    def _mode_key(self) -> str:
        return "line"

    _CHANNEL_COMBO_ATTRS = ("_line_channel_cb",)

    _PANELS = (
        Panel("mean", "Value"),
        Panel("frac", "Fraction above cutoff"),
        Panel("n", "N above cutoff"),
        Panel("cdf", "CDF"),
    )

    #: The three time panels share an x axis; the CDF's x is intensity and does not.
    _SHARE_X = ("mean", "frac", "n")

    #: The shared X row is typed in hours, so it leaves the CDF alone: applied there it clipped to 0–48 intensity
    #: units, giving three correct panels and a fourth that looks empty with nothing saying why.
    _X_PANELS = ("mean", "frac", "n")

    _CELL_SCOPE = "review.features.lineplot.cell_scope_compute"

    def _mode_title(self) -> str:
        """The mode's name, as the page's mode bar spells it (``_modes``)."""
        return _modes.label("line")

    def _build_output_panel(self, output: FormGrid, plot: FormGrid) -> None:
        """The Output form (where the files go) and the Plot form (what each figure draws)."""
        _output.build_output_header_and_io(self, output)
        self._build_channel_row(plot, attr="_line_channel_cb")
        self._build_output_tail(plot)

    def _run_batch(self) -> None:
        if self._run_is_refused():
            return
        groups_with_data = [g for g in self._groups_for_export()
                            if any(w in self._ctx.state.dataset.well_paths for w in g.wells)]
        if not groups_with_data:
            msg = (
                "Define at least one non-empty group on Home → Sample Map → Replicates."
                if self._use_sidebar_groups
                else "Define at least one non-empty group."
            )
            QMessageBox.warning(self, "No groups", msg)
            return
        self._log_sample_definitions_snapshot(groups_with_data)
        out_dir = self._resolve_out_dir()
        if out_dir is None:
            return

        request = read_line_request(self)
        used_stems: set = set()

        def _progress(grp: BarGroup, step: int, total: int) -> str:
            return f"Exporting '{grp.name}' ({step}/{total})\u2026"

        def _run_group(grp: BarGroup, write_dir: Path) -> str | None:
            return export_line_group(self, request, grp, write_dir, used_stems)

        self._run_batch_jobs(
            jobs=groups_with_data,
            progress_text_fn=_progress,
            run_job_fn=_run_group,
            success_text=f"\u2713 {len(groups_with_data)} group(s)",
            status_text=f"Batch export: {len(groups_with_data)} group(s)",
            out_dir=out_dir,
        )

    def _render_group_figure(
        self, grp: BarGroup, threshold: float, use_sem: bool, band_lbl: str,
        *,
        fc_state=None,
        val_col: str | None = None,
    ):
        """Render the batch line figure for *grp*, reusing the Line-Graphs tab's
        own renderer (``render_line_series``) so the figure is the SAME
        four-panel layout (mean / fraction / N(above) / CDF) the tab draws — no
        re-implementation to drift out of sync (this is what fixed the dropped
        N(above) panel). Series come from ``collect_line_series_for_group``,
        which reuses the tab's per-member statistic. Must be called inside
        ``_app_group_scope(grp)`` + ``_app_val_col_scope`` (``_run_group`` does):
        the rep-set stat reads ``active_val_col`` and a rep-set fold-change
        control resolves against the group's scoped selections."""
        _panel_fc = _fc.coerce_fc_state(fc_state)
        fc_vs_ctrl = _panel_fc.vs_control_on
        fc_vs_t0 = _panel_fc.vs_t0_on
        fc_active = _panel_fc.active
        _val_col = val_col if val_col is not None else self._export_val_col_for("_line_channel_cb")

        # Four stacked panels — identical to the tab (lineplot/tab_view.py).
        spec = _axes_block.axes_spec(self)
        drawn = spec.drawn_keys() or tuple(p.key for p in self._PANELS)
        fig = _Figure(figsize=_axes_block.panel_figsize(self, 10, 13, len(drawn)),
                      dpi=300, facecolor=theme.CPub.bg)
        # Only the panels this run kept reach the figure; the rest are drawn
        # onto a scratch figure so the shared renderer — which paints all four
        # members of its ``LineAxes`` — needs no new shape. See ``_panels``.
        laid = _axes_block.panel_figure(self, fig)
        ax_mean = laid.axes["mean"]
        ax_frac = laid.axes["frac"]
        ax_n = laid.axes["n"]
        ax_cdf = laid.axes["cdf"]
        fig.subplots_adjust(hspace=0.55, top=0.93, bottom=0.06, left=0.13, right=0.97)
        fig.suptitle(grp.name, fontsize=theme.PlotType.title, fontweight="bold", color=theme.CPub.text, y=0.98)

        legend_kw = dict(fontsize=theme.PlotType.caption, framealpha=0.0, facecolor="none",
                         edgecolor=theme.CPub.spine, labelcolor=theme.CPub.text)
        _ch_key = self._selected_export_channel() or self._ctx.state.channel.active_channel
        _ch = _ch_key.upper()
        _metric_key = self._selected_export_metric_key("_line_channel_cb")
        _metric_label = METRIC_KEY_TO_LABEL.get(_metric_key, "Mean Intensity")
        _thr_q = threshold_qualifier(cut_applies(self._ctx, _val_col, channel=self._resolved_channel_key(_ch_key)))
        _fov_active = bool(self._ctx.state.plot.use_fov_replicates)
        # The exported figure's title counts the controls the exported figure
        # used, not the tab's — the panel carries its own groups, so its member
        # list and therefore its distinct-control count can differ.
        _fc_controls = None
        if fc_vs_ctrl and _panel_fc.per_member:
            _fc_members = (
                [r.name for r in grp.members] + list(grp.solo_wells))
            _fc_controls = build_per_member_controls(
                self._ctx, _fc_members, _panel_fc.control_map_dict,
                member_wells=(
                    {r.name: list(r.wells) for r in grp.members}
                    | {w: [w] for w in grp.solo_wells}),
                render=_panel_fc.control_render,
            )
        def _fc_words(fallback=None, count=True) -> str:
            return _fc.fold_change_suffix(
                fc_vs_ctrl, fc_vs_t0,
                self._fc_control.display_name if self._fc_control is not None else "",
                op_ctrl=_fc.parse_fc_op_ctrl(self._ctx), op_t0=_fc.parse_fc_op_t0(self._ctx),
                baseline_label=_fc.baseline_words(self._ctx, fallback, count=count), controls=_fc_controls,
            ) if fc_active else ""

        _fc_suffix = _fc_words()
        apply_ax_style(ax_mean, f"{_ch} {_metric_label}{_thr_q} \u00b1 {band_lbl}{_fc_suffix}", f"{_ch} {_metric_label}{_fc_suffix}")
        apply_ax_style(ax_frac, f"{fraction_title(_metric_key)}{_fc_suffix}", "Fraction" + _fc_suffix)
        if _fov_active:
            _n_title, _n_ylabel = events_per_fov_title(_metric_key, band_lbl), "N(above)/FOV"
        else:
            _n_title, _n_ylabel = events_total_title(_metric_key), "N(above)"
        apply_ax_style(ax_n, f"{_n_title}{_fc_suffix}", _n_ylabel + _fc_suffix)
        apply_ax_style(ax_cdf, f"{_ch} {_metric_label} CDF", "Cumulative fraction")
        # Each time panel (mean / fraction / N) shows its own timepoints +
        # x-label, matching the on-tab figure (lineplot/controller.py). The
        # panels are well-separated by hspace, so each reads as its own graph.
        # Same rescale the on-tab Line figure applies, for the same reason: two
        # figures of the same series must not print two different time axes.
        _value_labels, _value_label_fmt = value_label_settings(self._ctx)
        _time_rescale = _time_rescale_for(self._ctx.state.plot)
        _time_lbl = _time_axis_label("Time (hours)", _time_rescale)
        for _ax_time in (ax_mean, ax_frac, ax_n):
            _ax_time.set_xlabel(_time_lbl, fontsize=theme.PlotType.small, labelpad=5)
            apply_time_rescale(_ax_time, _time_rescale)
        # Same rule as the on-tab figures (``barplot.renderer.clamp_fraction_axis``,
        # ``lineplot.controller``): a raw fraction is bounded so the clamp is a
        # good default, but under fold change the field is a ratio or a
        # difference and the clamp silently clips the effect out of the panel.
        # The batch twin of a fixed on-tab figure is exactly where a half-swept
        # rule hides — the exported PNG kept clipping after the tab stopped.
        if not fc_active:
            # Widened when the value labels are on, exactly as the on-tab Line
            # figure widens it: a trace at 1.0 otherwise has its label drawn
            # over the panel title.
            ax_frac.set_ylim(-0.05, _LABEL_FRAC_CAP if _value_labels else 1.05)
        ax_cdf.set_xlabel(f"{_ch} {_metric_label}", fontsize=theme.PlotType.small, labelpad=5)
        ax_cdf.set_ylim(-0.02, 1.05)

        # Batch collector (tab rep-set stat for members, aggregate_well for
        # solos) feeds the SAME renderer the on-tab redraw uses, so the batch
        # figure gets the identical four panels (incl. N(above)).
        series_list = collect_line_series_for_group(
            self._ctx, grp,
            threshold=threshold, use_sem=use_sem,
            val_col=_val_col, fluor_gates=_get_all_fluor_gates(self._ctx),
            fc_state=fc_state, include_cdf=True,
        )
        _render_line_series(
            _LineAxes(ax_mean, ax_frac, ax_n, ax_cdf), series_list,
            fov_active=_fov_active, fc_active=fc_active, threshold=threshold,
            legend_kw=legend_kw, warn_color=theme.Colors.warn, muted_fg=theme.CPub.text,
            legend_visible=None,
            # Batch has always drawn the CDF threshold line and derives its
            # x-range from the data (cdf_xrange=None).
            show_threshold_line=True, cdf_xrange=None,
            # A size-class ratio has no CDF; the panel says why rather than staying blank.
            empty_cdf_msg=_class_ratio_cdf_msg(_val_col),
            draggable_legends=False,
            # Properties → Overlays, the same overlay the on-tab Line figure
            # draws. The batch twin of an on-tab figure is exactly where a
            # half-applied option hides: an exported PNG without the labels
            # the user put on the plot looks like a complete figure.
            value_labels=_value_labels, value_label_format=_value_label_fmt,
            # Properties → Colours, resolved from the same state the on-tab
            # figure resolves it from. The batch twin of an on-tab figure is
            # where a half-applied mode hides: an export in plate colours
            # beside a screen figure in greys, drawn from one setting.
            color_mode=_line_color_mode(self._ctx.state.plot),
        )
        # The baseline words count each panel's own curves, which only the collected series know.
        for ax, panel in ((ax_mean, _fc.PANEL_MEAN), (ax_frac, _fc.PANEL_FRAC), (ax_n, _fc.PANEL_EVENTS)):
            counted = _fc.baseline_fallbacks(self._ctx, _fc.line_baselines_used(series_list, panel, per_fov=_fov_active))
            if counted[0]:
                for text, count in ((ax.title, True), (ax.yaxis.label, False)):
                    text.set_text(text.get_text().replace(_fc_suffix, _fc_words(counted, count)))
        # The unset-cutoff sentence and a nanowell plate's cells footer, as the Line Graphs tab draws them.
        finish_cell_figure(self._ctx, fig, ax_frac, ax_n, _val_col, grp.wells)
        return fig


def _class_ratio_cdf_msg(val_col) -> str | None:
    """The batch Line figure's CDF-panel sentence for a size-class ratio (``size_classes.class_ratio_not_per_cell``),
    which has no per-cell values to draw; ``None`` — the panel's usual nothing — for any other column."""
    return class_ratio_not_per_cell(val_col) if is_class_ratio_column(val_col) else None
