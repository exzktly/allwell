"""The range slider under the Playground's LUT min / max (design tracker P3).

The fields hold text ("auto" or a number) because "auto" re-derives the window
from the frame on every change (``controller._resolve_lut``); the slider spans
the frame on screen and shows the window drawn from it. A drag writes numbers
into the two fields as it goes and applies them once, on release — one redraw,
not one per field, since a Playground redraw recomputes the stage on screen.
"""
from __future__ import annotations

import numpy as np

from widgets.range_slider import RangeSlider

SLIDER = "_playground_lut_slider"


def build_lut_slider(ctx, parent, apply) -> RangeSlider:
    """The slider, registered so the controller can sync it after each redraw; *apply(lo, hi)* sets the range."""
    slider = RangeSlider(parent)
    slider.setObjectName("PlaygroundLutSlider")
    slider.setToolTip("Drag either end to set the display range; the fields above take an exact number")

    def _shown(lo: float, hi: float) -> None:
        for name, value in (("_playground_lmin_entry", lo), ("_playground_lmax_entry", hi)):
            edit = ctx.widgets.get_or_none(name)
            if edit is not None:
                edit.setText(f"{value:g}")

    slider.rangeChanged.connect(_shown)
    slider.rangeCommitted.connect(lambda lo, hi: apply(lo, hi) if hi > lo else None)
    ctx.widgets.register(SLIDER, slider)
    return slider                         # disabled until the first redraw syncs it


def sync_lut_slider(ctx, resolve) -> None:
    """Span the frame on screen, handles on the window it is drawn in (*resolve(pixels)* is the controller's
    ``_resolve_lut``, passed in so this module imports nothing of the feature); no frame, no slider to drag."""
    slider = ctx.widgets.get_or_none(SLIDER)
    if slider is None:
        return
    import shiboken6

    if not shiboken6.isValid(slider):
        return
    st = ctx.state.playground
    arr = st.display_arr
    values = np.asarray(arr, dtype="float64") if arr is not None else np.empty(0)
    values = values[np.isfinite(values)]
    if not values.size:
        slider.setExtent(None, None)
        return
    slider.setExtent(float(values.min()), float(values.max()))
    slider.setValues(*resolve(ctx, values))         # the finite pixels: Auto's min and max of a NaN are NaN
