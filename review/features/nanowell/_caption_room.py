"""How much of a figure's height a caption drawn with ``wrap=True`` takes once matplotlib has wrapped it.

A figure that leaves its caption a fixed share of its height — the crop strip's bottom 36 % — draws the caption over
its panels when the figure is narrow enough for the caption to wrap to more lines than that share holds: the site
detail at a 1280 × 800 desk, a 344 px column, laid three lines of caption across its row of crops
(``SMALL_SCREEN_FIT_TRACKER.md`` F12). This measures the wrapped caption the way matplotlib wraps it, so the panels
can start above it.
"""

from __future__ import annotations

from matplotlib.font_manager import FontProperties

#: Line height as a multiple of the font size: matplotlib's own default ``linespacing``.
LINE_SPACING = 1.2


def wrapped_lines(fig, text: str, fontsize: float, x: float) -> int:
    """How many lines *text* takes, left-aligned at figure fraction *x* with ``wrap=True``.

    matplotlib wraps a left-aligned text to the room between its *x* and the figure's right edge, a word at a time;
    this is that rule, measured with the figure's own renderer."""
    renderer = fig._get_renderer()      # the canvas's own, or an Agg one for a figure with no canvas
    room = fig.bbox.width * (1.0 - x)
    prop = FontProperties(size=fontsize)

    def width(s: str) -> float:
        return renderer.get_text_width_height_descent(s, prop, ismath=False)[0]

    lines, line = 0, ""
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            trial = f"{line} {word}" if line else word
            if line and width(trial) > room:
                lines += 1
                line = word
            else:
                line = trial
        lines += 1
    return max(1, lines)


def caption_fraction(fig, text: str, fontsize: float, x: float, y: float) -> float:
    """The figure fraction from the bottom edge to the top of *text* drawn at (*x*, *y*) with ``wrap=True``."""
    height = fig.bbox.height
    if height <= 0:
        return y
    line_px = fontsize * fig.dpi / 72.0 * LINE_SPACING
    return y + wrapped_lines(fig, text, fontsize, x) * line_px / height
