"""Rows U2 to U6: the editor's tools, driven by real mouse and key events on the real view.

The page is J13's tracked dataset (``tests/fixtures/tracked_dataset.py``) in field 001, opened through the page's real
*Correct tracks* menu. Every click is placed by the *test*: a scene point (pixel-edge units, which is what a polygon vertex
is) is turned into a viewport position with ``mapFromScene`` and clicked with ``qtbot.mouseClick`` on the canvas's viewport,
so the view's own ``mapToScene`` and snapping are what is under test, never a call into them. What is asserted is what leaves
the editor: the operation that reaches the file (read back from disk) and the pixels of the effective mask.

The script (nuclei are 5 x 5 squares of their own label, centre ``(row, col)``): 1 at ``(8, 8 + 2i)`` for every index ``i``;
2 at ``(24, 12)`` for ``i`` 0 to 3, dividing into 3 at ``(20, 12)`` (``i`` 4 to 7) and 4 at ``(30, 12)`` (``i`` 4 to 11);
3 divides into 5 at ``(17, 12)`` and 6 at ``(23, 12)`` (``i`` 8 to 11); 7 at ``(40 - 7i, 40)`` and 8 at ``(44, 24)``.
Index ``i`` is ``i`` half hours: ``00h00m``, ``00h30m``, ...
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt

from tests.test_tracking_editor import _press_correct, _shown
from tests.test_tracking_viewer import _open

pytest.importorskip("tifffile")

TP = {i: f"{i // 2:02d}h{(i % 2) * 30:02d}m" for i in range(12)}


@pytest.fixture(autouse=True)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield
    track_store.clear_memo()


@pytest.fixture(autouse=True)
def desk():
    from core import phone_layout

    phone_layout.set_on(False)
    yield
    phone_layout.set_on(False)


class Page:
    """The editor open on a frame, and the ways a person drives it."""

    def __init__(self, qtbot, tmp_path, **kwargs) -> None:
        self.qtbot = qtbot
        self.ctx, _st, self.ds = _open(qtbot, tmp_path, **kwargs)
        self.editor = _press_correct(self.ctx)
        _shown(qtbot, self.editor, TP[0])
        self.tools = self.editor.tools()
        self.canvas = self.editor.canvas()

    # where
    def goto(self, index: int) -> None:
        self.editor.set_position(index)
        _shown(self.qtbot, self.editor, TP[index])

    def settle(self, index: int) -> None:
        """Wait for the editor to have redrawn frame *index* after a write."""
        self.qtbot.waitUntil(lambda: self.editor.shown_timepoint() == TP[index] and self.editor.mask() is not None,
                             timeout=10000)

    # the mouse
    def at(self, x: float, y: float):
        return self.canvas.mapFromScene(QPointF(x, y))

    def click(self, x: float, y: float) -> None:
        self.qtbot.mouseClick(self.canvas.viewport(), Qt.LeftButton, pos=self.at(x, y))

    def double_click(self, x: float, y: float) -> None:
        self.qtbot.mouseDClick(self.canvas.viewport(), Qt.LeftButton, pos=self.at(x, y))

    def cell(self, row: int, col: int) -> None:
        """Click the centre of the pixel at ``(row, col)``."""
        self.click(col + 0.5, row + 0.5)

    def key(self, key, modifier=Qt.NoModifier) -> None:
        self.qtbot.keyClick(self.canvas, key, modifier)

    def tool(self, name: str) -> None:
        self.qtbot.mouseClick(self.tools.button(name), Qt.LeftButton)

    # what was saved
    def mask_ops(self) -> list[dict]:
        path = self.ds.out_dir / "tracks" / "A01_mask_corrections.json"
        return json.loads(path.read_text(encoding="utf-8"))["ops"] if path.exists() else []

    def track_ops(self) -> list[dict]:
        path = self.ds.out_dir / "tracks" / "A01_edits.json"
        return json.loads(path.read_text(encoding="utf-8"))["ops"] if path.exists() else []

    def effective(self, index: int) -> np.ndarray:
        from review.features.tracking import controller

        return controller.frame_mask(self.ctx, "A01", "001", TP[index])


@pytest.fixture
def page(qtbot, tmp_path):
    return Page(qtbot, tmp_path)


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _draw(page, corners):
    page.tool("Draw")
    for x, y in corners:
        page.click(x, y)


# ── the toolbar ──────────────────────────────────────────────────────────────────────────────────────────────


def test_the_toolbar_names_the_seven_tools_with_their_keys_and_arms_one_at_a_time(page):
    names = ["Draw", "Redraw", "Erase cell", "Merge", "Link", "Cut", "Remove from tracks"]
    keys = ["D", "R", "E", "M", "L", "C", "X"]
    for name, key in zip(names, keys):
        button = page.tools.button(name)
        assert button.accessibleName() == name and button.text() == f"{name} ({key})" and button.isEnabled()
    page.tool("Draw")
    assert page.tools.tool == "Draw" and page.tools.button("Draw").isChecked()
    page.tool("Cut")
    assert page.tools.tool == "Cut" and not page.tools.button("Draw").isChecked()
    page.key(Qt.Key_M)                                             # a tool's key arms it as well
    assert page.tools.tool == "Merge" and not page.tools.button("Cut").isChecked()
    page.key(Qt.Key_M)                                             # and pressed again disarms it
    assert page.tools.tool is None


# ── U2: Draw ────────────────────────────────────────────────────────────────────────────────────────────────


def test_draw_saves_an_add_whose_vertices_and_pixels_are_the_ones_clicked(page):
    from review.features.tracking import controller

    page.goto(5)                                                   # 02h30m: labels 1, 3, 4, 7, 8 are in the frame
    _draw(page, _rect(30, 30, 38, 34))                             # 8 wide and 4 tall: x and y cannot be swapped unseen
    assert page.tools.vertices() == [[30, 30], [38, 30], [38, 34], [30, 34]]
    page.key(Qt.Key_Return)
    (op,) = page.mask_ops()
    assert (op["op"], op["fov"], op["timepoint"], op["source"]) == ("add", "001", TP[5], "all-well")
    assert op["polygon"] == [[30, 30], [38, 30], [38, 34], [30, 34]]
    assert op["label"] == 9                                        # the original frame's largest label (8) plus one
    assert op["frames"] == controller.frame_stamp(page.ctx, "A01", "001", TP[5])
    expected = np.zeros((64, 64), dtype=bool)
    expected[30:34, 30:38] = True                                  # rows are y, columns are x
    assert np.array_equal(page.effective(5) == 9, expected)
    page.settle(5)
    page.qtbot.waitUntil(lambda: 9 in page.editor.cell_states(), timeout=10000)
    assert page.editor.cell_states()[9] == "no_parent_no_daughter"  # D3/D4: a new cell starts unlinked
    assert page.tools.vertices() == [] and "Added cell 9" in page.editor.message_text()


def test_the_pixels_a_polygon_would_take_are_previewed_before_it_is_closed(page):
    page.goto(5)
    _draw(page, _rect(20, 40, 24, 44))                             # cell 8 holds rows 42-46, columns 22-26
    covered = page.tools.preview_pixels()
    assert covered is not None and int(covered.sum()) == 16
    assert int((covered & (page.editor.mask() == 8)).sum()) == 4   # rows 42-43, columns 22-23
    assert "covers 16 pixels" in page.editor.message_text() and "4 of cell 8" in page.editor.message_text()
    assert page.mask_ops() == []                                   # a preview is no write
    page.key(Qt.Key_Return)
    assert int((page.effective(5) == 8).sum()) == 21               # 25 - 4: the polygon is on top (D2)


def test_a_cell_the_polygon_empties_is_named_before_and_after_saving(page):
    page.goto(5)
    _draw(page, _rect(20, 40, 30, 50))                             # covers all of cell 8 (rows 42-46, columns 22-26)
    assert "Cell 8 would be left with no pixels and removed" in page.editor.message_text()
    page.key(Qt.Key_Return)
    assert 8 not in set(np.unique(page.effective(5)).tolist())
    assert "Cell 8 was removed" in page.editor.message_text()


@pytest.mark.parametrize("how", ["enter", "double-click", "first-vertex"])
def test_a_polygon_closes_on_enter_a_double_click_or_a_click_on_its_first_vertex(page, how):
    page.goto(5)
    page.tool("Draw")
    for x, y in ((30, 30), (38, 30), (38, 34)):
        page.click(x, y)
    if how == "enter":
        page.click(30, 34)
        page.key(Qt.Key_Return)
    elif how == "double-click":
        page.double_click(30, 34)                                  # its first click places the vertex, the second closes
    else:
        page.click(30, 34)
        page.click(30, 30)                                         # the first vertex closes without adding a point
    (op,) = page.mask_ops()
    assert op["polygon"] == [[30, 30], [38, 30], [38, 34], [30, 34]]


def test_backspace_removes_the_last_vertex_and_escape_cancels(page):
    page.goto(5)
    page.tool("Draw")
    for x, y in ((30, 30), (38, 30), (38, 34), (30, 34), (50, 10)):
        page.click(x, y)
    page.key(Qt.Key_Backspace)
    assert page.tools.vertices() == [[30, 30], [38, 30], [38, 34], [30, 34]]
    page.key(Qt.Key_Return)
    assert page.mask_ops()[0]["polygon"] == [[30, 30], [38, 30], [38, 34], [30, 34]]
    page.settle(5)
    page.tool("Draw")
    for x, y in ((10, 50), (14, 50), (14, 54)):
        page.click(x, y)
    page.key(Qt.Key_Escape)
    assert page.tools.vertices() == [] and page.tools.preview_pixels() is None
    assert len(page.mask_ops()) == 1                               # nothing more was saved


def test_a_click_off_the_picture_is_no_vertex_and_a_step_to_another_frame_drops_the_polygon(page):
    page.goto(5)
    page.tool("Draw")
    page.click(30, 30)
    page.click(-20, 30)                                            # well outside the 64 x 64 frame
    assert page.tools.vertices() == [[30, 30]]
    page.key(Qt.Key_Right)
    _shown(page.qtbot, page.editor, TP[6])
    assert page.tools.vertices() == [] and page.mask_ops() == []


# ── U5: every operation is previewed, and a refusal writes nothing ───────────────────────────────────────────


def test_a_shape_that_covers_no_pixel_is_refused_with_its_reason_and_nothing_is_written(page):
    page.goto(5)
    _draw(page, [(30, 30), (32, 30), (34, 30)])                    # three points on one line enclose nothing
    page.key(Qt.Key_Return)
    assert page.editor.message_text() == "Not saved: The shape covers no pixel of this frame."
    assert page.mask_ops() == []
    assert page.tools.vertices() == [[30, 30], [32, 30], [34, 30]]  # kept, so one can be moved with Backspace
    assert not page.tools.button("Undo").isEnabled()


def test_a_link_to_a_parent_in_the_same_frame_is_refused_with_its_reason(page):
    page.goto(8)                                                   # cells 5 (17, 12) and 6 (23, 12) are both here
    page.tool("Link")
    page.cell(17, 12)
    assert "Cell 5 at 04h00m is the child" in page.editor.message_text()
    page.cell(23, 12)
    assert page.editor.message_text() == "Not saved: The parent is not at an earlier timepoint than the child."
    assert page.track_ops() == []


# ── U3: Redraw, Erase cell, Merge ───────────────────────────────────────────────────────────────────────────


def test_redraw_picks_a_cell_then_saves_its_new_edge_under_the_same_label(page):
    page.tool("Redraw")
    page.cell(8, 8)                                                # cell 1: rows 6-10, columns 6-10
    assert page.tools.picked() == [1] and page.tools.vertices() == []
    for x, y in _rect(6, 6, 12, 10):
        page.click(x, y)
    page.key(Qt.Key_Return)
    (op,) = page.mask_ops()
    assert (op["op"], op["label"], op["polygon"]) == ("redraw", 1, [[6, 6], [12, 6], [12, 10], [6, 10]])
    expected = np.zeros((64, 64), dtype=bool)
    expected[6:10, 6:12] = True
    assert np.array_equal(page.effective(0) == 1, expected)        # row 10 is no longer the cell's
    page.settle(0)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(1) == "linked", timeout=10000)  # same label, links stay


def test_erase_cell_saves_a_mask_delete_and_the_cell_leaves_the_picture(page):
    page.tool("Erase cell")
    page.cell(24, 12)                                              # cell 2
    (op,) = page.mask_ops()
    assert (op["op"], op["label"], op["timepoint"], op["fov"]) == ("delete", 2, TP[0], "001")
    assert 2 not in set(np.unique(page.effective(0)).tolist())
    page.settle(0)
    page.qtbot.waitUntil(lambda: 2 not in page.editor.cell_states(), timeout=10000)
    assert page.track_ops() == []                                  # Erase is a mask edit, not a track edit


@pytest.mark.parametrize("confirm", ["button", "enter"])
def test_merge_waits_for_its_confirmation_and_the_first_cell_picked_keeps_its_label_and_links(page, confirm):
    page.goto(4)                                                   # 02h00m: 3 at (20, 12) and 4 at (30, 12), daughters of 2
    page.tool("Merge")
    page.cell(20, 12)
    assert not page.tools.confirm_button().isEnabled()             # one cell is not a merge
    page.key(Qt.Key_Return)
    assert page.mask_ops() == [] and "two or more" in page.editor.message_text()
    page.cell(30, 12)
    assert page.tools.picked() == [3, 4] and page.mask_ops() == []  # picked, not yet merged
    assert page.tools.confirm_button().isVisibleTo(page.editor) and page.tools.confirm_button().isEnabled()
    if confirm == "button":
        page.qtbot.mouseClick(page.tools.confirm_button(), Qt.LeftButton)
    else:
        page.key(Qt.Key_Return)
    (op,) = page.mask_ops()
    assert (op["op"], op["labels"], op["into"]) == ("merge", [3, 4], 3)
    labels = set(np.unique(page.effective(4)).tolist())
    assert 3 in labels and 4 not in labels
    assert int((page.effective(4) == 3).sum()) == 50
    page.settle(4)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(3) == "linked", timeout=10000)  # `into` keeps its links


def test_clicking_a_picked_cell_again_drops_it_from_a_merge(page):
    page.goto(4)
    page.tool("Merge")
    page.cell(20, 12)
    page.cell(30, 12)
    page.cell(20, 12)
    assert page.tools.picked() == [4]


# ── U4: Link, Cut, Remove from tracks ───────────────────────────────────────────────────────────────────────


def test_cut_saves_a_track_cut_and_the_cell_then_has_no_parent(page):
    page.goto(8)
    page.tool("Cut")
    page.cell(17, 12)                                              # cell 5, a daughter of 3
    (op,) = page.track_ops()
    assert (op["op"], op["cell"], op["source"]) == ("cut", ["001", TP[8], 5], "all-well")
    assert set(op["frames"]) == {TP[8]} and page.mask_ops() == []
    page.settle(8)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(5) == "no_parent", timeout=10000)


def test_link_picks_a_child_then_a_parent_on_an_earlier_frame_and_restores_the_link(page):
    page.goto(8)
    page.tool("Cut")
    page.cell(17, 12)
    page.settle(8)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(5) == "no_parent", timeout=10000)
    page.tool("Link")
    page.cell(17, 12)                                              # the child, cell 5 at 04h00m
    assert page.tools.link_child == ("001", TP[8], 5)
    page.key(Qt.Key_Left)                                          # step to 03h30m, where 3 lives
    _shown(page.qtbot, page.editor, TP[7])
    assert page.tools.link_child == ("001", TP[8], 5)              # the child is still chosen on another frame
    assert len(page.track_ops()) == 1
    page.cell(20, 12)                                              # its parent, cell 3
    _cut, link = page.track_ops()
    assert (link["op"], link["parent"], link["child"]) == ("link", ["001", TP[7], 3], ["001", TP[8], 5])
    assert set(link["frames"]) == {TP[7], TP[8]}
    page.settle(7)
    page.goto(8)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(5) == "linked", timeout=10000)


def test_remove_from_tracks_saves_a_track_delete_and_leaves_the_pixels(page):
    page.goto(2)
    page.tool("Remove from tracks")
    page.cell(24, 12)                                              # cell 2
    (op,) = page.track_ops()
    assert (op["op"], op["cell"]) == ("delete", ["001", TP[2], 2])
    assert page.mask_ops() == []
    assert int((page.effective(2) == 2).sum()) == 25               # a track delete is not an erase: the pixels stay
    page.settle(2)
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(2) == "no_parent_no_daughter", timeout=10000)


# ── U6: Undo and Redo ───────────────────────────────────────────────────────────────────────────────────────


def test_undo_withdraws_the_operations_by_id_and_redo_writes_the_same_ones_back(page):
    page.goto(5)
    assert not page.tools.button("Undo").isEnabled() and not page.tools.button("Redo").isEnabled()
    _draw(page, _rect(30, 30, 38, 34))
    page.key(Qt.Key_Return)
    (saved,) = page.mask_ops()
    page.settle(5)
    assert page.tools.button("Undo").isEnabled() and not page.tools.button("Redo").isEnabled()
    page.key(Qt.Key_Z, Qt.ControlModifier)
    assert page.mask_ops() == [] and 9 not in set(np.unique(page.effective(5)).tolist())
    assert page.tools.button("Redo").isEnabled() and not page.tools.button("Undo").isEnabled()
    page.key(Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
    (again,) = page.mask_ops()
    assert again["id"] == saved["id"] and again["label"] == 9 and again["polygon"] == saved["polygon"]
    assert int((page.effective(5) == 9).sum()) == 32


def test_undo_takes_back_the_last_edit_of_either_kind_in_order_and_a_new_edit_ends_redo(page):
    page.goto(8)
    page.tool("Cut")
    page.cell(17, 12)                                              # a track edit
    page.settle(8)
    page.tool("Erase cell")
    page.cell(23, 12)                                              # then a mask edit (cell 6)
    assert len(page.track_ops()) == 1 and len(page.mask_ops()) == 1
    page.settle(8)
    page.qtbot.mouseClick(page.tools.button("Undo"), Qt.LeftButton)
    assert page.mask_ops() == [] and len(page.track_ops()) == 1    # the erase first
    page.qtbot.mouseClick(page.tools.button("Undo"), Qt.LeftButton)
    assert page.track_ops() == []                                  # then the cut
    assert not page.tools.button("Undo").isEnabled() and page.tools.button("Redo").isEnabled()
    page.settle(8)
    page.tool("Cut")
    page.cell(17, 12)                                              # a fresh edit
    assert len(page.track_ops()) == 1 and not page.tools.button("Redo").isEnabled()


# ── D11: no raw frames, no mask tools ───────────────────────────────────────────────────────────────────────


def test_without_the_raw_images_the_mask_tools_are_disabled_with_the_reason_and_the_track_tools_still_work(qtbot, tmp_path):
    ctx, _st, ds = _open(qtbot, tmp_path)
    (ds.in_dir / "A01.zip").unlink()
    editor = _press_correct(ctx)
    _shown(qtbot, editor, TP[0])
    tools = editor.tools()
    reason = f"Drawing and erasing cells needs the raw images: A01.zip is not in {ds.in_dir}."
    for name in ("Draw", "Redraw", "Erase cell", "Merge"):
        assert not tools.button(name).isEnabled() and tools.button(name).toolTip() == reason
    for name in ("Link", "Cut", "Remove from tracks"):
        assert tools.button(name).isEnabled()
    assert reason in editor.note_text()
    qtbot.keyClick(editor.canvas(), Qt.Key_D)                      # its key does not arm it
    assert tools.tool is None and editor.message_text() == reason
    editor.set_position(8)
    _shown(qtbot, editor, TP[8])
    qtbot.mouseClick(tools.button("Cut"), Qt.LeftButton)
    pos = editor.canvas().mapFromScene(QPointF(12.5, 17.5))
    qtbot.mouseClick(editor.canvas().viewport(), Qt.LeftButton, pos=pos)
    path = ds.out_dir / "tracks" / "A01_edits.json"
    assert json.loads(path.read_text(encoding="utf-8"))["ops"][0]["cell"] == ["001", TP[8], 5]


def test_a_label_freed_by_undo_is_not_given_to_the_next_cell_a_saved_link_named_it(page):
    """F1: draw (label 9), save a link to 9, Undo the add, draw another cell. The second cell must not be 9, or the link
    written for the first would attach to it (D3: relinking is manual only)."""
    from review.features.tracking import controller, editor_tools_compute as tc

    page.goto(5)
    _draw(page, _rect(30, 30, 38, 34))
    page.key(Qt.Key_Return)
    (first,) = page.mask_ops()
    assert first["label"] == 9
    page.settle(5)
    stamps = {**controller.frame_stamp(page.ctx, "A01", "001", TP[4]), **controller.frame_stamp(page.ctx, "A01", "001", TP[5])}
    link = tc.track_op("link", stamps, tc.new_id(), parent=["001", TP[4], 1], child=["001", TP[5], 9])
    controller.apply_track_ops(page.ctx, "A01", [link])
    assert [op["op"] for op in page.track_ops()] == ["link"]
    page.key(Qt.Key_Z, Qt.ControlModifier)                         # the add is the editor's last edit: Undo withdraws it
    assert page.mask_ops() == []
    page.settle(5)
    for x, y in _rect(44, 10, 52, 16):                             # Draw is still armed: clicking its button again would disarm it
        page.click(x, y)
    page.key(Qt.Key_Return)
    (second,) = page.mask_ops()
    assert second["label"] == 10                                   # 9 was named by the link and by the withdrawn add
    page.settle(5)
    page.qtbot.waitUntil(lambda: 10 in page.editor.cell_states(), timeout=10000)
    assert page.editor.cell_states()[10] == "no_parent_no_daughter"  # the new cell is not linked
