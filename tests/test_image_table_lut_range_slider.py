"""Image Table's LUT row sets its display range by dragging (design tracker P3).

The row's min and max were two text fields and nothing else, so a range could be
typed but not seen against the data. A range slider now sits between them,
spanning the channel's data over the last Generate. These tests drive the real
row builder (``builder_view._lut_row``) and the real pooling pass, and read the
window the render seam would draw (``image_compose._parse_lut``), not the
slider's own state.
"""
from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

pytest.importorskip("PySide6")

from review.features.image_browser.image_table import _auto_lut as A  # noqa: E402
from review.features.image_browser.image_table import builder_view as B  # noqa: E402
from review.features.image_browser.image_table._lut_slider import sync_all_lut_sliders  # noqa: E402
from tests.test_image_table_builder_shelf import _fake_ctx  # noqa: E402
from widgets.range_slider import RangeSlider  # noqa: E402


_HOSTS: list = []    # a host with no parent is deleted with its last Python reference, taking the slider with it


def _row(qtbot, ctx, cs):
    host = QWidget()
    _HOSTS.append(host)
    qtbot.addWidget(host)
    QVBoxLayout(host).addWidget(B._lut_row(ctx, cs.channel, [cs]))
    host.resize(900, 60)
    host.show()
    qtbot.waitExposed(host)
    slider = host.findChild(RangeSlider)
    lo, hi = (e for e in host.findChildren(QLineEdit) if e.objectName() == "ITBLutEdit")
    return slider, lo, hi


def _ctx_and_spec():
    ctx = _fake_ctx(wells=["A01", "A02"], channels=["gfp"], timepoints=["T01"])
    return ctx, B.builder_spec(ctx).rows.channels[0]


def test_before_any_generate_the_slider_is_disabled_and_says_why(qtbot):
    ctx, cs = _ctx_and_spec()
    slider, _lo, _hi = _row(qtbot, ctx, cs)
    assert slider is not None and not slider.isEnabled()
    assert "Generate" in slider.toolTip()


def test_dragging_the_high_handle_sets_the_range_the_table_draws(qtbot, monkeypatch):
    ctx, cs = _ctx_and_spec()
    ctx.state.image_table.data_range_by_channel = {"gfp": (0.0, 1000.0)}
    monkeypatch.setattr(B, "_schedule_apply", lambda _ctx: None)
    monkeypatch.setattr(B, "_refresh_shape", lambda *_a: None)
    slider, lo_field, hi_field = _row(qtbot, ctx, cs)
    assert slider.isEnabled() and slider.values() == (0.0, 1000.0)    # Auto, unpooled: the handles span the data

    left, right = slider._track()
    y = slider.height() // 2
    at = lambda frac: QPoint(round(left + frac * (right - left)), y)      # noqa: E731
    qtbot.mousePress(slider, Qt.LeftButton, pos=at(1.0))
    qtbot.mouseMove(slider, at(0.25))
    dragged = float(round(slider._value_of(at(0.25).x())))             # the 0–1000 extent snaps to whole numbers
    assert abs(dragged - 250) <= 10 and hi_field.text() == str(int(dragged))   # the field follows the drag
    assert cs.lut_max is None                                           # and nothing is committed until release
    qtbot.mouseRelease(slider, Qt.LeftButton, pos=at(0.25))

    assert (cs.lut_min, cs.lut_max) == (0.0, dragged)
    assert (lo_field.text(), hi_field.text()) == ("0", str(int(dragged)))
    assert B._rt(ctx).builder_dirty is True                             # "edited — press Generate"
    # What the debounced apply does on its way to Generate: the spec's channel options become the render seam's.
    from review.features.image_browser.image_table.image_compose import _parse_lut
    from review.features.image_browser.image_table.state import spec_to_state_fields
    ctx.state.image_table.channel_opts = spec_to_state_fields(B.builder_spec(ctx))["channel_opts"]
    assert _parse_lut(ctx, 0, "GFP") == (0.0, dragged)


def test_a_generate_measures_a_channel_with_a_set_range_too(qtbot, monkeypatch):
    """The pooling pass pools only Auto channels, but the slider of a channel with typed limits still needs the
    data's extent: a channel the user has already set must not lose its slider."""
    ctx, cs = _ctx_and_spec()
    cs.lut_min, cs.lut_max = 10.0, 20.0
    frames = {"A01": np.array([[5.0, 40.0]]), "A02": np.array([[2.0, 90.0]])}
    monkeypatch.setattr(A, "_find_ratio_for_channel", lambda _ctx, _c: None)
    monkeypatch.setattr(A, "_load_array", lambda _ctx, _cache, well, *_a, **_k: frames[well])
    monkeypatch.setattr(A, "is_raw_fallback", lambda *_a: False)
    monkeypatch.setattr(A, "_row_display_opts", lambda *_a: (True, False, ""))
    monkeypatch.setattr(A, "_parse_lut", lambda *_a: (10.0, 20.0))
    cells = [[{"chan": "GFP", "well": w, "tp": "T01", "fov": "1"} for w in ("A01", "A02")]]
    A._compute_auto_luts(ctx, cells, {}, None)
    assert ctx.state.image_table.data_range_by_channel == {"gfp": (2.0, 90.0)}
    assert ctx.state.image_table.auto_lut_by_channel == {}             # a set range is still not pooled

    slider, _lo, _hi = _row(qtbot, ctx, cs)
    sync_all_lut_sliders(ctx)
    assert slider.isEnabled()
    assert (slider.extent(), slider.values()) == ((2.0, 90.0), (10.0, 20.0))


def test_the_low_handle_cannot_pass_the_high_one(qtbot):
    slider = RangeSlider()
    qtbot.addWidget(slider)
    slider.resize(300, 30)
    slider.show()
    slider.setExtent(0.0, 100.0)
    slider.setValues(20.0, 40.0)
    left, right = slider._track()
    y = slider.height() // 2
    at = lambda frac: QPoint(round(left + frac * (right - left)), y)      # noqa: E731
    qtbot.mousePress(slider, Qt.LeftButton, pos=at(0.2))
    qtbot.mouseMove(slider, at(0.9))
    qtbot.mouseRelease(slider, Qt.LeftButton, pos=at(0.9))
    assert slider.values() == (40.0, 40.0)


def test_the_keys_move_the_focused_handle_and_tab_steps_to_the_other(qtbot):
    slider = RangeSlider()
    qtbot.addWidget(slider)
    slider.show()
    slider.setExtent(0.0, 100.0)
    slider.setValues(20.0, 40.0)
    committed = []
    slider.rangeCommitted.connect(lambda lo, hi: committed.append((lo, hi)))
    slider.setFocus()
    slider._active = 0
    qtbot.keyClick(slider, Qt.Key_Right)
    qtbot.keyClick(slider, Qt.Key_Tab)
    qtbot.keyClick(slider, Qt.Key_PageDown)
    assert committed == [(21.0, 40.0), (21.0, 30.0)]
