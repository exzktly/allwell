"""``RangePage`` and ``ColorButton`` offer a ``bindingAdapter()``, so ``ui.controls.build.adopt`` keeps them on a state.

The value of a range page is ``(low, high)`` (``(None, None)`` for Auto); setting it shows the range without making it what
Reset returns to, and never overwrites a number being typed. The value of a colour button is ``#rrggbb``, changed by
``pick``. Name the wrong implementation that still passes: an adapter whose setter was ``setRange`` would move Reset's target
on every refresh, and one that ignored ``isModified`` would erase a half-typed number on the next refresh.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def test_a_range_page_round_trips_and_leaves_what_reset_returns_to(qapp):
    from widgets.range_page import RangePage

    page = RangePage()
    get, set_, signal = page.bindingAdapter()
    page.setRange(5.0, 50.0)                                   # what the page opened with
    seen = []
    signal.connect(lambda low, high: seen.append((low, high)))
    set_((10.0, 200.0))
    assert get() == (10.0, 200.0) and seen == []               # filling is not an edit
    page.low_edit.setText("20")
    page.low_edit.editingFinished.emit()
    assert seen == [(20.0, 200.0)]
    page.auto_button.click()
    assert get() == (None, None) and seen[-1] == (None, None)
    page.reset_button.click()
    assert get() == (5.0, 50.0), "Reset did not return to the range the page opened with"


def test_a_half_typed_number_is_not_overwritten_by_a_refill(qapp):
    from widgets.range_page import RangePage

    page = RangePage()
    _get, set_, _signal = page.bindingAdapter()
    set_((1.0, 9.0))
    page.low_edit.setText("3")
    page.low_edit.setModified(True)                            # typed, not yet committed
    set_((1.0, 9.0))
    assert page.low_edit.text() == "3"
    page.low_edit.editingFinished.emit()                       # committed: the page's value is the state's again
    set_((2.0, 9.0))
    assert page.low_edit.text() == "2"


def test_a_colour_button_is_changed_by_a_pick_and_shows_what_it_is_given(qapp):
    from PySide6.QtGui import QColor

    from widgets.color_mark import ColorButton

    button = ColorButton("#102030")
    get, set_, signal = button.bindingAdapter()
    assert get() == "#102030"
    seen = []
    signal.connect(lambda colour: seen.append(colour.name()))
    set_("#aabbcc")
    assert get() == "#aabbcc" and seen == []                   # shown, not picked
    button.pick(QColor(1, 2, 3))
    assert get() == "#010203" and seen == ["#010203"]
