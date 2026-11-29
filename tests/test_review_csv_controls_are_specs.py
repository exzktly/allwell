"""Review CSV's Refresh and Open in Segmentation are specs (``review/features/review_csv/controls.py``), pressed through
the real builder in a minimal shell: Open is greyed, saying why, until a row is selected, and Refresh runs the page's
own refresh.
"""

from __future__ import annotations

from PySide6.QtWidgets import QPushButton, QTableWidgetItem, QWidget

from review.features.review_csv import tab_view as TV
from review.features.review_csv.controls import NO_ROW_SELECTED
from tests._minimal_shell import minimal_shell


def test_open_says_why_it_is_greyed_and_refresh_runs_the_pages_refresh(qtbot, monkeypatch):
    ctx, window = minimal_shell(qtbot)
    refreshed: list = []
    monkeypatch.setattr(TV, "refresh_review_csv", lambda c: refreshed.append(c))
    monkeypatch.setattr(TV, "refresh_review_csv_rows", lambda c: None)
    frame = QWidget()
    window.setCentralWidget(frame)
    TV.build_review_csv_tab(ctx, frame)
    table = ctx.widgets.get("_review_csv_table")
    table.setColumnCount(1)
    table.setRowCount(2)
    for r in range(2):
        table.setItem(r, 0, QTableWidgetItem(f"r{r}"))
    window.show()
    qtbot.waitExposed(window)

    open_btn = ctx.widgets.get("_review_csv_open_btn")
    assert not open_btn.isEnabled() and open_btn.toolTip().endswith(NO_ROW_SELECTED)
    table.selectRow(0)
    assert open_btn.isEnabled()
    refresh = next(b for b in window.findChildren(QPushButton) if b.text() == "Refresh")
    refresh.click()
    assert refreshed == [ctx]
