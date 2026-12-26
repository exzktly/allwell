"""What the 3-D view draws, worked out without Qt or OpenGL: how far a field is shrunk to fit the graphics card, the cells'
surfaces and which of them fit the face budget, the scale the picture is drawn at, the cell a click lands on, and every
sentence the window prints about those limits.

Everything here takes arrays and numbers, so the limits the window states are tested where they are computed
(``tests/test_view_3d_compute.py``). The canvas (``canvas_view``) only uploads what this module returns.

Coordinates: arrays are ``ZYX`` as the app reads a stack; a point handed to or returned from the canvas is ``(x, y, z)`` in the
shrunk volume's voxel indices, which is vispy's order for a ``Volume`` whose data is ``ZYX``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from review.domain import side_views as sv

#: The most mesh faces the window builds. About six frames a second with no graphics card at 500,000 faces; 2.2 million cost
#: 478 ms a frame and 7.6 million 3.7 GB of memory in the measurement that set it (R18's build measurement, §1.2).
FACE_BUDGET = 500_000

#: The surfaces' XY step: every second pixel in X and Y, every plane in Z. Z is never stepped over, because a stack is a handful
#: of planes and a step of two there moves a surface by up to a plane (a one-plane cell drawn three planes deep, a one-plane and a
#: two-plane cell drawn the same). XY at every second pixel is four times fewer faces on a cell's top and bottom and half on its
#: sides than step 1, for a surface that reads the same at the window's size.
MESH_STEP = 2

#: The Z stretch choices (Q173: true scale first, and the default).
Z_STRETCHES = (1, 2, 4, 8)

#: What the window can show (Q173 kept all three as a choice: a MIP and the meshes hide each other when drawn together, so
#: *Image and masks* draws the image faint).
IMAGE, MASKS, BOTH = "image", "masks", "both"
SHOW_CHOICES = ((IMAGE, "Image"), (MASKS, "Masks"), (BOTH, "Image and masks"))


# ── shrinking to the graphics card's limit ───────────────────────────────────────────────────────────────────────

def xy_stride(height: int, width: int, max_3d: int) -> int:
    """The whole factor every XY axis is shrunk by so that neither is wider than *max_3d* pixels (the context's
    ``GL_MAX_3D_TEXTURE_SIZE``): ``ceil(max(height, width) / max_3d)``, at least 1. Rounded up because a texture one pixel
    over the limit is refused by the driver."""
    longest = max(int(height), int(width), 1)
    limit = max(int(max_3d), 1)
    return max(1, -(-longest // limit))


def _padded(stack: np.ndarray, stride: int, fill) -> np.ndarray:
    z, h, w = stack.shape
    ph, pw = (-h) % stride, (-w) % stride
    if not ph and not pw:
        return stack
    return np.pad(stack, ((0, 0), (0, ph), (0, pw)), mode="constant", constant_values=fill)


def shrink_image(stack: np.ndarray, stride: int) -> np.ndarray:
    """*stack* (``ZYX``) shrunk in X and Y by *stride*, each output pixel the **maximum** of its block, so a bright spot one
    pixel wide survives at its full value (a stride would drop it, a mean would dim it). The edge's part block is kept (the
    output is ``ceil(h / stride)`` by ``ceil(w / stride)``). Z is not shrunk."""
    if stride <= 1:
        return stack
    lowest = np.iinfo(stack.dtype).min if np.issubdtype(stack.dtype, np.integer) else -np.inf
    arr = _padded(stack, stride, lowest)
    z, h, w = arr.shape
    return arr.reshape(z, h // stride, stride, w // stride, stride).max(axis=(2, 4))


def _block_centres(n: int, stride: int) -> np.ndarray:
    """The pixel at the centre of each *stride*-wide block of an axis *n* pixels long, the edge's part block's last pixel when it
    is shorter than half a block: one index per block, so ``ceil(n / stride)`` of them."""
    return np.minimum(np.arange(0, n, stride) + stride // 2, n - 1)


def shrink_labels(labels: np.ndarray, stride: int) -> np.ndarray:
    """*labels* (``ZYX``) shrunk in X and Y by *stride* by taking the pixel at the centre of each block :func:`shrink_image`
    takes the maximum of: an id is never averaged with its neighbour, which would invent a cell (the mean of 1 and 3 is 2), and
    a block's sample sits where the block is drawn, so the surfaces are not shifted half a block from the image. The shape
    matches :func:`shrink_image`'s."""
    if stride <= 1:
        return labels
    _z, h, w = labels.shape
    return labels[:, _block_centres(h, stride)][:, :, _block_centres(w, stride)]


# ── scale ────────────────────────────────────────────────────────────────────────────────────────────────────────

#: Whether a size is recorded (``review.domain.side_views.recorded``, the side views' own test).
known = sv.recorded


def voxel_scale(um_per_px, um_per_plane, stride: int, stretch: int) -> tuple[float, float, float]:
    """The size one voxel of the shrunk volume is drawn at, ``(x, y, z)``, shared by the image and the surfaces: micrometres
    when both sizes are recorded (*um_per_plane* is between two **stored** planes, ``dataset_dims.dataset_scale``'s, so a cut
    that kept every second plane is already in it), else the original image's pixels with one plane one pixel deep. Z is
    multiplied by the chosen *stretch*."""
    if known(um_per_px) and known(um_per_plane):
        xy = float(um_per_px) * stride
        return xy, xy, float(um_per_plane) * stretch
    return float(stride), float(stride), float(stretch)


def scale_line(um_per_px, um_per_plane, stretch: int) -> str:
    """The line saying what Z is drawn at, in the side views' words (``review.domain.side_views``): ``Z at true scale · 2.0 µm
    per plane``, ``Z stretched ×4 · true: 2.0 µm per plane``, or, when a size is not recorded (one plane is then drawn one pixel
    deep, times the stretch), the side views' head naming it (``side_views.unknown_scale_head``): ``Z spacing unknown: planes drawn
    ×1``, ``Pixel size unknown: planes drawn ×1 · true: 2.0 µm per plane`` (the step is recorded, the pixel size is not: the step is
    still a fact, as the side views print it) or ``Pixel size and Z spacing unknown: planes drawn ×1``."""
    unknown = sv.unknown_scale_head(um_per_px, um_per_plane)
    if unknown:
        # the side views' own lines: with only the pixel size missing, the recorded Z step still follows the head
        step = float(um_per_plane) if known(um_per_plane) else None
        return " · ".join(sv.stretch_lines(sv.StretchPlan(float(stretch), int(stretch), False, step), um_per_px))
    if stretch <= 1:
        return f"{sv.TRUE_SCALE} · {sv.um_text(um_per_plane)} µm per plane"
    return " · ".join(sv.stretch_lines(sv.StretchPlan(float(stretch), int(stretch), True, float(um_per_plane)), um_per_px))


def uneven_refusal(kept) -> str:
    """S-W10 for a dataset cut to planes *kept* (0-based acquisition indices) that are not evenly spaced, ``""`` when one
    spacing describes them or nothing was cut. The rule and the plane list are the side views' (``side_views.uneven_plane_list``);
    K9 refuses the same cut for the tracker."""
    planes = sv.uneven_plane_list(kept)
    if not planes:
        return ""
    return (f"This field cannot be drawn in 3-D: its planes were kept unevenly ({planes}), "
            "so there is no single plane spacing.")


def too_deep(depth: int, max_3d: int) -> str:
    """S-W12 when the stack has more planes than the context draws on one axis, ``""`` otherwise. Z is never shrunk, so such a
    stack is refused rather than drawn with planes silently dropped."""
    if depth <= max_3d:
        return ""
    return f"This field has {depth} planes, more than this computer can draw ({max_3d:,})."


# ── the cells' surfaces ──────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Meshes:
    """The surfaces of the cells that fit the budget, merged: ``vertices`` ``(n, 3)`` in ``(x, y, z)`` voxel indices of the
    shrunk volume, ``faces`` ``(m, 3)``, and ``face_label`` ``(m,)``, the cell each face belongs to (what the focused cell is
    recoloured by). ``drawn`` are the cells whose surfaces are here, in the order built; ``left_out`` the cells the budget had
    no room for; ``too_small`` the cells with no surface at :data:`MESH_STEP` (too small once shrunk). ``total`` counts every
    cell asked for, so ``drawn + left_out + too_small`` is all of them."""

    vertices: np.ndarray
    faces: np.ndarray
    face_label: np.ndarray
    drawn: tuple[int, ...]
    left_out: tuple[int, ...]
    too_small: tuple[int, ...]
    total: int
    budget: int


def _cell_mesh(box: np.ndarray, step: int) -> tuple[np.ndarray, np.ndarray] | None:
    """``(verts, faces)`` of one cell's surface inside its padded boolean *box* (``ZYX``), ``verts`` in the box's own ``ZYX``
    voxel indices; ``None`` when the cell has no surface at *step*.

    *step* thins X and Y only: the box is sampled at every *step*-th pixel in X and Y (and padded again, so a sample that lands
    on the cell's last row still closes the surface), meshed at every voxel, and the vertices' X and Y scaled back. Z keeps every
    plane, so a surface sits between the planes the cell is on and the one beside it, wherever the cell starts."""
    from skimage.measure import marching_cubes

    step = max(1, int(step))
    grid = box
    if step > 1:
        grid = np.pad(box[:, ::step, ::step], ((0, 0), (1, 1), (1, 1)), mode="constant", constant_values=False)
    if min(grid.shape) < 2:
        return None
    try:
        verts, faces, _normals, _values = marching_cubes(grid.astype(np.float32), level=0.5, allow_degenerate=False)
    except (ValueError, RuntimeError):
        return None                                     # no surface at this step: the cell is smaller than one step
    if len(faces) == 0:
        return None
    if step > 1:
        verts[:, 1:] = (verts[:, 1:] - 1.0) * step      # the re-padding off, then the sampled grid's indices into the box's
    return verts, faces


def build_order(labels: np.ndarray, ids, focused: int | None, spacing=(1.0, 1.0, 1.0)) -> tuple[list[int], dict]:
    """The cells of *ids* that are in *labels*, in the order their surfaces are built: the *focused* cell first, then by
    distance from it (from the field's centre when no cell is focused, or it is not among them); ties by id. Distance is
    measured with each axis's voxel size *spacing* ``(z, y, x)`` (:func:`order_spacing`), so a cell one plane away is as far as
    that plane is, not as far as one pixel. Returns the order and each cell's bounding box (``ndi.find_objects``)."""
    from scipy import ndimage as ndi

    wanted = sorted({int(i) for i in ids if int(i) > 0})
    if not wanted:
        return [], {}
    found = ndi.find_objects(labels, max_label=max(wanted))
    boxes = {nid: found[nid - 1] for nid in wanted if nid - 1 < len(found) and found[nid - 1] is not None}

    size = np.asarray(spacing, float)

    def centre(box) -> np.ndarray:
        return np.array([(s.start + s.stop - 1) / 2.0 for s in box]) * size

    origin = centre(boxes[focused]) if focused in boxes else (np.array(labels.shape, float) - 1) / 2.0 * size
    order = sorted(boxes, key=lambda nid: (nid != focused, float(np.linalg.norm(centre(boxes[nid]) - origin)), nid))
    return order, boxes


def order_spacing(um_per_px, um_per_plane, stride: int) -> tuple[float, float, float]:
    """The ``(z, y, x)`` voxel size of the shrunk volume at true scale (:func:`voxel_scale` with no stretch, reversed), the units
    :func:`build_order` measures distance in."""
    x, y, z = voxel_scale(um_per_px, um_per_plane, stride, 1)
    return z, y, x


def build_meshes(labels: np.ndarray, ids, *, focused: int | None = None, budget: int = FACE_BUDGET, step: int = MESH_STEP,
                 mesher=None, spacing=(1.0, 1.0, 1.0)) -> Meshes:
    """The surfaces of the cells *ids* of the label volume *labels* (``ZYX``, already shrunk), within *budget* faces.

    Built one cell at a time in :func:`build_order`'s order, each from its bounding box padded by one voxel, and the building
    **stops** at the first cell that would take the total over the budget, so no more than the budget is ever held (the cell
    that did not fit is the only one built and dropped). Every cell not drawn is counted, and a cell with no surface is counted
    apart from those the budget left out. A cell asked for that is not in *labels* at all is counted as too small: nothing of
    it is left once shrunk. *mesher* is :func:`_cell_mesh` (replaceable to count its calls); *spacing* is :func:`build_order`'s."""
    mesher = mesher or _cell_mesh
    asked = sorted({int(i) for i in ids if int(i) > 0})
    order, boxes = build_order(labels, asked, focused, spacing)
    absent = [nid for nid in asked if nid not in boxes]
    verts_all, faces_all, labels_all = [], [], []
    drawn, too_small = [], list(absent)
    used = 0
    offset = 0
    left_out: list[int] = []
    for k, nid in enumerate(order):
        box = boxes[nid]
        lo = [max(0, s.start - 1) for s in box]
        hi = [min(n, s.stop + 1) for s, n in zip(box, labels.shape)]
        sub = labels[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]] == nid
        sub = np.pad(sub, 1, mode="constant", constant_values=False)
        made = mesher(sub, step)
        if made is None:
            too_small.append(nid)
            continue
        verts, faces = made
        if used + len(faces) > budget:
            left_out = [n for n in order[k:] if n not in too_small]
            break
        verts = verts - 1.0 + np.array(lo, dtype=np.float32)   # the box's own indices, less the padding, into the volume's
        verts_all.append(verts[:, ::-1].astype(np.float32))      # ZYX → the canvas's XYZ
        faces_all.append(faces.astype(np.int32) + offset)
        labels_all.append(np.full(len(faces), nid, np.int32))
        offset += len(verts)
        used += len(faces)
        drawn.append(nid)
    if verts_all:
        vertices = np.concatenate(verts_all)
        faces = np.concatenate(faces_all)
        face_label = np.concatenate(labels_all)
    else:
        vertices = np.zeros((0, 3), np.float32)
        faces = np.zeros((0, 3), np.int32)
        face_label = np.zeros((0,), np.int32)
    return Meshes(vertices, faces, face_label, tuple(drawn), tuple(left_out), tuple(sorted(too_small)), len(asked), budget)


def face_colours(face_label: np.ndarray, focused: int | None, cell_rgba, focus_rgba) -> np.ndarray:
    """One RGBA row per face: *focus_rgba* for the focused cell's faces, *cell_rgba* for every other. Recolouring is this and
    one upload, never a rebuild."""
    out = np.empty((len(face_label), 4), np.float32)
    out[:] = cell_rgba
    if focused is not None:
        out[face_label == int(focused)] = focus_rgba
    return out


# ── picking ──────────────────────────────────────────────────────────────────────────────────────────────────────

def first_label_along(labels: np.ndarray, start, end, step: float = 0.5, allowed=None) -> int | None:
    """The first cell a ray from *start* towards *end* (both ``(x, y, z)`` voxel indices of *labels*, which is ``ZYX``) passes
    through: the one **nearest the eye**, not the one with most voxels on the ray. A ray that starts inside a cell is that
    cell's; one that meets no cell is ``None``. Cast on the CPU through the label volume, so picking needs no second render.

    *allowed* is the cells that can be picked (the window passes the ones it drew, :attr:`Meshes.drawn`); any other id on the ray
    is passed through as if it were background, since nothing of it is on the screen to click. ``None`` allows every cell."""
    p0 = np.asarray(start, float)[::-1]                 # → ZYX
    p1 = np.asarray(end, float)[::-1]
    d = p1 - p0
    length = float(np.linalg.norm(d))
    if length == 0 or labels.size == 0:
        return None
    d = d / length
    lo = np.full(3, -0.5)
    hi = np.array(labels.shape, float) - 0.5
    t0, t1 = 0.0, length
    for axis in range(3):
        if abs(d[axis]) < 1e-12:
            if not lo[axis] <= p0[axis] <= hi[axis]:
                return None
            continue
        a = (lo[axis] - p0[axis]) / d[axis]
        b = (hi[axis] - p0[axis]) / d[axis]
        t0, t1 = max(t0, min(a, b)), min(t1, max(a, b))
    if t0 > t1:
        return None
    shape = np.array(labels.shape)
    for t in np.arange(t0, t1 + step, step):
        idx = np.rint(p0 + d * t).astype(int)
        if np.any(idx < 0) or np.any(idx >= shape):
            continue
        nid = int(labels[idx[0], idx[1], idx[2]])
        if nid > 0 and (allowed is None or nid in allowed):
            return nid
    return None


# ── the window's sentences ───────────────────────────────────────────────────────────────────────────────────────

CHECKING = "Checking this computer's graphics…"
HONEST = ("A rendering, not a measurement: how big a cell looks here depends on brightness and on the drawn surface.")
HOW_TO = "Click a cell to select it; drag to turn; scroll to zoom."
#: Why a field has no surfaces (``collect.Prepared.masks``): the run made no whole-volume masks, the label volume could not be read,
#: or it is not this stack's shape. ``""`` is for a field that has surfaces.
WHY_NONE, WHY_UNREADABLE, WHY_MISMATCH = "none", "unreadable", "mismatch"
NO_VOLUME_MASKS = "This run made no whole-volume masks, so only the image is drawn."
UNREADABLE_MASKS = "This field's cell masks could not be read, so only the image is drawn."
MISMATCHED_MASKS = "The cell masks do not match this stack's size, so only the image is drawn."
RAW_PLANES = "The raw planes are drawn: this run kept no corrected stack."
RAW_PLANES_MEASURED = "The raw planes are drawn: this run's corrected stack holds only the planes it measured."
READING = "Reading the stack…"
#: The window's line once another dataset is loaded: its field belonged to the dataset that was open, so it is let go.
DATASET_CHANGED = "The dataset changed: pick a cell to show it here."
FLAT_BUILDING = "Building the flat-field…"
#: What a read is given when no flat-field is divided out (``image_browser.read_stack``'s own default).
NO_FLAT = (None, None, False, False)


def software_line(renderer: str) -> str:
    return f"Drawing without a graphics card ({renderer}): turning may be slow."


def stride_line(stride: int, limit: int) -> str:
    """S-W3, only when the field was shrunk."""
    if stride <= 1:
        return ""
    return f"XY shown at 1/{stride}: this computer draws at most {limit:,} pixels a side."


def masks_missing_line(why: str) -> str:
    """Why a field is drawn with no surfaces: the run made no whole-volume masks (``WHY_NONE``), the label volume could
    not be read, or it is not this stack's shape. Three different facts, three sentences."""
    return {WHY_UNREADABLE: UNREADABLE_MASKS, WHY_MISMATCH: MISMATCHED_MASKS}.get(why, NO_VOLUME_MASKS)


def masks_line(m: Meshes) -> str:
    """S-W4, only when the budget left cells out."""
    if not m.left_out:
        return ""
    return f"Masks: {len(m.drawn):,} of {m.total:,} cells drawn (limit {m.budget:,} faces)."


def small_line(m: Meshes) -> str:
    """S-W5, only when some cells have no surface at this size."""
    n = len(m.too_small)
    if n == 0:
        return ""
    if n == 1:
        return "1 cell is too small to draw at this size."
    return f"{n:,} cells are too small to draw at this size."


def frame_line(ms: float) -> str:
    return f"Last frame {ms:,.0f} ms"


def flat_failed_line(reason: str) -> str:
    """Said when the flat-field Stage's field could not be built, so the planes drawn are the uncorrected ones."""
    return f"The flat-field could not be built ({reason}): the planes are drawn uncorrected."


def picture_lines(p, src, *, show: str, stretch: int, um: tuple, flat_failure: str = "", channel_note: str = "",
                  elsewhere: str = "") -> list[str]:
    """What is said of a drawn field, under the window's canvas and with an agent's still: how it was shrunk, which planes and
    which cells are drawn, and at what scale. *p* is the :class:`~review.features.view_3d.collect.Prepared` field and *src* its
    ``StackSource``. A line that does not apply is ``""``."""
    out = [stride_line(p.stride, p.limit), channel_note, flat_failed_line(flat_failure) if flat_failure else ""]
    if src is not None and getattr(src, "raw_note", False):
        partial = getattr(getattr(src, "fields", None), "partial", False)
        out.append(RAW_PLANES_MEASURED if partial else RAW_PLANES)
    if p.meshes is None:
        out.append(masks_missing_line(p.masks))
    elif show != IMAGE:
        out += [masks_line(p.meshes), small_line(p.meshes)]
    return [*out, scale_line(*um, stretch), elsewhere, HONEST]


def is_click(start, end, distance: int) -> bool:
    """Whether a press at *start* and a release at *end* (``(x, y)`` in the canvas's pixels) is a click, which selects a cell, rather
    than a drag, which turns the view: both moved less than *distance*, the platform's own drag threshold
    (``QApplication.startDragDistance``), so the window reads a click the way every other widget on that computer does."""
    return abs(end[0] - start[0]) < distance and abs(end[1] - start[1]) < distance


def no_channel_line(channel: str) -> str:
    return f"{channel.upper()} has no stack of two or more planes in this field."


def channel_fallback_line(asked: str, shown: str) -> str:
    """The window was asked to open in *asked* (the track viewer's film channel), which has no stack here, and opened in *shown*
    (the Segmentation page's) instead."""
    return f"{asked.upper()} has no stack of two or more planes in this field, so {shown.upper()} is drawn."


def unreadable_line(error: str) -> str:
    return f"Could not read this field's stack: {error}"


def elsewhere_line(well: str, fov, tp) -> str:
    """S-W14: the selected cell is in a field the window does not show (Q173: the window stays on its field)."""
    return f"The selected cell is in another field ({well} · field {fov} · t {tp})."


def title(well: str, fov, tp, channel: str = "") -> str:
    head = f"3-D view: {well} · field {fov} · t {tp}"
    return f"{head} · {channel}" if channel else head


def phone_note(inspector: bool = False) -> str:
    """S-P1: said in the Segmentation page's Controls sheet in phone layout, where the 3-D view is not offered."""
    tools = "Side views and the cell inspector show" if inspector else "Side views show"
    return f"3-D view needs a desk-sized window. {tools} this field in depth on a phone."


BUTTON = "3-D view"
BUTTON_TIP = "Open this field's stack and its cells in a window you can turn"
