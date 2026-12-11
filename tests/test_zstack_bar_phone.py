"""The Z bar on a phone: through its own declared form (``form_registry``), at the phone's touch sizing.

The chevrons are a thumb wide and high, the slider is on a row of its own as wide as the bar, and the Show choice has left
the bar. Measured in geometry at the phone's type and touch scale (``tests/_touch_sizes``), so the numbers are those of
the font and style sheet the test runs in; the desk form is put back and measured too.
"""

from __future__ import annotations

import types

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QVBoxLayout, QWidget

from review.core.app_state import AppState
from review.core.z_bar_view import ZBar
from tests._touch_sizes import touch_sizes
from widgets import form_registry

PHONE = QRect(0, 0, 432, 936)


def _built(qtbot, qapp):
    from ui import theme

    qapp.setStyleSheet(theme.qss())
    bar = ZBar(types.SimpleNamespace(state=AppState()))
    bar.set_planes(11)
    host = QWidget()
    qtbot.addWidget(host)
    QVBoxLayout(host).addWidget(bar)
    host.resize(PHONE.width(), 200)
    host.show()
    qtbot.waitExposed(host)
    return bar, host


def test_the_bar_declares_a_form_of_its_own(qtbot, qapp):
    bar, _host = _built(qtbot, qapp)
    assert form_registry.kind_of(bar) == form_registry.CUSTOM
    assert form_registry.custom_apply(bar) is not None


def test_on_a_phone_the_chevrons_are_a_thumb_and_the_slider_has_its_own_full_width_row(qtbot, qapp):
    from core import phone_layout

    bar, host = _built(qtbot, qapp)
    sc = bar.scrubber
    with touch_sizes(qapp, PHONE, [host]) as unit:
        form_registry.custom_apply(bar)(True)
        qapp.processEvents()
        host.layout().activate()
        floor = round(phone_layout.TOUCH_MIN_PT * unit)
        for button in (sc.back_button, sc.forward_button):
            assert button.width() >= floor and button.height() >= floor, (button.size(), floor)
        assert bar.show_combo.isHidden()
        slider_row = sc.slider.geometry()
        assert slider_row.top() >= sc.back_button.geometry().bottom(), "the slider is under the chevrons"
        assert slider_row.left() == 0 and slider_row.width() == sc.width(), (slider_row, sc.width())
        assert sc.slider.maximumWidth() > PHONE.width(), "no ceiling on a phone: the row is the bar's width"


def test_back_at_the_desk_the_slider_shares_the_chevrons_row_and_show_returns(qtbot, qapp):
    bar, host = _built(qtbot, qapp)
    sc = bar.scrubber
    form_registry.custom_apply(bar)(True)
    form_registry.custom_apply(bar)(False)
    qapp.processEvents()
    host.layout().activate()
    assert not bar.show_combo.isHidden()
    assert sc.slider.geometry().top() < sc.back_button.geometry().bottom(), "one row again"
    assert sc.slider.geometry().left() > sc.forward_button.geometry().right()
    assert sc.slider.maximumWidth() < PHONE.width() * 2 and sc.slider.width() <= sc.slider.maximumWidth()
