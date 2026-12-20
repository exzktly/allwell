"""What the cell inspector works out before anything is drawn: the area on each plane, the planes a cell skips, the surface
mesh, the neighbours that touch it, the measurement rows and every sentence.

Qt-free and matplotlib-free (``skimage`` and ``scipy`` for the mesh and the contacts), so the card, a Saved Plots replay, the
headless report and the tests all call it.

**Not occupied is not zero.** A plane the cell has no voxel on is *not occupied*; a plane it occupies with an area of zero
cannot exist (an occupied plane has at least one voxel). The two are different states here (:data:`NOT_OCCUPIED`,
:data:`OCCUPIED`) and a plane *inside* the cell's span with no voxel is a third, :data:`SKIPPED`, which the card names
(:func:`skip_sentence`): it is a hole in the cell's Z extent, which is what a mis-stitched stack looks like. Only the planes
the cell occupies get a bar.

**The numbers under *Values from the run* are the run's** (``volume_um3`` or ``volume_vox``, ``z_extent_planes``, each
channel's ``<channel>_mean_intensity``). The run writes no surface area and no sphericity, and the mesh is a picture, so no
number from it is shown (:func:`measurement_rows`).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

#: A plane's state in the *Area on each plane* chart.
OCCUPIED = "occupied"
SKIPPED = "skipped"
NOT_OCCUPIED = "not occupied"

#: The most faces the surface is drawn with: what the rotation spike measured as still turning at about 15 frames a second
#: (3,272 faces: 15.6 fps, 2,504: 18.6 fps, 5,288: 9.6 fps, on 4 CPUs, offscreen, matplotlib 3.9).
MAX_FACES = 3000
#: The neighbours drawn beside the cell: the ones that touch it most. More are left out, and the card says so.
MAX_NEIGHBOURS = 6
#: The longest scale bar the surface offers, in micrometres, tried in this order.
SCALE_BAR_UM = (1, 2, 5, 10, 20, 50, 100)

SPACING_UNKNOWN_SURFACE = "Scale not recorded: the surface is drawn with one voxel as one unit."
ACTION = "Inspect cell"
BACK = "Back"


@dataclass(frozen=True)
class CellData:
    """One cell cut out of its field: everything the picture and the sentences are made from. ``intensity`` / ``mask`` /
    ``others`` are ``ZYX`` crops of the field over the cell's footprint on every plane (plus a margin)."""

    well: str
    fov: str
    tp: str
    nucleus_id: int
    channel: str
    intensity: np.ndarray                  # float32 ZYX
    mask: np.ndarray                       # bool ZYX: the cell's own voxels
    others: np.ndarray                     # int32 ZYX: the labels of every other cell, 0 where none
    plane_numbers: tuple[int, ...]         # the acquisition's number of each page, from 1
    centre_page: int                       # the page the cell is centred on (``cell_crop.volume_site``)
    depth: int                             # pages in the field's stack
    um_per_px: float | None
    um_per_plane: float | None             # between two stored planes
    row: dict = field(default_factory=dict)  # the run's row for the cell: column -> value
    mean_columns: tuple[tuple[str, str], ...] = ()  # (channel, column) of each channel mean the run wrote
    at_edge: bool = False                  # the cell's footprint touches the field's edge
    note: str = ""                         # said under the picture (e.g. the strips are raw planes)
    window: tuple[float, float] = (0.0, 1.0)
    window_rule: str = ""                  # ``cell_crop.SHARED_WINDOW`` / ``AUTO_WINDOW``


@dataclass(frozen=True)
class PlaneArea:
    """One stored plane of the *Area on each plane* chart. ``area`` is ``None`` unless the plane is :data:`OCCUPIED`."""

    page: int
    number: int
    voxels: int
    area: float | None
    state: str


@dataclass(frozen=True)
class PlaneAreas:
    planes: tuple[PlaneArea, ...]
    unit: str                              # ``µm²`` or ``px²``

    @property
    def skipped(self) -> tuple[int, ...]:
        """The plane numbers of the planes inside the cell's span it has no voxel on."""
        return tuple(p.number for p in self.planes if p.state == SKIPPED)

    @property
    def span(self) -> tuple[int, int] | None:
        """``(first, last)`` plane numbers the cell occupies, ``None`` when it occupies none."""
        held = [p.number for p in self.planes if p.state == OCCUPIED]
        return (min(held), max(held)) if held else None


def area_per_plane(mask: np.ndarray, plane_numbers: tuple[int, ...], um_per_px: float | None) -> PlaneAreas:
    """The cell's area on each plane of *mask* (``ZYX`` bool), in µm² when the pixel size is recorded, else in px².

    A plane the cell has no voxel on is :data:`NOT_OCCUPIED` when it lies outside the span of planes the cell occupies and
    :data:`SKIPPED` when it lies inside it; neither has an area."""
    counts = [int(c) for c in np.asarray(mask, dtype=bool).reshape(mask.shape[0], -1).sum(axis=1)]
    held = [i for i, c in enumerate(counts) if c > 0]
    first, last = (held[0], held[-1]) if held else (0, -1)
    known = isinstance(um_per_px, (int, float)) and um_per_px > 0
    factor = float(um_per_px) ** 2 if known else 1.0
    out = []
    for i, c in enumerate(counts):
        if c > 0:
            state, area = OCCUPIED, c * factor
        else:
            state, area = (SKIPPED if first < i < last else NOT_OCCUPIED), None
        out.append(PlaneArea(i, int(plane_numbers[i]) if i < len(plane_numbers) else i + 1, c, area, state))
    return PlaneAreas(tuple(out), "µm²" if known else "px²")


def skip_sentence(numbers: tuple[int, ...]) -> str:
    """``This cell skips plane 5. Check the stitching.``, and for several ``This cell skips planes 5 and 6.`` / ``planes 5, 6
    and 8``; ``""`` when it skips none."""
    nums = sorted(int(n) for n in numbers)
    if not nums:
        return ""
    if len(nums) == 1:
        return f"This cell skips plane {nums[0]}. Check the stitching."
    listed = ", ".join(str(n) for n in nums[:-1]) + f" and {nums[-1]}"
    return f"This cell skips planes {listed}. Check the stitching."


# ── the surface ──────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Mesh:
    """A closed surface: ``verts`` ``(n, 3)`` as ``(z, y, x)`` in micrometres (voxel units when the scale is unknown),
    ``faces`` ``(m, 3)`` indices into it, ``step`` the grid step marching cubes took (1: every voxel)."""

    verts: np.ndarray
    faces: np.ndarray
    step: int
    known: bool


def spacing_of(um_per_px: float | None, um_per_plane: float | None) -> tuple[tuple[float, float, float], bool]:
    """``((z, y, x) spacing, known)``: the micrometres between voxels, or ``(1, 1, 1)`` and ``False`` when either size is not
    recorded (a surface drawn at one unit per voxel, which the card says)."""
    ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in (um_per_px, um_per_plane))
    return ((float(um_per_plane), float(um_per_px), float(um_per_px)), True) if ok else ((1.0, 1.0, 1.0), False)


def mesh_of(mask: np.ndarray, um_per_px: float | None, um_per_plane: float | None, *, max_faces: int = MAX_FACES) -> Mesh | None:
    """The surface of the binary *mask* (``ZYX``), padded by one voxel so it closes at the crop's edge, by marching cubes at
    the voxel spacing; the coarsest-needed ``step_size`` is the smallest that brings it to *max_faces* faces or fewer
    (skimage has no decimation, so a coarser grid is the reduction). ``None`` when the mask has no surface to draw (empty, or
    one voxel thick everywhere marching cubes cannot close)."""
    from skimage.measure import marching_cubes

    padded = np.pad(np.asarray(mask, dtype=np.float32), 1)
    if not padded.any():
        return None
    spacing, known = spacing_of(um_per_px, um_per_plane)
    step = 1
    while True:
        try:
            verts, faces, _n, _v = marching_cubes(padded, 0.5, spacing=spacing, step_size=step)
        except (ValueError, RuntimeError):
            if step == 1:
                return None
            break
        if len(faces) <= max_faces or step >= max(padded.shape):
            break
        step += 1
    # the one voxel of padding put the surface one voxel off the crop's origin: put it back
    return Mesh(verts - np.array(spacing), faces, step, known)


def mesh_extent(mesh: Mesh) -> tuple[float, float, float]:
    """The ``(z, y, x)`` extent of the mesh, in the units of its vertices."""
    span = mesh.verts.max(axis=0) - mesh.verts.min(axis=0)
    return float(span[0]), float(span[1]), float(span[2])


def scale_bar_um(extent_um: float) -> int:
    """The longest of :data:`SCALE_BAR_UM` that is at most half of *extent_um* (the smallest when none is)."""
    fit = [b for b in SCALE_BAR_UM if b <= extent_um / 2.0]
    return fit[-1] if fit else SCALE_BAR_UM[0]


def neighbour_ids(mask: np.ndarray, others: np.ndarray, limit: int = MAX_NEIGHBOURS) -> tuple[list[int], int]:
    """``(ids, left_out)``: the cells of *others* that touch the cell *mask* (one voxel dilation, 6-connected), the *limit*
    that touch it most (by the voxels of theirs inside the dilation), and how many touching cells that leaves out."""
    from scipy import ndimage as ndi

    ring = ndi.binary_dilation(np.asarray(mask, dtype=bool)) & ~np.asarray(mask, dtype=bool)
    touching = np.asarray(others)[ring]
    touching = touching[touching > 0]
    if not touching.size:
        return [], 0
    ids, counts = np.unique(touching, return_counts=True)
    order = np.lexsort((ids, -counts))                      # most contact first, the lower id first among equals
    ranked = [int(i) for i in ids[order]]
    return ranked[:limit], max(0, len(ranked) - limit)


def neighbours_note(left_out: int, limit: int = MAX_NEIGHBOURS) -> str:
    """``Showing the 6 neighbours that touch it most.`` when some touching cells were left out, else ``""``."""
    return f"Showing the {limit} neighbours that touch it most." if left_out > 0 else ""


# ── the words ────────────────────────────────────────────────────────────────────────────────────────────────────

def title(nucleus_id: int) -> str:
    """``Cell 1,482``."""
    return f"Cell {int(nucleus_id):,}"


def subtitle(channel: str, fov: str, tp: str) -> str:
    """``C04 · field 3 · t 12`` is the mock-up's shape: the well, the field and the timepoint."""
    return " · ".join(p for p in (channel, f"field {fov}" if fov else "", f"t {tp}" if tp else "") if p)


def scale_caption(um_per_px: float | None, um_per_plane: float | None) -> str:
    """``True scale · 0.65 µm per pixel, 2.0 µm per plane``; the unknown-scale sentence when either is not recorded."""
    if spacing_of(um_per_px, um_per_plane)[1]:
        return f"True scale · {um_per_px:g} µm per pixel, {um_per_plane:.1f} µm per plane"
    from review.domain.side_views import SPACING_UNKNOWN

    return f"{SPACING_UNKNOWN}1"


def hint(buttons_only: bool) -> str:
    return ("Drawn from the measured mask. Turn it with the buttons." if buttons_only
            else "Drawn from the measured mask. Drag to turn.")


def _number(value) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(out) else out


def measurement_rows(data: CellData, areas: PlaneAreas) -> list[tuple[str, str]]:
    """``[(label, value)]`` of what the run wrote for the cell, in this order: the volume (µm³, else the voxel count labelled
    as voxels), the planes it spans, its centre plane and each channel's mean. Rows the run did not write are left out, never
    shown as zero. Nothing is computed from the mesh (no surface area, no sphericity)."""
    row = data.row
    rows: list[tuple[str, str]] = []
    vol = _number(row.get("volume_um3"))
    vox = _number(row.get("volume_vox"))
    if vol is not None:
        rows.append(("Volume", f"{vol:,.0f} µm³"))
    elif vox is not None:
        rows.append(("Volume (voxels)", f"{vox:,.0f}"))
    extent = _number(row.get("z_extent_planes"))
    span = areas.span
    if extent is not None:
        # the span is read from the run's own label volume: it is shown only when it agrees with the run's count
        if span is not None and not areas.skipped and span[1] - span[0] + 1 == int(extent):
            rows.append(("Planes", f"{span[0]}–{span[1]} of {data.depth}"))
        else:
            rows.append(("Planes", f"{int(extent)} of {data.depth}"))
    if 0 <= data.centre_page < len(data.plane_numbers):
        rows.append(("Centre plane", str(data.plane_numbers[data.centre_page])))
    for channel, column in data.mean_columns:
        mean = _number(row.get(column))
        if mean is not None:
            rows.append((f"{channel} mean", f"{mean:,.1f}"))
    return rows


RUN_VALUES = "Values from the run"
EDGE_NOTE = "Cut at the field edge"
TRACK_NO_CELL = "No cell at t {tp}."
TRACK_ENDS = "Track ends at t {tp}."


def track_position(tp: str, count: int) -> str:
    """``‹ t 12 of 48 ›``'s middle: ``t 12 of 48`` (the timepoint *tp*, of the *count* timepoints the track spans)."""
    return f"t {tp} of {count}"
