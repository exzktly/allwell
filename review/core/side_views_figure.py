"""The side-views figure: the XY image, a YZ strip to its right and an XZ strip under it, in one matplotlib figure.

Pure matplotlib and numpy (no Qt), in ``core`` because the Segmentation page, the Tracking film and Batch Export (removable features) all draw it, so the page's canvas, a Batch Export of it and a headless report all call
:func:`draw_side_views`. What is drawn, and why:

* **XY** is the page's own composed image (``ctx.runtime.review_image.base_rgb``, outlines and all: cells on the shown plane
  solid, a cell's footprint dashed on a plane it is not on, the focused cell in its own ink), cropped to the shown region.
* **XZ** (under XY, same x scale) and **YZ** (right of XY, same y scale) are the strips of :func:`review.domain.side_views.side_cuts`,
  in the page's brightness range and tint. Where the run left a 3-D label volume, each cell's cut is outlined solid in the
  app's outline ink and the focused cell's in the accent, 2 px.
* A **crosshair** in the accent ink with a small gap at its centre (the pixel under it stays visible), and the plane line in
  both strips.
* A **corner text block**: the Z stretch and the true plane spacing (words, never colour alone), then the crosshair's x / y and
  the plane. On a phone only the XZ strip is drawn, with that text in its corner.

Z is drawn at true micrometre aspect, stretched by the smallest whole factor that brings a strip to ``MIN_STRIP_PX`` screen
pixels when true scale is thinner (``review.domain.side_views.plan_stretch``, Q161). Colours are ``ui.theme`` tokens.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

# Set on every axes drawn here, so the Properties style pass (``plot_style.apply_export_style_prefs``) leaves the figure whole: it
# is laid out around its own measured tick labels (:func:`_tick_label_px`) and is images. Defined beside the pass that reads it.
from review.core.plot_style import OWN_STYLE_ATTR
from review.domain import side_views as sv
from ui import theme

#: Pixels of margin around the axes and of the gap between the XY image and a strip. The width the XZ tick labels take is
#: measured (:func:`_tick_label_px`), not named.
_PAD = 6
_GAP = 8
#: Matplotlib's own default distance of a tick label from its tick (``ytick.major.pad``), in points; ``_style`` sets the tick
#: length to 2 points.
_TICK_LENGTH_PT = 2.0
_TICK_PAD_PT = 3.5
#: A focused cell's outline is this many times as thick as the others', which are one hairline.
_FOCUS_WEIGHT = 2


@dataclass(frozen=True)
class SideInputs:
    """Everything one drawing needs."""

    rgb: np.ndarray                      # the composed XY image (full field)
    cuts: sv.SideCuts | None             # ``None`` while the stack is still being read: XY alone is drawn
    depth: int
    plane: int | None                    # the shown page of the stack, ``None`` when no single plane is shown
    plane_numbers: tuple[int, ...] | None  # the acquisition's number of each page, ``None``: 1..depth
    aspect: float | None                 # ``side_views.plane_aspect``; ``None``: scale not recorded
    um_per_plane: float | None
    um_per_px: float | None              # the pixel size, which the Z line names when it is not recorded
    lut: tuple[float, float]
    tint: tuple[int, int, int]
    included: frozenset | None = None    # label ids drawn in a strip (``None``: all)
    focused: int | None = None           # the focused cell's label id
    phone: bool = False                  # XZ only
    note: str = ""                       # said in the corner beside the strips (they are the raw planes, not the Stage's)
    message: str = ""                    # drawn in the strips' place while they cannot be (reading, unreadable, mismatch, uneven)
    crosshair: bool = True               # the crosshair and its x / y readout (off for a maximum over a whole field: no cut is drawn)
    publication: bool = False            # drawn for a file (white page, ``theme.CPub`` inks) rather than for the screen


@dataclass(frozen=True)
class _Inks:
    bg: str
    text: str
    edge: str


def _inks(inp: SideInputs) -> _Inks:
    """The background, the text and the edge ink: the screen's, or the publication page's for a file."""
    if inp.publication:
        return _Inks(theme.CPub.bg, theme.CPub.text_muted, theme.CPub.spine)
    return _Inks(theme.Colors.plot_bg, theme.Colors.text_secondary, theme.Colors.hairline)


def _px(points_dpi: float, px: float) -> float:
    return px * 72.0 / points_dpi


def _hairline_px() -> float:
    """One hairline, the thickness of every line the figure draws (``theme.Metrics.hairline``), in screen pixels."""
    return float(theme.Metrics.hairline)


def _tick_label_px(labels: list[str] | tuple[str, ...], dpi: float) -> float:
    """The width, in pixels at *dpi*, the XZ strip's tick labels take left of the axes: the widest of *labels* set in the
    figure's tick type size (``theme.PlotType.small``, in points), plus the tick and the gap to it. Measured with
    matplotlib's own text layout, so it follows the type size rather than a number written beside it."""
    from matplotlib.textpath import TextPath

    widest_pt = max((TextPath((0, 0), str(t), size=theme.PlotType.small).get_extents().width for t in labels), default=0.0)
    return (widest_pt + _TICK_LENGTH_PT + _TICK_PAD_PT) * dpi / 72.0


def layout(width_px: float, height_px: float, region: sv.Region, depth: int, aspect: float | None,
           um_per_plane: float | None, phone: bool, dpi: float, tick_labels: list[str] | tuple[str, ...]) -> dict:
    """Where everything goes, in pixels of a *width_px* x *height_px* figure, and the stretch that fits: ``scale`` (screen
    pixels to an image pixel), ``plan`` (:class:`~review.domain.side_views.StretchPlan`), and the ``xy`` / ``xz`` / ``yz``
    rectangles ``(left, top, width, height)`` from the figure's top-left. *dpi* and *tick_labels* size the margin the XZ
    tick labels take (:func:`_tick_label_px`). The stretch is chosen with the scale the figure ends
    up at, so a strip that the figure shrinks is stretched again until it is at least the minimum thick (three passes)."""
    left = _PAD + _tick_label_px(tick_labels, dpi)
    uw = max(1.0, width_px - left - _PAD)
    uh = max(1.0, height_px - 2 * _PAD)
    rw, rh = max(1, region.width), max(1, region.height)
    scale = min(0.75 * uw / rw, 0.75 * uh / rh)
    plan = sv.plan_stretch(depth, aspect, scale, um_per_plane)
    for _ in range(3):
        strip = depth * plan.aspect
        scale = min(uw / rw, (uh - _GAP) / (rh + strip)) if phone else min((uw - _GAP) / (rw + strip), (uh - _GAP) / (rh + strip))
        plan = sv.plan_stretch(depth, aspect, scale, um_per_plane)
    strip = depth * plan.aspect
    xy = (left, _PAD, rw * scale, rh * scale)
    xz = (left, _PAD + rh * scale + _GAP, rw * scale, strip * scale)
    yz = None if phone else (left + rw * scale + _GAP, _PAD, strip * scale, rh * scale)
    return {"scale": scale, "plan": plan, "xy": xy, "xz": xz, "yz": yz}


def plane_ticks(depth: int, plane_numbers) -> tuple[list[int], list[str]]:
    """``(pages, labels)``: the pages of a *depth*-page stack the strips mark with a tick (first, middle, last) and the plane
    number each is labelled with (the acquisition's own, else counted from 1). The one rule :func:`draw_side_views` draws with
    and :func:`layout`'s margin is measured from, so a surface that lays the figure out before drawing it reserves the same room."""
    d = max(1, int(depth))
    pages = [0, d // 2, d - 1] if d > 2 else list(range(d))
    labels = [str(int(plane_numbers[i]) if plane_numbers is not None and i < len(plane_numbers) else i + 1) for i in pages]
    return pages, labels


def _width_layout(width_px: float, region: sv.Region, depth: int, aspect: float | None, um_per_plane: float | None,
                  phone: bool, dpi: float, plane_numbers) -> dict:
    """The layout of a figure *width_px* wide and far taller than it needs, so the width alone decides the scale."""
    _pages, labels = plane_ticks(depth, plane_numbers)
    return layout(width_px, 8.0 * max(width_px, 1.0), region, max(1, depth), aspect, um_per_plane, phone, dpi, labels)


def fitted_height(width_px: float, region: sv.Region, depth: int, aspect: float | None, um_per_plane: float | None,
                  phone: bool, dpi: float, plane_numbers=None) -> int:
    """How tall a figure *width_px* wide (at *dpi*) must be to hold *region*'s image and its strips with nothing left over: what a
    surface that is sized by its width (the Tracking film's frame) asks for before it draws. *plane_numbers* label the ticks, whose
    width is part of the margin (:func:`plane_ticks`)."""
    _left, top, _w, height = _width_layout(width_px, region, depth, aspect, um_per_plane, phone, dpi, plane_numbers)["xz"]
    return int(math.ceil(top + height + _PAD))


#: The figure is held at the least height a figure this share as wide would need (:func:`readable_height`). A figure is laid out
#: from the room it is given, and one a screen leaves too little height is drawn at that height: an XY image a ninth of its width.
#: Half the width is where the image with its YZ strip beside it (the desk form) is still about a third of the figure.
READABLE_XY_SHARE = 0.5

#: The same for a phone's form (the XZ strip under the image, no YZ): the image has the figure's whole width, so a third of it is as
#: readable, and a phone held upright, whose room is as short as a screen's third, is not given a floor taller than that room.
READABLE_XY_SHARE_PHONE = 0.35


def readable_height(width_px: float, region: sv.Region, depth: int, aspect: float | None, um_per_plane: float | None,
                    phone: bool, dpi: float, plane_numbers=None) -> int:
    """The least height, in pixels, of a figure *width_px* wide: :func:`fitted_height` of a figure :data:`READABLE_XY_SHARE`
    (:data:`READABLE_XY_SHARE_PHONE` in a phone's form) as wide. A surface that can scroll holds its figure to this, so a short
    screen scrolls to the strips rather than squeezing the image."""
    share = READABLE_XY_SHARE_PHONE if phone else READABLE_XY_SHARE
    return fitted_height(width_px * share, region, depth, aspect, um_per_plane, phone, dpi, plane_numbers)


def xy_width(width_px: float, region: sv.Region, depth: int, aspect: float | None, um_per_plane: float | None,
             phone: bool, dpi: float, plane_numbers=None) -> float:
    """The width, in pixels, the XY image is drawn at in a figure *width_px* wide (at the height :func:`fitted_height` gives)."""
    return _width_layout(width_px, region, depth, aspect, um_per_plane, phone, dpi, plane_numbers)["xy"][2]


def render_rgba(inp: SideInputs, width_px: int, height_px: int, region: sv.Region | None = None, dpi: float = 100.0) -> tuple:
    """Draw *inp* with :func:`draw_side_views` into an off-screen figure of *width_px* x *height_px* pixels and return ``(rgba, drawn)``:
    the ``(height, width, 4)`` ``uint8`` picture and what the figure drew. Matplotlib's Agg canvas alone, so a Qt surface that is not
    a matplotlib canvas (the film's frame label) can show the figure."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(width_px / dpi, height_px / dpi), dpi=dpi)
    canvas = FigureCanvasAgg(fig)
    drawn = draw_side_views(fig, inp, region)
    canvas.draw()
    return np.asarray(canvas.buffer_rgba()).copy(), drawn


def _rect(fig_w: float, fig_h: float, box: tuple) -> list[float]:
    left, top, width, height = box
    return [left / fig_w, 1.0 - (top + height) / fig_h, width / fig_w, height / fig_h]


def _normalised(arr: np.ndarray, lut: tuple[float, float], tint) -> np.ndarray:
    from review.core.frame_render import lut_to_u8, tint_rgb

    return tint_rgb(lut_to_u8(arr, *lut), tint)


def _outline(ax, cols, rows, labels: np.ndarray, *, included, focused, dpi: float, colour: str, focus_colour: str) -> None:
    """Outline each label of the 2-D label cut *labels* (columns at the coordinates *cols*, rows at *rows*) solid, the focused one in
    its own ink and 2 px. Contours of each cell's own mask, so the line stays one pixel thin however Z is stretched."""
    ids = [int(i) for i in np.unique(labels) if i > 0 and (included is None or int(i) in included)]
    if focused is not None and focused in np.unique(labels) and focused not in ids:
        ids.append(int(focused))                        # the focused cell is always drawn: it is what the user asked about
    for nid in sorted(ids, key=lambda i: i == focused):
        mask = (labels == nid).astype(float)
        if mask.shape[0] < 2 or mask.shape[1] < 2:
            continue
        is_focus = nid == focused
        ax.contour(cols, rows, mask, levels=[0.5], colors=[focus_colour if is_focus else colour],
                   linewidths=_px(dpi, _hairline_px() * (_FOCUS_WEIGHT if is_focus else 1)))


def _style(ax, inks: _Inks, *, ticks: bool) -> None:
    setattr(ax, OWN_STYLE_ATTR, True)
    ax.set_facecolor(inks.bg)
    for spine in ax.spines.values():
        spine.set_color(inks.edge)
    ax.tick_params(colors=inks.text, labelsize=theme.PlotType.small, length=2)
    if not ticks:
        ax.set_xticks([])
        ax.set_yticks([])


def _cross(ax, x: int, y: int, region: sv.Region, gap: float, colour: str, lw: float) -> None:
    """The crosshair over the XY axes: two lines through ``(x, y)`` that leave a gap of *gap* image pixels at the centre."""
    for xs, ys in (((region.x0 - 0.5, x - gap / 2), (y, y)), ((x + gap / 2, region.x1 - 0.5), (y, y)),
                   ((x, x), (region.y0 - 0.5, y - gap / 2)), ((x, x), (y + gap / 2, region.y1 - 0.5))):
        ax.plot(xs, ys, color=colour, linewidth=lw, solid_capstyle="butt")


def corner_text(inp: SideInputs, plan: sv.StretchPlan) -> list[str]:
    """The lines of the corner block: the Z stretch and the true spacing, then the crosshair and the plane."""
    cuts = inp.cuts
    lines = sv.stretch_lines(plan, inp.um_per_px)
    if cuts is not None:
        number = None
        if inp.plane is not None:
            numbers = inp.plane_numbers
            number = int(numbers[inp.plane]) if numbers is not None and 0 <= inp.plane < len(numbers) else inp.plane + 1
        if inp.crosshair:
            lines += sv.readout(cuts.x, cuts.y, number)
        elif number is not None:
            lines.append(sv.plane_readout(number))
    if inp.note:
        lines.append(inp.note)
    return lines


def draw_side_views(fig, inp: SideInputs, region: sv.Region | None = None) -> dict:
    """Draw the side views into *fig* (cleared first) and return what was drawn: ``{"xy", "xz", "yz"}`` axes (``None`` for a
    strip not drawn), the ``layout`` and the corner ``text`` lines, for the page's click mapping and for tests."""
    fig.clear()
    dpi = float(fig.dpi)
    fw, fh = (float(v) for v in fig.bbox.size)         # pixels; a SubFigure has a bbox and no size in inches
    inks = _inks(inp)
    fig.patch.set_facecolor(inks.bg)
    h, w = inp.rgb.shape[:2]
    cuts = inp.cuts
    region = (cuts.region if cuts is not None else region) or sv.whole(w, h)
    d = max(1, inp.depth)
    ticks, labels = plane_ticks(d, inp.plane_numbers)
    lay = layout(fw, fh, region, d, inp.aspect, inp.um_per_plane, inp.phone, dpi, labels)
    plan, scale = lay["plan"], lay["scale"]
    accent, ink = theme.Colors.accent, theme.Colors.cell_outline

    ax_xy = fig.add_axes(_rect(fw, fh, lay["xy"]))
    ax_xy.imshow(inp.rgb, extent=(-0.5, w - 0.5, h - 0.5, -0.5), interpolation="nearest", aspect="auto")
    ax_xy.set_xlim(region.x0 - 0.5, region.x1 - 0.5)
    ax_xy.set_ylim(region.y1 - 0.5, region.y0 - 0.5)
    _style(ax_xy, inks, ticks=False)
    ax_xz = ax_yz = None
    if cuts is not None:
        a = plan.aspect
        zs = (np.arange(d) + 0.5) * a
        xs = np.arange(region.x0, region.x1)
        ys = np.arange(region.y0, region.y1)
        ax_xz = fig.add_axes(_rect(fw, fh, lay["xz"]), sharex=ax_xy)
        ax_xz.imshow(_normalised(cuts.xz, inp.lut, inp.tint), extent=(region.x0 - 0.5, region.x1 - 0.5, d * a, 0),
                     interpolation="nearest", aspect="auto")
        ax_xz.set_xlim(region.x0 - 0.5, region.x1 - 0.5)
        ax_xz.set_ylim(d * a, 0)
        _style(ax_xz, inks, ticks=True)
        ax_xz.set_xticks([])
        ax_xz.set_yticks([zs[i] for i in ticks])
        ax_xz.set_yticklabels(labels)
        if cuts.xz_labels is not None:
            _outline(ax_xz, xs, zs, cuts.xz_labels, included=inp.included, focused=inp.focused, dpi=dpi, colour=ink, focus_colour=accent)
        if inp.crosshair:
            ax_xz.axvline(cuts.x, color=accent, linewidth=_px(dpi, _hairline_px()))
        if inp.plane is not None:
            ax_xz.axhline(zs[min(inp.plane, d - 1)], color=accent, linewidth=_px(dpi, _hairline_px()))
        if lay["yz"] is not None:
            ax_yz = fig.add_axes(_rect(fw, fh, lay["yz"]), sharey=ax_xy)
            ax_yz.imshow(_normalised(cuts.yz, inp.lut, inp.tint), extent=(0, d * a, region.y1 - 0.5, region.y0 - 0.5),
                         interpolation="nearest", aspect="auto")
            ax_yz.set_xlim(0, d * a)
            ax_yz.set_ylim(region.y1 - 0.5, region.y0 - 0.5)
            _style(ax_yz, inks, ticks=True)
            ax_yz.set_yticks([])
            ax_yz.xaxis.tick_top()
            ax_yz.set_xticks([zs[i] for i in ticks])
            ax_yz.set_xticklabels(labels)
            if cuts.yz_labels is not None:
                _outline(ax_yz, zs, ys, cuts.yz_labels, included=inp.included, focused=inp.focused, dpi=dpi, colour=ink, focus_colour=accent)
            if inp.crosshair:
                ax_yz.axhline(cuts.y, color=accent, linewidth=_px(dpi, _hairline_px()))
            if inp.plane is not None:
                ax_yz.axvline(zs[min(inp.plane, d - 1)], color=accent, linewidth=_px(dpi, _hairline_px()))
        if inp.crosshair:
            _cross(ax_xy, cuts.x, cuts.y, region, theme.Spacing.sm / scale, accent, _px(dpi, _hairline_px()))
    if cuts is None and inp.message:
        left, top, bw, bh = lay["xz"]
        fig.text((left + bw / 2) / fw, 1.0 - (top + max(bh, 24) / 2) / fh, inp.message, ha="center", va="center",
                 color=inks.text, fontsize=theme.PlotType.body, wrap=True)
    text = corner_text(inp, plan)
    if cuts is not None:
        _draw_text(fig, ax_xz, lay, text, fw, fh, inp.note, inks.text, um_per_px=inp.um_per_px)
    return {"xy": ax_xy, "xz": ax_xz, "yz": ax_yz, "layout": lay, "text": text}


def _wrap_into(fig, ax, label, lines: list[str]) -> None:
    """Break *label*'s lines so none is wider than *ax* (a phone's strip is as wide as its image, which can be narrower than a
    sentence): measured with the figure's own renderer, wrapping each line at the character count that fits, never by a guess in pixels."""
    import textwrap

    try:
        renderer = fig.canvas.get_renderer()
        room = ax.get_window_extent(renderer).width * 0.98
        wide = label.get_window_extent(renderer).width
    except (AttributeError, RuntimeError):
        return                                                 # a figure with no renderer cannot be measured, and is left as drawn
    if wide <= room or wide <= 0:
        return
    longest = max(len(line) for line in lines)
    width = max(8, int(longest * room / wide))
    while True:
        wrapped = [piece for line in lines for piece in textwrap.wrap(line, width) or [""]]
        label.set_text("\n".join(wrapped))
        if label.get_window_extent(renderer).width <= room or width <= 8:
            return
        width -= 2


def _draw_text(fig, ax_xz, lay: dict, text: list[str], fw: float, fh: float, note: str = "", ink: str = theme.Colors.text_secondary,
               *, um_per_px: float | None) -> None:
    """The corner block: in the empty cell right of the XZ strip on a desk, inside the XZ strip's top-right corner on a phone
    (which has no YZ strip, so no empty cell)."""
    if lay["yz"] is not None:
        left, top, _w, _h = lay["xz"]
        x = fw - _PAD
        y = 1.0 - (top + 4) / fh
        fig.text(x / fw, y, "\n".join(text), ha="right", va="top", color=ink, fontsize=theme.PlotType.small, linespacing=1.4)
    else:
        lines = sv.stretch_lines(lay["plan"], um_per_px) + ([note] if note else [])
        label = ax_xz.text(0.99, 0.95, "\n".join(lines), transform=ax_xz.transAxes, ha="right", va="top",
                           color=ink, fontsize=theme.PlotType.small)
        _wrap_into(fig, ax_xz, label, lines)
