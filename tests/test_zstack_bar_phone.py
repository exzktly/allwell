"""The Z bar on a phone: through its own declared form (``form_registry``), at the phone's touch sizing.

The chevrons are a thumb wide and high, the slider is on a row of its own as wide as the bar, and the Show choice has left
the bar. Measured in geometry at the phone's type and touch scale (``tests/_touch_sizes``), so the numbers are those of
the font and style sheet the test runs in; the desk form is put back and measured too.
"""

from __future__ import annotations

import types

import pytest
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from review.core.app_state import AppState
from review.core.z_bar_view import ZBar
from tests._touch_sizes import touch_sizes
from tests._zstack_phone_pages import PHONE, _step, phone_page  # noqa: F401  (phone_page is a fixture)
from widgets import form_registry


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


# ── R14: what appears only once a plane is pressed (the pages are built in tests/_zstack_phone_pages.py) ──────────────

def _page_content(window) -> tuple[int, str]:
    """The width the page's own content asks for, and the widget that asks for most: the widest least width of any visible
    widget that is not a control band or holds one. The band is the Controls sheet's on a phone, and the minimal shell that
    builds these pages does not move it (the whole page's fit is the every-page tour's), so counting it would measure the shell."""
    from widgets.control_band import ControlBand

    def _in_band(w) -> bool:
        node = w
        while node is not None:
            if isinstance(node, ControlBand):
                return True
            node = node.parentWidget()
        return False

    widest = (0, "")
    for w in window.findChildren(QWidget):
        if not w.isVisibleTo(window) or _in_band(w) or w.findChildren(ControlBand):
            continue
        need = w.minimumSizeHint().width()
        if need > widest[0]:
            widest = (need, f"{type(w).__name__} {w.objectName() or w.text() if hasattr(w, 'text') else ''}".strip())
    return widest


def test_after_a_plane_is_pressed_the_page_asks_for_no_more_width_than_the_phone_has(phone_page, qapp, request):
    from PySide6.QtWidgets import QAbstractScrollArea

    _step(phone_page, qapp)
    window, bar = phone_page.window, phone_page.bar
    sideways = [(type(w).__name__, w.horizontalScrollBar().maximum())
                for w in window.findChildren(QAbstractScrollArea)
                if w.isVisibleTo(window) and w.horizontalScrollBar().maximum() > 0]
    assert not sideways, f"{phone_page.name}: scrolls sideways after '.': {sideways}"
    assert bar.minimumSizeHint().width() <= PHONE.width(), (
        f"{phone_page.name}: the bar asks for {bar.minimumSizeHint().width()} px of the phone's {PHONE.width()}")
    if phone_page.name == "smFISH":
        # Row R19, and the every-page tour's ``KNOWN`` entry for it: the status line is one non-wrapping label wider than the phone.
        request.applymarker(pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
            "row R19: smFISH's status line does not wrap, so the page's content asks for more width than a 432 px phone has; "
            "strict, so the test goes red the day the page wraps it and this mark is deleted")))
    need, widest = _page_content(window)
    assert need <= PHONE.width(), f"{phone_page.name}: the page's content asks for {need} px of the phone's {PHONE.width()} ({widest})"


def test_after_a_plane_is_pressed_the_chip_reads_its_first_sentence_whole(phone_page, qapp, request):
    if phone_page.name == "smFISH":
        # Measured by the every-page tour too (``KNOWN`` there, row R19): the status line is one non-wrapping label wider than the phone.
        request.applymarker(pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
            "row R19: smFISH's status line does not wrap: 'Loaded A01, field F001, 0 h. Plane 2 of 5 · measured on max projection' is one "
            "line wider than a 432 px phone; strict, so the test goes red the day the page wraps it and this mark is deleted")))
    from review.features.image_browser.playground import zbar_view
    from review.features.image_browser.playground.zbar_view import PlaygroundZ
    _step(phone_page, qapp)
    chip = phone_page.chip
    if phone_page.name == "smFISH":
        # smFISH says it in its status line under the image; a label wide enough for the sentence and wrapping to the page.
        _status_line_reads_its_first_sentence(phone_page)
        return
    if phone_page.name == "Playground":
        # The page's refresh ends in ``zbar_view.sync_z`` (``controller.py``), which the stubbed render here does not run:
        # run it, over the frame the '.' just chose, so the chip is the one the page's own path writes.
        ctx = phone_page.ctx
        ctx.state.playground.z_frame = PlaygroundZ(stacks=True, depth=11, view=ctx.state.image_view.z_view, read=None)
        zbar_view.sync_z(ctx)
        chip = phone_page.chip
    assert chip.isVisible(), f"{phone_page.name}: no chip after '.'"
    text = chip.text()
    assert text in ("Plane 2 of 11 · measured on max projection", "Raw · plane 2 of 11 · measured on max projection"), text
    labels = [lb for lb in chip.findChildren(QLabel) if lb.text()]
    assert len(labels) == 1
    label = labels[0]
    first = text.split(" · ")[0] if not text.startswith("Raw") else " · ".join(text.split(" · ")[:2])
    viewport = chip.parentWidget()
    room = viewport.width() - label.mapTo(viewport, label.rect().topLeft()).x()
    assert label.fontMetrics().horizontalAdvance(first) <= room, (
        f"{phone_page.name}: {first!r} needs {label.fontMetrics().horizontalAdvance(first)} px of the {room} the chip has "
        f"on a {viewport.width()} px canvas")


def _status_line_reads_its_first_sentence(page) -> None:
    label = page.ctx.widgets.get("_smfish_status_label")
    text = label.text()
    assert text.endswith("Plane 2 of 5 · measured on max projection"), text
    need = label.fontMetrics().horizontalAdvance(text)
    assert label.wordWrap() or need <= PHONE.width(), f"smFISH: the status line is one line of {need} px on a {PHONE.width()} px phone: {text!r}"


# ── R20: held sideways, height is what the page lacks ─────────────────────────────────────────────────────────────────

def _grid_row(scrubber, widget) -> int:
    """The grid row the scrubber put *widget* in: geometry would not do, Qt squeezes a second row up under the first."""
    return scrubber._grid.getItemPosition(scrubber._grid.indexOf(widget))[0]


def test_held_sideways_the_slider_keeps_the_chevrons_row_and_segmentation_fits_the_phone_s_height(phone_page, qapp):
    from tests._screens import PHONE_SIDEWAYS

    if phone_page.name != "Segmentation":
        pytest.skip("the every-page tour found the sideways phone's height short on Segmentation alone; the bar is the same on all three")
    window, sc = phone_page.window, phone_page.bar.scrubber
    assert _grid_row(sc, sc.slider) == 1, "upright, the slider has a row of its own"
    window.resize(PHONE_SIDEWAYS.width(), PHONE_SIDEWAYS.height())
    qapp.processEvents()
    window.layout().activate()
    assert _grid_row(sc, sc.slider) == 0, "sideways, the slider shares the chevrons' row"
    centre = sc.slider.geometry().center().y()
    assert sc.back_button.geometry().top() <= centre <= sc.back_button.geometry().bottom(), "and sits in the chevrons' span"
    assert sc.slider.maximumWidth() > PHONE.width(), "no ceiling on a phone"
    # The bar asks for one chevron's height, not two rows' (118 of the 432 px measured in the every-page tour, 64 + 46 + the gap).
    chevron = sc.back_button.height()
    assert phone_page.bar.minimumSizeHint().height() <= chevron * 3 // 2, (phone_page.bar.minimumSizeHint(), chevron)


def test_a_scrubber_just_wide_enough_for_one_row_goes_to_two_when_its_readout_grows(qtbot, qapp):
    from ui import theme
    from widgets.step_scrubber import StepScrubber

    qapp.setStyleSheet(theme.qss())
    sc = StepScrubber()
    qtbot.addWidget(sc)
    sc.set_stacked(True)
    sc.set_position(1, 9, "2 / 9")
    width = sc.back_button.sizeHint().width() * 2 + sc.readout.minimumWidth() + 3 * sc._grid.horizontalSpacing() + theme.Metrics.form_column_w
    sc.resize(width + 1, 100)
    sc.show()
    qtbot.waitExposed(sc)
    assert _grid_row(sc, sc.slider) == 0, "wide enough: one row"
    sc.set_position(1, 1000, "2 / 1000")
    assert _grid_row(sc, sc.slider) == 1, "the readout grew past what the width holds: two rows"
    sc.set_position(1, 9, "2 / 9")
    assert _grid_row(sc, sc.slider) == 0, "and back"
