"""The range slider on an Image Table LUT row (design tracker P3).

A LUT row's min and max fields say *what* the display window is; the slider
between them shows *where* it sits in the channel's data, and sets it by
dragging. The track spans the channel's data over the last Generate
(``ImageTableState.data_range_by_channel``, filled by the pooling pass in
``_auto_lut``); before any Generate there is no extent, and the slider is
disabled with a tooltip that says why.

A drag writes the numbers into the two fields as it goes and commits once, on
release, exactly as typing a number and leaving the field does: the specs get
``lut_min``/``lut_max`` and the table is marked "edited — press Generate". The
Image Table draws only on Generate, so the slider keeps that model rather than
re-rendering a plate-wide grid on every pixel of a drag.
"""
from __future__ import annotations

from widgets.range_slider import RangeSlider

from review.features.image_browser.image_table.image_compose import _binary_base

_NO_EXTENT_TIP = "Generate the table to drag the range along this channel's data"
_TIP = "Drag either end to set the display range; the fields beside it take an exact number"


def _base(channel: str) -> str:
    return _binary_base(channel).strip().lower()


def build_lut_slider(ctx, parent, specs, fields, fmt, on_commit) -> RangeSlider:
    """The slider for one LUT row. ``fields`` is the row's ``(min_edit, max_edit)``,
    ``fmt`` formats a number the way the fields show it, and ``on_commit`` is the
    row's own "a LUT value changed" call."""
    slider = RangeSlider(parent)
    slider.setObjectName("ITBLutSlider")
    base = _base(specs[0].channel)
    sync_lut_slider(ctx, slider, base, specs)

    def _shown(lo: float, hi: float) -> None:
        fields[0].setText(fmt(lo))
        fields[1].setText(fmt(hi))

    def _committed(lo: float, hi: float) -> None:
        _shown(lo, hi)
        for cs in specs:
            cs.lut_min, cs.lut_max = float(lo), float(hi)
        on_commit()

    slider.rangeChanged.connect(_shown)
    slider.rangeCommitted.connect(_committed)
    rt = ctx.runtime.image_table
    if rt.lut_sliders is None:
        rt.lut_sliders = []
    rt.lut_sliders.append((base, slider, specs))
    slider.destroyed.connect(lambda *_a, _row=(base, slider, specs): _forget(ctx, _row))
    return slider


def _forget(ctx, row) -> None:
    rows = getattr(ctx.runtime.image_table, "lut_sliders", None) or []
    if row in rows:
        rows.remove(row)


def sync_lut_slider(ctx, slider: RangeSlider, base: str, specs) -> None:
    """Span the channel's data, and put the handles on the window the table draws:
    the row's own limits, else the pooled Auto window, else the whole extent."""
    st = ctx.state.image_table
    extent = (getattr(st, "data_range_by_channel", None) or {}).get(base)
    slider.setExtent(*(extent or (None, None)))
    slider.setToolTip(_TIP if extent else _NO_EXTENT_TIP)
    if not extent:
        return
    pooled = (getattr(st, "auto_lut_by_channel", None) or {}).get(base) or extent
    cs0 = specs[0]
    lo = cs0.lut_min if cs0.lut_min is not None else pooled[0]
    hi = cs0.lut_max if cs0.lut_max is not None else pooled[1]
    slider.setValues(float(lo), float(hi))


def sync_all_lut_sliders(ctx) -> None:
    """After a Generate: every live LUT row's slider takes the new extent."""
    for base, slider, specs in list(getattr(ctx.runtime.image_table, "lut_sliders", None) or []):
        sync_lut_slider(ctx, slider, base, specs)
