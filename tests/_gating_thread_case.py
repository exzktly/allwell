"""The child process of ``test_a_gating_pass_touches_no_widget.py``: the real application with every page built, one
pass of each worker, and a record of every widget method that ran off the interface thread.

Run as ``python tests/_gating_thread_case.py <out.json>``. A child, because a ``ReviewApp`` is never freed in the
process that built it and a widget changed from a worker can abort the interpreter.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

#: The start of a method name that changes a widget, an action, a model or an item. A method that begins otherwise, or
#: that belongs to ``QObject`` or ``QTimer``, is not recorded.
_CHANGING = ("activate", "add", "append", "adjust", "clear", "close", "collapse", "deselect", "expand", "hide", "insert",
             "lower", "move", "raise", "remove", "repaint", "reset", "resize", "scroll", "select", "set", "show", "take",
             "toggle", "trigger", "update")
_CHANGED = (QtWidgets.QWidget, QtWidgets.QLayout, QtWidgets.QTableWidgetItem, QtWidgets.QTreeWidgetItem,
            QtWidgets.QListWidgetItem, QtGui.QAction, QtGui.QStandardItem, QtCore.QAbstractItemModel)

qapp = QtWidgets.QApplication([])
GUI_THREAD = threading.current_thread()
off_thread: list[str] = []
started: list[str] = []          # the threads started since the scenario began


def _record(cls, name, method):
    def recorded(*args, **kwargs):
        if threading.current_thread() is not GUI_THREAD:
            off_thread.append(f"{cls.__name__}.{name}")
        return method(*args, **kwargs)
    return recorded


def _count_starts(cls) -> None:
    start_thread = cls.start

    def counted(self, *args):
        started.append(type(self).__name__)
        return start_thread(self, *args)
    cls.start = counted


_count_starts(QtCore.QThread)
_count_starts(threading.Thread)

for module in (QtWidgets, QtGui, QtCore):
    for class_name in dir(module):
        cls = getattr(module, class_name)
        if isinstance(cls, type) and issubclass(cls, _CHANGED):
            for name, method in list(vars(cls).items()):
                if name.startswith(_CHANGING) and type(method).__name__ == "method_descriptor":
                    setattr(cls, name, _record(cls, name, method))

from review.features.home.cell_gating import controller as cg  # noqa: E402
from review.features.image_browser.controller import build_image_browser_subtab  # noqa: E402
from review.features.qc import controller as qc  # noqa: E402
from review.runtime_app import ReviewApp  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402

WAIT_S = 60.0


def pump(until=lambda: True) -> None:
    end = time.monotonic() + WAIT_S
    while time.monotonic() < end:
        qapp.processEvents()
        if until():
            break
        time.sleep(0.01)
    else:
        raise TimeoutError("the pass did not end")
    for _ in range(20):
        qapp.processEvents()
        time.sleep(0.01)


def idle() -> bool:
    rt = ctx.runtime.cell_gating
    runner = ctx.runtime.jobs.runner if ctx.runtime.jobs is not None else None
    return ((runner is None or runner.current is None)
            and all(w is None or not w.isRunning() for w in (rt.worker, rt.auto_worker)))


root = Path(tempfile.mkdtemp())
first = build_mini_dataset(root / "first", n_fovs=3)
second = build_mini_dataset(root / "second")
window = ReviewApp()
ctx = window._ctx
window._load_path(first)
window.show()
for title in list(window._centre_pending_builders):
    ctx.runtime.centre.build_pending(title)
for index in range(ctx.runtime.image_browser.subtabs.count()):
    build_image_browser_subtab(ctx, index)
for tabs in window.findChildren(QtWidgets.QTabWidget):
    for index in range(tabs.count()):
        tabs.setCurrentIndex(index)
        pump()
pump(idle)

cue_threads: list[bool] = []
_cue = ctx.runtime.image_table.inclusion_changed_cb


def _counted_cue() -> None:
    cue_threads.append(threading.current_thread() is GUI_THREAD)
    _cue()


ctx.runtime.image_table.inclusion_changed_cb = _counted_cue

real_gating = cg.apply_fluor_gating


class Hold:
    """Stops the next pass inside its first well until released; ``fail`` makes the passes after it raise."""

    def __init__(self, fail_after: bool = False) -> None:
        self.entered, self.release = threading.Event(), threading.Event()
        self.held, self.fail_after = False, fail_after
        cg.apply_fluor_gating = self

    def __call__(self, df, **config):
        if not self.held:
            self.held = True
            self.entered.set()
            if not self.release.wait(WAIT_S):
                raise TimeoutError("never released")
        elif self.fail_after:
            raise RuntimeError("planted failure")
        return real_gating(df, **config)


def _fail(df, **config):
    raise RuntimeError("planted failure")


def shown() -> list[bool]:
    """What every page's *Spread across FOVs* switch shows."""
    return [bound.widget.isChecked() for binder in list(ctx.runtime.sem.binders)
            for bound in binder.controls() if bound.spec.id == "stat_fov"]


results: dict = {}


def scenario(name, act) -> None:
    pump(idle)
    cg.apply_fluor_gating = real_gating
    off_thread.clear()
    started.clear()
    cue_threads.clear()
    # Flipped with no refresh, so the switches show the new value only if something refreshes them from here on.
    ctx.state.plot.use_fov_replicates = not ctx.state.plot.use_fov_replicates
    workers = []
    act(workers)
    pump(idle)
    bar = ctx.widgets.get_or_none("_progress_bar")
    results[name] = {
        "off_thread": sorted(set(off_thread)), "started": list(started), "errors": [w.error for w in workers],
        "cancelled": [w.cancelled for w in workers], "state": bool(ctx.state.plot.use_fov_replicates),
        "shown": shown(), "cues_on_gui_thread": list(cue_threads), "bar_visible": bar.isVisible(),
    }


def start(workers):
    workers.append(cg.cell_gating_start_gating_worker(ctx))


def plain(workers):
    start(workers)


def with_curation(workers):
    well = next(iter(ctx.state.dataset.well_paths))
    row = ctx.state.dataset.cache.get(well).iloc[0]
    from review.data.curation import cell_key_tuples_for_dataframe
    key = cell_key_tuples_for_dataframe(row.to_frame().T).iloc[0]
    ctx.runtime.review.included_overrides[(well, *key)] = 0
    start(workers)


def replaced(workers, fail_after=False):
    hold = Hold(fail_after)
    start(workers)
    assert hold.entered.wait(WAIT_S)
    start(workers)
    hold.release.set()


def replaced_by_a_failing_pass(workers):
    replaced(workers, fail_after=True)


def failed(workers):
    cg.apply_fluor_gating = _fail
    start(workers)


def recomputed_over_a_running_pass(workers):
    hold = Hold()
    start(workers)
    assert hold.entered.wait(WAIT_S)
    assert cg.cell_gating_recompute_now(ctx)
    hold.release.set()


def recompute_fails(workers):
    cg.apply_fluor_gating = _fail
    assert not cg.cell_gating_recompute_now(ctx)


def behind_the_popup(workers):
    cg.cell_gating_regate_with_progress(ctx)
    workers.append(ctx.runtime.cell_gating.worker)


def auto_threshold(workers):
    cg.cell_gating_auto_threshold(ctx)


def optimizer(workers):
    wells = list(ctx.state.dataset.well_paths)
    ctx.widgets.get_or_none("_cell_gating_opt_state").values.update({
        "opt.channel": ctx.state.channel.fluor_channels[0], "opt.well_a": wells[0], "opt.well_b": wells[1],
        "opt.min": "1", "opt.max": "10000", "opt.steps": "10", "opt.weight": "1"})
    cg.cell_gating_optimize_thresh_frac_on(ctx)


def quality_parameters(workers):
    qc.set_qc_params_with_progress(ctx, replace(qc.get_qc_params(ctx), focus_min=1.0))


def fields_of_view(workers):
    cg.apply_fov_selection_with_progress(ctx, [cg.available_fovs(ctx)[0]])


def dataset_switched(workers):
    hold = Hold()
    start(workers)
    assert hold.entered.wait(WAIT_S)
    window._load_path(second)
    hold.release.set()
    pump(idle)
    workers[0].over.wait(WAIT_S)


def unheard(cancel: bool) -> list:
    """Whether a pass's own thread dropped the cached statistics and marked the include map out of date, looked at
    before any of its signals is delivered."""
    pump(idle)
    hold = Hold()
    worker = cg.cell_gating_start_gating_worker(ctx)
    assert hold.entered.wait(WAIT_S)
    image = ctx.state.feature_slice("review_image")
    ctx.state.stats_cache.cache["planted"] = 1
    before = image.override_version
    if cancel:
        worker.cancel()
    hold.release.set()
    assert worker.over.wait(WAIT_S)
    return ["planted" in ctx.state.stats_cache.cache, image.override_version - before]


results["unheard"] = {"ended": unheard(False), "cancelled": unheard(True)}

for act in (plain, with_curation, replaced, replaced_by_a_failing_pass, failed, recomputed_over_a_running_pass,
            recompute_fails, behind_the_popup, auto_threshold, optimizer, quality_parameters, fields_of_view):
    scenario(act.__name__, act)

# Last: the load replaces the Image Table's cue and the plot state the others flip.
off_thread.clear()
switched: list = []
dataset_switched(switched)
results["dataset_switched"] = {
    "off_thread": sorted(set(off_thread)), "errors": [w.error for w in switched],
    "cancelled": [w.cancelled for w in switched], "state": bool(ctx.state.plot.use_fov_replicates), "shown": shown(),
}
Path(sys.argv[1]).write_text(json.dumps(results))
sys.stdout.flush()
import os  # noqa: E402

os._exit(0)          # the application is not torn down: nothing here is about closing it
