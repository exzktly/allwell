"""Saved Cells' row commands are specs (``review/features/saved_cells/controls.py``), pressed through the real page:
each is offered only while a row of its table is selected and says what to select when it is not, and the two toggles
show the selected set's own state.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from tests.test_saved_cells_page import _CELLS, _page, ctx  # noqa: E402,F401


def test_with_nothing_saved_every_row_command_is_greyed_and_says_what_to_select(ctx):  # noqa: F811
    from review.features.saved_cells.controls import NO_GATE, NO_SET

    page = _page(ctx)
    for widget in (page.view_set, page.highlight, page.exclude, page.name, page.delete):
        assert not widget.isEnabled() and widget.toolTip().endswith(NO_SET)
    assert not page.view_gate.isEnabled() and page.view_gate.toolTip().endswith(NO_GATE)
    assert page.manage.isEnabled(), "Manage on Cell Gating needs no selection"


def test_the_toggles_show_the_selected_sets_own_state_and_a_second_press_undoes_it(ctx):  # noqa: F811
    from review.core.cell_sets import add_set, set_highlighted

    add_set(ctx, _CELLS, source="lasso")
    add_set(ctx, _CELLS[:1], source="lasso", name="Other")
    set_highlighted(ctx, "Other")
    page = _page(ctx)
    page.sets.selectRow(0)
    assert not page.highlight.isChecked()
    page.sets.selectRow(1)
    assert page.highlight.isChecked() and not page.exclude.isChecked()
    page.highlight.click()
    assert ctx.state.cell_sets.highlight is None and not page.highlight.isChecked()
