"""Scatter draws any nanowell metric against any other (ARCHITECTURE §6.2l).

Through the real Scatter builder and orchestrated redraw in a minimal shell (CLAUDE.md §7.8 #3), on the synthetic
nanowell dataset, reading the points the figure holds (§7.4 #1). The fixture is built so the right and wrong
answers differ (§7.8 #2): cell rows would give one point per *cell* with GFP on both axes, nanowell rows give one
point per *nanowell* with its count on X and its cells' mean GFP on Y; a per-well median is neither.
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.domain.observation import NANOWELLS  # noqa: E402
from tests.fixtures.nanowell_dataset import COUNTS, GFP, SITES  # noqa: E402


@pytest.fixture
def scatter_ctx(qtbot, tmp_path):
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.features.scatter.controller import update_scatter_menus
    from review.features.scatter.tab_view import build_scatter_tab
    from tests._minimal_shell import load_dataset, minimal_shell
    from tests.fixtures.nanowell_dataset import build_nanowell_dataset

    root = build_nanowell_dataset(tmp_path / "nw")
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, root / "out")
    ctx.state.dataset.data_dir = root / "out"
    frame = QWidget()
    QHBoxLayout(frame)
    window.setCentralWidget(frame)
    # The Plotting page's shared band, as centre_view registers it: a leaf's controls live in its slots, and a
    # free-standing fallback band nothing holds would be collected with every control in it.
    from review.core.ui_helpers import PLOTTING_BAND_KEY
    from widgets.control_band import ControlBand
    ctx.widgets.register(PLOTTING_BAND_KEY, ControlBand(frame))
    build_scatter_tab(ctx, frame)
    update_scatter_menus(ctx)
    ctx.state.selection.selected_wells = {"A01", "B01"}
    return ctx


def _points(ax) -> np.ndarray:
    """Every drawn marker: the nanowell scatter's collections and the cell scatter's marker-only lines."""
    offsets = [c.get_offsets() for c in ax.collections if len(c.get_offsets())]
    offsets += [np.column_stack(ln.get_data()) for ln in ax.lines
                if ln.get_linestyle() in ("None", "none", "") and len(ln.get_xdata())]
    return np.vstack(offsets) if offsets else np.empty((0, 2))


def _footer(fig) -> str:
    return next(t.get_text() for t in fig.texts if t.get_gid() == "observations_footer")


def test_each_nanowell_is_a_point_with_its_count_against_its_brightness(scatter_ctx):
    from review.features.scatter.controller import redraw_scatter_orchestrate

    scatter_ctx.state.plot.observations = NANOWELLS
    redraw_scatter_orchestrate(scatter_ctx)
    ax = scatter_ctx.widgets.get("_ax_scatter")
    got = sorted(map(tuple, _points(ax)))
    want = sorted((float(n), GFP[w][i]) for w, by_tp in COUNTS.items() for counts in by_tp.values()
                  for i, n in enumerate(counts) if n)            # an empty nanowell has no brightness
    assert got == want
    # The figure's own log toggles (on by default, as the Properties panel shows them) say so on each axis.
    assert ax.get_xlabel() == "Cell count  (log₁₀, +1)"
    assert ax.get_ylabel() == "GFP Cell fluorescence (mean per cell, own-well background subtracted)  (log₁₀, +1)"
    empty = sum(c == 0 for by in COUNTS.values() for cs in by.values() for c in cs)
    total = len(COUNTS) * len(SITES) * 2
    assert _footer(scatter_ctx.widgets.get("_scatter_fig")).startswith(
        f"Observations: nanowells · {total - empty} of {total} used · excluded: no cells {empty}")
    # The per-cell axis pickers give way to the nanowell pair while nanowells are drawn.
    from tests._scatter_axes import open_axes

    reg = open_axes(scatter_ctx)            # the Axes page holds the pickers only while it is open
    assert reg.get("_scatter_ch_x_cb").parentWidget().isHidden()
    assert not reg.get("_scatter_cells_nw_x_cb").parentWidget().isHidden()


def test_any_two_metrics_can_be_set_against_each_other(scatter_ctx):
    from review.features.scatter.controller import redraw_scatter_orchestrate

    scatter_ctx.state.plot.observations = NANOWELLS
    redraw_scatter_orchestrate(scatter_ctx)
    from tests._scatter_axes import open_axes

    y = open_axes(scatter_ctx).get("_scatter_cells_nw_y_cb")
    y.setCurrentIndex(y.findData("c"))                     # confluence: the fixture's 0.1 × count
    got = sorted(map(tuple, _points(scatter_ctx.widgets.get("_ax_scatter"))))
    want = sorted((float(n), round(0.1 * n, 3)) for by_tp in COUNTS.values() for counts in by_tp.values()
                  for n in counts)
    assert np.allclose(got, want)


def test_per_well_points_are_each_well_s_median_over_its_nanowells(scatter_ctx):
    from review.features.scatter.controller import redraw_scatter_agg_orchestrate

    scatter_ctx.state.plot.observations = NANOWELLS
    scatter_ctx.state.scatter.mode = "aggregate"
    redraw_scatter_agg_orchestrate(scatter_ctx)
    got = sorted(map(tuple, _points(scatter_ctx.widgets.get("_ax_scatter_agg"))))
    want = []
    for w, by_tp in COUNTS.items():
        for counts in by_tp.values():
            occupied = [(n, GFP[w][i]) for i, n in enumerate(counts) if n]
            want.append((float(np.median([n for n, _ in occupied])), float(np.median([g for _, g in occupied]))))
    assert got == sorted(want)


def test_under_cells_the_scatter_draws_cells_as_before(scatter_ctx):
    from review.features.scatter.controller import redraw_scatter_orchestrate

    redraw_scatter_orchestrate(scatter_ctx)
    fig = scatter_ctx.widgets.get("_scatter_fig")
    # Cells, and the footer says they are a nanowell plate's cells, pooled from its occupied nanowells.
    assert _footer(fig) == "Observations: cells · pooled from 3–4 occupied nanowells per well"
    from tests._scatter_axes import open_axes

    assert not open_axes(scatter_ctx).get("_scatter_ch_x_cb").parentWidget().isHidden()


def test_a_cell_can_be_set_against_its_own_nanowell_s_metric(scatter_ctx):
    """Cells on X, each cell's own nanowell's count on Y (ARCHITECTURE §6.2l)."""
    from review.features.scatter.controller import redraw_scatter_orchestrate, update_scatter_menus

    update_scatter_menus(scatter_ctx)
    from tests._scatter_axes import open_axes

    reg = open_axes(scatter_ctx)
    y = reg.get("_scatter_ch_y_cb")
    entry = "Nanowell ▸ Cell count"
    assert y.findText(entry) >= 0
    y.setCurrentText(entry)
    x = reg.get("_scatter_ch_x_cb")
    x.setCurrentText("GFP")
    scatter_ctx.runtime.scatter.tp_selections = {k: float(k) == 24.0 for k in scatter_ctx.runtime.scatter.tp_selections}
    redraw_scatter_orchestrate(scatter_ctx)
    got = sorted(map(tuple, _points(scatter_ctx.widgets.get("_ax_scatter"))))
    # Every cell at 24 h: its GFP, and the count of the nanowell it sits in — one point per cell, so a nanowell of
    # n cells contributes n points at (its GFP, n).
    want = sorted((GFP[w][i], float(n)) for w in COUNTS for i, n in enumerate(COUNTS[w]["24h"]) for _ in range(n))
    assert got == want
    assert scatter_ctx.widgets.get("_ax_scatter").get_ylabel().startswith("Nanowell ▸ Cell count")


# Asked for: "Dropdown selectors for metric to show on scatter plots is set at the width of whatever is currently
# selected, making the text in the dropdown truncated … the width of the dropdown box when not currently clicked
# should be a fixed width and not change with selection".
_AXIS_PICKERS = ("_scatter_cells_nw_x_cb", "_scatter_cells_nw_y_cb", "_scatter_aggregate_nw_x_cb",
                 "_scatter_aggregate_nw_y_cb", "_scatter_ch_x_cb", "_scatter_metric_x_cb", "_scatter_ch_y_cb",
                 "_scatter_metric_y_cb", "_scatter_agg_ch_x_cb", "_scatter_agg_metric_x_cb", "_scatter_agg_ch_y_cb",
                 "_scatter_agg_metric_y_cb")


def test_every_scatter_axis_picker_keeps_one_width_whatever_is_chosen(scatter_ctx):
    from review.features.scatter.controller import redraw_scatter_orchestrate

    scatter_ctx.state.plot.observations = NANOWELLS
    redraw_scatter_orchestrate(scatter_ctx)                 # fills the nanowell pickers from the dataset's metrics
    from review.features.scatter import _observations
    _observations.redraw(scatter_ctx, "aggregate")          # … and the Wells page's, on its own redraw
    from PySide6.QtCore import QSignalBlocker

    from tests._scatter_axes import open_axes

    for name in _AXIS_PICKERS:
        # Each page's pickers exist while that page's Axes row is open (a nanowell picker belongs to the page it names).
        combo = open_axes(scatter_ctx, "aggregate" if ("_agg_" in name or "_aggregate_" in name) else "cells").get(name)
        assert combo.count() > 1, name
        widths = set()
        # Signals blocked: the width is the box's own (``setFitsWidest``, or a row's few characters), and each choice
        # otherwise redraws the scatter — 20 s for this sweep, against well under one with nothing redrawn.
        blocker = QSignalBlocker(combo)
        try:
            for i in range(combo.count()):
                combo.setCurrentIndex(i)
                widths.add(combo.sizeHint().width())
        finally:
            blocker.unblock()
        assert len(widths) == 1, (name, sorted(widths))


def test_a_scatter_property_picker_takes_its_row_s_width_not_its_longest_entry_s(scatter_ctx):
    """A picker in the Axes page's row takes the width the row gives it, never its longest entry's (#1388 phone-sheet tracker row P14:
    a picker sized to its entries held a phone's Controls sheet 838 px wide in a 432 px sheet). So a channel change
    that refills it with longer entries asks the row for no more room than before; the entries are whole in its list.

    It was sized to its entries (``AdjustToContents``), and asserted that it grew; the decided design is the
    opposite. The edit that breaks this: put ``setSizeAdjustPolicy(QComboBox.AdjustToContents)`` back in
    ``_axes_page.AxesPage._build``."""
    from tests._scatter_axes import open_axes

    combo = open_axes(scatter_ctx).get("_scatter_metric_x_cb")
    before = combo.minimumSizeHint().width()
    long_entry = "A property label far longer than any of the entries it was first given"
    combo.addItem(long_entry)
    assert combo.minimumSizeHint().width() == before
    assert combo.minimumSizeHint().width() < combo.fontMetrics().horizontalAdvance(long_entry)
    assert combo.findText(long_entry) >= 0
