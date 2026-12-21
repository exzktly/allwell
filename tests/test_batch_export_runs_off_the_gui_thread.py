"""Batch Export's loop runs on a worker: the thread each figure is drawn on, progress, cancel, a second start, a dataset load.

Driven through the real panel and its real controls (the Export and Cancel export buttons, ``_run_batch``) on the Side
views mode, whose one group of two wells makes six figures — the mode the freeze was reported on — with the worker
**held inside a figure** by the test so every state of a run in flight can be looked at on the GUI thread. What is
asserted is where the work ran (the thread id at the call that draws), what the window showed while it ran, and what
reached the disk and the sentence after a cancel; the other modes' threading is ``test_batch_export_run_app.py``.

The suite's other tests run the same loop on the calling thread (``ALLWELL_EXPORT_INLINE``, set by ``conftest``); these
clear it, because the thing under test is the thread.
"""
from __future__ import annotations

import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("tifffile")

from PySide6.QtCore import QTimer  # noqa: E402

from review.core import side_views_figure as fig  # noqa: E402
from review.domain.batch_models import BarGroup  # noqa: E402
from tests.fixtures.tracked_dataset import timepoint_token  # noqa: E402
from tests.test_batch_export_side_views_mode import TIMEPOINTS, _open  # noqa: E402

FIGURES = 2 * TIMEPOINTS


class Gate:
    """Draws figures for real, noting the thread, and holds the *n*-th one until the test lets it go."""

    def __init__(self, monkeypatch):
        self.threads: list[int] = []
        self.reached = threading.Event()
        self.release = threading.Event()
        self.hold_at: int | None = None
        real = fig.draw_side_views

        def draw(figure, inp, region=None):
            self.threads.append(threading.get_ident())
            if self.hold_at == len(self.threads):
                self.reached.set()
                assert self.release.wait(30), "the test never let the held figure go"
            return real(figure, inp, region)

        monkeypatch.setattr(fig, "draw_side_views", draw)

    def hold(self, n: int) -> None:
        self.hold_at = n
        self.reached.clear()
        self.release.clear()


@pytest.fixture
def gate(monkeypatch):
    monkeypatch.delenv("ALLWELL_EXPORT_INLINE", raising=False)
    return Gate(monkeypatch)


def _finished(qtbot, panel, timeout=30000):
    qtbot.waitUntil(lambda: panel._export_run is None, timeout=timeout)


def test_every_figure_is_drawn_off_the_gui_thread_while_the_window_answers_and_reports_each_field(qtbot, tmp_path, gate, monkeypatch):
    panel, ctx, out = _open(qtbot, tmp_path)
    progress: list[tuple[int, int, str]] = []
    real = panel._on_run_progress
    monkeypatch.setattr(panel, "_on_run_progress", lambda v, m, t: (progress.append((v, m, t)), real(v, m, t)))
    gate.hold(1)

    panel._run_batch()

    # ``_run_batch`` returned with the first figure still being drawn: nothing is written and the run is in flight.
    qtbot.waitUntil(gate.reached.is_set, timeout=30000)
    assert panel._export_run is not None and panel._export_run.running
    assert not (out / "side_views_fields.csv").exists(), "nothing is committed while a figure is still being drawn"
    # The window answers while that figure is held: a timer on this thread fires, and the worker's report of the first
    # field has been delivered to the label (through the event loop) while the worker sits inside the figure.
    ticks: list[int] = []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start(10)
    qtbot.waitUntil(lambda: len(ticks) >= 5 and "field 1 of 6" in panel._prog_lbl.text(), timeout=5000)
    timer.stop()
    assert panel._cancel_btn.isEnabled() and not panel._run_btn.isEnabled(), "Cancel is live and Export is greyed for the run"
    gate.release.set()
    _finished(qtbot, panel)

    main = threading.get_ident()
    assert len(gate.threads) == FIGURES and main not in gate.threads, "every figure was drawn off the GUI thread"
    assert len(set(gate.threads)) == 1, "one worker drew them all"
    fields = [t for _v, _m, t in progress if "field " in t]
    assert [t.split(": field ")[1].split(" of ")[0] for t in fields] == [str(i) for i in range(1, FIGURES + 1)]
    assert all(" of 6 (" in t for t in fields)
    assert fields[2].endswith(f"(A01 001 {timepoint_token(2)})…"), "each report names the well, field and timepoint it is drawing"
    ticks_of_bar = [(v, m) for v, m, t in progress if "field " in t]
    assert ticks_of_bar == [(i, FIGURES) for i in range(FIGURES)], "the bar counts figures: 0 of 6 before the first, 5 before the last"
    assert sorted(f.name for f in out.glob("*.png")) == sorted(
        f"side_views_Drug_A_{w}_001_{timepoint_token(i)}.png" for w in ("A01", "A02") for i in range(TIMEPOINTS))
    assert panel._prog_lbl.text().startswith("Exported 1 group(s)") and ctx.runtime.batch_export.active_run is None
    assert not panel._cancel_btn.isEnabled() and panel._run_btn.isEnabled()


def test_cancel_stops_before_the_next_figure_says_how_many_were_drawn_and_leaves_the_folder_as_it_was(qtbot, tmp_path, gate):
    panel, _ctx, out = _open(qtbot, tmp_path)
    out.mkdir()
    previous = {"side_views_fields.csv": b"PRIOR COMPLETE EXPORT", f"side_views_Drug_A_A01_001_{timepoint_token(0)}.png": b"PRIOR PNG"}
    for name, data in previous.items():
        (out / name).write_bytes(data)
    gate.hold(3)

    panel._run_batch()
    qtbot.waitUntil(gate.reached.is_set, timeout=30000)
    panel._cancel_btn.click()                                           # the real button, while figure 3 is being drawn
    qtbot.waitUntil(lambda: "Cancelling" in panel._prog_lbl.text(), timeout=5000)
    gate.release.set()
    _finished(qtbot, panel)

    assert len(gate.threads) == 3, "figure 3 was in progress and finished; figure 4 was never drawn"
    assert panel._prog_lbl.text().startswith("Cancelled after 3 figure(s) drawn (0 of 1 export steps finished). Nothing was kept")
    assert {p.name: p.read_bytes() for p in out.iterdir()} == previous, "the output folder holds exactly what it held: no new file, no staging, no .part"


def test_a_second_start_is_refused_by_the_run_in_flight_and_says_which_it_is(qtbot, tmp_path, gate):
    from review.features.batch_export.side_views_panel import SideViewsBatchExportPanel

    panel, ctx, out = _open(qtbot, tmp_path)
    other = SideViewsBatchExportPanel(ctx, panel.parent(), use_sidebar_groups=False)
    other._groups = [BarGroup("Drug B", solo_wells=["A02"])]
    other._out_dir_edit.setText(str(tmp_path / "other"))
    other._out_dir_edit.editingFinished.emit()
    gate.hold(2)

    panel._run_batch()
    qtbot.waitUntil(gate.reached.is_set, timeout=30000)
    run = ctx.runtime.batch_export.active_run
    qtbot.waitUntil(lambda: "field 2 of 6" in run.status, timeout=5000)

    panel._run_btn.click()                                              # the running panel's own button is greyed: a click starts nothing
    panel._run_batch()                                                  # a start by any other route is refused
    other._run_batch()                                                  # and so is another mode's, which is the one that had no button to grey
    for refused in (panel, other):
        assert refused._prog_lbl.text().startswith("An export is already running (Exporting 'Drug A' (1/1): field 2 of 6"), refused._prog_lbl.text()
    assert ctx.runtime.batch_export.active_run is run, "the run in flight is the one it was, not replaced by the refused starts"
    assert not (tmp_path / "other").exists(), "the refused start made no folder"
    gate.release.set()
    _finished(qtbot, panel)
    assert len(gate.threads) == FIGURES, "one run's figures and no other's"

    # Not sticky: once the run has ended the next start goes ahead.
    gate.hold_at = None
    other._run_batch()
    _finished(qtbot, other)
    assert len(gate.threads) == FIGURES + TIMEPOINTS and (tmp_path / "other" / "side_views_fields.csv").exists()


def test_stopping_the_run_as_a_dataset_load_does_waits_for_the_worker_and_nothing_is_written_after(qtbot, tmp_path, gate):
    from core.worker_bridge import stop_runtime_callable

    panel, ctx, out = _open(qtbot, tmp_path)
    gate.hold(2)
    panel._run_batch()
    qtbot.waitUntil(gate.reached.is_set, timeout=30000)
    run = ctx.runtime.batch_export.active_run
    worker = run._thread
    threading.Timer(0.3, gate.release.set).start()                      # the held figure ends on its own, as a real one does

    stop_runtime_callable(ctx.runtime, "batch_export", "stop_run")      # what ``load_controller`` and the window's close both call

    assert not worker.is_alive(), "the worker had stopped by the time the load went on"
    assert panel._export_run is None and ctx.runtime.batch_export.active_run is None, "the run had reported before the load went on"
    assert len(gate.threads) == 2 and panel._prog_lbl.text().startswith("Cancelled after 2 figure(s) drawn")
    before = sorted(p.name for p in out.rglob("*"))
    ctx.state.dataset.data_dir = tmp_path / "another dataset"           # the dataset changes
    qtbot.wait(300)
    assert sorted(p.name for p in out.rglob("*")) == before == [], "nothing is written after the dataset changed"
    stop_runtime_callable(ctx.runtime, "batch_export", "stop_run")      # with nothing running it is a no-op, not an error


def test_a_run_that_committed_does_not_file_gallery_records_for_a_dataset_that_is_no_longer_open(qtbot, tmp_path, monkeypatch):
    """The gallery is filled on the GUI thread after the commit; a dataset switched in between must not receive it."""
    from review.features.batch_export._run import RunOutcome

    monkeypatch.setenv("ALLWELL_EXPORT_INLINE", "1")
    panel, ctx, _out = _open(qtbot, tmp_path)
    filed: list = []

    class Spool:
        to_gallery, to_deck, wanted = True, False, True

        def file_in_gallery(self, _ctx): filed.append(1)
        def discard(self): pass
        def summary(self): return ""
        def shortfall(self): return ""

    panel._spool, panel._run_out_dir, panel._run_dataset = Spool(), tmp_path / "export", ctx.state.dataset.data_dir
    panel._run_notes = []
    ctx.state.dataset.data_dir = tmp_path / "a different dataset"
    panel._finish_run(RunOutcome(committed=True, total=1))
    assert filed == [], "the records belong to the dataset the run was started on"
    panel._spool, panel._run_dataset = Spool(), ctx.state.dataset.data_dir
    panel._run_notes = []
    panel._finish_run(RunOutcome(committed=True, total=1))
    assert filed == [1], "and go to it when it is still the open one"


def test_a_dataset_that_changes_under_the_run_cancels_it_says_so_and_never_mixes_the_two(qtbot, tmp_path, gate):
    """Not through the load controller (which stops the run first): the open dataset is swapped from underneath, as
    any other path that reassigns it would. The worker notices at its next checkpoint, draws nothing more, and the
    folder is left as it was."""
    panel, ctx, out = _open(qtbot, tmp_path)
    gate.hold(2)
    panel._run_batch()
    qtbot.waitUntil(gate.reached.is_set, timeout=30000)
    original = ctx.state.dataset.data_dir
    ctx.state.dataset.data_dir = tmp_path / "another_dataset"
    gate.release.set()
    _finished(qtbot, panel)
    ctx.state.dataset.data_dir = original

    assert len(gate.threads) == 2, "figure 2 was in progress and finished; no figure of the other dataset was drawn"
    assert panel._prog_lbl.text() == ("Cancelled after 2 figure(s) drawn: the open dataset changed during the export. "
                                      "Nothing was kept, and no figure of one dataset was filed under the other.")
    assert not out.exists() or not any(out.iterdir()), list(out.iterdir())


def test_the_run_draws_every_figure_from_what_it_read_at_the_start_not_from_the_context_as_it_is_later(qtbot, tmp_path, gate, monkeypatch):
    """The plane spacing and the whole-volume flag are read once, on the GUI thread, when the run starts. Changing
    them while figure 2 is held must not reach figures 3 to 6 (a worker that asked the context again would draw the
    later figures with the changed spacing)."""
    from review.data import dataset_dims

    panel, _ctx, _out = _open(qtbot, tmp_path)
    seen = []
    real_draw = fig.draw_side_views

    def spy(figure, inp, region=None):
        seen.append(inp.um_per_plane)
        return real_draw(figure, inp, region)

    monkeypatch.setattr(fig, "draw_side_views", spy)
    gate.hold(2)
    panel._run_batch()
    qtbot.waitUntil(gate.reached.is_set, timeout=30000)
    monkeypatch.setattr(dataset_dims, "dataset_scale", lambda _ctx: (0.75, 99.0))
    gate.release.set()
    _finished(qtbot, panel)
    assert len(seen) == FIGURES and set(seen) == {1.0}, seen


def test_a_run_whose_every_group_is_skipped_still_writes_its_csv_alone_from_the_worker(qtbot, tmp_path, gate, monkeypatch):
    from review.data.image_repository import ImageRepository
    from tests.test_batch_export_side_views_mode import _rows

    panel, _ctx, out = _open(qtbot, tmp_path)
    monkeypatch.setattr(ImageRepository, "page_count", staticmethod(lambda ref: 1))
    panel._run_batch()
    _finished(qtbot, panel)
    rows = _rows(out)
    assert len(rows) == FIGURES and all(r["file"] == "" for r in rows), rows
    assert [p.name for p in out.iterdir()] == ["side_views_fields.csv"], "the CSV alone: no figure, no manifest, no staging"
    assert gate.threads == []
