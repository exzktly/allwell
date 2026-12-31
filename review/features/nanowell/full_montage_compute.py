"""A well's registered montage at full resolution, drawn from the raw tiles: the Array view's *Full resolution* image.

The run keeps one montage per (well, timepoint), downsampled to 4,096 px on its long side (``image_compute``'s
``read_montage``). That is enough to see where the tiles went and not enough to see a cell, or to point at the
central square of an array whose square the run could not find. This draws the same montage from the input images
themselves, at whatever resolution the view asks for, down to one image pixel per screen pixel and beyond.

**Where each tile goes.** Every tile is placed where the run's registration put it (the grid record's ``tiles``:
``left_um``, ``top_um``, in the well frame), from the phase image of that tile in ``in/<well>.zip`` — or from a
fluorescence channel's image of it, paired with the phase image as the pipeline pairs them
(``image_compute._member_for``, the member the run read) — at the x pixel size, as the pipeline places them
(``nanowell_run.locate_timepoint``). Overlaps are not blended: tiles are drawn in the record's order and a later
tile covers an earlier one where they overlap, so every pixel shown is a pixel of one real image.

**Memory.** A well can be a hundred tiles of 2,048 px; held whole, that is about 800 MB. So each tile is kept as a
pyramid of 2× means: the levels at a quarter of the resolution and coarser are kept for every tile once it is read
(about 1/6 of a 16-bit tile's bytes), and the two finest only within a byte budget (:data:`FINE_BYTES_KEPT`), each level of
each tile separately, never evicting a tile the current view draws.
A view that needs finer levels than are held is drawn from the coarser ones and says which tiles it wants, and the
page reads them on a worker and draws again (:class:`Rendered.wants`).

**Contrast** is one stretch for the whole well (the 1st to 99.5th percentile of every tile's coarse level, as
``tile_register.build_montage`` stretches its montage), so one tile does not look brighter than its neighbour only
because it was stretched alone. The page's **Display range**, when set, replaces that stretch
(:attr:`TileStore.display`).

Qt-free; reading tiles is file work, so the page's controller calls :meth:`TileStore.load` on a worker.
"""

from __future__ import annotations

import math
import threading
import zipfile
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from review.domain.z_view import ZView
from review.features.nanowell.image_compute import _member_for, no_plane_sentence, read_tile, tile_read

#: Levels this coarse and coarser (1/4 resolution, 1/8, …) are kept for every tile once it is read.
KEEP_FROM_LEVEL = 2
#: The bytes the two finest levels (full and half resolution) may hold across tiles, beyond those the last view
#: drew. About 30 full-resolution 2,048-px 16-bit tiles.
FINE_BYTES_KEPT = 256 * 1024 * 1024
#: A pyramid stops when its level's longer side would be under this many pixels.
MIN_LEVEL_SIDE = 32
#: The stretch, as ``tile_register.build_montage`` applies it.
STRETCH_PERCENTILES = (1.0, 99.5)


@dataclass(frozen=True)
class PlacedTile:
    tile: str
    member: str              # the archive member holding its image (phase, or the source's channel)
    left_um: float           # well frame
    top_um: float


@dataclass(frozen=True)
class MontageSource:
    """What the Array view needs to draw one (well, timepoint): the archive, the tiles and where they go."""
    well: str
    timepoint: str
    archive: Path
    pixel_size_um: float
    tiles: tuple[PlacedTile, ...]
    tile_size_um: tuple[float, float]          # width, height
    status: str                                # the grid record's status for this timepoint
    reason: str                                # and its reason, when it has one
    origin_method: str | None
    channel: str = ""                          # the fluorescence channel drawn; "" for the phase image
    #: How many pages the tiles hold (counted on the first, from its TIFF header), 0 when not counted. Counted only for a
    #: dataset whose run recorded no Z handling, which is the one that has no ``planes_total`` to say whether it is a stack.
    depth: int = 0
    #: Placed tiles the archive holds no image of; ``reason`` then ends with the sentence that names them.
    tiles_without_image: int = 0

    def extent_um(self) -> tuple[float, float, float, float]:
        """``(left, top, right, bottom)`` of every tile together, in the well frame."""
        w, h = self.tile_size_um
        return (min(t.left_um for t in self.tiles), min(t.top_um for t in self.tiles),
                max(t.left_um for t in self.tiles) + w, max(t.top_um for t in self.tiles) + h)


def montage_source(data, well: str, timepoint: str, channel: str = "") -> tuple[MontageSource | None, str]:
    """The full-resolution montage of *well* at *timepoint* — of the phase image, or of *channel*'s — or
    ``(None, why not)``.

    Needs the grid record's tile placements, the acquisition block's pixel and tile size, and the input archive
    the run read. Each is a reason of its own when it is missing, because they are fixed in different places: a
    timepoint the run could not place has no placements; an output folder copied without ``in/`` has no images.
    """
    block = (data.grids.get(well) or {}).get(timepoint) or {}
    placed = block.get("tiles") or []
    if not placed:
        return None, (f"The grid record has no tile placements for {well} at {timepoint} "
                      f"({block.get('status', 'no record')}), so there is nothing registered to draw.")
    acquisition = (data.acquisition or {}).get(timepoint) or {}
    px = float((acquisition.get("pixel_size_um") or {}).get("x") or 0)
    size = acquisition.get("tile_size_px") or {}
    if px <= 0:
        return None, (f"No pixel size is known for {timepoint}: neither an acquisition record nor the run's "
                      "settings give one.")
    if data.in_dir is None:
        return None, "The dataset's in/ folder is not beside its results, so the raw tiles cannot be read."
    archive = Path(data.in_dir) / f"{well}.zip"
    try:
        with zipfile.ZipFile(archive) as zf:
            names = zf.namelist()
    except FileNotFoundError:
        return None, f"{archive.name} is not in {archive.parent}."
    except (OSError, zipfile.BadZipFile) as exc:
        return None, f"{archive.name} could not be read ({exc})."
    tiles, unfound = [], []
    for row in placed:
        member = _member_for(names, data, well, timepoint, str(row["tile"]), channel)
        if member is None:
            unfound.append(str(row["tile"]))
            continue
        tiles.append(PlacedTile(str(row["tile"]), member, float(row["left_um"]), float(row["top_um"])))
    if not tiles:
        return None, f"{archive.name} holds no {channel or data.phase_token} image of any tile of {well} at {timepoint}."
    if not size.get("x") or not size.get("y"):
        # A plate placed from a scan pattern has no record to state a tile size; the run read it from the image.
        shape = _tile_shape(archive, tiles[0].member)
        if isinstance(shape, str):
            return None, (f"The tile size of {well} at {timepoint} is not recorded and {tiles[0].member} "
                          f"cannot be read: {shape}")
        size = {"x": shape[1], "y": shape[0]}
    note = (f" {len(unfound)} tile(s) have no image in {archive.name} and are not drawn: {', '.join(unfound)}."
            if unfound else "")
    depth = 0 if (data.z_block or {}).get("handling") else _tile_depth(archive, tiles[0].member)
    return MontageSource(well, timepoint, archive, px, tuple(tiles),
                         (float(size["x"]) * px, float(size["y"]) * px), str(block.get("status") or ""),
                         str(block.get("reason") or "") + note, block.get("origin_method"), channel, depth, len(unfound)), ""


def _tile_shape(archive: Path, member: str) -> tuple[int, int] | str:
    """``(rows, columns)`` of one tile image, from its TIFF header; the reader's reason (a ``str``) when it cannot be read."""
    import tifffile

    from pipeline.zstack import stack_header

    try:
        with zipfile.ZipFile(archive) as zf:
            rows, columns, _dtype, _depth = stack_header(zf.read(member))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, tifffile.TiffFileError) as exc:
        return str(exc) or type(exc).__name__
    return rows, columns


def _tile_depth(archive: Path, member: str) -> int:
    """How many pages one tile image holds, decoding no pixel; 1 for an image that cannot be read (the read says so itself)."""
    # Not ImageRepository.page_count: that reads the member into Review's decode cache, which the nanowell stores avoid
    # (read_tile uses cache=False), and it must count the shown channel's own tile (Q87), not the archive's first member.
    import tifffile

    from pipeline.zstack import page_count

    try:
        with zipfile.ZipFile(archive) as zf, zf.open(member) as handle:
            return page_count(handle)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, tifffile.TiffFileError):
        return 1


def pyramid(image: np.ndarray) -> list[np.ndarray]:
    """``[full, 1/2, 1/4, …]``: the image as it was read (its own dtype, the cheapest to hold), then float32 levels,
    each the 2×2 mean of the one above (an odd edge row is dropped)."""
    levels = [np.asarray(image)]
    while max(levels[-1].shape[:2]) // 2 >= MIN_LEVEL_SIDE:
        a = levels[-1].astype(np.float32, copy=False)
        h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
        levels.append(a[:h, :w].reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3)))
    return levels


@dataclass
class Rendered:
    image: np.ndarray                 # uint8, rows × columns
    covered: np.ndarray               # bool: a tile was drawn at this pixel
    wants: set = field(default_factory=set)       # (tile, level): finer levels the view needs and does not hold
    unread: set = field(default_factory=set)      # tiles in view never read at all


class TileStore:
    """The tiles of one :class:`MontageSource`, read on demand and kept as pyramids (see the module docstring).

    :meth:`load` is called on a worker; :meth:`render` on the GUI thread. A lock guards the maps, and :meth:`load`
    builds a pyramid before taking it, so the GUI never waits on a decode.
    """

    def __init__(self, source: MontageSource, view: ZView = ZView.MEASURED, *, data):
        self.source = source
        #: The Z view the tiles are read at, and the dataset whose ``z`` block and per-tile located planes say what
        #: ``measured`` means (:func:`image_compute.tile_read`). *data* is required: a store built without it would
        #: read page 0 of every stack in silence.
        self.view = view
        self.data = data
        self._coarse: dict[str, dict[int, np.ndarray]] = {}
        self._fine: OrderedDict[tuple[str, int], np.ndarray] = OrderedDict()     # (tile, level) -> pixels
        self._fine_bytes = 0
        self._in_view: set[str] = set()
        self._stretch: tuple[float, float] | None = None
        #: The page's **Display range** ``(low, high)`` in the tiles' own units, drawn in place of the well-wide
        #: stretch when set; ``None`` keeps the stretch. Set by the page before each draw.
        self.display: tuple[float, float] | None = None
        self._lock = threading.Lock()
        #: Tiles that could not be read, with why: not drawn, never asked for again, and named by the figure.
        self.failed: dict[str, str] = {}
        #: Set when the view moves to another well or timepoint, or the image is turned off: a read in flight stops at its next tile.
        self.cancelled = False

    def _read(self, tile: PlacedTile) -> np.ndarray:
        """One tile's pixels through the decode door, un-cached (the store holds its own pyramids). A tile whose
        plane cannot be told raises ``ValueError`` naming it, so :meth:`load` records it as failed and the figure
        says so, rather than drawing another plane."""
        name = tile.tile
        try:
            read = tile_read(self.data, self.source.well, self.source.timepoint, name, self.source.channel, self.view)
        except NotImplementedError as exc:             # a whole-volume run: said, as a tile that could not be read
            raise ValueError(str(exc)) from exc
        if read is None:
            raise ValueError(no_plane_sentence(name))
        return read_tile(self.source.archive, tile.member, read)

    def load(self, names, *, level: int | None = None) -> None:
        """Read *names* (tile ids): their coarse levels and, with *level* finer than those, that level too.

        Tile by tile: one that cannot be read is recorded in :attr:`failed` with its reason and the rest are still
        read — a well with one corrupt image is drawn without it, never left half-read, and the failed tile is not
        asked for again (the first version re-read it on every repaint, for ever)."""
        import tifffile

        by_name = {t.tile: t for t in self.source.tiles}
        fine = level is not None and level < KEEP_FROM_LEVEL
        for name in names:
            if self.cancelled:
                return
            with self._lock:
                held = name in self.failed or (name in self._coarse and (not fine or (name, level) in self._fine))
            if held:
                continue
            try:
                levels = pyramid(self._read(by_name[name]))
            except (OSError, ValueError, KeyError, zipfile.BadZipFile, tifffile.TiffFileError) as exc:
                with self._lock:
                    self.failed[name] = f"{type(exc).__name__}: {exc}"
                    self._settle_stretch(len(by_name))
                continue
            with self._lock:
                self._coarse[name] = {k: a for k, a in enumerate(levels) if k >= KEEP_FROM_LEVEL or k == len(levels) - 1}
                if fine and level < len(levels) and (name, level) not in self._fine:
                    self._fine[(name, level)] = levels[level]
                    self._fine_bytes += levels[level].nbytes
                self._evict()
                self._settle_stretch(len(by_name))

    def _settle_stretch(self, total: int) -> None:
        """Fix the well-wide stretch once every tile has been read or found unreadable."""
        if self._coarse and len(self._coarse) + len(self.failed) >= total:
            self._stretch = self._well_stretch()

    def _evict(self) -> None:
        """Let the least recently drawn fine levels go while over :data:`FINE_BYTES_KEPT`, never one of a tile the
        last view drew: evicting what the view needs would have it ask for the level again, and the two would
        trade tiles for ever. One view's needs are bounded by the screen, so this stays bounded too."""
        for key in [k for k in self._fine if k[0] not in self._in_view]:
            if self._fine_bytes <= FINE_BYTES_KEPT:
                break
            self._fine_bytes -= self._fine.pop(key).nbytes

    def loaded(self) -> int:
        with self._lock:
            return len(self._coarse)

    def _well_stretch(self) -> tuple[float, float]:
        values = np.concatenate([levels[max(levels)].ravel() for levels in self._coarse.values()])
        lo, hi = (float(v) for v in np.percentile(values, STRETCH_PERCENTILES))
        return lo, hi if hi > lo else lo + 1.0

    def _best(self, name: str, wanted: int) -> tuple[int, np.ndarray] | None:
        """The finest held level not finer than *wanted*, else the finest held at all."""
        levels = dict(self._coarse.get(name) or {})
        for level in range(KEEP_FROM_LEVEL):
            if (name, level) in self._fine:
                levels[level] = self._fine[(name, level)]
                self._fine.move_to_end((name, level))
        if not levels:
            return None
        usable = [k for k in levels if k >= wanted]
        k = min(usable) if usable else max(levels)
        return k, levels[k]

    def render(self, region_um: tuple[float, float, float, float], width: int, height: int) -> Rendered:
        """The well frame's *region_um* ``(left, top, right, bottom)`` drawn into *width* × *height* pixels.

        Each output pixel takes the value of the source pixel under its centre, from the level whose pixels are
        no larger than one output pixel (so a zoomed-out view averages, and a zoomed-in one shows image pixels
        as blocks). The region's aspect is the caller's to match to the output's.
        """
        canvas, out, stretch = self._sample(region_um, width, height)
        covered = out.covered
        if stretch is None and covered.any():
            stretch = (float(np.percentile(canvas[covered], STRETCH_PERCENTILES[0])),
                       float(np.percentile(canvas[covered], STRETCH_PERCENTILES[1])))
        if stretch is not None:
            lo, hi = stretch
            scaled = np.clip((canvas - lo) / max(hi - lo, 1e-9), 0.0, 1.0) * 255.0
            out.image = np.where(covered, scaled, 0).astype(np.uint8)
        return out

    def values(self, region_um: tuple[float, float, float, float], width: int, height: int) -> tuple[np.ndarray, Rendered]:
        """:meth:`render`'s pixels in the tiles' own units, unstretched — float32, NaN where no tile was drawn —
        for a viewer that applies its own display window (the Image Table's LUT), with the :class:`Rendered`
        bookkeeping (its *image* left blank)."""
        canvas, out, _stretch = self._sample(region_um, width, height)
        return np.where(out.covered, canvas, np.float32(np.nan)).astype(np.float32, copy=False), out

    def _sample(self, region_um, width: int, height: int) -> tuple[np.ndarray, Rendered, tuple | None]:
        """``(canvas, bookkeeping, stretch)``: every tile in view sampled into *width* × *height* (see :meth:`render`)."""
        left, top, right, bottom = region_um
        um_x, um_y = (right - left) / width, (bottom - top) / height
        px = self.source.pixel_size_um
        factor = min(um_x, um_y) / px                     # image pixels under one output pixel
        wanted = level_for(factor)
        canvas = np.zeros((height, width), dtype=np.float32)
        covered = np.zeros((height, width), dtype=bool)
        out = Rendered(np.zeros((height, width), dtype=np.uint8), covered)
        xs = left + (np.arange(width) + 0.5) * um_x
        ys = top + (np.arange(height) + 0.5) * um_y
        tw, th = self.source.tile_size_um
        in_view = set()
        with self._lock:
            stretch = self.display if self.display is not None else self._stretch
            for tile in self.source.tiles:
                cols = np.nonzero((xs >= tile.left_um) & (xs < tile.left_um + tw))[0]
                rows = np.nonzero((ys >= tile.top_um) & (ys < tile.top_um + th))[0]
                if not len(cols) or not len(rows):
                    continue
                if tile.tile in self.failed:
                    continue
                in_view.add(tile.tile)
                best = self._best(tile.tile, wanted)
                if best is None:
                    out.unread.add(tile.tile)
                    continue
                level, image = best
                if level > wanted and wanted < KEEP_FROM_LEVEL:
                    out.wants.add((tile.tile, wanted))
                scale = px * 2 ** level
                sx = np.clip(((xs[cols] - tile.left_um) / scale).astype(int), 0, image.shape[1] - 1)
                sy = np.clip(((ys[rows] - tile.top_um) / scale).astype(int), 0, image.shape[0] - 1)
                canvas[np.ix_(rows, cols)] = image[np.ix_(sy, sx)]
                covered[np.ix_(rows, cols)] = True
            self._in_view = in_view
        return canvas, out, stretch


def level_for(factor: float) -> int:
    """The pyramid level whose pixels are no larger than one output pixel, *factor* image pixels across."""
    return max(0, int(math.floor(math.log2(factor)))) if factor >= 1 else 0


def fit_region(extent, width: int, height: int, *, margin: float = 0.02) -> tuple[float, float, float, float]:
    """The region that shows all of *extent* in a *width* × *height* view, centred, keeping its aspect."""
    left, top, right, bottom = extent
    span = max((right - left) / width, (bottom - top) / height) * (1 + 2 * margin)
    cx, cy = (left + right) / 2, (top + bottom) / 2
    return cx - span * width / 2, cy - span * height / 2, cx + span * width / 2, cy + span * height / 2


@dataclass(frozen=True)
class CentreZoom:
    """A region the Array view works out when it draws: *factor* times *Fit*, about the centre of the image layer
    (the whole-well montage), or of everything drawn when no image is. The anchor queue opens each timepoint this
    way, because the central square an anchor marks is usually there; a pan or a zoom replaces it with the
    ``(left, top, right, bottom)`` it lands on. With *at* (a well-frame point, µm) it centres there instead: the
    *Resolve* walk's best guess at where the square is (``resolve_compute.hint_for``)."""
    factor: float
    at: tuple | None = None


def zoom_region(region, factor: float, at_um: tuple[float, float]):
    """*region* scaled by *factor* (under 1 zooms in) about the well-frame point *at_um*, which stays put."""
    left, top, right, bottom = region
    x, y = at_um
    return (x - (x - left) * factor, y - (y - top) * factor, x + (right - x) * factor, y + (bottom - y) * factor)


def to_well(region, width: int, height: int, px: float, py: float) -> tuple[float, float]:
    """The well-frame point under view pixel ``(px, py)`` (continuous; pixel *i* covers ``[i, i + 1)``)."""
    left, top, right, bottom = region
    return left + px * (right - left) / width, top + py * (bottom - top) / height


def to_view(region, width: int, height: int, x_um: float, y_um: float) -> tuple[float, float]:
    """The view pixel position of the well-frame point ``(x_um, y_um)``; the inverse of :func:`to_well`."""
    left, top, right, bottom = region
    return (x_um - left) * width / (right - left), (y_um - top) * height / (bottom - top)


# ── the anchor ──────────────────────────────────────────────────────────────
def anchors_file(data) -> Path | None:
    """The dataset's anchors file (``util.nanowell_anchors``), or ``None`` without an ``in/`` folder to keep it in."""
    from util.nanowell_anchors import anchors_path

    return None if data.in_dir is None else anchors_path(data.in_dir)


def read_well_anchor(data, well: str, timepoint: str) -> tuple[tuple[float, float] | None, str]:
    """``(position, "")`` of the anchor set for *well* at *timepoint*, ``(None, "")`` without one, or
    ``(None, why)`` when the file cannot be used."""
    from util.nanowell_anchors import AnchorsFileError, read_anchors, well_anchors

    path = anchors_file(data)
    if path is None:
        return None, ""
    try:
        return well_anchors(read_anchors(path), well).get(timepoint), ""
    except AnchorsFileError as exc:
        return None, str(exc)


def anchored_wells(data) -> list[str]:
    """The wells with an anchor set at any timepoint: what a re-run to use them is limited to."""
    from util.nanowell_anchors import AnchorsFileError, read_anchors

    path = anchors_file(data)
    try:
        return sorted({well for well, _tp in read_anchors(path)}) if path is not None else []
    except AnchorsFileError:
        return []


def wells_to_rerun(data) -> list[str]:
    """The wells *Re-run anchored wells…* runs: those whose results were made under other anchors than the ones set
    now — an anchor set or moved since the well's last run, or one cleared since a run used it
    (``util.nanowell_anchors.wells_with_unused_anchors``, the same test the run's own skip makes). A well whose
    anchors the last run already used, accepted or refused, is left out: running it again would locate it from the
    same click. Without a results folder to compare against, every anchored well."""
    from util.nanowell_anchors import wells_with_unused_anchors

    if data.in_dir is None:
        return []
    if data.out_dir is None:
        return anchored_wells(data)
    return wells_with_unused_anchors(data.in_dir, data.out_dir)


#: The grid statuses an anchor can change: a timepoint left unaddressed, or one anchored on the wrong site. The
#: others (no lattice, a refused orientation, a grid that could not be placed) fail before an origin is chosen.
ANCHORABLE = ("ok", "unaddressed")


def status_text(well: str, timepoint: str, status: str, reason: str, origin_method, anchor,
                anchor_problem: str = "") -> str:
    """What the Array view says about this timepoint when its anchor is shown: how it was addressed (or why not),
    and what its anchor does — set and used, set and not yet used, or how to set one."""
    from util.nanowell_anchors import origin_phrase

    head = f"{well} at {timepoint}: {status or 'no status'}"
    if origin_method:
        head += f", origin from {origin_phrase(origin_method)}"
    lines = [head + (f". {reason}" if reason else ".")]
    if anchor_problem:
        lines.append(f"The anchors file cannot be used: {anchor_problem}")
    elif anchor is not None:
        where = f"Anchor set by hand at ({anchor[0]:.1f}, {anchor[1]:.1f}) µm"
        if origin_method == "manual":
            lines.append(where + "; this run used it.")
        elif reason.startswith("The anchor set by hand"):
            lines.append(where + "; the last run did not use it (above): set it again on the central square.")
        else:
            lines.append(where + "; not used yet: re-run the well in Analyze to address it from the anchor.")
    elif status == "unaddressed":
        lines.append("Turn on Set anchor and click the central square to anchor this well; the other timepoints "
                     "are then addressed from it, through the rest of the plate, when the well is re-run.")
    return "\n".join(lines)
