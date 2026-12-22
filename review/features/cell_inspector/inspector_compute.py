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

from review.domain.scale_bar import SCALE_BAR_UM, largest_bar

#: A plane's state in the *Area on each plane* chart.
OCCUPIED = "occupied"
SKIPPED = "skipped"
NOT_OCCUPIED = "not occupied"

#: The most faces the surface is drawn with: what the rotation spike measured as still turning at about 15 frames a second
#: (3,272 faces: 15.6 fps, 2,504: 18.6 fps, 5,288: 9.6 fps, on 4 CPUs, offscreen, matplotlib 3.9).
MAX_FACES = 3000
#: The neighbours drawn beside the cell: the ones that touch it most. More are left out, and the card says so.
MAX_NEIGHBOURS = 6

SPACING_UNKNOWN_SURFACE = "Scale not recorded: the surface is drawn with one voxel as one unit."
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
    # the acquired stack's plane count, the total ``plane_numbers`` count against: ``depth`` when the files hold every plane,
    # the acquisition record's ``z_planes`` when they hold a cut (``dataset_dims.source_planes``), ``None`` when that is not
    # recorded. Not ``depth`` for a cut: "planes 9–11 of 7" printed acquisition numbers against the stored page count
    total_planes: int | None = None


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
    """``This cell skips plane 5. Check the stitching.``; several are listed by the one plane-list rule
    (``util.z_words.plane_list``): ``This cell skips planes 5 to 6, 8. Check the stitching.``; ``""`` when it skips none."""
    from util.z_words import plane_list

    return f"This cell skips {plane_list(numbers)}. Check the stitching." if numbers else ""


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
    """The surface's bar: the longest round length (``review.domain.scale_bar``, the rule the Tracking film's bar follows) that
    is at most half of *extent_um*, the shortest when none is."""
    return largest_bar(lambda um: um <= extent_um / 2.0) or SCALE_BAR_UM[0]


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


def subtitle(well: str, fov: str, tp: str) -> str:
    """``C04 · field 3 · t 12`` is the mock-up's shape: the well, the field and the timepoint."""
    return " · ".join(p for p in (well, f"field {fov}" if fov else "", f"t {tp}" if tp else "") if p)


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
    as voxels), the planes it spans, its Z centroid (:func:`centroid_row`) and each channel's mean. Rows the run did not write
    are left out, never shown as zero. Nothing is computed here: not from the mesh (no surface area, no sphericity), and not
    the centre plane the picture is cut at, which the viewer works out from the mask it draws and says apart from these
    (:func:`centre_note`)."""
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
            of = f" of {data.total_planes}" if data.total_planes else ""
            rows.append(("Planes", f"{span[0]}–{span[1]}{of}"))
        else:
            rows.append(("Planes", f"{int(extent)} of {data.depth}"))
    centroid = centroid_row(row)
    if centroid is not None:
        rows.append(centroid)
    for channel, column in data.mean_columns:
        mean = _number(row.get(column))
        if mean is not None:
            rows.append((f"{channel} mean", f"{mean:,.1f}"))
    return rows


def centroid_row(row: dict) -> tuple[str, str] | None:
    """The run's Z centroid of the cell: ``centroid_z_um`` as ``Centroid (Z)  12.5 µm`` when the run knew the Z step, else
    ``centroid_z_index`` (0-based on the acquisition axis, so shown as the plane number a person reads, index + 1, to one
    decimal: ``plane 6.3``); ``None`` when the run wrote neither."""
    um = _number(row.get("centroid_z_um"))
    if um is not None:
        return CENTROID, f"{um:,.1f} µm"
    index = _number(row.get("centroid_z_index"))
    if index is not None:
        return CENTROID, f"plane {index + 1:.1f}"
    return None


def centre_note(data: CellData) -> str:
    """Where the XY cut is, said apart from the run's values because the viewer chose it: ``XY cut on plane 5, the centre of
    the mask drawn.``; ``""`` when the page is not one of the stack's. The centre is the rounded mean plane of the cell's voxels,
    which can be a plane the cell skips: the XY outline is then empty, and the note says so in the words the Cell Browser and
    the Scatter popup use (``cell_crop.NO_CENTRE_PIXELS_NOTE``), rather than leaving an empty cut to read as a missing cell."""
    from review.data.cell_crop import NO_CENTRE_PIXELS_NOTE

    if not 0 <= data.centre_page < len(data.plane_numbers):
        return ""
    note = CENTRE_NOTE.format(plane=data.plane_numbers[data.centre_page])
    mask = np.asarray(data.mask)
    if mask.ndim == 3 and data.centre_page < mask.shape[0] and not mask[data.centre_page].any():
        note = f"{note} {NO_CENTRE_PIXELS_NOTE}"
    return note


CENTROID = "Centroid (Z)"
CENTRE_NOTE = "XY cut on plane {plane}, the centre of the mask drawn."
RUN_VALUES = "Values from the run"
#: Said under *Values from the run* (and on the card's line) when the run's table has no row for the cell: a cell a correction
#: made since the run, or one the table does not list. Without it the empty heading would read as a cell measured with nothing.
NO_RUN_ROW = "The run's table has no row for this cell (added by a correction since the run, or not in the table), so no values are shown."
EDGE_NOTE = "Cut at the field edge"
TRACK_NO_CELL = "No cell at t {tp}."
TRACK_ENDS = "Track ends at t {tp}."


def track_position(index: int, count: int) -> str:
    """The track stepper's middle, ``Frame 12 of 48``: the step *index* (0-based) of the *count* steps the track has. The step's
    timepoint is the subtitle's, so the stepper counts steps and never puts a timepoint label beside a count."""
    return f"Frame {int(index) + 1} of {int(count)}"
