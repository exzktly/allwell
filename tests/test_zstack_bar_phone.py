"""The Z bar on a phone: through its own declared form (``form_registry``), at the phone's touch sizing.

The chevrons are a thumb wide and high, the slider is on a row of its own as wide as the bar, and the Show choice has left
the bar. Measured in geometry at the phone's type and touch scale (``tests/_touch_sizes``), so the numbers are those of
the font and style sheet the test runs in; the desk form is put back and measured too.
"""

from __future__ import annotations

import types

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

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


# ── R14: what appears only once a plane is pressed, on each page that hosts the bar, through its real builder ──────────
#
# The every-page tour measures a page as it opens and, on the ``stacks`` dataset, once ``.`` has been pressed
# (``tests/_page_tour._plane_two``); these measure what the tour's checks do not say about that state, at the phone held
# upright (CLAUDE.md §7.10 #1, #4): the page asks for no more width than the phone has and scrolls nowhere sideways, the
# chip's first sentence is whole, and a vertical drag on the image is a scroll of the page, never a step of the plane.

PAGES = ("Segmentation", "smFISH", "Playground")
DEPTH = {"Segmentation": 11, "smFISH": 5, "Playground": 11}


class _Page:
    """One page built by its real builder, with the Z bar visible and the parts the checks look at."""

    def __init__(self, window, ctx, bar, chip, image, expect):
        self.window, self.ctx, self.bar, self.chip, self.image, self.expect = window, ctx, bar, chip, image, expect


def _segmentation(qtbot, tmp_path):
    from tests.test_zstack_segmentation import MAX_BLOCK, _World

    world = _World(qtbot, tmp_path, block={**MAX_BLOCK, "planes_total": 11}, depth=11)
    return _Page(world.window, world.ctx, world.bar, world.chip, world.label, "2 / 11")


def _smfish(qtbot, tmp_path):
    from tests.test_zstack_smfish import _page

    ctx = _page(qtbot, tmp_path)
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    return _Page(ctx.window, ctx, ctx.widgets.get("_smfish_z_bar"), ctx.widgets.get_or_none("_smfish_z_chip"),
                 ctx.runtime.smfish.canvas_img, "2 / 5")


def _playground(qtbot, tmp_path):
    from PySide6.QtWidgets import QHBoxLayout

    from review.core.dataset_state import DatasetState
    from review.core.image_view_state import ImageViewState
    from review.core.widget_registry import WidgetRegistry
    from review.features.image_browser.playground import tab_view as T
    from review.features.image_browser.playground import zbar_view
    from review.features.image_browser.playground.state import PlaygroundState
    from ui import theme

    T.playground_repopulate_dropdowns = lambda *_a: None
    T.render_playground_display = lambda *_a: None
    win = types.SimpleNamespace(_app_state=types.SimpleNamespace(
        playground=PlaygroundState(), image_view=ImageViewState(), dataset=DatasetState()))
    ctx = types.SimpleNamespace(window=win, widgets=WidgetRegistry(), state=win._app_state)
    win._ctx = ctx
    frame = QWidget()
    qtbot.addWidget(frame)
    QHBoxLayout(frame)
    frame.setStyleSheet(theme.qss())
    T.build_playground_tab(ctx, frame)
    ctx.state.dataset.pipeline_info = {"z": {"handling": "max", "planes_total": 11, "plane_indices": list(range(11))}}
    bar = ctx.widgets.get(zbar_view.BAR_KEY)
    bar.show()
    bar.set_planes(11)
    frame.show()
    qtbot.waitExposed(frame)
    return _Page(frame, ctx, bar, ctx.widgets.get(zbar_view.CHIP_KEY), win._playground_image_canvas, "2 / 11")


BUILDERS = {"Segmentation": _segmentation, "smFISH": _smfish, "Playground": _playground}


@pytest.fixture(params=PAGES)
def phone_page(request, qtbot, qapp, tmp_path, monkeypatch):
    """The page, in a window of the phone's size, in the phone's touch sizing and with the bar in its phone form."""
    from core import phone_layout
    from ui import theme

    monkeypatch.setattr(phone_layout, "is_on", lambda: True)
    qapp.setStyleSheet(theme.qss())
    page = BUILDERS[request.param](qtbot, tmp_path)
    page.name = request.param
    page.window.resize(PHONE.width(), PHONE.height())
    page.window.show()
    qtbot.waitExposed(page.window)
    with touch_sizes(qapp, PHONE, [page.window]):
        form_registry.custom_apply(page.bar)(True)
        qapp.processEvents()
        yield page


def _step(page, qapp):
    from tests._page_tour import press_period

    press_period(page.window, qapp, page.name, page.bar, page.expect)
    page.bar.flush()
    qapp.processEvents()


def test_after_a_plane_is_pressed_the_page_asks_for_no_more_width_than_the_phone_has(phone_page, qapp):
    from PySide6.QtWidgets import QAbstractScrollArea

    _step(phone_page, qapp)
    window, bar = phone_page.window, phone_page.bar
    # What the phone leaves on the page: the image and the bar. The page's control band is the Controls sheet's there, and
    # a minimal shell does not move it (the whole page's fit is the every-page tour's), so the window is not what is measured.
    assert bar.minimumSizeHint().width() <= PHONE.width(), (
        f"{phone_page.name}: the bar asks for {bar.minimumSizeHint().width()} px of the phone's {PHONE.width()}")
    sideways = [(type(w).__name__, w.horizontalScrollBar().maximum())
                for w in window.findChildren(QAbstractScrollArea)
                if w.isVisibleTo(window) and w.horizontalScrollBar().maximum() > 0]
    assert not sideways, f"{phone_page.name}: scrolls sideways after '.': {sideways}"


def test_after_a_plane_is_pressed_the_chip_reads_its_first_sentence_whole(phone_page, qapp, request):
    if phone_page.name == "smFISH":
        # Measured by the every-page tour too (``KNOWN`` there): the status line is one non-wrapping label wider than the phone.
        request.applymarker(pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
            "smFISH's status line does not wrap: 'Loaded A01, field F001, 0 h. Plane 2 of 5 · measured on max projection' is one "
            "line wider than a 432 px phone; strict, so the test goes red the day the page wraps it and this mark is deleted")))
    from review.core.z_bar_view import update_chip
    _step(phone_page, qapp)
    chip = phone_page.chip
    if phone_page.name == "smFISH":
        # smFISH says it in its status line under the image; a label wide enough for the sentence and wrapping to the page.
        _status_line_reads_its_first_sentence(phone_page)
        return
    if phone_page.name == "Playground":
        update_chip(chip, phone_page.ctx, None)              # the controller's call, with the frame the test has no files for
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


def test_a_vertical_drag_on_the_image_does_not_change_the_plane(phone_page, qapp):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from review.domain.z_view import ZView

    _step(phone_page, qapp)
    image = phone_page.image
    before = (phone_page.bar.scrubber.readout.text(), phone_page.ctx.state.image_view.z_view)
    assert before == (phone_page.expect, ZView("plane", 1)), before
    start = image.rect().center()
    QTest.mousePress(image, Qt.LeftButton, Qt.NoModifier, start)
    for dy in (20, 60, 120):
        QTest.mouseMove(image, start + QPoint(0, dy))
    QTest.mouseRelease(image, Qt.LeftButton, Qt.NoModifier, start + QPoint(0, 120))
    phone_page.bar.flush()
    qapp.processEvents()
    after = (phone_page.bar.scrubber.readout.text(), phone_page.ctx.state.image_view.z_view)
    assert after == before, f"{phone_page.name}: a vertical drag moved the plane from {before} to {after}"
