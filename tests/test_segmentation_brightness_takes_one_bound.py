"""Segmentation's Brightness applies a change to one bound with the other left open (#1385 review row B2).

The image's range is resolved a bound at a time — a blank or "auto" field falls back to the data's own min or max
(``display_view.review_image_resolve_lut``) — so typing only a maximum applied it before the range page arrived. The
range page speaks only for a whole range, and on its own a one-sided edit emitted nothing: the field showed a value
the image was not drawn with. Driven through the real panel's fields.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def _build(qtbot, monkeypatch, *, stub_apply: bool):
    """The Segmentation panel in the minimal shell with its Brightness page open. With *stub_apply* the view's apply
    entry points record what they are given; without it the real ones run (the redraw alone is stubbed)."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.preview import panel_view
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    frame = QWidget()
    QVBoxLayout(frame)
    # In the splitter the desk inspector docks beside (``app_shell_view``), so the Brightness page can open.
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QSplitter

    split = QSplitter(Qt.Horizontal)
    split.addWidget(frame)
    window.setCentralWidget(split)
    window._h_pane = split
    window.resize(1400, 900)
    window.show()
    from review.core import inspector_panels
    from review.features.preview import controls

    committed = []
    if stub_apply:
        monkeypatch.setattr(controls, "review_image_set_lut", lambda c, lo, hi: committed.append((lo, hi)))
        monkeypatch.setattr(controls, "review_image_auto_lut", lambda c: committed.append("auto"))
    else:
        from review.features.image_browser.review_image import display_view

        monkeypatch.setattr(display_view, "refresh_review_image_ctx", lambda c: None)
    panel_view.build_review_image_panel(ctx, frame)
    assert inspector_panels.press(ctx.widgets.get("_review_lut_btn")), "the Brightness row did not open"
    return ctx, committed


@pytest.fixture
def panel(qtbot, monkeypatch):
    return _build(qtbot, monkeypatch, stub_apply=True)


@pytest.fixture
def real_panel(qtbot, monkeypatch):
    return _build(qtbot, monkeypatch, stub_apply=False)


@pytest.mark.parametrize("low, high, applied", [("", "2500", (None, 2500.0)), ("auto", "2500", (None, 2500.0)),
                                                ("120", "", (120.0, None))])
def test_one_bound_alone_is_applied(panel, low, high, applied):
    ctx, committed = panel
    low_edit, high_edit = ctx.widgets.get("_review_lmin_entry"), ctx.widgets.get("_review_lmax_entry")
    low_edit.setText(low)
    high_edit.setText(high)
    (high_edit if high else low_edit).editingFinished.emit()
    assert committed == [applied], committed


def test_a_whole_range_is_applied_once(panel):
    ctx, committed = panel
    low_edit, high_edit = ctx.widgets.get("_review_lmin_entry"), ctx.widgets.get("_review_lmax_entry")
    low_edit.setText("120")
    high_edit.setText("2500")
    high_edit.editingFinished.emit()
    assert committed == [(120.0, 2500.0)], committed


def test_typing_only_the_high_bound_leaves_the_data_minimum_and_the_typed_high_in_the_state(real_panel):
    """End to end through the real ``review_image_set_lut``: a bound left open is the data's own, so the channel's saved range
    (``image_view.lut_by_channel``, which the drawing reads) is the image's minimum and the typed maximum."""
    import numpy as np

    ctx, _committed = real_panel
    ctx.state.review_image.last_fluor_arr = np.array([[30.0, 100.0], [250.0, 4000.0]], dtype=np.float32)
    chan = str(ctx.state.channel.active_image_channel).lower()
    low_edit, high_edit = ctx.widgets.get("_review_lmin_entry"), ctx.widgets.get("_review_lmax_entry")
    low_edit.setText("")
    high_edit.setText("2500")
    high_edit.editingFinished.emit()
    assert ctx.state.image_view.lut_by_channel[chan] == (30.0, 2500.0)


def test_a_float_image_shows_its_true_range_not_one_rounded_to_whole_numbers(real_panel):
    """The saved range of a 0–1 image is 0.02 to 0.85; the page shows those, not 0 and 1 (``.0f`` rounded them, and then
    read the rounded text back as the other bound of a one-sided edit)."""
    ctx, _committed = real_panel
    chan = str(ctx.state.channel.active_image_channel).lower()
    ctx.state.image_view.lut_by_channel[chan] = (0.02, 0.85)
    ctx.widgets.get("_review_image_binder").refresh()
    low_edit, high_edit = ctx.widgets.get("_review_lmin_entry"), ctx.widgets.get("_review_lmax_entry")
    assert (low_edit.text(), high_edit.text()) == ("0.02", "0.85")
    ctx.widgets.get("_review_image_binder").refresh()                  # a refresh puts back what it read: nothing drifts
    assert (low_edit.text(), high_edit.text()) == ("0.02", "0.85")


def test_reset_returns_to_the_range_of_the_channel_now_shown(real_panel):
    """Reset is the range on screen when the page opened, and after a channel switch the range of the new channel: it
    used to put back the previous channel's numbers."""
    ctx, _committed = real_panel
    binder = ctx.widgets.get("_review_image_binder")
    first = str(ctx.state.channel.active_image_channel)
    ctx.state.image_view.lut_by_channel[first.lower()] = (100.0, 900.0)
    ctx.state.image_view.lut_by_channel["other"] = (5.0, 50.0)
    binder.refresh()
    page = ctx.widgets.get("_review_lut_page")
    assert (page.low_edit.text(), page.high_edit.text()) == ("100", "900")
    ctx.state.channel.active_image_channel = "other"
    binder.refresh()                                                   # the channel switch's refresh
    assert (page.low_edit.text(), page.high_edit.text()) == ("5", "50")
    page.low_edit.setText("7")
    page.reset_button.click()
    assert (page.low_edit.text(), page.high_edit.text()) == ("5", "50")
