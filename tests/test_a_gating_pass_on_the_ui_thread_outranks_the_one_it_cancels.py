"""A gating pass run on the UI thread cancels the one on its worker thread, which may still be inside a well.

Nothing that cancelled pass computed may reach the cached frames afterwards, and the UI thread does not wait for it.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from review.core import load_controller, plot_hold                                   # noqa: E402
from review.features.agent import _cell_rules                                        # noqa: E402
from review.features.home.cell_gating import controller                              # noqa: E402
from review.features.home.cell_gating.gating_compute import apply_fluor_gating       # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset                           # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import _two_datasets, build_shell  # noqa: E402

REPO = Path(__file__).resolve().parent.parent

#: Every cell of the mini dataset passes it, and none passes ``NOTHING``.
ALL, NOTHING = 0.001, 1e9


@pytest.fixture
def shell(qtbot, monkeypatch):
    return build_shell(qtbot, monkeypatch)


class _Held:
    """Real gating, in which the *nth* call stops until :meth:`go`."""

    def __init__(self, monkeypatch, nth: int = 1):
        self.reached, self._go, self.calls = threading.Event(), threading.Event(), 0
        real = controller.apply_fluor_gating

        def gate(df, **config):
            self.calls += 1
            if self.calls == nth:
                self.reached.set()
                assert self._go.wait(20)
            return real(df, **config)

        monkeypatch.setattr(controller, "apply_fluor_gating", gate)

    def go(self):
        self._go.set()


def _verdicts(df) -> list:
    return list(zip(df["Included"].tolist(), df["Gate_Pass"].tolist()))


def _now(ctx) -> dict:
    return {well: _verdicts(ctx.state.repo.rows(well)) for well in ctx.state.dataset.well_paths}


def _fresh(ctx) -> dict:
    """What a fresh pass by the gates in force gives every well."""
    out = {}
    for well in ctx.state.dataset.well_paths:
        frame = ctx.state.repo.rows(well).copy()
        apply_fluor_gating(frame, **controller.gating_pass_config(ctx))
        out[well] = _verdicts(frame)
    return out


def _included(ctx) -> list[int]:
    return [sum(v[0] for v in rows) for rows in _now(ctx).values()]


def _start_held(ctx, window, tmp_path, monkeypatch, nth: int) -> tuple:
    """Load the dataset whose gate passes no cell, and hold its pass inside its *nth* well."""
    x, _y = _two_datasets(tmp_path, window, y_gated=False)
    held = _Held(monkeypatch, nth)
    load_controller.load_directory(ctx, x)
    assert held.reached.wait(20)
    assert plot_hold.held_for(ctx) == plot_hold.HOLD_GATING
    return held, ctx.runtime.cell_gating.worker


def _let_it_end(held, old, qtbot):
    held.go()
    assert old.wait(20000)
    qtbot.wait(50)
    assert old.error == "", "the cancelled pass ended in an error"


def _draw_a_gate_holding_nothing(ctx):
    cg = ctx.state.cell_gating
    cg.scatter_gates = [{"name": "none", "x_col": "gfp_mean_intensity", "y_col": "mcherry_mean_intensity",
                         "x0": 1e9, "x1": 2e9, "y0": 1e9, "y1": 2e9}]
    cg.use_scatter_gates = True


@pytest.mark.parametrize("nth", [1, 3, 4])      # the first, a middle and the last of the four wells
@pytest.mark.parametrize("new", ["every cell", "a scatter gate holding none"])
def test_the_replaced_pass_writes_nothing_after_the_recompute(shell, tmp_path, monkeypatch, qtbot, nth, new):
    ctx, window, _said = shell
    held, old = _start_held(ctx, window, tmp_path, monkeypatch, nth)
    if new == "every cell":
        ctx.state.cell_gating.fluor_gates.update(GFP=ALL)
    else:
        ctx.state.cell_gating.fluor_gates.update(GFP=ALL)
        _draw_a_gate_holding_nothing(ctx)

    started = time.monotonic()
    assert controller.cell_gating_recompute_now(ctx) is True
    waited = time.monotonic() - started
    expected = _fresh(ctx)
    assert _now(ctx) == expected
    _let_it_end(held, old, qtbot)

    assert _now(ctx) == expected, _included(ctx)
    assert ctx.state.cell_gating.applied_gating == {**controller.gating_pass_config(ctx), "nanowell_values": None}
    assert plot_hold.held_for(ctx) == ""
    assert ctx.widgets.get_or_none("_progress_bar").visible is False
    assert waited < 10, "the recompute waited for the pass it replaced"      # the hold itself gives up after 20 s


def test_a_recompute_takes_down_the_bar_of_a_pass_an_edit_started(shell, tmp_path, monkeypatch, qtbot):
    ctx, window, _said = shell
    window._cell_gating_fluor_gate_edits = {}
    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))
    held = _Held(monkeypatch)
    ctx.state.cell_gating.fluor_gates.update(GFP=NOTHING)
    old = controller.cell_gating_start_gating_worker(ctx)
    assert held.reached.wait(20) and ctx.widgets.get_or_none("_progress_bar").visible is True
    ctx.state.cell_gating.fluor_gates.update(GFP=ALL)

    assert controller.cell_gating_recompute_now(ctx) is True
    _let_it_end(held, old, qtbot)

    assert ctx.widgets.get_or_none("_progress_bar").visible is False
    assert _now(ctx) == _fresh(ctx)
    assert _included(ctx) == [18, 18, 18, 18]


def test_a_change_of_the_agents_cell_rules_is_not_overwritten(shell, tmp_path, monkeypatch, qtbot):
    ctx, window, _said = shell
    held, old = _start_held(ctx, window, tmp_path, monkeypatch, 1)
    before = {name: getattr(ctx.state.cell_gating, name) for name in ("fov_selection", *_cell_rules._GATES)}
    before["fluor_gates"] = dict(before["fluor_gates"])
    ctx.state.cell_gating.fluor_gates.update(GFP=ALL)

    _cell_rules.reapply(ctx, before, ctx.state.qc.params)
    _let_it_end(held, old, qtbot)

    assert _now(ctx) == _fresh(ctx)
    assert _included(ctx) == [18, 18, 18, 18]
    assert plot_hold.held_for(ctx) == ""


def test_a_recompute_after_another_dataset_was_opened_gates_it_by_its_own_gates(shell, tmp_path, monkeypatch, qtbot):
    ctx, window, _said = shell
    held, old = _start_held(ctx, window, tmp_path, monkeypatch, 3)
    of_x = [ctx.state.repo.rows(well) for well in ctx.state.dataset.well_paths]
    columns_of_the_third = [c for c in of_x[2].columns if c in ("Gate_Pass", "Gate_On")]
    load_controller.load_directory(ctx, tmp_path / "y")

    assert controller.cell_gating_recompute_now(ctx) is True
    _let_it_end(held, old, qtbot)

    assert _now(ctx) == _fresh(ctx)
    assert _included(ctx) == [18, 18, 18, 18]
    assert [c for c in of_x[2].columns if c in ("Gate_Pass", "Gate_On")] == columns_of_the_third, (
        "the cancelled pass wrote the well it was inside after it was cancelled")


def test_a_recompute_that_fails_leaves_no_hold_and_no_bar(shell, tmp_path, monkeypatch, qtbot):
    ctx, window, _said = shell
    held, old = _start_held(ctx, window, tmp_path, monkeypatch, 1)

    def cannot(*_args, **_kwargs):
        raise ValueError("no such gate")

    with monkeypatch.context() as failing:
        failing.setattr(controller.GatingWorker, "_run_inner", cannot)
        assert controller.cell_gating_recompute_now(ctx) is False
    assert plot_hold.held_for(ctx) == ""
    assert ctx.widgets.get_or_none("_progress_bar").visible is False
    _let_it_end(held, old, qtbot)
    assert all("Gate_Pass" not in ctx.state.repo.rows(w).columns for w in ctx.state.dataset.well_paths)


def test_a_cancel_and_a_write_never_overlap(shell, tmp_path):
    """The check and the write are one step: ``cancel`` returns only between writes, and nothing is written after it."""
    ctx, _window, _said = shell
    worker = controller.GatingWorker(ctx)
    writing, finish, cancelled, wrote = threading.Event(), threading.Event(), threading.Event(), []

    def write():
        writing.set()
        assert finish.wait(10)
        wrote.append("first")

    writer = threading.Thread(target=worker._write_unless_cancelled, args=(write,))
    writer.start()
    assert writing.wait(10)
    canceller = threading.Thread(target=lambda: (worker.cancel(), cancelled.set()))
    canceller.start()
    assert not cancelled.wait(0.3), "cancel() returned while a write was in progress"
    finish.set()
    writer.join(10)
    canceller.join(10)

    assert cancelled.is_set() and wrote == ["first"]
    assert worker._write_unless_cancelled(lambda: wrote.append("second")) is False
    assert wrote == ["first"]


def test_the_third_pass_waits_for_the_first_when_the_second_was_cancelled_unstarted(shell, tmp_path, monkeypatch, qtbot):
    ctx, window, said = shell
    held, first = _start_held(ctx, window, tmp_path, monkeypatch, 1)
    ctx.state.cell_gating.fluor_gates.update(GFP=ALL)
    second = controller.cell_gating_start_gating_worker(ctx)
    ctx.state.cell_gating.fluor_gates.update(GFP=NOTHING)
    ctx.state.cell_gating.fluor_gates.update(GFP=ALL)
    third = controller.cell_gating_start_gating_worker(ctx)
    assert second.cancelled and not third.cancelled

    assert not third.wait(1000), "the third pass ran while the first was still inside its well"
    assert held.calls == 1
    held.go()
    assert first.wait(20000) and second.wait(20000) and third.wait(20000)
    qtbot.wait(50)

    assert _now(ctx) == _fresh(ctx)
    assert _included(ctx) == [18, 18, 18, 18]
    assert said[-1] == "Cell gating applied."
    assert plot_hold.held_for(ctx) == ""
    assert ctx.widgets.get_or_none("_progress_bar").visible is False


#: A child process, since a thread destroyed while it runs aborts the process.
_AUTO = """
    import sys, threading, time
    from pathlib import Path

    import pytest
    from PySide6.QtWidgets import QApplication

    qapp = QApplication([])
    from core import worker_bridge
    from review.core import load_controller
    from review.data import auto_threshold
    from review.features.home.cell_gating import controller
    from tests.fixtures.mini_dataset import build_mini_dataset
    from tests.test_a_dataset_load_that_fails_part_way import build_shell

    class Widgets:
        kept = []
        def addWidget(self, widget, **_kw):
            self.kept.append(widget)

    patch = pytest.MonkeyPatch()
    ctx, window, said = build_shell(Widgets(), patch)
    window._cell_gating_fluor_gate_edits = {}
    load_controller.load_directory(ctx, build_mini_dataset(Path(sys.argv[1]) / "x"))
    ctx.runtime.cell_gating.fluor_gate_edits = {}
    reached, go = threading.Event(), threading.Event()

    def held(*_args, **_kwargs):
        reached.set()
        assert go.wait(30)
        return {}

    patch.setattr(auto_threshold, "compute_auto_thresholds", held)
    controller.cell_gating_auto_threshold(ctx)
    assert reached.wait(20)
    worker_bridge.stop_runtime_callable(ctx.runtime, "jobs", "stop")
    worker_bridge.stop_runtime_workers(ctx.runtime, "cell_gating", ("worker", "auto_worker"), wait_ms=10)
    assert ctx.runtime.cell_gating.auto_worker is None
    import gc; gc.collect()
    go.set()
    end = time.monotonic() + 30
    while worker_bridge._running_threads:
        assert time.monotonic() < end
        qapp.processEvents()
        time.sleep(0.01)
    print("ended")
"""


def test_an_auto_threshold_pass_let_go_of_while_it_runs_ends_without_an_abort(tmp_path):
    script = tmp_path / "child.py"
    script.write_text(textwrap.dedent(_AUTO), encoding="utf-8")
    child = subprocess.run([sys.executable, str(script), str(tmp_path / "data")], cwd=REPO, capture_output=True, text=True,
                           timeout=120, env=_environment(tmp_path))

    assert child.returncode == 0 and child.stdout.strip().endswith("ended"), child.stderr[-3000:]


def _environment(home: Path) -> dict[str, str]:
    import os
    return {**os.environ, "HOME": str(home), "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(REPO)}
