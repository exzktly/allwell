"""The pages that host the Z bar, built by their real builders and held at the phone's size.

Shared by ``tests/test_zstack_bar_phone.py`` (UI lane: geometry) and ``tests/test_zstack_plane_drag.py`` (behaviour), which
must stay in different files because the first is on the UI roster, whose tests never run in CI.
"""

from __future__ import annotations

import types

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QWidget

from tests._touch_sizes import touch_sizes
from widgets import form_registry

PHONE = QRect(0, 0, 432, 936)

# What appears only once a plane is pressed, on each page that hosts the bar, through its real builder.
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


def _release_the_bands_width(window) -> None:
    """On a phone a page's control band is the Controls sheet's, not the page's; this minimal shell leaves it in the page,
    where its least width (533 px at the phone's type) holds the window wider than the phone and the image is fitted to
    that width. Hiding it puts the window at the phone's width, which is what a person's page is."""
    from widgets.control_band import ControlBand

    for band in window.findChildren(ControlBand):
        band.hide()


@pytest.fixture(params=PAGES)
def phone_page(request, qtbot, qapp, tmp_path, monkeypatch):
    """The page, in a window of the phone's size, in the phone's touch sizing and with the bar in its phone form."""
    from core import phone_layout
    from ui import theme

    monkeypatch.setattr(phone_layout, "is_on", lambda: True)
    qapp.setStyleSheet(theme.qss())
    if request.param == "Playground":
        # The dock is built with the frame selectors and the render stubbed. These were plain assignments to
        # ``tab_view``, never undone, so every later test that built the dock on this worker got a dock whose
        # selectors were never filled (``test_playground_controls_are_specs.py`` saw a combo holding only '—').
        from review.features.image_browser.playground import tab_view as T

        monkeypatch.setattr(T, "playground_repopulate_dropdowns", lambda *_a: None)
        monkeypatch.setattr(T, "render_playground_display", lambda *_a: None)
    page = BUILDERS[request.param](qtbot, tmp_path)
    page.name = request.param
    page.window.resize(PHONE.width(), PHONE.height())
    page.window.show()
    qtbot.waitExposed(page.window)
    with touch_sizes(qapp, PHONE, [page.window]):
        form_registry.custom_apply(page.bar)(True)
        # After the touch sizing, which is what puts the band's least width up; then the window is put at the phone's width.
        _release_the_bands_width(page.window)
        qapp.processEvents()
        page.window.resize(PHONE.width(), PHONE.height())
        qapp.processEvents()
        yield page


def _step(page, qapp):
    from tests._page_tour import press_period

    press_period(page.window, qapp, page.name, page.bar, page.expect)
    page.bar.flush()
    qapp.processEvents()
