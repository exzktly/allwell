"""The last step of a gating pass writes the hand exclusions onto the cached frames, and obeys the same rule as the
gating itself: nothing after the pass is cancelled, and nothing from an exclusion map that has been cleared since.

The pass is held inside that step, where it reads a well's cell keys.
"""

from __future__ import annotations

import threading
import time

import pandas as pd
import pytest

pytest.importorskip("PySide6")

from domain.image_identity import cell_key_tuples_for_dataframe                      # noqa: E402
from review.core import load_controller                                              # noqa: E402
from review.data import curation                                                     # noqa: E402
from review.features.home.cell_gating import controller                              # noqa: E402
from review.persistence import reset_scopes                                          # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import build_shell                # noqa: E402
from tests.test_a_gating_pass_on_the_ui_thread_outranks_the_one_it_cancels import (   # noqa: E402
    ALL, _let_it_end, _start_held)

#: How many cells are excluded by hand in each curated well.
BY_HAND = 5


@pytest.fixture
def shell(qtbot, monkeypatch):
    return build_shell(qtbot, monkeypatch)


class _HeldStep:
    """The first reading of a well's cell keys on a pass's thread stops until :meth:`go`."""

    def __init__(self, monkeypatch):
        self.reached, self._go, self.calls = threading.Event(), threading.Event(), 0
        real = curation.cell_key_tuples_for_dataframe

        def keys(df):
            if threading.current_thread() is not threading.main_thread():
                self.calls += 1
                if self.calls == 1:
                    self.reached.set()
                    self._go.wait(20)
            return real(df)

        monkeypatch.setattr(curation, "cell_key_tuples_for_dataframe", keys)

    def go(self):
        self._go.set()


def _exclude(ctx, *wells) -> None:
    for well in wells:
        for key in list(cell_key_tuples_for_dataframe(ctx.state.repo.rows(well)))[:BY_HAND]:
            ctx.runtime.review.included_overrides[(well, *key)] = "0"


def _excluded(ctx) -> dict[str, int]:
    """Cells marked deleted by hand on each well's frame, as it is read now."""
    frames = {well: ctx.state.repo.rows(well) for well in ctx.state.dataset.well_paths}
    return {well: int((df["Curation_Pass"] == 0).sum()) if "Curation_Pass" in df.columns else 0
            for well, df in frames.items()}


def _held_in_the_last_step(ctx, window, tmp_path, monkeypatch, qtbot, *wells):
    held, worker = _start_held(ctx, window, tmp_path, monkeypatch, 1)
    _exclude(ctx, *wells)
    step = _HeldStep(monkeypatch)
    held.go()
    assert step.reached.wait(20)
    return step, worker


def test_the_next_dataset_gets_none_of_the_exclusions_of_the_one_that_was_closed(shell, tmp_path, monkeypatch, qtbot):
    ctx, window, _said = shell
    step, old = _held_in_the_last_step(ctx, window, tmp_path, monkeypatch, qtbot, "A01", "A02")
    of_x = {well: ctx.state.repo.rows(well) for well in ctx.state.dataset.well_paths}

    started = time.monotonic()
    load_controller.load_directory(ctx, tmp_path / "y")
    waited = time.monotonic() - started
    assert controller.cell_gating_recompute_now(ctx) is True
    _let_it_end(step, old, qtbot)

    assert _excluded(ctx) == {"A01": 0, "A02": 0, "B01": 0, "B02": 0}
    assert [w for w, df in of_x.items() if "Curation_Pass" in df.columns] == [], (
        "the cancelled pass wrote a frame after it was cancelled")
    assert step.calls == 1, "the cancelled pass went on to another well"
    assert waited < 10, "opening the next dataset waited for the step it cancelled"   # the hold gives up after 20 s


def test_cleared_exclusions_are_not_written_back_by_the_pass_that_is_writing_them(shell, tmp_path, monkeypatch, qtbot):
    ctx, window, _said = shell
    step, worker = _held_in_the_last_step(ctx, window, tmp_path, monkeypatch, qtbot, "A01", "A02", "B02")

    reset_scopes.clear_curation(ctx)
    assert _excluded(ctx) == {"A01": 0, "A02": 0, "B01": 0, "B02": 0}      # the wells are read again, as a redraw does
    _let_it_end(step, worker, qtbot)

    assert not worker.cancelled
    assert _excluded(ctx) == {"A01": 0, "A02": 0, "B01": 0, "B02": 0}


@pytest.mark.parametrize("replaced_by", ["a pass on its thread", "a pass on this thread"])
def test_the_pass_that_replaces_one_writes_every_exclusion_itself(shell, tmp_path, monkeypatch, qtbot, replaced_by):
    ctx, window, said = shell
    step, old = _held_in_the_last_step(ctx, window, tmp_path, monkeypatch, qtbot, "A01", "A02", "B02")
    ctx.state.dataset.cache.pop("B02")                     # not held: it gets its exclusions when it is next read
    ctx.state.cell_gating.fluor_gates.update(GFP=ALL)

    if replaced_by == "a pass on its thread":
        new = controller.cell_gating_start_gating_worker(ctx)
        _let_it_end(step, old, qtbot)
        assert new.wait(20000) and new.error == ""
    else:
        assert controller.cell_gating_recompute_now(ctx) is True
        _let_it_end(step, old, qtbot)

    assert _excluded(ctx) == {"A01": BY_HAND, "A02": BY_HAND, "B01": 0, "B02": BY_HAND}


class _SlowWrite(pd.DataFrame):
    """A frame whose write of *column* stops until ``go``. Its copies are plain frames."""

    _metadata = ["column", "reached", "go"]

    def __setitem__(self, name, value):
        super().__setitem__(name, value)
        if name == self.column:
            self.reached.set()
            self.go.wait(20)


def _slow(column: str) -> _SlowWrite:
    frame = _SlowWrite({"Included": [1, 1], "GFP_mean_intensity": [5.0, 0.5]})
    frame.column, frame.reached, frame.go = column, threading.Event(), threading.Event()
    return frame


def test_a_cancel_during_the_commit_of_a_well_returns_only_after_all_of_it(shell):
    ctx, _window, _said = shell
    worker = controller.GatingWorker(ctx)
    frame = _slow("Included")
    config = {"fluor_gates": {"GFP": 1.0}, "use_scatter": False, "gating_gates": [], "use_thresh": False,
              "thresh_gates": [], "ratios": {}}
    writer = threading.Thread(target=worker._gate_well, args=(frame, config))
    seen: list = []
    canceller = threading.Thread(target=lambda: (worker.cancel(), seen.append(list(frame.columns))))
    writer.start()
    assert frame.reached.wait(10)
    canceller.start()
    canceller.join(0.3)
    returned_early = not canceller.is_alive()
    frame.go.set()
    writer.join(10)
    canceller.join(10)

    assert not returned_early, "cancel() returned while a well's columns were being written"
    assert seen == [["Included", "GFP_mean_intensity", "Gate_Pass", "Gate_On"]]
    assert frame["Included"].tolist() == [1, 0]


def test_a_cancel_during_the_exclusions_of_a_well_returns_only_after_all_of_them(shell, tmp_path):
    ctx, _window, _said = shell
    worker = controller.GatingWorker(ctx)
    frame = _slow("Curation_Pass")
    frame["fov"], frame["timepoint"], frame["nucleus_id"] = ["1", "1"], ["0", "0"], ["1", "2"]
    ctx.state.dataset.well_paths["A01"] = tmp_path / "A01.csv"
    ctx.state.dataset.cache["A01"] = frame
    keys = list(cell_key_tuples_for_dataframe(frame))
    ctx.runtime.review.included_overrides = {("A01", *keys[1]): "0"}
    writer = threading.Thread(target=curation.apply_curation_to_cache, args=(ctx,),
                              kwargs={"guarded": worker._write_unless_cancelled})
    seen: list = []
    canceller = threading.Thread(target=lambda: (worker.cancel(), seen.append(frame["Curation_Pass"].tolist())))
    writer.start()
    assert frame.reached.wait(10)
    canceller.start()
    canceller.join(0.3)
    returned_early = not canceller.is_alive()
    frame.go.set()
    writer.join(10)
    canceller.join(10)

    assert not returned_early, "cancel() returned while a well's exclusions were being written"
    assert seen == [[1, 0]]


def test_a_pass_cancelled_before_it_starts_records_no_configuration(shell):
    ctx, _window, _said = shell
    ctx.state.cell_gating.applied_gating = {"of": "the replacement"}
    worker = controller.GatingWorker(ctx)
    worker.cancel()

    worker._run_inner()

    assert ctx.state.cell_gating.applied_gating == {"of": "the replacement"}


def test_a_well_with_no_rows_keeps_its_column_types(shell):
    ctx, _window, _said = shell
    frame = pd.DataFrame({"Included": pd.Series([], dtype="Int64"), "Gate_Pass": pd.Series([], dtype="category")})
    before = frame.dtypes.to_dict()

    assert controller.GatingWorker(ctx)._gate_well(frame, controller.gating_pass_config(ctx)) == 0

    assert frame.dtypes.to_dict() == before


def test_a_cancelled_pass_takes_no_further_well(shell, tmp_path, monkeypatch):
    ctx, _window, _said = shell
    frame = pd.DataFrame({"fov": ["1"], "timepoint": ["0"], "nucleus_id": ["1"]})
    ctx.state.dataset.well_paths["A01"] = tmp_path / "A01.csv"
    ctx.state.dataset.cache["A01"] = frame
    ctx.runtime.review.included_overrides = {("A01", *cell_key_tuples_for_dataframe(frame)[0]): "0"}
    matched: list = []
    monkeypatch.setattr(curation, "cell_key_tuples_for_dataframe", matched.append)
    worker = controller.GatingWorker(ctx)
    worker.cancel()

    curation.apply_curation_to_cache(ctx, guarded=worker._write_unless_cancelled)

    assert matched == [] and list(frame.columns) == ["fov", "timepoint", "nucleus_id"]
