"""The mask editor on a whole-volume run, driven by the real tools: a redraw and an undo on one plane, a new cell's label, what the
film and the editor read back, and a projection's outlines.

The dataset is ``tests/test_zstack_tracking_film.py``'s: ``tests/fixtures/tracked_dataset.py``'s volume variant holding acquisition planes
``CUT = (1, 3, 5, 7, 9)`` (pages 0 to 4). At timepoint index 0 nucleus 1 is a 5 x 5 box at rows 6 to 10, columns 6 to 10 on pages 0 to 2;
nucleus 2 at rows 22 to 26, columns 10 to 14 on pages 1 to 3; nuclei 7 and 8 on pages 2 to 4. So page 0 holds the label 1 alone, while the
largest label of the whole stack is 8: a label minted from page 0 alone (2) is one the stack holds on other pages, and one minted from
the whole stack (9) is not. Every test enters through the page's real builder and the editor's real tool buttons and canvas; what is
asserted is what reached the saved file, the effective stack, the film's frames and the editor's pixels.
"""
from __future__ import annotations

import json

import numpy as np
import pytest
from PySide6.QtCore import Qt

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")

from review.data import volume_mask  # noqa: E402
from review.domain.z_view import ZView  # noqa: E402
from review.features.tracking import editor_compute  # noqa: E402
from tests.fixtures.tracked_dataset import timepoint_token  # noqa: E402
from tests.test_tracking_editor import _press_correct, _shown  # noqa: E402
from tests.test_tracking_editor_tools import _draw, _rect  # noqa: E402
from tests.test_tracking_viewer import _focus  # noqa: E402
from tests.test_zstack_tracking_film import (  # noqa: E402
    CUT,
    _Driver,
    _mask_ref,
    _open_volume,
    _until,
    clean_memo,  # noqa: F401
    desk,  # noqa: F401
    show_the_two_overlapping_cells,
)

TP0 = timepoint_token(0)


def _stack(ctx):
    """``(labels, planes)``: the edited label stack of field 001 at timepoint index 0, read the way Segmentation reads it."""
    return volume_mask.edited_stack(ctx, _mask_ref(ctx, TP0), "A01", "001", TP0)


def _saved(ds) -> list[dict]:
    path = ds.out_dir / "tracks" / "A01_mask_corrections.json"
    return json.loads(path.read_text())["ops"] if path.exists() else []


def _editor_on_page(qtbot, tmp_path, page: int):
    """``(ctx, ds, editor, driver)``: the editor open on timepoint index 0 showing page *page* of the five."""
    ctx, ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    editor = _press_correct(ctx)
    _shown(qtbot, editor, TP0)
    before, _planes = _stack(ctx)
    editor.z_bar().set_view(ZView("plane", page))
    _until(qtbot, lambda: editor.z().plane == CUT[page] and editor.mask() is not None and np.array_equal(editor.mask(), before[page]),
           f"the editor does not show page {page} (acquisition plane {CUT[page]}) of the saved stack")
    return ctx, ds, editor, _Driver(qtbot, editor)


def _the_one_saved(ds, editor) -> dict:
    """The single operation the editor saved, or an ``AssertionError`` that says how many and what the editor said (a refused edit
    saves none; a bare unpack of it is a ``ValueError`` that names neither)."""
    ops = _saved(ds)
    assert len(ops) == 1, f"{len(ops)} operations saved ({ops!r}); the editor said {editor.message_text()!r}"
    return ops[0]


def _redraw_cell_1(driver, editor) -> None:
    """Redraw cell 1 (clicked at its centre, row 8, column 8) as the 4 x 2 rectangle at rows 6 to 8, columns 6 to 10, and confirm."""
    driver.tool("Redraw")
    driver.click(8.5, 8.5)
    for x, y in _rect(6, 6, 10, 8):
        driver.click(x, y)
    driver.qtbot.keyClick(editor.canvas(), Qt.Key_Return)


def test_a_redraw_on_a_volume_is_saved_for_the_plane_on_show_and_changes_that_plane_only(qtbot, tmp_path):
    ctx, ds, editor, driver = _editor_on_page(qtbot, tmp_path, 1)               # acquisition plane 3
    before, planes = _stack(ctx)
    assert planes == CUT and (before[1] == 1).sum() == 25
    _redraw_cell_1(driver, editor)
    op = _the_one_saved(ds, editor)
    assert (op["op"], op["label"], op["plane_index"]) == ("redraw", 1, 3), f"saved {op!r}; the editor said {editor.message_text()!r}"
    after, _planes = _stack(ctx)
    changed = [p for p in range(after.shape[0]) if not np.array_equal(after[p], before[p])]
    assert changed == [1] and (after[1] == 1).sum() == 8                         # that plane's cell is the 4 x 2 rectangle; the others are as they were
    assert (after[0] == 1).sum() == (after[2] == 1).sum() == 25


def test_undoing_a_plane_edit_restores_the_stack_and_the_file(qtbot, tmp_path):
    ctx, ds, editor, driver = _editor_on_page(qtbot, tmp_path, 1)
    before, _planes = _stack(ctx)
    _redraw_cell_1(driver, editor)
    assert len(_saved(ds)) == 1 and not np.array_equal(_stack(ctx)[0], before), "the redraw did not change the stack"
    assert editor.tools().undo()
    assert _saved(ds) == []
    assert np.array_equal(_stack(ctx)[0], before)
    _until(qtbot, lambda: np.array_equal(editor.mask(), before[1]), "the editor still shows the undone redraw")


def test_a_new_cell_is_labelled_beyond_every_label_of_the_stack_not_only_of_the_plane_shown(qtbot, tmp_path):
    ctx, ds, editor, driver = _editor_on_page(qtbot, tmp_path, 0)               # page 0 holds the label 1 alone
    before, _planes = _stack(ctx)
    assert set(np.unique(before[0])) == {0, 1} and before.max() == 8             # the fixture's premise: the other labels live on other planes
    _draw(driver, _rect(50, 50, 58, 54))
    qtbot.keyClick(editor.canvas(), Qt.Key_Return)
    op = _the_one_saved(ds, editor)
    assert (op["op"], op["plane_index"], op["label"]) == ("add", CUT[0], 9), f"saved {op!r}"
    after, _planes = _stack(ctx)
    assert (after[0] == 9).sum() == 8 * 4 and not (after[1:] == 9).any()


def test_the_film_and_the_editor_both_show_a_saved_edit(qtbot, tmp_path):
    ctx, ds, editor, driver = _editor_on_page(qtbot, tmp_path, 1)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)                             # track 1: nucleus 1 through the whole movie
    assert viewer.z_bar().view() == ZView("plane", 1)
    assert (viewer._loaded[0].mask_crop == 1).sum() == 25
    _redraw_cell_1(driver, editor)
    assert len(_saved(ds)) == 1, f"not saved: {editor.message_text()!r}"
    _until(qtbot, lambda: editor.mask() is not None and (editor.mask() == 1).sum() == 8, "the editor does not show the saved redraw")
    _until(qtbot, lambda: viewer.loaded_count() == 12 and (viewer._loaded[0].mask_crop == 1).sum() == 8,
           "the film does not show the saved redraw")
    assert (viewer._loaded[1].mask_crop == 1).sum() == 25                        # the next timepoint, edited by nobody


def test_a_projection_is_outlined_in_the_editor_on_the_look_only_dash(qtbot, tmp_path):
    from ui.dash_mask import look_only_dash_mask

    ctx, _ds, editor, _driver = _editor_on_page(qtbot, tmp_path, 1)
    before, _planes = _stack(ctx)
    editor.z_bar().set_view(ZView("max"))
    _until(qtbot, lambda: editor.projection() and np.array_equal(editor.mask(), before.max(axis=0)), "the editor does not show the max projection")
    height, width = before.shape[1:]
    solid = editor_compute.footprint_rgba(before, {}, lambda state: "#FFFFFF", np.ones((height, width), dtype=bool))[..., 3] > 0
    dash = look_only_dash_mask(height, width)
    drawn = np.array([[editor.outline_ink_at(r, c) is not None for c in range(width)] for r in range(height)])
    assert solid.any() and (solid & ~dash).any()                                 # the premise: the dash leaves out part of the footprint outline
    assert np.array_equal(drawn, solid & dash)                                   # drawn on exactly the dash, over exactly the footprints


def test_the_projection_outlines_a_cell_whole_whatever_cell_lies_over_it(qtbot, tmp_path, monkeypatch):
    """Two cells overlap in the max projection (``tests/test_zstack_tracking_film.py``'s: label 3 on rows 18 to 22, columns 10 to 14 of pages 0
    to 2, label 8, the higher, on rows 20 to 24, columns 12 to 16 of page 3). The editor draws each one's whole 5 x 5 footprint, on the
    look-only dash: the outline pixels are the two squares' perimeters, written out by hand, and not the 16 pixels of label 3 that the
    max projection leaves visible (whose outline has no pixel on rows 20 to 22 of column 14 or on row 22 of columns 12 to 14)."""
    from ui.dash_mask import look_only_dash_mask

    ctx, _ds = _open_volume(qtbot, tmp_path)
    show_the_two_overlapping_cells(ctx, monkeypatch)
    editor = _press_correct(ctx)
    _shown(qtbot, editor, TP0)
    editor.z_bar().set_view(ZView("max"))
    _until(qtbot, lambda: editor.projection() and editor.mask() is not None and set(np.unique(editor.mask())) == {0, 3, 8},
           "the editor does not show the max projection of the two cells")
    shape = editor.mask().shape
    lower_only = np.zeros(shape, dtype=bool)
    lower_only[18:23, 10:15] = True
    lower_only[19:22, 11:14] = False                              # the lower cell's own perimeter, by hand: 16 pixels
    upper_only = np.zeros(shape, dtype=bool)
    upper_only[20:25, 12:17] = True
    upper_only[21:24, 13:16] = False                              # the upper cell's: 16 pixels
    expected = (lower_only | upper_only) & look_only_dash_mask(*shape)
    assert lower_only.sum() == 16 and upper_only.sum() == 16
    assert expected[22, 13] and not (upper_only[22, 13])          # the premise: a pixel of the lower cell's perimeter that the upper cell covers
    drawn = np.array([[editor.outline_ink_at(r, c) is not None for c in range(shape[1])] for r in range(shape[0])])
    assert np.array_equal(drawn, expected), (f"{int((drawn & ~expected).sum())} outline pixels drawn that are no cell's footprint, "
                                             f"{int((expected & ~drawn).sum())} of the footprints' outlines missing")


def test_erasing_a_cell_on_a_volume_says_it_leaves_every_plane_in_segmentations_words(qtbot, tmp_path):
    ctx, ds, editor, driver = _editor_on_page(qtbot, tmp_path, 1)
    before, _planes = _stack(ctx)
    assert [p for p in range(5) if (before[p] == 1).any()] == [0, 1, 2]            # cell 1: acquisition planes 1, 3 and 5, numbered 2 to 6
    driver.tool("Erase cell")
    driver.click(8.5, 8.5)
    op = _the_one_saved(ds, editor)
    assert (op["op"], op["label"]) == ("delete", 1) and "plane_index" not in op     # the whole cell, on no plane
    assert editor.message_text() == "Erased cell 1. Delete removes the cell from every plane (2 to 6). Cell 1 at 00h30m now has no parent and starts a track of its own."     # the editor's own report follows
    assert volume_mask.delete_note(ctx, _mask_ref(ctx, TP0), 1).strip() in editor.message_text()      # Segmentation's own sentence
    after, _planes = _stack(ctx)
    assert not (after == 1).any()                                                  # and it did: no plane holds the cell
    assert editor.tools().undo()
    assert editor.message_text().startswith("Undone: erased cell 1.") and "Delete removes" not in editor.message_text()                       # the note is not part of the edit's own words
