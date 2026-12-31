"""Review-image (Segmentation tab) LUT min/max should take effect, including
when only one box is edited and the other is left at 'auto'.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
import numpy as np

from review.features.image_browser.review_image.display_view import review_image_resolve_lut


def _ctx(saved=None):
    # review_image_resolve_lut is ctx-native and reads state only: the active channel and the per-channel range
    # (``image_view.lut_by_channel``), which is the one place the Brightness page, the renderer and the other image
    # viewers agree on the range.
    return SimpleNamespace(
        state=SimpleNamespace(
            channel=SimpleNamespace(active_image_channel="gfp"),
            image_view=SimpleNamespace(lut_by_channel={} if saved is None else {"gfp": saved}),
        ),
    )


ARR = np.array([[0.0, 10.0], [20.0, 30.0]], dtype=np.float32)  # min 0, max 30


def test_a_saved_range_is_used(qtbot):
    assert review_image_resolve_lut(_ctx((8.0, 22.0)), ARR) == (8.0, 22.0)


def test_no_saved_range_falls_back_to_the_data_range(qtbot):
    assert review_image_resolve_lut(_ctx(), ARR) == (0.0, 30.0)


def test_a_saved_range_that_is_not_a_range_falls_back_to_the_data_range(qtbot):
    assert review_image_resolve_lut(_ctx((9.0, 9.0)), ARR) == (0.0, 30.0)


def test_resolved_value_is_cached_per_channel(qtbot):
    ctx = _ctx()
    review_image_resolve_lut(ctx, ARR)
    assert ctx.state.image_view.lut_by_channel["gfp"] == (0.0, 30.0)


def _set_lut_ctx(saved=None):
    ctx = _ctx(saved)
    ctx.state.review_image = SimpleNamespace(last_fluor_arr=ARR, preserve_view_on_refresh=False)
    return ctx


@pytest.mark.parametrize("low, high, expected", [(8, 22, (8.0, 22.0)), (5, None, (5.0, 30.0)), (None, 25, (0.0, 25.0))])
def test_set_lut_applies_a_bound_left_open_from_the_data(monkeypatch, low, high, expected):
    from review.features.image_browser.review_image import display_view

    monkeypatch.setattr(display_view, "refresh_review_image_ctx", lambda c: None)
    ctx = _set_lut_ctx()
    display_view.review_image_set_lut(ctx, low, high)
    assert ctx.state.image_view.lut_by_channel["gfp"] == expected


def test_set_lut_refuses_a_range_whose_high_is_not_above_its_low(monkeypatch):
    from review.features.image_browser.review_image import display_view

    monkeypatch.setattr(display_view, "refresh_review_image_ctx", lambda c: None)
    ctx = _set_lut_ctx((1.0, 2.0))
    display_view.review_image_set_lut(ctx, 20, 10)
    assert ctx.state.image_view.lut_by_channel["gfp"] == (1.0, 2.0)


def _open(ctx):
    from review.core import inspector_panels

    assert inspector_panels.press(ctx.widgets.get("_review_lut_btn")), "the Brightness row did not open"


def test_segmentation_brightness_is_the_range_page_wired_to_set_and_auto(loaded_app, monkeypatch):
    """Segmentation's Brightness page is the one ``RangePage``, adopted over the channel's saved range. A typed range
    is applied as typed; Auto fits the range to the image, as the old Auto LUT did."""
    from review.features.image_browser.controller import show_image_browser_subtab
    from review.features.preview import controls
    from widgets.range_page import RangePage

    ctx = loaded_app._ctx
    assert show_image_browser_subtab(ctx, "Segmentation")
    calls = []
    monkeypatch.setattr(controls, "review_image_set_lut", lambda c, lo, hi: calls.append((lo, hi)))
    monkeypatch.setattr(controls, "review_image_auto_lut", lambda c: calls.append("auto"))
    _open(ctx)
    page = loaded_app.findChild(RangePage, "ReviewImageRange")
    assert page is not None
    assert ctx.widgets.get("_review_lmin_entry") is page.low_edit
    assert ctx.widgets.get("_review_lmax_entry") is page.high_edit
    page.low_edit.setText("5")
    page.high_edit.setText("90")
    page.high_edit.editingFinished.emit()
    page.auto_button.click()
    assert calls == [(5.0, 90.0), "auto"]


def test_segmentation_brightness_reset_returns_to_the_range_it_opened_with(loaded_app, monkeypatch):
    """Reset is not Auto: it puts back the range on screen when the page opened."""
    from review.features.image_browser.controller import show_image_browser_subtab
    from review.features.preview import controls
    from widgets.range_page import RangePage

    ctx = loaded_app._ctx
    assert show_image_browser_subtab(ctx, "Segmentation")
    ctx.state.image_view.lut_by_channel[str(ctx.state.channel.active_image_channel).lower()] = (100.0, 900.0)
    calls = []
    monkeypatch.setattr(controls, "review_image_set_lut", lambda c, lo, hi: calls.append((lo, hi)))
    _open(ctx)
    page = loaded_app.findChild(RangePage, "ReviewImageRange")
    assert (page.low_edit.text(), page.high_edit.text()) == ("100", "900")
    page.low_edit.setText("5")
    page.reset_button.click()
    assert (page.low_edit.text(), page.high_edit.text()) == ("100", "900") and calls == [(100.0, 900.0)]


def test_segmentation_brightness_slider_spans_the_image_and_letting_go_sets_the_range(loaded_app, monkeypatch, qtbot):
    """Design tracker P3: Segmentation's Brightness page has a range slider over the image on screen, and letting go
    of a handle applies the dragged range through the same call a typed one does."""
    from PySide6.QtCore import QPoint, Qt

    from review.features.image_browser.controller import show_image_browser_subtab
    from review.features.preview import controls
    from widgets.range_page import RangePage

    ctx = loaded_app._ctx
    assert show_image_browser_subtab(ctx, "Segmentation")
    ctx.state.review_image.last_fluor_arr = np.array([[10.0, 20.0], [400.0, np.nan]], dtype=np.float32)
    calls = []
    monkeypatch.setattr(controls, "review_image_set_lut", lambda c, lo, hi: calls.append((lo, hi)))
    _open(ctx)
    page = loaded_app.findChild(RangePage, "ReviewImageRange")
    slider = page.slider
    assert not slider.isHidden() and slider.extent() == (10.0, 400.0)
    slider.resize(300, slider.height())
    left, right = slider._track()
    y = slider.height() // 2
    qtbot.mousePress(slider, Qt.LeftButton, pos=QPoint(round(right), y))
    qtbot.mouseMove(slider, QPoint(round((left + right) / 2), y))
    low, high = slider.values()                       # read before release: the stubbed setter stores nothing back
    assert high < 400.0 and page.high_edit.text() == f"{high:g}" and calls == []
    qtbot.mouseRelease(slider, Qt.LeftButton, pos=QPoint(round((left + right) / 2), y))
    assert calls == [(low, high)]
