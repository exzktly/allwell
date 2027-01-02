"""A mask edit in the Tracking editor of a real ``ReviewApp`` says what it took out of the tracks
(``track_store.removal_notes``), once, and of that edit only; a redrawn cell of a whole-volume run says it was
re-measured, once it has been.

The tracked dataset's nucleus 2 divides into 3 and 4: its last frame is the fourth (``01h30m``).

Slow lane — this constructs a real ``ReviewApp``."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")

from review.domain.z_view import ZView  # noqa: E402
from tests.test_tracking_editor import _shown  # noqa: E402
from tests.test_tracking_editor_app import CUT, TP, _clean, _open_app, _tracking_table  # noqa: E402,F401
from tests.test_tracking_editor_tools import _rect  # noqa: E402
from tests.test_zstack_tracking_film import _Driver, _until  # noqa: E402

PARENT_FRAME = 3                                        # 01h30m, the frame before nucleus 2 divides
PARENT = "Erased cell 2. Cell 3 at 02h00m and cell 4 at 02h00m now have no parent and start tracks of their own."
OTHER = "Erased cell 1. Cell 1 at 02h00m now has no parent and starts a track of its own."


def _editor(qtbot, ctx):
    """The editor, opened as a person opens it: track 1's row of the Table, then the viewer's *Correct this track…*."""
    header, rows = _tracking_table(ctx)
    table = ctx.widgets.get("_tr_table")
    row = [r[header.index("Track")] for r in rows].index("1")
    QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=table.visualItemRect(table.item(row, 0)).center())
    viewer = ctx.widgets.get("_tr_viewer")
    _until(qtbot, lambda: viewer.loaded_count() == 12, "the viewer did not read track 1's frames", timeout=20000)
    QTest.mouseClick(ctx.widgets.get("_tr_viewer_edit_btn"), Qt.LeftButton)
    editor = ctx.widgets.get("_tr_editor")
    _shown(qtbot, editor, TP)
    return editor


def _toast(editor) -> str:
    """What the editor's toast reads now (``""`` when none is shown)."""
    toast = editor.toast()
    return toast.findChild(QLabel, "ToastLabel").text() if toast is not None else ""


def _centre(editor, label):
    import numpy as np

    rows, cols = np.nonzero(editor.mask() == label)
    return float(cols.mean()) + 0.5, float(rows.mean()) + 0.5


def _goto(qtbot, ctx, editor, index):
    from review.features.tracking.controller import mask_landing_pending

    _until(qtbot, lambda: not mask_landing_pending(ctx, "A01"), "an edit was not re-measured", timeout=30000)
    qtbot.wait(300)                                     # the redraw the landing ends with
    editor.set_position(index)
    _shown(qtbot, editor, ("00h00m", "00h30m", "01h00m", "01h30m")[index])


@pytest.mark.parametrize("volume", [False, True], ids=["2d", "volume"])
def test_an_erase_says_what_left_the_tracks_once_and_only_of_that_erase(viewer_app, qtbot, tmp_path, volume):
    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, volume)
    editor = _editor(qtbot, ctx)
    driver = _Driver(qtbot, editor)
    _goto(qtbot, ctx, editor, PARENT_FRAME)
    driver.tool("Erase cell")
    driver.click(*_centre(editor, 2))
    first = editor.message_text()
    _goto(qtbot, ctx, editor, PARENT_FRAME)
    assert editor.tools().tool == "Erase cell"          # still armed from the first erase
    driver.click(*_centre(editor, 1))
    second = editor.message_text()

    assert ("from every plane" in first, "from every plane" in second) == (volume, volume)
    assert _without_planes(first) == PARENT
    assert _without_planes(second) == OTHER

    editor.tools().undo()
    assert "no parent" not in editor.message_text()
    editor.tools().redo()
    assert editor.message_text() == "Redone: erased cell 1. Cell 1 at 02h00m now has no parent and starts a track of its own."

    _goto(qtbot, ctx, editor, PARENT_FRAME)
    driver.tool("Cut")                                  # an edit of the tracks takes no cell out of them
    driver.click(*_centre(editor, 7))
    assert editor.message_text() == "Cut the link of cell 7."


def _without_planes(text: str) -> str:
    """*text* without the sentence a whole-volume erase adds about its planes."""
    import re

    return re.sub(r" Delete removes the cell from every plane \([^)]*\)\.", "", text)


def _redraw(qtbot, ctx, volume, before_saving=lambda: None):
    """Cell 1 of the first frame redrawn with the editor's *Redraw* tool, on acquisition plane 4 of a whole volume."""
    editor = _editor(qtbot, ctx)
    driver = _Driver(qtbot, editor)
    if volume:
        editor.z_bar().set_view(ZView("plane", 1))
        _until(qtbot, lambda: editor.z().plane == CUT[1] and editor.mask() is not None, "the plane was not drawn")
    driver.tool("Redraw")
    driver.click(*_centre(editor, 1))
    for x, y in _rect(6, 6, 16, 11):
        driver.click(x, y)
    before_saving()
    qtbot.keyClick(editor.canvas(), Qt.Key_Return)
    return editor


def _settle(qtbot, ctx):
    from review.features.tracking.controller import mask_landing_pending

    _until(qtbot, lambda: not mask_landing_pending(ctx, "A01"), "the edit was not re-measured", timeout=30000)
    qtbot.wait(500)


def test_a_redrawn_cell_of_a_volume_says_it_was_re_measured_after_it_was(viewer_app, qtbot, tmp_path):
    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, True)
    editor = _redraw(qtbot, ctx, True)
    saved = _toast(editor)
    assert saved == "Redrew cell 1."

    _settle(qtbot, ctx)
    assert _toast(editor) == f"{saved} Cell 1 reshaped on plane 4. Volume and Z extent re-measured."


def test_the_re_measure_is_said_alone_after_something_else_was_said(viewer_app, qtbot, tmp_path):
    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, True)
    editor = _redraw(qtbot, ctx, True)
    editor.tools().redo()
    assert _toast(editor) == "There is nothing to redo."

    _settle(qtbot, ctx)
    assert _toast(editor) == "Cell 1 reshaped on plane 4. Volume and Z extent re-measured."


@pytest.mark.parametrize("why", ["2d", "no-raw-images"])
def test_nothing_is_said_to_be_re_measured_that_was_not(viewer_app, qtbot, tmp_path, why):
    ctx, ds = _open_app(viewer_app, qtbot, tmp_path, why != "2d")
    away = (lambda: (ds.in_dir / "A01.zip").rename(ds.in_dir / "A01.away")) if why == "no-raw-images" else (lambda: None)
    editor = _redraw(qtbot, ctx, why != "2d", away)
    assert _toast(editor) == "Redrew cell 1."
    said, report = [], editor.report

    def heard(text, *args):
        said.extend([text] if text else [])               # an empty one shows no toast
        report(text, *args)

    editor.report = heard

    _settle(qtbot, ctx)
    assert said == []


def test_a_redraw_taken_back_before_it_was_measured_is_not_announced(viewer_app, qtbot, tmp_path):
    from review.features.tracking.controller import mask_landing_pending

    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, True)
    editor = _redraw(qtbot, ctx, True)
    assert mask_landing_pending(ctx, "A01")
    editor.tools().undo()

    _settle(qtbot, ctx)
    assert _toast(editor).startswith("Undone: ")

    editor.tools().redo()
    _settle(qtbot, ctx)
    assert _toast(editor) == "Redone: redrew cell 1. Cell 1 reshaped on plane 4. Volume and Z extent re-measured."


def _redraw_again(qtbot, editor, page, corners):
    """Cell 1 redrawn once more, on the volume's *page*, the Redraw tool still armed."""
    editor.z_bar().set_view(ZView("plane", page))
    _until(qtbot, lambda: editor.z().plane == CUT[page] and editor.mask() is not None, "the plane was not drawn")
    driver = _Driver(qtbot, editor)
    if editor.tools().tool != "Redraw":
        driver.tool("Redraw")
    driver.click(*_centre(editor, 1))
    for x, y in corners:
        driver.click(x, y)
    qtbot.keyClick(editor.canvas(), Qt.Key_Return)


@pytest.mark.parametrize("first_landed", [True, False], ids=["first-landed", "both-waiting"])
def test_undoing_a_second_redraw_never_announces_it(viewer_app, qtbot, tmp_path, monkeypatch, first_landed):
    import threading

    from review.features.tracking import _mask_projector

    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, True)
    release, prepare = threading.Event(), _mask_projector.prepare

    def held(*args):
        release.wait(30)
        return prepare(*args)

    if not first_landed:
        monkeypatch.setattr(_mask_projector, "prepare", held)
    editor = _redraw(qtbot, ctx, True)
    if first_landed:
        _settle(qtbot, ctx)
        monkeypatch.setattr(_mask_projector, "prepare", held)
    _redraw_again(qtbot, editor, 2, _rect(6, 6, 15, 12))
    editor.tools().undo()
    release.set()

    _settle(qtbot, ctx)
    first = "Cell 1 reshaped on plane 4. Volume and Z extent re-measured."
    assert _toast(editor) == ("Undone: redrew cell 1." if first_landed else first)


def test_a_replaced_dataset_leaves_nothing_to_announce(viewer_app, qtbot, tmp_path):
    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, True)
    editor = _redraw(qtbot, ctx, True)
    editor.tools().discard()

    _settle(qtbot, ctx)
    assert _toast(editor) == "Redrew cell 1."


def test_a_landing_says_nothing_once_the_editor_shows_another_well(viewer_app, qtbot, tmp_path, monkeypatch):
    from review.features.tracking.controller import mask_landing_pending

    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, True)
    editor = _redraw(qtbot, ctx, True)
    assert mask_landing_pending(ctx, "A01")
    landed = editor.tools().landed

    def moved_first(well):
        monkeypatch.setattr(editor, "well", "A02")        # as if the editor showed another well when the values arrived
        landed(well)
        monkeypatch.undo()

    monkeypatch.setattr(editor.tools(), "landed", moved_first)

    _settle(qtbot, ctx)
    assert _toast(editor) == "Redrew cell 1."


@pytest.mark.parametrize("volume", [False, True], ids=["2d", "volume"])
def test_a_merge_of_a_volume_says_the_kept_cell_was_re_measured(viewer_app, qtbot, tmp_path, volume):
    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, volume)
    editor = _editor(qtbot, ctx)
    driver = _Driver(qtbot, editor)
    driver.tool("Merge")
    driver.click(*_centre(editor, 2))
    driver.click(*_centre(editor, 1))
    qtbot.keyClick(editor.canvas(), Qt.Key_Return)
    saved = _toast(editor)
    assert saved.startswith("Merged cells 2, 1 into 2."), editor.message_text()

    _settle(qtbot, ctx)
    after = " Cell 2 merged. Volume and Z extent re-measured." if volume else ""
    assert _toast(editor) == saved + after
