"""A segmented control wider than the row it is given is drawn in another form, not cut off (PHONE_SHEET_TRACKER P10).

On a phone held upright every plot's Appearance tab draws Bar Plots' *Show* (Bars, Beeswarm, Violin, Histogram) as a
segmented control that runs past the sheet's right edge: the last segments are not drawn and cannot be pressed. The
renderer (``ui/controls/build.py``) makes a segmented control in an inspector row collapsible
(``SegmentedControl.setCollapsible``): below the width its segments need side by side it is one button reading the
chosen segment as a pop-up choice of every segment — the same choices and the same binding, in a pop-up's form.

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


def _store_of(win):
    return win._store


def _rendered_in_a_narrow_column(qtbot, spec=None, *, share: float = ROW_SHARE):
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
    win.resize(int(needs * share), 240)
    win._store = store
    win.show()
    for _ in range(3):
        QApplication.processEvents()
    return win, [o.label for o in spec.options]


def test_a_segmented_spec_too_wide_for_its_row_is_drawn_as_a_pop_up_of_its_choices(qtbot):
    """Nothing runs off the row, the one control offers all four choices whole, and a pick writes the setting.

    The edit that breaks it: drop ``setCollapsible(True)`` in ``build_control``'s SEGMENTED branch (the segments
    run off the row, ``cut off`` / ``scroll``), or make ``_choose`` select the segment without ``_on_clicked`` (the
    pick never reaches the store)."""
    from widgets.segmented_control import SegmentedControl

    win, labels = _rendered_in_a_narrow_column(qtbot)
    findings = lc.cut_off_controls(win) + lc.clipped_scroll_content(win)
    assert findings == [], "the control runs off its row:\n" + "\n".join(map(str, findings))
    (seg,) = [w for w in win.findChildren(SegmentedControl) if w.isVisibleTo(win)]
    assert seg.isCollapsed(), "a segmented control too wide for its row is still drawn as segments"
    combo = seg._collapsed
    assert isinstance(combo, QComboBox) and combo.isVisibleTo(win), "the collapsed form is not a visible pop-up choice"
    assert combo.currentText() == labels[0], "the pop-up does not show the chosen segment"
    assert [combo.itemText(i) for i in range(combo.count())] == labels, "the pop-up does not offer every choice"
    store = _store_of(win)
    combo.setCurrentIndex(2)
    combo.activated.emit(2)                    # the user's pick
    assert seg.currentIndex() == 2 and store.values[_show_spec().bind] == _show_spec().options[2].value, \
        "a pick from the pop-up did not reach the setting"


def test_a_segmented_control_with_room_stays_segments(qtbot):
    """With the room its segments need, the control is drawn as segments: collapsing is for a narrow row only."""
    from widgets.segmented_control import SegmentedControl

    win, _labels = _rendered_in_a_narrow_column(qtbot, share=1.6)
    (seg,) = [w for w in win.findChildren(SegmentedControl) if w.isVisibleTo(win)]
    assert not seg.isCollapsed()
