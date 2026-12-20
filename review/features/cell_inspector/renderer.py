"""The inspector's figure: one matplotlib function, :func:`draw_inspector`, that the card, the phone's Controls sheet, a Saved
Plots replay and the headless report all call. Pure matplotlib and numpy (no Qt).

Top to bottom: the cell's name; the ortho triplet (XY at the cell's centre plane, YZ and XZ through its centre) drawn by
``review.core.side_views_figure.draw_side_views`` into a sub-figure, so the Z stretch rule and its printed words are the side
views' and not a second copy; the surface (marching cubes of the cell's mask, ``accent`` with a light, its touching neighbours as
a faint ``accent2`` wireframe); the area on each plane; the run's numbers and the sentences. Colours are ``ui.theme`` tokens.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from review.domain import side_views as sv
from review.features.cell_inspector import inspector_compute as ic
from ui import theme

#: ``height_ratios`` of the figure's rows: title, triplet, surface, area chart, numbers.
_ROWS = (0.07, 0.36, 0.25, 0.16, 0.16)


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


def _text(fig, x: float, y: float, s: str, **kw):
    kw.setdefault("color", theme.Colors.text_secondary)
    kw.setdefault("fontsize", theme.PlotType.small)
    return fig.text(x, y, s, **kw)


def _xy_rgb(data: ic.CellData) -> np.ndarray:
    """The centre plane of the crop in grey, with the cell's boundary in the outline ink."""
    from review.core.frame_render import lut_to_u8, tint_rgb
    from review.data.cell_crop import outline

    page = min(max(data.centre_page, 0), data.intensity.shape[0] - 1)
    rgb = tint_rgb(lut_to_u8(data.intensity[page], *data.window), (255, 255, 255))
    edge = outline(data.mask[page].astype(np.int32), 1)
    ink = theme.Colors.cell_outline.lstrip("#")
    rgb[edge] = [int(ink[i:i + 2], 16) for i in (0, 2, 4)]
    return rgb


def triplet_inputs(data: ic.CellData, phone: bool):
    """``SideInputs`` of the crop, cut through the cell's own centre."""
    from review.core.side_views_figure import SideInputs

    nid = data.nucleus_id
    labelled = data.mask.astype(np.int32) * nid
    centre = sv.cell_centre(labelled, nid) or (data.mask.shape[2] // 2, data.mask.shape[1] // 2)
    h, w = data.mask.shape[1:]
    cuts = sv.side_cuts(data.intensity, centre[0], centre[1], sv.whole(w, h), sv.CUT, labelled)
    return SideInputs(
        rgb=_xy_rgb(data), cuts=cuts, depth=data.mask.shape[0], plane=data.centre_page, plane_numbers=data.plane_numbers,
        aspect=sv.plane_aspect(data.um_per_px, data.um_per_plane), um_per_plane=data.um_per_plane, lut=data.window,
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


def _draw_surface(fig, inp: InspectorInputs) -> None:
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    ax = fig.add_subplot(111, projection="3d")
    ax.set_facecolor(theme.Colors.plot_bg)
    ax.set_axis_off()
    mesh = inp.mesh
    if mesh is None:
        fig.text(0.5, 0.5, "There is no surface to draw for this cell.", ha="center", va="center",
                 color=theme.Colors.text_secondary, fontsize=theme.PlotType.body)
        return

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
            ax.add_collection3d(Poly3DCollection(v[other.faces], facecolors=(0, 0, 0, 0), edgecolors=theme.Colors.accent2,
                                                 linewidths=0.4, alpha=0.4))
    everything = np.concatenate(pts)
    lo, hi = everything.min(axis=0), everything.max(axis=0)
    mid, half = (lo + hi) / 2.0, max(float((hi - lo).max()) / 2.0, 1e-6)
    ax.set_xlim(mid[0] - half, mid[0] + half)
    ax.set_ylim(mid[1] - half, mid[1] + half)
    ax.set_zlim(mid[2] - half, mid[2] + half)
    ax.set_box_aspect((1, 1, 1))
    ax.view_init(elev=inp.elev, azim=inp.azim)
    if mesh.known:
        bar = ic.scale_bar_um(float((hi - lo).max()))
        x0, y0, z0 = mid[0] - half, mid[1] - half, mid[2] - half
        ax.plot([x0, x0 + bar], [y0, y0], [z0, z0], color=theme.Colors.text_primary, linewidth=1.5)
        ax.text(x0 + bar / 2, y0, z0, f"{bar} µm", color=theme.Colors.text_secondary, fontsize=theme.PlotType.small, ha="center", va="top")
    else:
        fig.text(0.5, 0.02, ic.SPACING_UNKNOWN_SURFACE, ha="center", color=theme.Colors.text_secondary, fontsize=theme.PlotType.small)
    ax._aw_surface = True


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


def draw_inspector(fig, inp: InspectorInputs) -> dict:
    """Draw the inspector into *fig* (cleared first). Returns what was drawn, for tests and the card: ``{"surface"`` (the 3-D axes),
    ``"areas"`` (the area axes), ``"triplet"`` (what ``draw_side_views`` returned), ``"areas_data"``, ``"rows"``, ``"text"``}."""
    from review.core.side_views_figure import draw_side_views

    fig.clear()
    fig.patch.set_facecolor(theme.Colors.plot_bg)
    data = inp.data
    areas = ic.area_per_plane(data.mask, data.plane_numbers, data.um_per_px)
    grid = fig.add_gridspec(len(_ROWS), 1, height_ratios=_ROWS, left=0, right=1, top=1, bottom=0, hspace=0)
    head, tri, surf, bars, nums = (fig.add_subfigure(grid[i]) for i in range(len(_ROWS)))
    for sub in (head, tri, surf, bars, nums):
        sub.patch.set_facecolor(theme.Colors.plot_bg)

    _text(head, 0.03, 0.62, ic.title(data.nucleus_id), color=theme.Colors.text_primary, fontsize=theme.PlotType.title, fontweight="bold")
    _text(head, 0.03, 0.18, ic.subtitle(data.well, data.fov, data.tp))

    triplet = draw_side_views(tri, triplet_inputs(data, inp.phone))

    _draw_surface(surf, inp)
    _text(surf, 0.03, 0.02, ic.hint(inp.buttons_only), fontsize=theme.PlotType.small)
    note = ic.neighbours_note(inp.left_out) if inp.show_neighbours else ""
    if note:
        _text(surf, 0.03, 0.09, note, fontsize=theme.PlotType.small)

    centre = data.plane_numbers[data.centre_page] if 0 <= data.centre_page < len(data.plane_numbers) else None
    _text(bars, 0.03, 0.9, "Area on each plane", color=theme.Colors.text_primary, fontsize=theme.PlotType.body)
    _draw_areas(bars, areas, centre)

    rows = ic.measurement_rows(data, areas)
    y = 0.9
    _text(nums, 0.03, y, ic.RUN_VALUES, color=theme.Colors.text_primary, fontsize=theme.PlotType.body)
    lines = [ic.RUN_VALUES]
    for label, value in rows:
        y -= 0.13
        _text(nums, 0.03, y, label)
        _text(nums, 0.97, y, value, ha="right", color=theme.Colors.text_primary)
        lines.append(f"{label}  {value}")
    extra = ([ic.EDGE_NOTE] if data.at_edge else []) + list(inp.track_lines) + list(inp.extra)
    for sentence in extra:
        y -= 0.13
        _text(nums, 0.03, y, sentence)
        lines.append(sentence)
    surface_axes = [a for a in surf.axes if getattr(a, "_aw_surface", False)]
    area_axes = [a for a in bars.axes]
    return {"surface": surface_axes[0] if surface_axes else None, "areas": area_axes[0] if area_axes else None,
            "triplet": triplet, "areas_data": areas, "rows": rows, "text": lines}
