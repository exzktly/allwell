"""The inspector's figure: one matplotlib function, :func:`draw_inspector`, that the card, the phone's Controls sheet, a Saved
Plots replay and the headless report all call. Pure matplotlib and numpy (no Qt).

Top to bottom: the cell's name; the ortho triplet (XY at the cell's centre plane, YZ and XZ through its centre) drawn by
``review.core.side_views_figure.draw_side_views`` into a sub-figure, so the Z stretch rule and its printed words are the side
views' and not a second copy; the surface (marching cubes of the cell's mask, ``accent`` with a light, its touching neighbours as
a faint ``accent2`` wireframe); the area on each plane; the run's numbers and the sentences. Colours are ``ui.theme`` tokens.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field, replace
import textwrap

import numpy as np

from review.domain import side_views as sv
from review.domain.scale_bar import bar_label
from review.features.cell_inspector import inspector_compute as ic
from ui import theme
from widgets.rc_lock import rc_overrides

#: The figure's width in inches: the card, a saved picture and the report all draw this design, the card scaled to its width.
FIG_W_IN = 3.6
#: Heights of the figure's fixed rows in inches: title, triplet, surface, area chart. The numbers row below them is as tall as
#: its lines (:func:`figure_height_in`), so a sentence is never drawn off the figure's foot.
_HEAD_IN, _TRIPLET_IN, _SURFACE_IN, _AREAS_IN = 0.6, 3.2, 2.3, 1.45
#: The numbers row: its top margin, the step between two lines and its bottom margin, in inches.
_NUMS_TOP_IN, _LINE_IN, _NUMS_FOOT_IN = 0.14, 0.2, 0.1
#: The step between two notes under the surface, in inches, and the first one's height above the row's foot.
_NOTE_STEP_IN, _NOTE_FOOT_IN = 0.17, 0.05
#: The longest line of a sentence in the numbers row, in characters: a longer sentence goes on over the next line, so it stays
#: inside :data:`FIG_W_IN` at ``PlotType.small``.
_WRAP_CHARS = 56
#: A saved picture's resolution (the card's *Save to Saved Plots* and the headless report draw at it).
SAVED_DPI = 200


@dataclass(frozen=True)
class InspectorInputs:
    data: ic.CellData
    mesh: ic.Mesh | None
    neighbours: tuple[ic.Mesh, ...] = ()
    left_out: int = 0
    show_neighbours: bool = False
    azim: float = -60.0
    elev: float = 20.0
    buttons_only: bool = False
    phone: bool = False
    track_lines: tuple[str, ...] = ()
    extra: tuple[str, ...] = field(default=())
    #: The *Drag to turn* / *Turn it with the buttons* hint: on the card only, never in a saved picture (it names controls a
    #: picture has not got).
    show_hint: bool = False


def _text(fig, x: float, y: float, s: str, *, color: str | None = None, fontsize: float | None = None, **kw):
    """A line of the figure's text, in the secondary text ink and the small plot size unless the caller names its own."""
    return fig.text(x, y, s, color=color or theme.Colors.text_secondary, fontsize=fontsize or theme.PlotType.small, **kw)


def _xy_rgb(data: ic.CellData) -> np.ndarray:
    """The centre plane of the crop in grey, with the cell's boundary in the outline ink (the Scatter popup's drawing)."""
    # heavy: would load tifffile
    from review.data.cell_crop import grey_with_outline, outline

    page = min(max(data.centre_page, 0), data.intensity.shape[0] - 1)
    edge = outline(data.mask[page].astype(np.int32), 1)
    return grey_with_outline(data.intensity[page], data.window, edge, theme.Colors.cell_outline)


def triplet_inputs(data: ic.CellData, phone: bool):
    """``SideInputs`` of the crop, cut through the cell's own centre."""
    # heavy: would load PySide6, matplotlib, matplotlib.backends
    from review.core.side_views_figure import SideInputs

    nid = data.nucleus_id
    labelled = data.mask.astype(np.int32) * nid
    centre = sv.cell_centre(labelled, nid) or (data.mask.shape[2] // 2, data.mask.shape[1] // 2)
    h, w = data.mask.shape[1:]
    cuts = sv.side_cuts(data.intensity, centre[0], centre[1], sv.whole(w, h), sv.CUT, labelled)
    return SideInputs(
        rgb=_xy_rgb(data), cuts=cuts, depth=data.mask.shape[0], plane=data.centre_page, plane_numbers=data.plane_numbers,
        aspect=sv.plane_aspect(data.um_per_px, data.um_per_plane), um_per_plane=data.um_per_plane, um_per_px=data.um_per_px, lut=data.window,
        tint=(255, 255, 255), included=frozenset({nid}), focused=nid, phone=phone, note=data.note)


def _shaded(verts: np.ndarray, faces: np.ndarray, base: str) -> np.ndarray:
    """Per-face RGBA of *base* lit from the upper left, so the surface reads as a solid."""
    from matplotlib.colors import to_rgb

    tri = verts[faces]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(normal, axis=1, keepdims=True)
    normal = normal / np.where(length == 0, 1, length)
    light = np.array([0.4, -0.5, 0.75])
    light /= np.linalg.norm(light)
    shade = 0.55 + 0.45 * np.abs(normal @ light)
    return np.concatenate([np.asarray(to_rgb(base))[None, :] * shade[:, None], np.ones((len(faces), 1))], axis=1)


def _draw_surface(fig, inp: InspectorInputs) -> bool:
    """Draw the surface into *fig*; ``False`` when the scale is not recorded (drawn in voxels, which the caller says)."""
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    ax = fig.add_subplot(111, projection="3d")
    ax.set_facecolor(theme.Colors.plot_bg)
    ax.set_axis_off()
    mesh = inp.mesh
    if mesh is None:
        fig.text(0.5, 0.5, "There is no surface to draw for this cell.", ha="center", va="center",
                 color=theme.Colors.text_secondary, fontsize=theme.PlotType.body)
        return True

    def xyz(m: ic.Mesh) -> np.ndarray:
        return m.verts[:, ::-1]                                  # (z, y, x) -> (x, y, z)

    centre_verts = xyz(mesh)
    ax.add_collection3d(Poly3DCollection(centre_verts[mesh.faces], facecolors=_shaded(centre_verts, mesh.faces, theme.Colors.accent),
                                         edgecolor="none", linewidths=0))
    pts = [centre_verts]
    if inp.show_neighbours:
        for other in inp.neighbours:
            v = xyz(other)
            pts.append(v)
            wire = Poly3DCollection(v[other.faces], facecolors=(0, 0, 0, 0), edgecolors=theme.Colors.accent2, linewidths=0.4,
                                    alpha=0.4)
            wire._aw_neighbour = True                            # the card hides these while a drag turns the surface
            ax.add_collection3d(wire)
    everything = np.concatenate(pts)
    lo, hi = everything.min(axis=0), everything.max(axis=0)
    mid, half = (lo + hi) / 2.0, max(float((hi - lo).max()) / 2.0, 1e-6)
    ax.set_xlim(mid[0] - half, mid[0] + half)
    ax.set_ylim(mid[1] - half, mid[1] + half)
    ax.set_zlim(mid[2] - half, mid[2] + half)
    ax.set_box_aspect((1, 1, 1))
    ax.view_init(elev=inp.elev, azim=inp.azim)
    ax._aw_surface = True
    if not mesh.known:
        return False
    bar = ic.scale_bar_um(float((hi - lo).max()))
    x0, y0, z0 = mid[0] - half, mid[1] - half, mid[2] - half
    ax.plot([x0, x0 + bar], [y0, y0], [z0, z0], color=theme.Colors.text_primary, linewidth=1.5)
    # a flat label in the axes' corner: a 3-D text's extent is not where it is drawn, and it is the bar's length that matters
    ax.text2D(0.03, 0.97, bar_label(bar), transform=ax.transAxes, va="top", color=theme.Colors.text_secondary,
              fontsize=theme.PlotType.small)
    ax._aw_scale_bar_um = bar
    return True


def _draw_areas(fig, areas: ic.PlaneAreas, centre_number: int | None) -> None:
    ax = fig.add_axes([0.14, 0.34, 0.82, 0.5])
    ax.set_facecolor(theme.Colors.plot_bg)
    for spine in ax.spines.values():
        spine.set_color(theme.Colors.hairline)
    ax.tick_params(colors=theme.Colors.text_secondary, labelsize=theme.PlotType.small, length=2)
    for p in areas.planes:
        if p.state == ic.OCCUPIED:
            ax.bar(p.number, p.area, width=0.7,
                   color=theme.Colors.accent if p.number == centre_number else theme.Colors.text_secondary)
        else:
            # not occupied: no bar, a dotted baseline; a plane inside the cell's span says so in the warning ink
            ax.plot([p.number - 0.35, p.number + 0.35], [0, 0], linestyle=":", linewidth=1.5, clip_on=False,
                    color=theme.Colors.warn if p.state == ic.SKIPPED else theme.Colors.plot_undefined_ink)
    numbers = [p.number for p in areas.planes]
    ax.set_xticks(numbers if len(numbers) <= 12 else numbers[:: max(1, len(numbers) // 8)])
    ax.set_ylim(bottom=0)
    ax.set_ylabel(areas.unit, color=theme.Colors.text_secondary, fontsize=theme.PlotType.small)
    skip = ic.skip_sentence(areas.skipped)
    if skip:
        fig.text(0.04, 0.12, skip, color=theme.Colors.warn, fontsize=theme.PlotType.small)


def _sentences(inp: InspectorInputs) -> list[str]:
    """The numbers row's sentences under the values: that the run has no row for the cell (when it has none), where the XY cut is (the viewer's choice, so not a run value), the
    brightness rule (the Scatter popup's words), the field edge, the track stepper's line and any extra."""
    # heavy: would load tifffile
    from review.data.cell_crop import window_sentence

    data = inp.data
    brightness = [window_sentence(data.window_rule, data.channel, over_planes=True)] if data.window_rule else []
    centre = [n for n in (ic.centre_note(data),) if n]
    missing = [] if data.row else [ic.NO_RUN_ROW]          # first, so it sits under the heading it explains
    said = missing + centre + brightness + ([ic.EDGE_NOTE] if data.at_edge else []) + list(inp.track_lines) + list(inp.extra)
    return [line for sentence in said for line in textwrap.wrap(sentence, _WRAP_CHARS) or [""]]


def _numbers_in(n_lines: int) -> float:
    return _NUMS_TOP_IN + n_lines * _LINE_IN + _NUMS_FOOT_IN


def figure_height_in(inp: InspectorInputs) -> float:
    """The figure's height in inches at :data:`FIG_W_IN` wide: the fixed rows plus a numbers row as tall as its lines."""
    data = inp.data
    areas = ic.area_per_plane(data.mask, data.plane_numbers, data.um_per_px)
    lines = 1 + len(ic.measurement_rows(data, areas)) + len(_sentences(inp))
    return _HEAD_IN + _TRIPLET_IN + _SURFACE_IN + _AREAS_IN + _numbers_in(lines)


def draw_inspector(fig, inp: InspectorInputs) -> dict:
    """Draw the inspector into *fig* (cleared first). Returns what was drawn, for tests and the card: ``{"surface"`` (the 3-D axes),
    ``"areas"`` (the area axes), ``"triplet"`` (what ``draw_side_views`` returned), ``"areas_data"``, ``"rows"``, ``"text"``,
    ``"height_in"`` (:func:`figure_height_in`)}.

    The rows' heights are fixed in inches and the numbers row is as tall as its lines, so a figure drawn at least
    ``height_in`` tall holds every line; the card pins its canvas to that height."""
    # heavy: would load PySide6, matplotlib, matplotlib.backends
    from review.core.side_views_figure import draw_side_views

    fig.clear()
    fig.patch.set_facecolor(theme.Colors.plot_bg)
    data = inp.data
    areas = ic.area_per_plane(data.mask, data.plane_numbers, data.um_per_px)
    rows = ic.measurement_rows(data, areas)
    sentences = _sentences(inp)
    n_lines = 1 + len(rows) + len(sentences)
    nums_in = _numbers_in(n_lines)
    heights = (_HEAD_IN, _TRIPLET_IN, _SURFACE_IN, _AREAS_IN, nums_in)
    grid = fig.add_gridspec(len(heights), 1, height_ratios=heights, left=0, right=1, top=1, bottom=0, hspace=0)
    head, tri, surf, bars, nums = (fig.add_subfigure(grid[i]) for i in range(len(heights)))
    for sub in (head, tri, surf, bars, nums):
        sub.patch.set_facecolor(theme.Colors.plot_bg)

    _text(head, 0.03, 0.62, ic.title(data.nucleus_id), color=theme.Colors.text_primary, fontsize=theme.PlotType.title, fontweight="bold")
    _text(head, 0.03, 0.18, ic.subtitle(data.well, data.fov, data.tp))

    triplet = draw_side_views(tri, triplet_inputs(data, inp.phone))

    known = _draw_surface(surf, inp)
    notes = [n for n in (
        ic.hint(inp.buttons_only) if inp.show_hint else "",
        "" if known else ic.SPACING_UNKNOWN_SURFACE,
        ic.neighbours_note(inp.left_out) if inp.show_neighbours else "") if n]
    for i, note in enumerate(reversed(notes)):                 # stacked up from the row's foot, one line apart
        _text(surf, 0.03, (_NOTE_FOOT_IN + i * _NOTE_STEP_IN) / _SURFACE_IN, note)

    centre = data.plane_numbers[data.centre_page] if 0 <= data.centre_page < len(data.plane_numbers) else None
    _text(bars, 0.03, 0.9, "Area on each plane", color=theme.Colors.text_primary, fontsize=theme.PlotType.body)
    _draw_areas(bars, areas, centre)

    def at(i: int) -> float:                                   # line *i* of the numbers row, as a fraction of its height
        return 1.0 - (_NUMS_TOP_IN + (i + 0.5) * _LINE_IN) / nums_in

    _text(nums, 0.03, at(0), ic.RUN_VALUES, color=theme.Colors.text_primary, fontsize=theme.PlotType.body, va="center")
    lines = [ic.RUN_VALUES]
    for i, (label, value) in enumerate(rows, start=1):
        _text(nums, 0.03, at(i), label, va="center")
        _text(nums, 0.97, at(i), value, ha="right", va="center", color=theme.Colors.text_primary)
        lines.append(f"{label}  {value}")
    for i, sentence in enumerate(sentences, start=1 + len(rows)):
        _text(nums, 0.03, at(i), sentence, va="center")
        lines.append(sentence)
    surface_axes = [a for a in surf.axes if getattr(a, "_aw_surface", False)]
    area_axes = [a for a in bars.axes]
    return {"surface": surface_axes[0] if surface_axes else None, "areas": area_axes[0] if area_axes else None,
            "triplet": triplet, "areas_data": areas, "rows": rows, "text": lines + notes,
            "height_in": _HEAD_IN + _TRIPLET_IN + _SURFACE_IN + _AREAS_IN + nums_in}


def export(inp: InspectorInputs) -> tuple[bytes, bytes]:
    """``(png, svg)`` of the picture a saved inspector is: drawn offscreen at :data:`FIG_W_IN` by :func:`figure_height_in` and
    :data:`SAVED_DPI`, with no hint and no track stepper's line (a picture has neither control), and both strips. The card's
    *Save to Saved Plots* and the headless report both call it, so the two pictures are one drawing; the PowerPoint deck places
    the saved one as it is and draws nothing."""
    from matplotlib.figure import Figure

    still = replace(inp, show_hint=False, buttons_only=True, phone=False, track_lines=())
    fig = Figure(figsize=(FIG_W_IN, figure_height_in(still)), dpi=SAVED_DPI)
    draw_inspector(fig, still)
    png, svg = io.BytesIO(), io.BytesIO()
    fig.savefig(png, format="png", dpi=SAVED_DPI, facecolor=fig.get_facecolor())
    # Under the process-wide rc lock: the SVG writer reads ``svg.fonttype``, which a Batch Export saving on its worker
    # holds overridden for the length of its own save, and an unlocked write here would take the export's setting.
    with rc_overrides():
        fig.savefig(svg, format="svg", facecolor=fig.get_facecolor())
    return png.getvalue(), svg.getvalue()
