"""Row M7: a saved or withdrawn mask edit reaches every page at once, and the re-measurement never runs on the window's thread.

The writers (``controller.apply_mask_ops`` / ``withdraw_mask_ops``) are called as the editor calls them, and the tests then
let the event loop deliver the worker's result (``qtbot.waitUntil``): nothing here calls ``refresh_well``, the plots'
redraw or the image pages' refresh itself, which is the call whose absence this row closes. The dataset is
``test_tracking_mask_projector.py``'s (one well ``A01`` with raw frames and a sidecar), so every expected number is counted
by hand: nucleus 2 is a 5 x 5 square of 1000 on a background of 100.

Every expectation names the wrong implementation that would still pass it (CLAUDE.md §7.8).
"""

from __future__ import annotations

import threading

import numpy as np
import pytest

pytest.importorskip("pyarrow.parquet")
pytest.importorskip("tifffile")

from review.data import data_loading as dl  # noqa: E402
from review.data import track_store  # noqa: E402
from tests._minimal_shell import build_page  # noqa: E402
from tests.test_tracking_mask_projector import (  # noqa: E402
    INSIDE_NUCLEUS_2, VALUE, WELL, _build,
)

NOTICE_REMOVED = "Includes cells edited in the track editor (1 removed; well A01)."


@pytest.fixture
def world(tmp_path):
    from review.data import mask_source
    from review.features.tracking import _mask_projector

    track_store.clear_memo()
    _mask_projector.forget()
    yield _build(tmp_path)
    mask_source.clear_mask_source()
    track_store.clear_memo()
    _mask_projector.forget()


def _page(qtbot, world, name="Segmentation"):
    ctx = build_page(qtbot, name, world.ds.out_dir)[0]
    ctx.state.dataset.in_dir = world.ds.in_dir
    dl.get_rows(ctx, WELL)                      # the well's rows are held, as on a page that shows it
    return ctx


def _values(ctx) -> list[float]:
    """What the histogram's collector returns for the well: the included cells' values, sorted."""
    return np.sort(dl._all_fluor_values_filtered(dl.get_rows(ctx, WELL), val_col=VALUE)).tolist()


def _op(world, kind: str, **keys) -> dict:
    from review.features.tracking import editor_tools_compute as tc

    return {**world.op(kind, **keys), "id": tc.new_id()}


class Spy:
    """The real ``_build_plan`` and ``refresh_well`` wrapped to record which thread ran them and in what order."""

    def __init__(self, monkeypatch):
        from review.features.tracking import _mask_projector as mp

        self.events: list[tuple[str, threading.Thread]] = []
        build, refresh = mp._build_plan, mp.refresh_well

        def spy_build(*args, **kwargs):
            self.events.append(("build", threading.current_thread()))
            return build(*args, **kwargs)

        def spy_refresh(*args, **kwargs):
            self.events.append(("refresh", threading.current_thread()))
            return refresh(*args, **kwargs)

        monkeypatch.setattr(mp, "_build_plan", spy_build)
        monkeypatch.setattr(mp, "refresh_well", spy_refresh)

    def names(self) -> list[str]:
        return [name for name, _thread in self.events]


def test_a_saved_edit_changes_a_pages_values_and_its_notice_with_no_reload_and_the_plan_is_built_off_the_window_thread(
        qtbot, world, monkeypatch):
    """The row's evidence. Without the new step the held frame keeps the old values until the well is next read; with the
    re-measurement on the window's thread the recorded thread of ``build`` is the main one."""
    from review.core.plot_style import _NOTICE_TAG, apply_export_style_to_current
    from review.features.tracking import controller as trc

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ctx = _page(qtbot, world)
    before = _values(ctx)
    spy = Spy(monkeypatch)
    # the redraw the landing makes is the plots' one fan-out; the notice itself is read below from the real final step
    redraws: list[str] = []
    from review.core import plot_orchestrator
    monkeypatch.setattr(plot_orchestrator, "redraw_every_scope", lambda c: redraws.append("every scope"))

    redraw = _op(world, "redraw", label=2, polygon=INSIDE_NUCLEUS_2)
    delete = _op(world, "delete", label=1)
    report = trc.apply_mask_ops(ctx, WELL, [redraw, delete])
    assert sorted(report.applied) == sorted([redraw["id"], delete["id"]])

    assert _values(ctx) == before, "the writer returned before anything was re-measured: the held frame is still the old one"
    qtbot.waitUntil(lambda: "refresh" in spy.names(), timeout=20000)

    after = _values(ctx)
    # cell 1 gone, cell 2 re-measured inside its 3 x 3 corner (1000 there): one value fewer than before, and the set differs
    assert len(after) == len(before) - 1 and after != before
    fig = plt.figure()
    try:
        apply_export_style_to_current(ctx, fig)
        notice = [t.get_text() for t in fig.texts if getattr(t, _NOTICE_TAG, False)]
    finally:
        plt.close(fig)
    assert notice == ["Includes cells edited in the track editor (1 removed, 1 reshaped; well A01)."]
    assert redraws == ["every scope"], "every plot is repainted once, through the one fan-out"

    main = threading.main_thread()
    build_threads = [thread for name, thread in spy.events if name == "build"]
    assert build_threads and all(thread is not main for thread in build_threads), (
        "the re-measurement ran on the window's thread: " + ", ".join(t.name for t in build_threads))
    assert spy.names().index("build") < spy.names().index("refresh"), "the plan is built first, then the well re-projected"
    assert all(thread is main for name, thread in spy.events if name == "refresh")
    assert trc._state(ctx).mask_bridges == [], "the bridge of a landed re-measurement is let go"


def test_the_segmentation_status_line_updates_when_the_edit_is_saved_and_when_it_is_withdrawn(qtbot, world):
    """An image page that is open says so without being drawn again by the test. Not refreshing it leaves the old status."""
    from review.features.image_browser.review_image import display_view as rr
    from review.features.tracking import controller as trc

    ctx = _page(qtbot, world)
    ctx.state.channel.active_image_channel = "DAPI"
    ctx.state.preview.selected_well = WELL
    rr.update_preview_ctx(ctx, WELL)
    rr.refresh_review_image_ctx(ctx)
    status = ctx.widgets.get("_review_image_status")
    assert "track editor" not in status.text() and ctx.runtime.review_image.label is not None

    delete = _op(world, "delete", label=1)
    trc.apply_mask_ops(ctx, WELL, [delete])
    qtbot.waitUntil(lambda: status.text().endswith("  ·  " + NOTICE_REMOVED), timeout=20000)

    assert trc.withdraw_mask_ops(ctx, WELL, [delete["id"]]) == 1
    qtbot.waitUntil(lambda: "track editor" not in status.text(), timeout=20000)


def test_the_cell_browser_count_updates_when_the_edit_is_saved(qtbot, world, monkeypatch):
    """The gallery's count label is drawn from its state at recount; saving an edit must recount it. Without the service
    call the label keeps the run's own sentence."""
    from types import SimpleNamespace

    from review.features.image_browser.cell_browser import controller as C
    from review.features.tracking import controller as trc

    ctx = _page(qtbot, world, "Cell Browser")
    st = ctx.runtime.cell_browser.state
    st.cells = [SimpleNamespace(well=WELL, fov="001", tp_token="00h00m", timepoint_h=0.0, nucleus_id="2")]
    cells = list(st.cells)
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: list(cells))   # a hand-built gallery: collect what it holds
    st.n_matched, st.loaded = 1, 1
    C._update_count(ctx)
    label = ctx.widgets.get("_cell_browser_count_label")
    assert label.text() == "Showing 1 / 1 cells"
    trc.apply_mask_ops(ctx, WELL, [_op(world, "delete", label=1)])
    qtbot.waitUntil(lambda: label.text() == "Showing 1 / 1 cells  ·  " + NOTICE_REMOVED, timeout=20000)


def test_withdrawing_the_edit_returns_the_original_values_to_every_page(qtbot, world, monkeypatch):
    from review.features.tracking import controller as trc

    ctx = _page(qtbot, world)
    before = _values(ctx)
    spy = Spy(monkeypatch)
    delete = _op(world, "delete", label=2)
    trc.apply_mask_ops(ctx, WELL, [delete])
    qtbot.waitUntil(lambda: spy.names().count("refresh") == 1, timeout=20000)
    assert len(_values(ctx)) == len(before) - 1

    assert trc.withdraw_mask_ops(ctx, WELL, [delete["id"]]) == 1
    qtbot.waitUntil(lambda: spy.names().count("refresh") == 2, timeout=20000)
    assert _values(ctx) == before, "an undone edit gives the cell its original numbers back"


def test_two_saves_made_in_quick_succession_refresh_once_and_show_both(qtbot, world, monkeypatch):
    """The first landing is dropped because a newer request exists; the newer plan is built from the file with both edits.
    Landing every request would refresh twice; landing only the first would show one edit."""
    from review.features.tracking import controller as trc

    ctx = _page(qtbot, world)
    before = _values(ctx)
    spy = Spy(monkeypatch)
    trc.apply_mask_ops(ctx, WELL, [_op(world, "delete", label=1)])
    trc.apply_mask_ops(ctx, WELL, [_op(world, "delete", label=2)])
    qtbot.waitUntil(lambda: "refresh" in spy.names(), timeout=20000)
    qtbot.wait(300)                                   # a second landing, were there one, has had its chance
    assert spy.names().count("refresh") == 1
    assert len(_values(ctx)) == len(before) - 2, "both deletes are in the one refreshed frame"
    assert trc._state(ctx).mask_bridges == []


def test_a_landing_after_the_dataset_changed_does_nothing(qtbot, world, monkeypatch):
    """A re-measurement that finishes after another dataset was opened must not re-project the old well onto it."""
    from review.features.tracking import controller as trc
    from review.features.tracking.state import TrackingState

    ctx = _page(qtbot, world)
    spy = Spy(monkeypatch)
    trc.apply_mask_ops(ctx, WELL, [_op(world, "delete", label=1)])
    trc._state(ctx).adopt(TrackingState())             # what loading another dataset does to the slice
    qtbot.waitUntil(lambda: trc._state(ctx).mask_bridges == [], timeout=20000)
    qtbot.wait(200)
    assert "refresh" not in spy.names()


def test_closing_the_editor_while_the_plan_is_built_still_refreshes_the_page(qtbot, tmp_path, monkeypatch):
    """The landing finds the editor through the registry and never holds it: an editor closed and deleted mid-build must
    not break the refresh of the Tracking page, which is what a held editor reference would have done."""
    import shiboken6

    from review.features.tracking import controller as trc
    from review.features.tracking import editor_tools_compute as tc
    from tests.test_tracking_editor import _press_correct, _shown
    from tests.test_tracking_viewer import _open

    ctx, st, _ds = _open(qtbot, tmp_path)
    editor = _press_correct(ctx)
    _shown(qtbot, editor, "00h00m")
    spy = Spy(monkeypatch)
    op = tc.mask_op("delete", "001", "00h00m", trc.frame_stamp(ctx, "A01", "001", "00h00m"), tc.new_id(), label=2)
    assert trc.apply_mask_ops(ctx, "A01", [op]).applied == (op["id"],)
    editor.close()
    editor.deleteLater()
    qtbot.waitUntil(lambda: not shiboken6.isValid(editor), timeout=5000)
    qtbot.waitUntil(lambda: "refresh" in spy.names() and st.mask_bridges == [], timeout=20000)
    qtbot.waitUntil(lambda: st.bridge is None, timeout=20000)          # the page's own collection after the refresh landed


def test_a_writer_with_no_qt_application_runs_the_same_steps_inline(world, monkeypatch):
    """No window thread to keep free: the plan is built and the well re-projected before the writer returns."""
    from PySide6.QtCore import QCoreApplication

    from review.features.tracking import controller as trc

    before = _values(world.ctx)
    monkeypatch.setattr(QCoreApplication, "instance", staticmethod(lambda: None))
    trc.apply_mask_ops(world.ctx, WELL, [_op(world, "delete", label=1)])
    assert len(_values(world.ctx)) == len(before) - 1


def test_a_refused_edit_writes_and_refreshes_nothing(qtbot, world, monkeypatch):
    from review.features.tracking import controller as trc

    ctx = _page(qtbot, world)
    spy = Spy(monkeypatch)
    nothing_there = _op(world, "delete", label=9999)
    assert trc.apply_mask_ops(ctx, WELL, [nothing_there]).applied == ()
    qtbot.wait(200)
    assert spy.events == [] and trc._state(ctx).mask_request == 0
