"""Segmentation's tool row keeps each tool beside the scope that modifies it, at every width.

The row (``review/features/preview/panel_view.py``) is an ``OverflowRow``: what does not fit goes into its ⋯ menu.
Items used to leave one at a time from the end, so between about 540 and 680 px the ⋯ held *Crop scope* while
*Crop cells* stayed on the row — a crop that filters frames nobody could see were chosen, the very thing the panel's
comment says the readout exists to prevent. Each scope is added ``with_item=`` its tool now, so the two leave and
come back together; an armed tool in the ⋯ reads as ticked.

Driven through the panel's real builder in the minimal shell (CLAUDE.md §7.8 rule 3).
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def tools_row(qtbot):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.preview.panel_view import build_review_image_panel
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    build_review_image_panel(ctx, frame)
    window.show()
    return ctx, ctx.widgets.get("_review_image_tools_row")


def _pairs(ctx, row):
    """``(tool, its scope)`` for Delete and Crop: the scope is the item straight after its tool."""
    items = row.items()
    pairs = []
    for key in ("_review_image_delete_btn", "_review_image_crop_btn"):
        tool = ctx.widgets.get(key)
        pairs.append((tool, items[items.index(tool) + 1]))
    return pairs


def test_each_scope_is_hidden_exactly_when_its_tool_is(qtbot, tools_row):
    ctx, row = tools_row
    pairs = _pairs(ctx, row)
    assert [t.text() for t, _ in pairs] == ["Delete cell", "Crop cells"]
    parted, both_gone = [], set()
    for width in range(900, 150, -10):
        row.setFixedWidth(width)
        qtbot.wait(1)
        row.fit()
        for tool, scope in pairs:
            if tool.isHidden() != scope.isHidden():
                parted.append((width, tool.text(), "tool hidden" if tool.isHidden() else "tool shown",
                               "scope hidden" if scope.isHidden() else "scope shown"))
            if tool.isHidden():
                both_gone.add(tool.text())
    assert parted == [], f"a tool and its scope parted: {parted}"
    assert both_gone == {"Delete cell", "Crop cells"}, "the sweep never narrowed the row past both tools"


def test_an_armed_tool_in_the_menu_reads_as_ticked(qtbot, tools_row):
    ctx, row = tools_row
    crop = ctx.widgets.get("_review_image_crop_btn")
    row.setFixedWidth(200)
    qtbot.wait(1)
    row.fit()
    assert crop in row.hidden_items()
    crop.setChecked(True)                    # the mode armed (as its own toggle leaves it)
    row._fill_menu()
    entry = next(a for a in row.menu.actions() if a.text() == "Crop cells")
    assert (entry.isCheckable(), entry.isChecked()) == (True, True)
