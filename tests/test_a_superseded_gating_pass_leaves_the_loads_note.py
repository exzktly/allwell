"""A gating pass that ended, with its signal still queued, when the next pass started says nothing: the next one does.

The real ``GatingWorker`` on its own thread; the note is the one a load leaves for the pass it started
(``CellGatingState.load_notice``), and what is asserted is the status line once both passes are over.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.core import load_controller  # noqa: E402
from review.features.home.cell_gating import controller  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import build_shell  # noqa: E402

GAP = "Loaded with 1 item(s) missing: saved cells"


def test_the_loads_note_stands_when_a_second_pass_starts_before_the_first_was_heard(qtbot, monkeypatch, tmp_path):
    ctx, _window, said = build_shell(qtbot, monkeypatch)
    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "mini"))
    ctx.state.cell_gating.load_notice = GAP
    first = controller.cell_gating_start_gating_worker(ctx)
    assert first.wait(20000)                                # its thread is over; its signals wait on this thread

    second = controller.cell_gating_start_gating_worker(ctx)
    assert second.wait(20000)
    qtbot.waitUntil(lambda: not ctx.state.cell_gating.pass_pending, timeout=20000)
    qtbot.wait(100)

    assert said[-1] == GAP, said[-4:]
    assert said.count("Cell gating applied.") == 1, said[-4:]
