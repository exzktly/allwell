"""A window that has been closed and deleted is freed, even when it ran a job or wired a worker or the event bus.

Qt holds the callable a signal is connected to where Python's collector cannot see, so a callable that names the window's
``ViewerContext`` (or something that reaches it) keeps the whole window's Python side alive for the life of the process when
the signal's owner is itself reachable from the context. Every one of these was a window a test (or a user closing a
dataset) had opened and deleted:

* the Cell Browser's image loader, connected to ``partial(handler, ctx)``;
* the Cell Gating pass and Auto-threshold workers, connected to closures over ``ctx``;
* the job runner's list of job threads, whose ``finished`` was connected to a lambda holding the thread and the runner;
* a ``core.worker_bridge.run_off_thread`` job, whose delivery functions Qt kept after the result had arrived;
* the focus ring's repaint on the event bus (Spatial, Multivariate), the Scatter cells page's, the focus chip's and the
  plotting band's.

Each case drives the entry the app uses and then asserts what a user's session pays: the context is collected once the window
is deleted. Name the wrong implementation that still passes: a test that read the connection's callable, or that asserted the
handler still ran, passes with the strong reference in place.
"""

from __future__ import annotations

from core.worker_bridge import stop_runtime_callable
import gc
import weakref

import pytest
import shiboken6

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("matplotlib")

from tests._screens import pump  # noqa: E402


def _collected(ref: weakref.ReferenceType) -> bool:
    for _ in range(3):
        gc.collect()
    return ref() is None


def _dispose(ctx, qapp) -> weakref.ReferenceType:
    """Close and delete *ctx*'s window the way a test or a closed dataset does; return a weak reference to the context."""
    ref = weakref.ref(ctx)
    window = ctx.window
    window.close()
    shiboken6.delete(window)
    pump(qapp, 10, 50)
    return ref


@pytest.mark.parametrize("module, why", [
    ("review.features.image_browser.cell_browser.controls", "the Cell Browser's loader is connected to the context"),
    ("review.features.multivariate.controls", "the focus ring's repaint is connected on the event bus"),
    ("review.features.spatial.controls", "the focus ring's repaint is connected on the event bus"),
    ("review.features.scatter.controls", "the Scatter cells page connects the focus ring on the event bus"),
])
def test_a_page_built_by_its_real_builder_is_freed_with_its_window(module, why, qtbot, tmp_path, qapp):
    from tests._spec_pages import SPEC_PAGES

    build, views_of, *_rest = SPEC_PAGES[module]
    ctx = build(qtbot, tmp_path)
    views_of(ctx)[0][1]()
    pump(qapp, 10, 50)
    ref = _dispose(ctx, qapp)
    del ctx, build, views_of, _rest
    assert _collected(ref), f"the deleted window's context is still held: {why}"


def test_the_cell_gating_workers_and_the_job_threads_do_not_keep_the_window(qtbot, tmp_path, qapp, monkeypatch):
    """An Auto-threshold job (a cell-gating worker with signals to the context, run on a job thread the runner keeps) and
    the gating pass a load starts, each finished, and the window then deleted."""
    from PySide6.QtWidgets import QWidget

    from review.data import auto_threshold
    from review.features.home.cell_gating import controller
    from review.features.home.cell_gating.controller import cell_gating_load_cell_areas
    from review.features.home.cell_gating.tab_view import build_cell_gating_tab
    from tests._minimal_shell import load_dataset, minimal_shell
    from tests._panel_jobs import wait_for_panel_jobs
    from tests.fixtures.mini_dataset import build_mini_dataset

    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, build_mini_dataset(tmp_path / "ds", n_fovs=3))
    parent = QWidget()
    qtbot.addWidget(parent)
    build_cell_gating_tab(ctx, parent)
    cell_gating_load_cell_areas(ctx)
    monkeypatch.setattr(controller, "redraw_app", lambda _ctx: None)
    monkeypatch.setattr(auto_threshold, "compute_auto_thresholds", lambda *a, **k: {"gfp": 321.0})

    ctx.runtime.cell_gating.auto_btn.click()
    wait_for_panel_jobs(qtbot, ctx)
    assert ctx.state.cell_gating.thresh_frac_on["gfp"] == 321.0, "the job's result never reached the context"
    # An edit that runs on a job thread the runner keeps (``progress_jobs._Runner.keep_thread``).
    box = ctx.widgets.get("_qc_gate_widgets")["enable"]
    box.setChecked(not box.isChecked())
    wait_for_panel_jobs(qtbot, ctx)
    controller.cell_gating_start_gating_worker(ctx)
    qtbot.waitUntil(lambda: not ctx.runtime.cell_gating.worker.isRunning(), timeout=10_000)
    pump(qapp, 10, 50)
    stop_runtime_callable(ctx.runtime, "jobs", "stop")

    shiboken6.delete(parent)       # the tab's own top-level frame: its controls' connections go with it
    ref = _dispose(ctx, qapp)
    ctx = parent = _window = None
    assert _collected(ref), "the deleted window's context is still held (by a worker's connection, or a job thread's?)"


def test_a_job_off_thread_lets_go_of_its_callbacks_once_delivered(qtbot, qapp):
    """``run_off_thread``'s delivery functions stay referenced by Qt after the connections are dropped, so what they close over
    must be released explicitly: a callback names the window's context."""
    from core.worker_bridge import run_off_thread

    class Holder:
        pass

    owner = Holder()
    ref = weakref.ref(owner)
    seen: list = []
    progress: list = []
    bridge = run_off_thread(lambda reporter: reporter.progress(1, 2) or 7,
                            on_done=lambda result, owner=owner: seen.append((result, owner)),
                            on_progress=lambda done, total, owner=owner: progress.append((done, total, owner)))
    qtbot.waitUntil(lambda: bool(seen), timeout=5_000)
    assert seen[0][0] == 7 and progress[0][:2] == (1, 2), "the job's outcome was not delivered"
    del bridge, owner
    seen.clear()
    progress.clear()
    assert _collected(ref), "the job's callbacks are still held after the result was delivered"


def test_the_focus_chip_and_the_z_line_do_not_keep_the_window(qtbot, qapp):
    """Both are wired to the event bus, which belongs to the context, by a handler that names the context."""
    from PySide6.QtWidgets import QWidget

    from review.core.focus_view import build_focus_chip
    from review.core.plotting_band import build_z_line
    from tests._minimal_shell import minimal_shell
    from widgets.control_band import ControlBand

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._widget_registry = ctx, ctx.widgets
    parent = QWidget()
    build_focus_chip(window, parent)
    band = ControlBand()
    build_z_line(ctx, band)
    shiboken6.delete(parent)
    shiboken6.delete(band)
    ref = _dispose(ctx, qapp)
    del ctx, window, parent, band
    assert _collected(ref), "the deleted window's context is still held by the focus chip's or the z line's bus connection"


def test_the_weakly_named_connections_still_deliver_while_the_window_lives(qtbot, tmp_path, qapp):
    """The other wrong implementation: a weak slot that never calls its handler frees the window too.

    The Cell Browser loader's ``page_finished`` must still finish the page (clear ``loading_page``), and the inspector's
    ``closeRequested`` must still close it (clear ``wanted``), through the connections this file holds weak.
    """
    from review.core import inspector_service
    from tests._spec_pages import SPEC_PAGES

    build, views_of, *_rest = SPEC_PAGES["review.features.image_browser.cell_browser.controls"]
    ctx = build(qtbot, tmp_path)
    views_of(ctx)[0][1]()
    pump(qapp, 10, 50)
    runtime = ctx.runtime.cell_browser
    runtime.state.loading_page = True
    runtime.loader.page_finished.emit({"gen": runtime.gen or 0})
    assert runtime.state.loading_page is False, "the loader's page_finished no longer reaches the controller"

    h = inspector_service.host(ctx)
    h.wanted = True
    h.inspector.closeRequested.emit()
    assert h.wanted is False, "the inspector's closeRequested no longer reaches close()"
