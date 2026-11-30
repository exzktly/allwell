"""A segmented control wider than the row it is given is drawn in another form, not cut off (PHONE_SHEET_TRACKER P10).

On a phone held upright every plot's Appearance tab draws Bar Plots' *Show* (Bars, Beeswarm, Violin, Histogram) as a
segmented control that runs past the sheet's right edge: the last segments are not drawn and cannot be pressed. The
decision recorded in the tracker is that the renderer (``ui/controls/build.py``) draws a CHOICE where a SEGMENTED spec
cannot fit its row. That is not built yet, so the test is ``xfail(strict=True)``: the day the renderer gives the spec
another form, this passes, the strict marker turns the pass into a failure, and the marker has to go.

Name the wrong implementation that still passes: a row that scrolls sideways (the content grows and the area shows a
bar) reaches the last segment only by dragging a form read down a phone sideways, so ``scroll`` is held too, and a row
that hides the control entirely offers nothing — so the four choices must be on screen, whole, in one control.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QScrollArea, QVBoxLayout, QWidget  # noqa: E402

from tests import _layout_checks as lc  # noqa: E402

#: The share of the segments' own width the column is given: short of it (and of the caption beside it), so no rounding
#: makes them fit, while a choice listing the same four entries fits with room to spare.
ROW_SHARE = 0.85


def _show_spec():
    from review.features.barplot.controls import SPECS

    return next(s for s in SPECS if s.id == "show")


def _rendered_in_a_narrow_column(qtbot, spec=None):
    """The spec rendered by the real builder into an inspector column (``ColumnRows``) inside a scroll area that, like
    the inspector's page (``widgets/inspector.py``), never scrolls sideways — at a width the segments do not fit."""
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import ColumnRows, build_control, render_rows

    segmented = _show_spec()
    spec = spec or segmented
    store = MappingStore({spec.bind: "bars"})
    natural, _adapter = build_control(segmented, None, store=store)
    needs = natural.sizeHint().width()
    natural.deleteLater()

    win = QWidget()
    qtbot.addWidget(win)
    outer = QVBoxLayout(win)
    outer.setContentsMargins(0, 0, 0, 0)
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    body = QWidget()
    column = QVBoxLayout(body)
    binder = Binder(store)
    render_rows(ColumnRows(body, column), [spec], binder)
    binder.refresh()
    column.addStretch(1)
    area.setWidget(body)
    outer.addWidget(area)
    win.resize(int(needs * ROW_SHARE), 240)
    win.show()
    for _ in range(3):
        QApplication.processEvents()
    return win, [o.label for o in spec.options]


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="PHONE_SHEET_TRACKER P10: the renderer does not yet draw a CHOICE where a SEGMENTED spec "
                          "cannot fit its row")
def test_a_segmented_spec_too_wide_for_its_row_is_drawn_as_a_choice(qtbot):
    win, labels = _rendered_in_a_narrow_column(qtbot)
    findings = lc.cut_off_controls(win) + lc.clipped_scroll_content(win)
    assert findings == [], "the control runs off its row:\n" + "\n".join(map(str, findings))
    combos = [w for w in win.findChildren(QComboBox) if w.isVisibleTo(win)]
    offered = [[c.itemText(i) for i in range(c.count())] for c in combos]
    assert labels in offered, f"no visible choice offers {labels}: {offered}"
