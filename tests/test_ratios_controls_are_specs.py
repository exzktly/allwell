"""Home › Ratios' two table commands are specs (``review/features/home/ratios/controls.py``), pressed through the real
panel: Add ratio grows the table, Remove selected shrinks it and is greyed, saying why, while there is nothing to remove.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from tests.test_ratios_panel import _panel, _stub_app  # noqa: E402


def _button(panel, text):
    from PySide6.QtWidgets import QPushButton

    return next(b for b in panel.findChildren(QPushButton) if b.text() == text)


def test_remove_is_greyed_with_its_reason_until_there_is_a_row(qtbot):
    from review.features.home.ratios.controls import NOTHING_TO_REMOVE

    panel = _panel(qtbot, _stub_app())
    remove = _button(panel, "Remove selected")
    if panel._table.rowCount():                       # the stub carries no ratios; clear any it does
        panel._table.setRowCount(0)
        panel._binder.refresh()
    assert not remove.isEnabled() and remove.toolTip().endswith(NOTHING_TO_REMOVE)
    _button(panel, "Add ratio").click()
    assert panel._table.rowCount() == 1 and remove.isEnabled()
    panel._table.selectRow(0)
    remove.click()
    assert panel._table.rowCount() == 0 and not remove.isEnabled()
