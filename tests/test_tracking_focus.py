"""Row J10, the part that needs no viewer: the focus state, ``set_focus`` and ``clear_focus``, and what clears the focus.

What is not here, and lands later: picking (a press sent to the canvas), Saved Plots, and every assertion that names
the track viewer (row K1). The focused lineage's highlight (the artist with ``gid`` ``focus:A01:6`` in the Lineage
view) is asserted by the row that finishes J10, beside the click that reaches it.

Page tests build through ``tests/_minimal_shell.py::build_page`` and read the figure back: the artists' ``gid``, not the
model behind them. ``gfp_mean_intensity`` of a cell is the fixture's ``base + 10 * index + n``, so track 6 (the
nucleus-3 segment, timepoint indices 4 to 7) reads 143, 153, 163, 173.
"""

from __future__ import annotations

import pytest

from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")


@pytest.fixture(autouse=False)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield track_store
    track_store.clear_memo()


def _show(qtbot, tmp_path, *wells, shown=None, **kwargs):
    """A built Tracking page over *wells*, GFP chosen, the first of *wells* (or *shown*) selected and collected."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller

    kwargs.setdefault("fovs", ("001",))
    kwargs.setdefault("gap_fov", None)
    ds = build_tracked_dataset(tmp_path / "ds", wells=wells, **kwargs)
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    chosen = tuple(shown or wells[:1])
    ctx.state.selection.selected_wells = set(chosen)
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and set(chosen) <= set(st.data), timeout=10000)
    return ctx, st


def _gids(ctx) -> set[str]:
    return {a.get_gid() for ax in ctx.widgets.get("_tr_fig").axes for a in ax.get_lines() if a.get_gid()}


def test_set_focus_records_the_track_and_its_first_timepoint_and_draws_it_last(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    assert (st.focus, st.frame) == (None, None)
    assert "focus:A01:6" not in _gids(ctx)
    controller.set_focus(ctx, "A01", 6)
    assert st.focus == ("A01", 6)
    assert st.frame == "02h00m"                       # track 6 starts at timepoint index 4 of 0.5 h
    lines = [ln for ax in ctx.widgets.get("_tr_fig").axes for ln in ax.get_lines() if ln.get_gid() == "focus:A01:6"]
    assert [ln.get_ydata().tolist() for ln in lines] == [[143, 153, 163, 173]]


def test_set_focus_takes_the_given_timepoint_over_the_track_s_first(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")
    controller.set_focus(ctx, "A01", 7)
    assert (st.focus, st.frame) == (("A01", 7), "02h00m")      # a new track starts at its own first timepoint
    assert "focus:A01:6" not in _gids(ctx) and "focus:A01:7" in _gids(ctx)


def test_clear_focus_forgets_the_track_the_frame_and_the_drawing(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    controller.clear_focus(ctx)
    assert (st.focus, st.frame) == (None, None)
    assert not [g for g in _gids(ctx) if g.startswith("focus")]
    assert "track:A01:6" in _gids(ctx)                # the track itself is still drawn, as every other


def test_focus_is_not_a_signal_on_the_bus_and_not_a_focused_cell(qtbot, tmp_path, monkeypatch, clean_memo):
    from PySide6.QtCore import QMetaMethod

    from review.core import cell_focus
    from review.features.tracking import controller

    ctx, _st = _show(qtbot, tmp_path, "A01")
    meta = ctx.bus.metaObject()
    signals = [meta.method(i).name().data().decode() for i in range(meta.methodOffset(), meta.methodCount())
               if meta.method(i).methodType() == QMetaMethod.Signal]
    assert sorted(signals) == sorted(["channel_changed", "selection_changed", "dataset_loaded",
                                      "plot_options_changed", "focused_cell_changed"])
    heard, touched = [], []
    for name in signals:
        getattr(ctx.bus, name).connect(lambda *_a, _n=name: heard.append(_n))
    for name in ("focused_cell", "set_focused_cell", "focus_cell", "focused_nucleus_in"):
        monkeypatch.setattr(cell_focus, name, lambda *a, _n=name, **k: touched.append(_n))
    controller.set_focus(ctx, "A01", 6)
    controller.clear_focus(ctx)
    assert (heard, touched) == ([], [])


def test_set_focus_reads_the_first_timepoint_from_the_focused_well_not_another(qtbot, tmp_path, clean_memo):
    from dataclasses import replace

    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01", "B01", shown=("A01", "B01"))
    b01 = st.data["B01"]
    st.data["B01"] = replace(b01, table=b01.table.assign(
        first_timepoint=["09h00m" if t == 6 else v for t, v in zip(b01.table["track_id"], b01.table["first_timepoint"])]))
    controller.set_focus(ctx, "B01", 6)
    assert st.frame == "09h00m"                               # A01's track 6 starts at 02h00m
    controller.set_focus(ctx, "A01", 6)
    assert st.frame == "02h00m"


def test_changing_the_view_keeps_the_focus(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    controller.set_view(ctx, "motility")
    assert (st.view, st.focus, st.frame) == ("motility", ("A01", 6), "02h30m")
    controller.set_view(ctx, "traces")
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")
    assert "focus:A01:6" in _gids(ctx)


def test_selecting_wells_that_leave_the_focused_well_out_clears_the_focus_and_its_drawing(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01", "B01", shown=("A01", "B01"))
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_on_selection_changed(ctx)
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")        # the focused well is still among the page's
    ctx.state.selection.selected_wells = {"B01"}
    controller.tr_on_selection_changed(ctx)
    assert (st.focus, st.frame) == (None, None)
    assert not [g for g in _gids(ctx) if g.startswith("focus")]


def test_loading_a_dataset_clears_the_focus_and_the_frame(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    controller.tr_on_dataset_loaded(ctx)
    assert (st.focus, st.frame) == (None, None)
