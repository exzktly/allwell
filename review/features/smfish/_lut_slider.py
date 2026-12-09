"""The range slider under the smFISH Display page's LUT min / max (design tracker P3).

The fields hold text — a number, or blank for that end of the image — and the slider spans the frame on screen
(``runtime.smfish.current_log_img``). A drag writes numbers into both fields as it goes; letting go writes the pair
to the state and redraws once.
"""
from __future__ import annotations

import numpy as np

from widgets.range_slider import RangeSlider

SLIDER = "_smfish_lut_slider"


def build_lut_slider(ctx, parent, apply) -> RangeSlider:
    """The slider, registered so a redraw can sync it; *apply(lo, hi)* writes the range and redraws."""
    slider = RangeSlider(parent)
    slider.setObjectName("SmfishLutSlider")
    slider.setToolTip("Drag either end to set the display range; the fields above take an exact number")

    def _shown(lo: float, hi: float) -> None:
        for name, value in (("_smfish_lut_min_edit", lo), ("_smfish_lut_max_edit", hi)):
            edit = ctx.widgets.get_or_none(name)
            if edit is not None:
                edit.setText(f"{value:g}")

    slider.rangeChanged.connect(_shown)
    slider.rangeCommitted.connect(lambda lo, hi: apply(lo, hi) if hi > lo else None)
    ctx.widgets.register(SLIDER, slider)
    sync_lut_slider(ctx)
    return slider


def sync_lut_slider(ctx) -> None:
    """Span the frame on screen, handles on the typed limits (an end left blank sits at the image's own)."""
    import shiboken6

    slider = ctx.widgets.get_or_none(SLIDER)
    if slider is None or not shiboken6.isValid(slider):
        return
    img = ctx.runtime.smfish.current_log_img
    values = np.asarray(img, dtype="float64") if img is not None else np.empty(0)
    values = values[np.isfinite(values)]
    if not values.size:
        slider.setExtent(None, None)
        return
    lo, hi = float(values.min()), float(values.max())
    slider.setExtent(lo, hi)
    slider.setValues(_number(ctx.state.smfish.lut_min, lo), _number(ctx.state.smfish.lut_max, hi))


def _number(text, fallback: float) -> float:
    try:
        return float(str(text or "").strip())
    except ValueError:
        return fallback
