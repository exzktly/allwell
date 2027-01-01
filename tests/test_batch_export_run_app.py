"""Batch Export's real modes, on a real ``ReviewApp``, run on their worker thread.

``test_batch_export_runs_off_the_gui_thread`` drives the Side views panel, whose figure code is stubbed. This file
drives the line, bar and scatter panels of a fully-loaded app through their own controls, without the inline seam
(``ALLWELL_EXPORT_INLINE``) the rest of the suite uses, and asks three things the stubbed file cannot:

* the figures are saved from a thread that is not the GUI thread, and **no Qt widget is called from that thread**
  (a mode that reads a combo or sets a label inside its figure code works by luck and corrupts later);
* the files written are byte-for-byte the files the same export writes inline, so moving the loop changed where it
  runs and not what it computes (the CSV carries every number the figure draws);
* closing the window or loading another dataset while a figure is being drawn stops the run **before** the dataset
  changes, and nothing is written afterwards.

The mixed group (a replicate set and a single well) is the one ``test_csv_batch_export_eval`` uses, so the numbers
those tests pin are the numbers compared here.
"""
from __future__ import annotations

import threading
import time

import pytest

from tests._widgets_off_thread import watching_widgets
from tests.test_csv_batch_export_eval import (  # noqa: F401 — the fixtures are used by name
    _make_mixed_group,
    _tick_timepoints,
    ctx,
    eval_app,
)

pytestmark = pytest.mark.slow


def _line(ctx, out_dir):
    from review.features.batch_export import LineBatchExportPanel

    panel = LineBatchExportPanel(ctx, None, use_sidebar_groups=False)
    return panel


def _bar(ctx, out_dir):
    from review.features.batch_export import BarBatchExportPanel

    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    panel._pool_reps_cb.setChecked(True)
    _tick_timepoints(panel, ("0",))
    return panel


def _scatter_cells(ctx, out_dir):
    from review.features.batch_export import ScatterBatchExportPanel

    panel = ScatterBatchExportPanel(ctx, None, scatter_mode="cells", use_sidebar_groups=False)
    _tick_timepoints(panel, ("0.0",))
    return panel


def _scatter_agg(ctx, out_dir):
    from review.features.batch_export import ScatterBatchExportPanel

    panel = ScatterBatchExportPanel(ctx, None, scatter_mode="aggregate", use_sidebar_groups=False)
    _tick_timepoints(panel, ("0.0",))
    return panel


MODES = {"line": _line, "bar": _bar, "scatter cells": _scatter_cells, "scatter aggregate": _scatter_agg}


def _panel(ctx, mode, out_dir):
    panel = MODES[mode](ctx, out_dir)
    panel._groups = [_make_mixed_group("Cond1")]
    panel._out_dir_edit.setText(str(out_dir))
    panel._out_dir_edit.editingFinished.emit()
    return panel


def _pump_until(predicate, timeout=60.0):
    from PySide6.QtWidgets import QApplication

    end = time.monotonic() + timeout
    while not predicate():
        QApplication.processEvents()
        if time.monotonic() > end:
            raise AssertionError("timed out waiting for the export")
        time.sleep(0.005)


def _record_saves(monkeypatch):
    """Record the thread each figure is written from (and let the real writer run)."""
    from review.features.batch_export import base_panel

    threads: list[threading.Thread] = []
    real = base_panel.save_export_figure

    def spy(*a, **k):
        threads.append(threading.current_thread())
        return real(*a, **k)

    monkeypatch.setattr(base_panel, "save_export_figure", spy)
    return threads


def _folder(out_dir):
    """Every file the run left, by name, with its bytes — the manifest and figures aside, which carry stamps."""
    return {p.name: p.read_bytes() for p in sorted(out_dir.iterdir()) if p.suffix == ".csv"}


def _compare_with_inline(ctx, tmp_path, monkeypatch, mode):
    inline_dir, threaded_dir = tmp_path / "inline", tmp_path / "threaded"
    monkeypatch.setenv("ALLWELL_EXPORT_INLINE", "1")
    _panel(ctx, mode, inline_dir)._run_batch()
    expected = _folder(inline_dir)
    assert expected, f"the inline {mode} run wrote no CSV, so there is nothing to compare"

    monkeypatch.setenv("ALLWELL_EXPORT_INLINE", "0")
    threads = _record_saves(monkeypatch)
    panel = _panel(ctx, mode, threaded_dir)
    with watching_widgets() as off_thread:
        panel._run_batch()
        _pump_until(lambda: panel._export_run is None)
    assert threads and all(t is not threading.main_thread() for t in threads), (
        f"{mode}: figures were saved from {[t.name for t in threads]}")
    assert off_thread == [], f"{mode}: a Qt widget was called off the GUI thread: {off_thread[:5]}"
    assert _folder(threaded_dir) == expected, f"{mode}: the threaded run wrote different CSV bytes"
    assert (threaded_dir / "batch_export_manifest.json").exists()


@pytest.mark.parametrize("mode", ["line", "bar", "scatter cells", "scatter aggregate"])
def test_each_mode_draws_off_the_gui_thread_touches_no_widget_there_and_writes_what_the_inline_run_writes(
        ctx, tmp_path, monkeypatch, mode):
    _compare_with_inline(ctx, tmp_path, monkeypatch, mode)


@pytest.mark.parametrize("mode", ["line", "scatter cells"])
def test_a_mode_leaves_the_windows_group_selection_alone_while_it_draws(ctx, tmp_path, monkeypatch, mode):
    """The export draws a group by selecting it. The window thread must keep seeing the user's own selection the
    whole time: this holds the worker at its first figure and reads the shared state from the GUI thread."""
    monkeypatch.setenv("ALLWELL_EXPORT_INLINE", "0")
    ctx.state.selection.selected_wells = {"B02"}
    release, reached = threading.Event(), threading.Event()
    from review.features.batch_export import base_panel

    real = base_panel.save_export_figure

    def held(*a, **k):
        reached.set()
        release.wait(30)
        return real(*a, **k)

    monkeypatch.setattr(base_panel, "save_export_figure", held)
    panel = _panel(ctx, mode, tmp_path / "out")
    panel._run_batch()
    _pump_until(reached.is_set)
    try:
        assert ctx.state.selection.selected_wells == {"B02"}, "the worker's group selection leaked to the window"
    finally:
        release.set()
        _pump_until(lambda: panel._export_run is None)
    assert ctx.state.selection.selected_wells == {"B02"}


def _hold_first_figure(monkeypatch):
    from review.features.batch_export import base_panel

    release, reached = threading.Event(), threading.Event()
    real = base_panel.save_export_figure
    written = []

    def held(*a, **k):
        reached.set()
        release.wait(30)
        written.append(1)
        return real(*a, **k)

    monkeypatch.setattr(base_panel, "save_export_figure", held)
    return reached, release, written


def test_loading_a_dataset_mid_export_stops_the_run_before_the_dataset_changes_and_writes_nothing(
        eval_app, ctx, tmp_path, monkeypatch):
    from tests.fixtures.mini_dataset import build_mini_dataset

    monkeypatch.setenv("ALLWELL_EXPORT_INLINE", "0")
    out = tmp_path / "out"
    panel = _panel(ctx, "line", out)
    reached, release, _written = _hold_first_figure(monkeypatch)
    panel._run_batch()
    _pump_until(reached.is_set)
    run = ctx.runtime.batch_export.active_run
    assert run is not None and run.running

    seen = {}
    dataset = ctx.state.dataset
    real_begin = dataset.begin_load

    def begin_load(*a, **k):
        seen["worker_alive_at_begin_load"] = run.running
        return real_begin(*a, **k)

    monkeypatch.setattr(dataset, "begin_load", begin_load)
    threading.Timer(0.3, release.set).start()          # the figure in flight finishes; the load must wait for it
    eval_app._load_path(build_mini_dataset(tmp_path / "other"))
    assert seen == {"worker_alive_at_begin_load": False}, seen
    assert not run.running and ctx.runtime.batch_export.active_run is None
    assert not out.exists() or not any(out.iterdir()), list(out.iterdir())

    eval_app._load_path(build_mini_dataset(tmp_path / "back"))   # leave a usable dataset for the next test


def test_closing_the_window_mid_export_stops_the_run_and_writes_nothing(eval_app, ctx, tmp_path, monkeypatch):
    from review.runtime_app import teardown_review_pane

    monkeypatch.setenv("ALLWELL_EXPORT_INLINE", "0")
    out = tmp_path / "out"
    panel = _panel(ctx, "bar", out)
    reached, release, _written = _hold_first_figure(monkeypatch)
    panel._run_batch()
    _pump_until(reached.is_set)
    run = ctx.runtime.batch_export.active_run
    threading.Timer(0.3, release.set).start()
    teardown_review_pane(eval_app)
    assert not run.running
    assert not out.exists() or not any(out.iterdir()), list(out.iterdir())


def test_cancelling_a_line_export_between_groups_stops_before_the_next_group_and_keeps_nothing(ctx, tmp_path, monkeypatch):
    """A cancel lands after the figure in hand (``_save_figure`` checks once the figure is written), not at the end
    of its job: two groups, the first held mid-figure, Cancel pressed through the real button, then released. The
    first group's job stops after its figure — so no step finished — the second group's never starts, and the folder
    must not exist (an all-or-nothing run that was cancelled leaves it as it was)."""
    from review.domain.batch_models import BarGroup

    monkeypatch.setenv("ALLWELL_EXPORT_INLINE", "0")
    out = tmp_path / "out"
    panel = _panel(ctx, "line", out)
    panel._groups = [_make_mixed_group("Cond1"), BarGroup("Cond2", solo_wells=["B02"])]
    reached, release, written = _hold_first_figure(monkeypatch)
    panel._run_batch()
    _pump_until(reached.is_set)
    assert panel._cancel_btn.isEnabled()
    panel._cancel_btn.click()
    release.set()
    _pump_until(lambda: panel._export_run is None)
    assert len(written) == 1, "the figure in flight finishes; the second group never starts"
    assert panel._prog_lbl.text().startswith("Cancelled after 1 figure(s) drawn (0 of 2 export steps finished)"), (
        panel._prog_lbl.text())
    assert not out.exists() or not any(out.iterdir()), list(out.iterdir())


def _response(ctx, out_dir):
    """The Response Curves panel on the mini dataset: a Number variable (Dose) on A01, A02 and B01, on the x axis."""
    from review.domain import sample_variables as sv
    from review.features.batch_export.response_panel import ResponseBatchExportPanel

    dose = sv.Variable(id="dose", name="Dose", kind=sv.NUMBER, unit="µM",
                       values=(sv.VariableValue("d0", "1", 1.0), sv.VariableValue("d1", "10", 10.0),
                               sv.VariableValue("d2", "100", 100.0)))
    ctx.state.selection.variables = sv.VariableSet(
        variables=(dose,), assignments={"dose": {"A01": "d0", "A02": "d1", "B01": "d2"}})
    panel = ResponseBatchExportPanel(ctx, None, use_sidebar_groups=False)
    panel._reconcile_variables()
    assert panel._resp.x_var == "dose"
    _tick_timepoints(panel, tuple(panel._tp_lb.keys())[:1])
    return panel


MODES["response"] = _response


def test_response_curves_draw_off_the_gui_thread_touch_no_widget_there_and_write_what_the_inline_run_writes(
        ctx, tmp_path, monkeypatch):
    _compare_with_inline(ctx, tmp_path, monkeypatch, "response")
