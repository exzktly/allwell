"""A gating pass that is cancelled and replaced while it is inside a well must not take the application down.

Qt aborts the process when a running ``QThread`` is destroyed, and Python destroys one with its last reference. So each
sequence runs in a child process, and nothing in it holds the first worker: a test that keeps one in a local cannot fail.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

REPO = Path(__file__).resolve().parent.parent

_START = """
    import sys, time
    from pathlib import Path

    import pytest
    from PySide6.QtWidgets import QApplication

    qapp = QApplication([])
    from core import worker_bridge
    from review.core import load_controller
    from review.features.home.cell_gating import controller
    from tests.test_a_dataset_load_that_fails_part_way import _HeldPass, _two_datasets, build_shell

    class Widgets:
        kept = []
        def addWidget(self, widget, **_kw):
            self.kept.append(widget)

    def until(done):
        end = time.monotonic() + 30
        while not done():
            assert time.monotonic() < end, "timed out"
            qapp.processEvents()
            time.sleep(0.01)

    def included():
        return {w: int(ctx.state.repo.rows(w)["Included"].sum()) for w in ctx.state.dataset.well_paths}

    patch = pytest.MonkeyPatch()
    ctx, window, said = build_shell(Widgets(), patch)
    x, y = _two_datasets(Path(sys.argv[1]), window, y_gated=True)
    held = _HeldPass(patch)
    load_controller.load_directory(ctx, x)
    assert held.reached.wait(20)
"""

_END = """
    assert ctx.runtime.cell_gating.worker.cancelled is False
    assert len(worker_bridge._running_threads) == 2, "the replaced pass is still inside its well"
    waited = time.monotonic() + 1
    until(lambda: time.monotonic() > waited)
    assert held.calls == 1, "the new pass wrote a well before the replaced one had written the well it is in"
    held.go()
    until(lambda: said[-1] == "Cell gating applied.")
    until(lambda: not worker_bridge._running_threads)
    assert included() == {"A01": 18, "A02": 18, "B01": 18, "B02": 18}, included()
"""

SEQUENCES = {
    "another dataset": "load_controller.load_directory(ctx, y)\n" + _END,
    "the same dataset again": """
    ctx.state.cell_gating.fluor_gates.update(GFP=0.001)
    controller.cell_gating_start_gating_worker(ctx)
""" + _END,
    "the window closing": """
    worker_bridge.stop_runtime_workers(ctx.runtime, "cell_gating", ("worker", "auto_worker"), wait_ms=10)
    assert ctx.runtime.cell_gating.worker is None
    held.go()
    until(lambda: not worker_bridge._running_threads)
""",
}


@pytest.mark.parametrize("sequence", sorted(SEQUENCES))
def test_a_pass_replaced_inside_a_well_ends_without_an_abort(tmp_path, sequence):
    script = tmp_path / "child.py"
    script.write_text(textwrap.dedent(_START) + textwrap.dedent("    " + SEQUENCES[sequence].lstrip()) + "\nprint('ended')\n",
                      encoding="utf-8")
    child = subprocess.run([sys.executable, str(script), str(tmp_path / "data")], cwd=REPO, capture_output=True, text=True,
                           timeout=120, env=_environment())

    assert child.returncode == 0 and child.stdout.strip().endswith("ended"), child.stderr[-3000:]


def _environment() -> dict[str, str]:
    import os
    return {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(REPO)}
