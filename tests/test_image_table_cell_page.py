"""One cell of the Image Table is changed from a page a user can see.

A cell's own Well / Channel / Timepoint / FOV used to be reachable only by
right-clicking the cell — the application's one context menu, which nobody
finds by looking and phone layout cannot open. The action strip's **Cell** row
opens the same choice as a page of the inspector; the right-click is a shortcut
to that page with the cell chosen.

Through the real Image Table (``image_table_app``): the page is opened by its
row, a value is chosen in it, and what is asserted is the render-model cell the
renderer reads — and that the table was re-rendered.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def _table(app):
    from review.features.image_browser.image_table import controller as C

    ctx = app._ctx
    assert app._notebook.setCurrentByName("Image Browser")
    C.image_table_apply_preset(ctx, "channel", "timepoint")
    cells = ctx.runtime.image_table.cells
    assert cells and len(cells[0]) >= 1
    return ctx, cells


def _widgets(ctx):
    """The open page's choices by spec id, found on the page's own binder."""
    binder = ctx.widgets.get("_image_table_cell_binder")
    return {sid: binder.widget(sid) for sid in ("cell_row", "cell_col", "cell_well", "cell_chan", "cell_tp", "cell_fov")}


@pytest.mark.qt
def test_the_cell_row_opens_a_page_and_a_choice_reaches_that_cell_only(image_table_app, monkeypatch):
    from review.core import inspector_service as svc
    from review.features.image_browser.image_table import grid_ops as G

    ctx, cells = _table(image_table_app)
    generated = []
    monkeypatch.setattr(G, "image_table_generate", lambda c: generated.append(c))
    button = ctx.widgets.get("_image_table_cell_btn")
    assert button.text() == "Cell ›"
    button.click()
    w = _widgets(ctx)                                    # the page is built when its row is pressed
    assert svc.is_open(ctx) and svc.inspector(ctx).isAncestorOf(w["cell_row"])
    assert svc.inspector(ctx).currentTab() == "data"
    assert w["cell_row"].count() == len(cells) and w["cell_col"].count() == len(cells[0])

    # Choose the last cell of the first row, and give it another well.
    r, c = 0, len(cells[0]) - 1
    w["cell_col"].setCurrentIndex(c)
    wells = _widgets(ctx)["cell_well"]
    assert wells.currentText() == cells[r][c]["well"]
    other = next(wells.itemText(i) for i in range(wells.count())
                 if wells.itemText(i) != cells[r][c]["well"])
    before = [[dict(cell) for cell in row] for row in cells]
    wells.setCurrentIndex(wells.findText(other))

    assert cells[r][c]["well"] == other
    assert generated == [ctx], "the table was not re-rendered once for the one change"
    changed = [(i, j) for i, row in enumerate(cells) for j, cell in enumerate(row)
               if cell != before[i][j]]
    assert changed == [(r, c)], f"cells other than the chosen one changed: {changed}"
    # Choosing what the cell already shows writes and renders nothing.
    assert G.set_cell_value(ctx, r, c, "well", other) is False
    assert generated == [ctx]


@pytest.mark.qt
def test_a_right_click_on_a_cell_is_a_shortcut_to_the_page_on_that_cell(image_table_app):
    from review.core import inspector_service as svc
    from review.features.image_browser.image_table import controller as C

    ctx, cells = _table(image_table_app)
    selection = ctx.widgets.get("_image_table_cell_selection")
    r, c = len(cells) - 1, len(cells[0]) - 1
    C._open_cell_page(ctx, r, c)
    w = _widgets(ctx)
    assert svc.inspector(ctx).isAncestorOf(w["cell_row"])
    assert (w["cell_row"].currentText(), w["cell_col"].currentText()) == (str(r + 1), str(c + 1))
    assert w["cell_chan"].currentText() == str(cells[r][c]["chan"])
    # A second right-click, on another cell, moves the page rather than closing it.
    C._open_cell_page(ctx, 0, 0)
    w = _widgets(ctx)
    assert svc.inspector(ctx).isAncestorOf(w["cell_row"]) and (w["cell_row"].currentText(), w["cell_col"].currentText()) == ("1", "1")
    # A cell that is not there opens nothing and moves nothing.
    C._open_cell_page(ctx, 99, 99)
    assert (selection.r, selection.c) == (0, 0)


@pytest.mark.qt
def test_a_cell_with_no_value_for_a_dimension_shows_none_never_the_previous_cells(image_table_app):
    """Section 7: degraded output must never look like good output. A list that kept the entry shown for the cell before
    would say a cell holds a value it does not; the old page showed it empty."""
    from review.features.image_browser.image_table import controller as C

    ctx, cells = _table(image_table_app)
    if len(cells) * len(cells[0]) < 2:
        pytest.skip("premise: the table has a second cell")
    last = (len(cells) - 1, len(cells[0]) - 1)
    C._open_cell_page(ctx, *last)
    fov = _widgets(ctx)["cell_fov"]
    assert fov.currentIndex() >= 0 and fov.currentText() == str(cells[last[0]][last[1]]["fov"])
    cells[0][0]["fov"] = ""                                   # this cell holds no field of view
    C._open_cell_page(ctx, 0, 0)
    fov = _widgets(ctx)["cell_fov"]
    assert fov.currentIndex() == -1 and fov.currentText() == ""
