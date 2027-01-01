"""Every figure mode of Batch Export runs on its worker thread, and the window never sees what the worker swaps in.

The rest of the suite runs exports inline (``ALLWELL_EXPORT_INLINE``, set by ``conftest``), so the threading itself
would be tested only by the slow real-app file (``test_batch_export_run_app.py``), which CI does not run. These tests
take the seam out, one mode at a time, on a minimal shell holding the mini dataset (real state classes, real panels,
real collectors), and hold the worker **inside its first figure** while the GUI thread reads the shared state:

* the figure is written from a thread that is not the GUI thread;
* the worker sees the export's group, column and Scatter settings — so the scope is really in force — while the
  window, at the same moment, sees the user's own selection, column, Scatter state and hover data, unchanged in
  identity and in content (``review.domain.thread_scoped``);
* nothing the worker computes is stored in the window's statistics stores (``review.core.stats_cache_state``), even
  when the window invalidates them while the worker is between a read and its store.

The user's state is chosen so that each wrong implementation shows: the user's selection is one well the export's
group does not hold, the user's column is another channel's, and the Scatter page's hover data and gates are set.
"""
from __future__ import annotations

import threading

import pytest

pytest.importorskip("PySide6")

from review.domain.batch_models import BarGroup, ReplicateSet  # noqa: E402

USER_WELLS = {"B02"}
USER_COLUMN = "mcherry_mean_intensity"
EXPORT_COLUMN = "gfp_mean_intensity"


def _group():
    """A replicate set and a single well, none of them the user's own selection."""
    return BarGroup("Cond1", members=[ReplicateSet("RepA", ["A01", "A02"])], solo_wells=["B01"])


@pytest.fixture
def shell(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from tests._minimal_shell import load_dataset, minimal_shell
    from tests.fixtures.mini_dataset import build_mini_dataset

    monkeypatch.delenv("ALLWELL_EXPORT_INLINE", raising=False)
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: 0))
    ctx, window = minimal_shell(qtbot, saves=True)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, build_mini_dataset(tmp_path / "mini"))
    return ctx


def _user_state(ctx):
    """Put the user's own state on the window, distinct from everything the export will draw."""
    ctx.state.selection.selections = []
    ctx.state.selection.selected_wells = set(USER_WELLS)
    ctx.state.channel.active_val_col = USER_COLUMN
    ctx.runtime.scatter.metadata = {"Live group": ["live hover"]}
    ctx.runtime.scatter.gate_render = ["live gate"]
    ctx.runtime.scatter.axes_cols = ("live x", "live y")
    ctx.state.scatter.gates_hidden = True
    ctx.state.scatter.color_by_tp = False
    ctx.state.stats_cache.invalidate()


def _window_view(ctx) -> dict:
    """What the GUI thread reads of every name an export scopes: identities and contents."""
    rt, st = ctx.runtime.scatter, ctx.state.scatter
    return {
        "selections": (id(ctx.state.selection.selections), list(ctx.state.selection.selections)),
        "selected_wells": set(ctx.state.selection.selected_wells),
        "val_col": ctx.state.channel.active_val_col,
        "metadata": (id(rt.metadata), {k: list(v) for k, v in (rt.metadata or {}).items()}),
        "gate_render": (id(rt.gate_render), list(rt.gate_render or [])),
        "axes_cols": rt.axes_cols,
        "gates_hidden": st.gates_hidden,
        "color_by_tp": st.color_by_tp,
        "cache": (id(ctx.state.stats_cache.cache), dict(ctx.state.stats_cache.cache)),
        "populations": (id(ctx.state.stats_cache.populations), len(ctx.state.stats_cache.populations)),
    }


class HeldFigure:
    """Writes figures for real, noting the thread each is written from.

    With *panel*, the worker is also held the first time it is inside the panel's group scope (``_app_group_scope``,
    which every per-group mode draws or computes under) and records what it sees there; without, it is held inside
    its first figure write.
    """

    def __init__(self, monkeypatch, ctx, panel=None):
        from contextlib import contextmanager

        from review.features.batch_export import base_panel

        self.threads: list[threading.Thread] = []
        self.seen: list[dict] = []
        self.reached, self.release = threading.Event(), threading.Event()
        self.window_cache = ctx.state.stats_cache.cache
        real_save = base_panel.save_export_figure

        def look_and_hold():
            self.seen.append({
                "selected_wells": set(ctx.state.selection.selected_wells),
                "metadata": dict(ctx.runtime.scatter.metadata or {}),
                "cache_is_window_s": ctx.state.stats_cache.cache is self.window_cache,
            })
            if len(self.seen) == 1:
                self.reached.set()
                assert self.release.wait(30), "the test never let the held worker go"

        def save(*a, **k):
            self.threads.append(threading.current_thread())
            if panel is None:
                look_and_hold()
            return real_save(*a, **k)

        monkeypatch.setattr(base_panel, "save_export_figure", save)
        if panel is not None:
            real_scope = panel._app_group_scope

            @contextmanager
            def scope(grp):
                with real_scope(grp):
                    if threading.current_thread() is not threading.main_thread():
                        look_and_hold()
                    yield

            monkeypatch.setattr(panel, "_app_group_scope", scope)


def _pump_until(qtbot, predicate, timeout=60000):
    qtbot.waitUntil(predicate, timeout=timeout)


# ── the modes ────────────────────────────────────────────────────────────────────────────────────────────────────


def _tick(panel, wanted=None):
    keys = list(panel._tp_lb.keys())
    wanted = set(wanted) if wanted is not None else {keys[0]}
    for box, key in zip(panel._tp_lb.boxes(), keys, strict=True):
        box.setChecked(key in wanted)


def _line(ctx):
    from review.features.batch_export import LineBatchExportPanel

    return LineBatchExportPanel(ctx, None, use_sidebar_groups=False)


def _bar(ctx):
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.core.ui_helpers import PLOTTING_BAND_KEY
    from review.features.barplot.collect import bar_well_display_label
    from review.features.barplot.controller import ordered_bar_keys
    from review.features.barplot.tab_view import build_bar_plots_tab
    from review.features.batch_export import BarBatchExportPanel
    from widgets.control_band import ControlBand

    frame = QWidget()
    QHBoxLayout(frame)
    ctx.widgets.register(PLOTTING_BAND_KEY, ControlBand(frame))
    build_bar_plots_tab(ctx, frame)
    ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)
    ctx.runtime.barplot.well_display_label = lambda label: bar_well_display_label(ctx, label)
    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    panel._keep_alive = frame
    panel._pool_reps_cb.setChecked(True)
    _tick(panel)
    return panel


def _scatter(kind):
    def build(ctx):
        from review.features.batch_export import ScatterBatchExportPanel

        panel = ScatterBatchExportPanel(ctx, None, scatter_mode=kind, use_sidebar_groups=False)
        _tick(panel)
        return panel
    return build


def _response(ctx):
    from review.domain import sample_variables as sv
    from review.features.batch_export.response_panel import ResponseBatchExportPanel

    dose = sv.Variable(id="dose", name="Dose", kind=sv.NUMBER, unit="µM",
                       values=(sv.VariableValue("d0", "1", 1.0), sv.VariableValue("d1", "10", 10.0),
                               sv.VariableValue("d2", "100", 100.0)))
    ctx.state.selection.variables = sv.VariableSet(
        variables=(dose,), assignments={"dose": {"A01": "d0", "A02": "d1", "B01": "d2"}})
    panel = ResponseBatchExportPanel(ctx, None, use_sidebar_groups=False)
    panel._reconcile_variables()
    _tick(panel)
    return panel


#: The modes, and whether each draws under the panel's group scope (``_app_group_scope``). The bar mode hands its
#: collector the group's wells itself and swaps nothing; it is held at its first figure instead.
SCOPED = {"line", "scatter cells", "scatter aggregate", "response"}

MODES = {
    "line": _line,
    "bar": _bar,
    "scatter cells": _scatter("cells"),
    "scatter aggregate": _scatter("aggregate"),
    "response": _response,
}


def _panel(ctx, mode, out_dir):
    panel = MODES[mode](ctx)
    panel._groups = [_group()]
    panel._out_dir_edit.setText(str(out_dir))
    panel._out_dir_edit.editingFinished.emit()
    return panel


@pytest.mark.parametrize("mode", list(MODES))
def test_each_mode_draws_on_its_worker_and_the_window_sees_none_of_what_it_swaps_in(qtbot, shell, tmp_path, monkeypatch,
                                                                                   mode):
    ctx = shell
    panel = _panel(ctx, mode, tmp_path / "out")
    _user_state(ctx)
    before = _window_view(ctx)
    held = HeldFigure(monkeypatch, ctx, panel if mode in SCOPED else None)

    panel._run_batch()
    _pump_until(qtbot, held.reached.is_set)
    try:
        # The worker is inside its first group scope (or figure), the group in force: the window sees its own.
        during = _window_view(ctx)
        worker = held.seen[0]
    finally:
        held.release.set()
        _pump_until(qtbot, lambda: panel._export_run is None)

    assert held.threads and all(t is not threading.main_thread() for t in held.threads), (
        f"{mode}: figures were written from {[t.name for t in held.threads]}")
    if mode in SCOPED:
        assert worker["selected_wells"] and worker["selected_wells"] <= {"A01", "A02", "B01"}, (
            f"{mode}: the worker drew without the group in force: {worker['selected_wells']}")
    assert not worker["cache_is_window_s"], f"{mode}: the worker computed into the window's statistics cache"
    assert during == before, f"{mode}: the window saw the export's state while it drew"
    assert _window_view(ctx) == before, f"{mode}: the export left its state on the window"
    text = panel._prog_lbl.text()
    assert "error" not in text.lower() and "failed" not in text.lower() and "no data" not in text, text
    assert (tmp_path / "out" / "batch_export_manifest.json").exists(), f"{mode}: the run did not commit"


def test_a_scatter_export_keeps_its_hover_data_to_itself(qtbot, shell, tmp_path, monkeypatch):
    """The drawers add each group's points to ``metadata`` in place: the worker sees its own dict holding the export's
    group, and the window's dict — the same object, with the same content — never receives it."""
    ctx = shell
    panel = _panel(ctx, "scatter cells", tmp_path / "out")
    _user_state(ctx)
    live = ctx.runtime.scatter.metadata
    held = HeldFigure(monkeypatch, ctx)

    panel._run_batch()
    _pump_until(qtbot, held.reached.is_set)
    try:
        assert ctx.runtime.scatter.metadata is live and set(live) == {"Live group"}
    finally:
        held.release.set()
        _pump_until(qtbot, lambda: panel._export_run is None)
    assert held.seen[0]["metadata"] and "Live group" not in held.seen[0]["metadata"], held.seen[0]["metadata"]
    assert ctx.runtime.scatter.metadata is live and live == {"Live group": ["live hover"]}


def test_an_invalidation_in_the_window_mid_group_leaves_no_answer_of_the_run_in_the_window_s_stores(
        qtbot, shell, tmp_path, monkeypatch):
    """The window clears its statistics (a QC or crop edit does, without moving ``rows_version``) while the worker is
    between reading a well and storing what it built from it. Stored where the window reads, that answer would be
    served to every later redraw as current; it must land in the run's own store and go with the run."""
    from review.domain import well_population

    ctx = shell
    panel = _panel(ctx, "line", tmp_path / "out")
    _user_state(ctx)
    reached, release = threading.Event(), threading.Event()
    real = well_population.build_population
    built: list[threading.Thread] = []

    def held(*a, **k):
        built.append(threading.current_thread())
        if len(built) == 1:
            reached.set()
            assert release.wait(30)
        return real(*a, **k)

    monkeypatch.setattr(well_population, "build_population", held)
    panel._run_batch()
    _pump_until(qtbot, reached.is_set)
    try:
        ctx.state.stats_cache.invalidate()            # the window's edit, while the worker holds rows read before it
    finally:
        release.set()
        _pump_until(qtbot, lambda: panel._export_run is None)

    assert built and all(t is not threading.main_thread() for t in built)
    assert len(ctx.state.stats_cache.populations) == 0, "a population the run built was stored in the window's store"
    assert ctx.state.stats_cache.cache == {}, "a result the run computed was stored in the window's cache"
    assert (tmp_path / "out" / "batch_export_manifest.json").exists()


class _LoadReachedTheData(Exception):
    """Raised where the load would begin replacing the dataset: what is asserted has happened by then."""


def test_a_dataset_load_stops_the_running_export_says_so_and_waits_before_it_replaces_anything(
        qtbot, shell, tmp_path, monkeypatch):
    """Through the load the app runs (``load_controller.load_directory``), with an export held inside its first
    figure: the panel says it is cancelling **before** the window waits for the worker, the worker has stopped and
    reported by the time the load begins to replace the dataset, and nothing was written."""
    from review.core import load_controller
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx = shell
    other = build_mini_dataset(tmp_path / "other")
    out = tmp_path / "out"
    panel = _panel(ctx, "line", out)
    held = HeldFigure(monkeypatch, ctx)
    panel._run_batch()
    _pump_until(qtbot, held.reached.is_set)
    run = ctx.runtime.batch_export.active_run
    assert run is not None and run.running

    said: list[str] = []
    real_wait = run.cancel_and_wait

    def cancel_and_wait():
        said.append(panel._prog_lbl.text())
        threading.Timer(0.2, held.release.set).start()   # the figure in hand finishes while the window waits
        real_wait()

    monkeypatch.setattr(run, "cancel_and_wait", cancel_and_wait)
    at_begin: dict = {}

    def begin_load(*_a, **_k):
        at_begin.update(running=run.running, active=ctx.runtime.batch_export.active_run, text=panel._prog_lbl.text())
        raise _LoadReachedTheData

    monkeypatch.setattr(ctx.state.dataset, "begin_load", begin_load)
    monkeypatch.setattr(ctx.window, "_persistence", None, raising=False)
    with pytest.raises(_LoadReachedTheData):
        load_controller.load_directory(ctx, other)

    assert said == ["Cancelling — the export stops before its next figure."], said
    assert at_begin["running"] is False and at_begin["active"] is None, at_begin
    assert at_begin["text"].startswith("Cancelled after 1 figure(s) drawn"), at_begin["text"]
    assert not out.exists() or not any(out.iterdir()), list(out.iterdir())


def test_a_run_that_has_reported_deletes_its_bridge_on_the_gui_thread_and_drops_a_signal_still_queued(qtbot, tmp_path):
    """The run and its bridge (the QObject its queued signals travel through) refer to each other; left to the garbage
    collector the QObject could be freed on any thread. Once the run has reported, the bridge is deleted from the GUI
    thread's own event loop — and a progress signal the worker emitted while a dataset load was waiting for it, still
    queued when the run reported, is dropped rather than delivered to a run that is over."""
    import shiboken6

    from review.features.batch_export._run import ExportRun

    reached, release = threading.Event(), threading.Event()
    finished, progress = [], []

    def run_job(_job, _staging):
        reached.set()
        assert release.wait(30)
        for i in range(20):
            run.control.report(f"step {i}")      # queued while the GUI thread is inside ``cancel_and_wait``

    run = ExportRun(jobs=[1], progress_text=lambda *_a: "job", run_job=run_job, prepare=None,
                    begin=lambda: tmp_path, commit=lambda _s: None, discard=lambda _s: None,
                    finish=finished.append, on_progress=lambda *a: progress.append(a))
    bridge = run._bridge
    run.start()
    qtbot.waitUntil(reached.is_set, timeout=10000)
    threading.Timer(0.1, release.set).start()
    run.cancel_and_wait()                        # as a load does: the events the worker queued are still waiting
    assert len(finished) == 1 and finished[0].cancelled and run._bridge is None
    delivered = len(progress)
    qtbot.waitUntil(lambda: not shiboken6.isValid(bridge), timeout=5000)
    assert len(progress) == delivered, "a progress signal reached a run that had already reported"
    assert len(finished) == 1
