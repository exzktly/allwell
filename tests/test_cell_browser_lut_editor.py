"""LUT editor on the Cell Browser tab edits the shared per-channel LUT."""
from __future__ import annotations



def test_lut_editor_rows_built_and_edit_shared_lut(loaded_app):
    from review.features.image_browser.cell_browser import tab_view as cbt

    app = loaded_app
    from review.features.image_browser.controller import show_image_browser_subtab
    assert show_image_browser_subtab(app._ctx, "Cell Browser")
    from review.core import inspector_panels
    assert inspector_panels.press(app._ctx.widgets.get("_cell_browser_lut_btn"))    # the page is built when pressed
    rows = app._ctx.runtime.cell_browser.lut_rows
    assert rows, "expected per-channel LUT rows"
    chan = next(iter(rows))

    # Typing min/max writes the shared LUT.
    cbt._apply_cell_browser_lut(app._ctx, chan, "10", "200")
    assert app._app_state.image_view.get_lut(chan) == (10.0, 200.0)

    # Auto / blank clears it back to per-crop auto.
    cbt._apply_cell_browser_lut(app._ctx, chan, "", "")
    assert app._app_state.image_view.get_lut(chan) is None


def test_each_channel_s_brightness_is_the_range_page_and_its_buttons_reach_the_shared_lut(loaded_app):
    """The Brightness page is one ``RangePage`` per channel, not a pair of
    fields of its own: typing a range, Auto and Reset each reach the shared
    per-channel LUT through the page's real controls."""
    from review.features.image_browser.cell_browser import tab_view as cbt
    from review.features.image_browser.controller import show_image_browser_subtab
    from widgets.range_page import RangePage

    ctx = loaded_app._ctx
    assert show_image_browser_subtab(ctx, "Cell Browser")
    iv = loaded_app._app_state.image_view
    chan = next(iter(cbt.cell_browser_channels(ctx)))
    iv.set_lut(chan, 120.0, 3400.0)                    # the page opens on this range
    from review.core import inspector_panels
    assert inspector_panels.press(ctx.widgets.get("_cell_browser_lut_btn"))
    page = ctx.widgets.get("_cell_browser_binder").widget(f"cb_lut_{chan}")
    assert isinstance(page, RangePage)
    assert page is not None and page.caption.text() == chan.upper()
    assert ctx.runtime.cell_browser.lut_rows[chan] == (page.low_edit, page.high_edit)

    page.low_edit.setText("10")
    page.high_edit.setText("200")
    page.high_edit.editingFinished.emit()
    assert iv.get_lut(chan) == (10.0, 200.0)
    page.auto_button.click()
    assert iv.get_lut(chan) is None
    page.reset_button.click()
    assert iv.get_lut(chan) == (120.0, 3400.0), "Reset did not return to the range the page opened with"


def test_a_channel_s_colour_swatch_is_bound_to_the_staged_tint_and_reset_goes_back_to_the_default(loaded_app):
    """The swatch is a ``ColorButton`` adopted on the tint: a colour picked in its page is written by the binder, shown
    by the swatch, and the channel's reset button puts the default palette colour back."""
    from PySide6.QtGui import QColor

    from review.core import inspector_panels
    from review.features.image_browser.cell_browser import tab_view as cbt
    from review.features.image_browser.controller import show_image_browser_subtab

    ctx = loaded_app._ctx
    assert show_image_browser_subtab(ctx, "Cell Browser")
    iv = loaded_app._app_state.image_view
    chan = next(iter(cbt.cell_browser_channels(ctx)))
    assert inspector_panels.press(ctx.widgets.get("_cell_browser_lut_btn"))
    swatch = ctx.widgets.get("_cell_browser_binder").widget(f"cb_tint_{chan}")
    default = swatch.color().name()
    swatch.pick(QColor(10, 200, 30))
    assert iv.get_tint(chan) == (10, 200, 30) and swatch.color().name() == "#0ac81e"
    reset = next(w for w in swatch.parentWidget().children()
                 if getattr(w, "toolTip", lambda: "")() == "Reset this channel's color to the default.")
    reset.click()
    assert iv.get_tint(chan) is None and swatch.color().name() == default


def test_an_open_brightness_page_shows_the_new_channels_when_the_dataset_s_channels_change(loaded_app, monkeypatch):
    """Section 7: a page that keeps the old channels says a channel is there that is not, and has none for one that is.
    A page open while the channel list changes is built again for the new list."""
    from review.core import inspector_panels
    from review.features.image_browser.cell_browser import tab_view as cbt
    from review.features.image_browser.controller import show_image_browser_subtab

    ctx = loaded_app._ctx
    assert show_image_browser_subtab(ctx, "Cell Browser")
    chans = list(cbt.cell_browser_channels(ctx))
    assert inspector_panels.press(ctx.widgets.get("_cell_browser_lut_btn"))
    binder = ctx.widgets.get("_cell_browser_binder")
    assert {f"cb_lut_{c}" for c in chans} <= {b.spec.id for b in binder.controls()}
    monkeypatch.setattr(cbt, "cell_browser_channels", lambda _ctx: [*chans, "NEWCHAN"])
    cbt.cell_browser_refresh_lut_rows(ctx)
    ids = {b.spec.id for b in binder.controls()}
    assert "cb_lut_NEWCHAN" in ids and "cb_tint_NEWCHAN" in ids
    assert {f"cb_lut_{c}" for c in chans} <= ids


def test_pressing_brightness_opens_it_on_the_appearance_tab(loaded_app):
    """Brightness is a row of the Appearance tab (how the crops are drawn), as it was before it was an owned page: the page
    it opens must be shown on that tab, not on Data, which is where a page made without a tab opens."""
    from review.core import inspector_panels, inspector_service
    from review.features.image_browser.controller import show_image_browser_subtab

    ctx = loaded_app._ctx
    assert show_image_browser_subtab(ctx, "Cell Browser")
    inspector_service.pop(ctx)
    assert inspector_panels.press(ctx.widgets.get("_cell_browser_lut_btn"))
    assert inspector_service.inspector(ctx).currentTab() == "appearance"


def test_the_brightness_page_is_rebuilt_in_place_under_a_page_pushed_over_it(loaded_app, monkeypatch):
    """A colour page opened from a swatch sits over the Brightness page. A channel change then builds Brightness again
    where it stands: the colour page stays on top, and leaving it shows Brightness with the new channel (popping the top
    page and pressing the row would close the colour page, and left Brightness shut when the inspector had been opened for
    the colour page alone)."""
    import shiboken6
    from PySide6.QtWidgets import QLabel

    from review.core import inspector_panels, inspector_service
    from review.features.image_browser.cell_browser import tab_view as cbt
    from review.features.image_browser.controller import show_image_browser_subtab

    ctx = loaded_app._ctx
    assert show_image_browser_subtab(ctx, "Cell Browser")
    chans = list(cbt.cell_browser_channels(ctx))
    inspector_service.pop(ctx)
    assert inspector_panels.press(ctx.widgets.get("_cell_browser_lut_btn"))
    brightness = inspector_service.inspector(ctx).currentWidget()
    over = QLabel("a colour page")
    assert inspector_service.push(ctx, "cell_browser/colour/x", "colour", over, tab="appearance")
    monkeypatch.setattr(cbt, "cell_browser_channels", lambda _ctx: [*chans, "NEWCHAN"])
    cbt.cell_browser_refresh_lut_rows(ctx)
    assert inspector_service.inspector(ctx).currentWidget() is over, "the page on top was closed"
    assert shiboken6.isValid(brightness)
    assert "cb_lut_NEWCHAN" in {b.spec.id for b in ctx.widgets.get("_cell_browser_binder").controls()}
    inspector_service.pop(ctx)
    assert inspector_service.inspector(ctx).currentWidget() is brightness


def test_a_page_s_measured_pixels_are_what_each_channel_s_slider_spans_and_a_drag_sets_the_shared_lut(loaded_app,
                                                                                                    qtbot):
    """Design tracker P3, in the order the app runs it: the loader's thread measures each channel's pixels as it
    composes a page and hands them to the controller with each cell; the Brightness page opened afterwards spans them,
    and letting go of a handle writes the shared LUT as typing does. (This fixture's plate has no cells to compose,
    so the loader's payload is delivered to the controller's real sink by hand.)"""
    from PySide6.QtCore import QPoint, Qt

    from review.core import inspector_panels
    from review.features.image_browser.cell_browser import controller as ctl
    from review.features.image_browser.cell_browser import tab_view as cbt
    from review.features.image_browser.cell_browser.collect import CellDescriptor
    from review.features.image_browser.controller import show_image_browser_subtab

    ctx = loaded_app._ctx
    assert show_image_browser_subtab(ctx, "Cell Browser")
    chan = next(iter(cbt.cell_browser_channels(ctx)))
    desc = CellDescriptor(well="A1", fov="1", tp_token="1", timepoint_h=0.0, filename="f", nucleus_id="7",
                          row_idx=0, centroid_row=None, centroid_col=None)
    ctl.on_cell_ready(ctx, {"gen": ctx.runtime.cell_browser.gen or 0, "index": 0, "rgb": None, "desc": desc,
                            "extents": {chan.lower(): (30.0, 4030.0)}})
    assert inspector_panels.press(ctx.widgets.get("_cell_browser_lut_btn"))
    page = ctx.widgets.get("_cell_browser_binder").widget(f"cb_lut_{chan}")
    slider = page.slider
    assert not slider.isHidden() and slider.extent() == (30.0, 4030.0)

    slider.resize(300, slider.height())
    left, right = slider._track()
    y = slider.height() // 2
    qtbot.mousePress(slider, Qt.LeftButton, pos=QPoint(round(right), y))
    qtbot.mouseMove(slider, QPoint(round(left + 0.6 * (right - left)), y))
    qtbot.mouseRelease(slider, Qt.LeftButton, pos=QPoint(round(left + 0.6 * (right - left)), y))
    low, high = slider.values()
    assert high < 4030.0
    assert loaded_app._app_state.image_view.get_lut(chan) == (low, high)
