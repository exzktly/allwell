"""Room above a histogram for its key.

A histogram's key goes where matplotlib's "best" placement finds the least data, and over bars that reach the top
across the whole axis there is no such place: the UX review found the Distribution key written over its bars (U8).
Rather than move the key out of the axes, the y axis is raised until the key fits above the tallest bar or curve —
measured in pixels once the panel has its final size, because the key's height in data units depends on the panel's
height (a phone's is not a desk's). The same shape as Bar Plots' ``fit_relative_headroom``: the style pass calls
:func:`fit_room_for_key` as the axes' ``_aw_fit_to_panel``, and each fit starts from the limits the renderer drew, so
a resize does not ratchet the axis up. A y range set since (typed in Properties) is left alone.
"""

from __future__ import annotations

from ui import theme

#: Kept between the key's lower edge and the highest bar or curve beneath it: the tightest gap the theme spaces by.
_KEY_CLEARANCE = theme.Spacing.xs
#: The most of the panel's height the key may take: past it the data would be squeezed into a strip, and the key is
#: left where "best" put it.
_MOST_SHARE = 0.5


def _ink_tops(ax) -> list[float]:
    """The data-unit tops of what is drawn on *ax*: every bar, and every curve's highest finite point."""
    tops = [float(p.get_y() + p.get_height()) for p in ax.patches if p.get_visible()]
    for line in ax.lines:
        ys = [float(y) for y in line.get_ydata() if y == y and abs(float(y)) != float("inf")]
        if line.get_visible() and ys:
            tops.append(max(ys))
    return tops


def keep_room_for_key(ax) -> None:
    """Have the style pass raise *ax*'s top until its key fits above the data drawn so far. Call it once the bars and
    curves are drawn and before anything spanning the axis (a threshold line) is."""
    tops = _ink_tops(ax)
    if not tops:
        return
    top, drawn = max(tops), ax.get_ylim()
    ax._aw_fit_to_panel = lambda fig, a, _top=top, _ylim=drawn: fit_room_for_key(fig, a, _top, _ylim)


def fit_room_for_key(fig, ax, top: float, drawn_ylim) -> None:
    """Raise *ax*'s upper y limit so a visible key stands clear above *top*, from the limits the renderer drew."""
    if ax.get_ylim() != tuple(drawn_ylim) and getattr(ax, "_aw_key_room", None) != ax.get_ylim():
        return                                        # someone else set the range since
    ax.set_ylim(*drawn_ylim)
    legend = ax.get_legend()
    if legend is not None and legend.get_visible():
        height = ax.bbox.height
        # The key stands its border pad below the axes' top (``borderaxespad``, in units of its font size).
        pad = legend.borderaxespad * legend.prop.get_size_in_points() * fig.dpi / 72.0
        key = legend.get_window_extent(fig.canvas.get_renderer()).height + pad + _KEY_CLEARANCE
        lo, hi = drawn_ylim
        if height > 0 and key < height * _MOST_SHARE and top > lo:
            needed = lo + (top - lo) * height / (height - key)
            if needed > hi:
                ax.set_ylim(lo, needed)
    ax._aw_key_room = ax.get_ylim()
