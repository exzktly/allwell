"""The ``dataset 1 + dataset 2 = destination`` row hides its ``+`` and ``=`` when a phone stacks it (design tracker P23).

Stacked by the generic phone pass, the row put each glyph on a line of its own between labelled fields, where it
read as a stray mark. The row has its own phone form now (``setStacked``), and the phone pass takes it. Driven through
the real Merge Plates and Concatenate pages and the real ``ui/phone_fit.fit`` on their scroll areas.
"""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QBoxLayout, QScrollArea

from datasets.core.equation_row import EquationRowWidget
from ui import phone_fit


def _page(qtbot, which: str):
    if which == "merge":
        from datasets.merge_plates.view import MergePlatesPage as Page
    else:
        from datasets.concatenate.view import ConcatenatePage as Page
    page = Page()
    qtbot.addWidget(page)
    return page


@pytest.mark.parametrize("which", ["merge", "concatenate"])
def test_a_phone_stacks_the_fields_and_hides_the_operators(qtbot, which):
    page = _page(qtbot, which)
    page.resize(360, 800)
    page.show()
    qtbot.waitExposed(page)
    row = page.findChild(EquationRowWidget)
    area = page.findChild(QScrollArea)
    assert row is not None and area is not None
    assert [op.text() for op in row.operators] == ["+", "="]
    assert all(op.isVisibleTo(row) for op in row.operators)

    phone_fit.fit(area)
    assert row.layout().direction() == QBoxLayout.TopToBottom, "the row was not stacked at phone width"
    assert not any(op.isVisibleTo(row) for op in row.operators), "a glyph is left on a line of its own"

    phone_fit.unfit(area)
    assert row.layout().direction() == QBoxLayout.LeftToRight
    assert all(op.isVisibleTo(row) for op in row.operators), "the desk form lost its operators"
