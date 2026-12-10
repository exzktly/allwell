"""The crop strip's panels start above its caption as matplotlib wraps it.

The strip left its caption the bottom 36 % of the figure. In the site detail at a 1280 × 800 desk, a 344 px column
about 125 px tall, the caption wrapped to three lines and was drawn across the row of crops
(``SMALL_SCREEN_FIT_TRACKER.md`` F12). Wrong implementation: any fixed share, which a narrow enough figure outgrows.
"""

from __future__ import annotations

import pytest

pytest.importorskip("matplotlib")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from review.features.nanowell.image_compute import Crop  # noqa: E402
from review.features.nanowell.renderer import render_crop_strip  # noqa: E402


def _caption_top_px(fig) -> float:
    """The top of the caption as matplotlib draws it: its wrapped text, measured by matplotlib."""
    t = next(t for t in fig.texts if t.get_gid() == "nw-crop-caption")
    renderer = fig.canvas.get_renderer()
    wrapped = t._get_wrapped_text()
    with t._cm_set(text=wrapped):
        return t.get_window_extent(renderer).y1


def _caption_bottom_px(fig) -> float:
    t = next(t for t in fig.texts if t.get_gid() == "nw-crop-caption")
    with t._cm_set(text=t._get_wrapped_text()):
        return t.get_window_extent(fig.canvas.get_renderer()).y0


@pytest.mark.parametrize("w_px,h_px,dpi", [(344, 125, 150), (344, 180, 150), (900, 125, 150), (344, 125, 100)])
def test_the_crops_start_above_the_wrapped_caption(w_px, h_px, dpi):

    fig = Figure(figsize=(w_px / dpi, h_px / dpi), dpi=dpi)
    FigureCanvasAgg(fig)
    note = "The grid record has no montage for A01 at {tp} (ok)."
    crops = {tp: Crop(None, "", note.format(tp=tp)) for tp in ("t_c", "t_a")}
    render_crop_strip(fig, crops, ("A01", 1, 0))
    fig.canvas.draw()
    top = _caption_top_px(fig)
    renderer = fig.canvas.get_renderer()
    bottom = _caption_bottom_px(fig)
    assert bottom >= 0, f"{w_px}×{h_px}: the caption runs {-bottom:.0f} px off the figure's bottom edge"
    for ax in fig.axes:
        assert ax.get_window_extent(renderer).y0 >= top, (
            f"{w_px}×{h_px}: a crop starts at {ax.get_window_extent(renderer).y0:.0f} px, the caption ends at {top:.0f}")
