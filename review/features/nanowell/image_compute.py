"""The pictures behind the numbers: a well's montage and tiles (Array QC, V7a) and a nanowell's crops (V3c).

**Montage.** The run stores one downsampled 8-bit phase montage per (well, timepoint) in ``<well>_out.zip``
(role ``montage``, ``<well>_<timepoint>_montage.png``); the grid record gives its origin and scale in the
well frame (``montage_origin_um``, ``montage_um_per_px``) and every tile's placement — left, top, how it was
placed (``source``) and the registration residual. Tile sizes come from the sidecar's acquisition block.

**Crops.** A nanowell is cut from its **owner tile** at each timepoint, from the input archive the run read
(``in/<well>.zip``), at full resolution; the tile-local centre is the site's well-frame position less the
tile's placement, over the pixel size. When the input archive is not beside the dataset (an output folder
copied alone) the crop is cut from the montage instead, at its lower resolution, and says so. A timepoint
whose crop cannot be cut at all says why — never a blank square presented as a picture.

**Channel.** Crops are cut from the phase image by default, or from a fluorescence channel the run read
(``NanowellData.image_channels``). A fluorescence image is the member the pipeline paired with the phase image
(``process_microscopy._derive_fluor_filename``): the phase name with its channel field — or, in a schema without
one, the phase token — replaced by the channel's token, matched case-insensitively. The montage the run kept is
phase only, so a fluorescence crop never falls back to it: a timepoint without the channel's tile says so, rather
than showing the phase picture under the channel's name (CLAUDE.md §7).

Qt-free; reads files, so the page calls it on a worker.
"""

from __future__ import annotations

import io
import logging
import math
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from pipeline.nanowell_tiles import GEOMETRY_PLANE_KEY
from review.data.frame_load import measured_read
from review.domain.z_view import FOCUS_PLANE_KEY, ZRead, ZView, resolve
from review.features.nanowell.cell_outline_compute import crop_outlines, well_outlines
from review.features.nanowell.collect import cell_positions, is_volume

log = logging.getLogger("review")


@dataclass(frozen=True)
class TileBox:
    tile: str
    left_um: float
    top_um: float
    width_um: float | None
    height_um: float | None
    source: str
    residual_um: float | None


@dataclass
class Montage:
    image: np.ndarray                      # 8-bit, rows × columns
    origin_um: tuple[float, float]         # the well-frame position of the image's top-left corner
    um_per_px: float

    def extent(self) -> tuple[float, float, float, float]:
        """``(left, right, bottom, top)`` in well µm, for ``imshow(extent=…)`` with y down."""
        h, w = self.image.shape[:2]
        x0, y0 = self.origin_um
        return x0, x0 + w * self.um_per_px, y0 + h * self.um_per_px, y0


def _png(data: bytes) -> np.ndarray:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        return np.asarray(im.convert("L"))


def read_montage(data, well: str, timepoint: str) -> tuple[Montage | None, str]:
    """The montage of *well* at *timepoint* and ``""``, or ``(None, why not)``."""
    block = (data.grids.get(well) or {}).get(timepoint) or {}
    origin, scale = block.get("montage_origin_um"), block.get("montage_um_per_px")
    if not origin or not scale:
        return None, f"The grid record has no montage for {well} at {timepoint} ({block.get('status', 'no record')})."
    if data.out_dir is None:
        return None, "The output folder is not known."
    archive = Path(data.out_dir) / f"{well}_out.zip"
    member = f"{well}_{timepoint}_montage.png"
    try:
        with zipfile.ZipFile(archive) as zf:
            image = _png(zf.read(member))
    except FileNotFoundError:
        return None, f"{archive.name} is not in the output folder."
    except KeyError:
        return None, f"{archive.name} holds no {member}."
    except (OSError, zipfile.BadZipFile, ValueError) as exc:
        return None, f"The montage could not be read ({exc})."
    return Montage(image, (float(origin[0]), float(origin[1])), float(scale)), ""


def tile_boxes(data, well: str, timepoint: str) -> list[TileBox]:
    """Each tile's placement in the well frame, as the grid record states it."""
    block = (data.grids.get(well) or {}).get(timepoint) or {}
    acquisition = (data.acquisition or {}).get(timepoint) or {}
    px, size = acquisition.get("pixel_size_um") or {}, acquisition.get("tile_size_px") or {}
    # Both from the x pixel size, as the pipeline places tiles (``nanowell_run.locate_timepoint``).
    width = (size.get("x") or 0) * (px.get("x") or 0) or None
    height = (size.get("y") or 0) * (px.get("x") or 0) or None
    out = []
    for tile in block.get("tiles") or []:
        if not isinstance(tile, dict) or tile.get("left_um") is None or tile.get("top_um") is None:
            continue
        out.append(TileBox(str(tile.get("tile")), float(tile["left_um"]), float(tile["top_um"]), width, height,
                           str(tile.get("source") or ""), tile.get("residual_um")))
    return out


@dataclass
class Crop:
    image: np.ndarray | None
    source: str                            # "tile" (full resolution) or "montage"
    note: str                              # why there is no image, or what the image is
    #: The cells the run counted in the crop's own nanowell, as ``(column, row)`` pixel positions in the crop
    #: (N × 2), from the well's cell table; ``None`` when the well has no cell table, so "no table" never reads as
    #: "no cell". A neighbour's cells that the crop's margin takes in are left out (:func:`_cells_in`).
    cells: np.ndarray | None = None
    #: The fluorescence channel the image is of; ``""`` for the phase image.
    channel: str = ""
    #: The cell-table rows of :attr:`cells`, in the same order (``collect.cell_positions``' columns), so the page can
    #: leave out the dots Cell Gating leaves out of the counts (``cell_gate_compute.hidden_cells``); ``None`` when
    #: there is no table, or for a crop made without them.
    cell_rows: object = None
    #: How many dots the page left out of :attr:`cells` for Cell Gating, and how many for an excluded field.
    gated: int = 0
    in_fields: int = 0
    #: Each of :attr:`cells`' outline in the crop, in the same order: a list of ``(column, row)`` boundaries, or
    #: ``None`` for a cell the run kept no outline of. ``None`` as a whole when the well has no outlines file
    #: (``cell_outline_compute``), so the page draws dots and says why.
    outlines: list | None = None
    #: Whether :attr:`outlines` are each cell's **footprint** (a whole-volume run stores the pixels any plane of the cell
    #: covers, not each plane's slice), which the page draws dashed on whatever plane is shown
    #: (``collect.is_volume``).
    footprint: bool = False
    #: Each of :attr:`cells`' size class under Cell Gating's rule (``review.domain.size_classes.classify``: 0, 1, …,
    #: ``UNCLASSIFIED``), in the same order, with the rule's labels in :attr:`size_labels`; ``None`` when no
    #: complete rule is set or the cell table has no area column, so the cells are drawn as they always were
    #: (``controller.gated_crops`` fills both).
    size_class: np.ndarray | None = None
    size_labels: tuple = ()
    #: The nanowell's own rim, as ``(column, row, radius)`` in the crop's pixel indices, and how many micrometres a pixel
    #: is. A crop that an edge of its image cuts short does not have its nanowell in its middle.
    rim: tuple | None = None
    um_per_px: float | None = None


#: How far a crop reaches on each side of its nanowell's middle, in radii of the nanowell.
CROP_PAD = 1.4

_IMAGE_SUFFIXES = (".tif", ".tiff")


def _member_for(names, data, well: str, timepoint: str, tile: str, channel: str = "") -> str | None:
    """The input archive member holding the image of *tile* at *timepoint* — the phase image, or with *channel* that
    fluorescence channel's image (:func:`_channel_member`) — by the run's schema.

    Only TIFF members are judged — an archive also carries ``.DS_Store``, ``__MACOSX/`` AppleDouble sidecars
    (``._<name>``, the same stem as the image) and directory entries, none of which is an image (CLAUDE.md
    §7.1). A name with more tokens than the schema matches on its leading ones, as the pipeline's
    ``parse_filename`` reads it.
    """
    fields = [f for f in data.schema.split(":") if f]
    sep = data.separator or "_"
    want = {"channel": data.phase_token.lower(), "fov": tile.lower(), "timepoint": timepoint.lower(),
            "well": well.lower()}
    for name in names:
        base = Path(name).name
        if ("__MACOSX/" in name or base.startswith("._") or name.endswith("/")
                or not base.lower().endswith(_IMAGE_SUFFIXES)):
            continue
        parts = base.rsplit(".", 1)[0].split(sep)
        if len(parts) < len(fields):
            continue
        # Without a channel field the pipeline tells the phase image by its token in the name
        # (``process_microscopy._is_nuclear_filename``); without this a fluorescence image of the same tile, named
        # the same but for its token, would be taken for the phase image.
        if "channel" not in fields and data.phase_token and data.phase_token.lower() not in base.lower():
            continue
        tokens = {f: p.lower() for f, p in zip(fields, parts)}
        if all(tokens[k] == v for k, v in want.items() if k in tokens):
            return _channel_member(names, data, name, channel) if channel else name
    return None


def _channel_member(names, data, phase_member: str, channel: str) -> str | None:
    """The member holding *channel*'s image beside *phase_member*, named as the pipeline pairs them: the channel
    field of the schema replaced by *channel*, or — in a schema with no channel field — the phase token replaced by
    it. Matched case-insensitively in the same folder of the archive; ``None`` when the archive holds no such image."""
    folder, _sep, base = phase_member.rpartition("/")
    stem, dot, suffix = base.rpartition(".")
    fields = [f for f in data.schema.split(":") if f]
    sep = data.separator or "_"
    if "channel" in fields:
        parts = stem.split(sep)
        index = fields.index("channel")
        if index >= len(parts):
            return None
        parts[index] = channel
        derived = sep.join(parts) + dot + suffix
    elif data.phase_token and data.phase_token.lower() in base.lower():
        start = base.lower().index(data.phase_token.lower())
        derived = base[:start] + channel + base[start + len(data.phase_token):]
    else:
        return None
    wanted = ((folder + "/") if folder else "") + derived
    return next((name for name in names if name.lower() == wanted.lower()), None)


def _cut(image: np.ndarray, cx: float, cy: float, half: float) -> np.ndarray | None:
    cut = _cut_at(image, cx, cy, half)
    return None if cut is None else cut[0]


def _cut_at(image: np.ndarray, cx: float, cy: float, half: float) -> tuple[np.ndarray, int, int] | None:
    """The crop of *image* about ``(cx, cy)`` and the image pixel ``(x0, y0)`` its top-left corner is at."""
    h, w = image.shape[:2]
    x0, x1 = int(math.floor(cx - half)), int(math.ceil(cx + half))
    y0, y1 = int(math.floor(cy - half)), int(math.ceil(cy + half))
    if x1 <= 0 or y1 <= 0 or x0 >= w or y0 >= h:
        return None
    # A copy, not a view: a view keeps the whole tile alive for as long as the crop is cached.
    left, top = max(x0, 0), max(y0, 0)
    return np.array(image[top:min(y1, h), left:min(x1, w)], copy=True), left, top


def _cells_in(cells, left_um: float, top_um: float, um_per_px: float, shape, address, outlines=None,
              footprint: bool = False) -> dict:
    """The counted cells of the nanowell at *address* ``(q, r)`` (*cells*, a frame of ``nw_q`` / ``nw_r`` /
    ``well_x_um`` / ``well_y_um``) that fall inside a crop whose top-left pixel is at ``(left_um, top_um)`` in the
    well frame, as :class:`Crop`'s ``cells`` (pixel positions in the crop) and ``cell_rows`` (their rows); both
    ``None`` without a table.

    Only the crop's own nanowell's cells: the crop is cut wider than the nanowell (``pad``), so its margin takes in
    parts of the neighbours, and a dot on a neighbour's cell read as a cell of the selected nanowell. The cell
    table's ``nw_q`` / ``nw_r`` is the nanowell the run counted the cell in, so the dots are exactly the cells that
    nanowell's count is made of. ``cell_rows`` lets the page leave out, when it draws, the ones Cell Gating leaves
    out of that count (``controller.gated_crops``).

    A position is placed in the crop's pixel *indices*, as ``imshow`` draws them: pixel ``i`` covers
    ``[corner + i·scale, corner + (i+1)·scale)`` in the well frame and is drawn centred on ``i``, so a well-frame
    position is ``(µm − corner) / scale − ½`` — the rule ``nanowell_measure.cell_table`` placed the cell's centre by,
    and the one each cell's outline is placed by (``outlines``, the well's ``cell_outline_compute.well_outlines``:
    the crop's ``outlines``)."""
    if cells is None:
        return {"cells": None, "cell_rows": None}

    h, w = shape[:2]
    x = (cells["well_x_um"].to_numpy(dtype=float) - left_um) / um_per_px - 0.5
    y = (cells["well_y_um"].to_numpy(dtype=float) - top_um) / um_per_px - 0.5
    own = ((cells["nw_q"].to_numpy(dtype=float) == float(address[0]))
           & (cells["nw_r"].to_numpy(dtype=float) == float(address[1])))
    inside = own & (x >= -0.5) & (x <= w - 0.5) & (y >= -0.5) & (y <= h - 0.5)
    rows = cells[inside].reset_index(drop=True)
    return {"cells": np.column_stack([x[inside], y[inside]]), "cell_rows": rows,
            "outlines": crop_outlines(outlines, rows, left_um, top_um, um_per_px), "footprint": footprint}


def _rim_in(row, left_um: float, top_um: float, um_per_px: float) -> dict:
    """``Crop.rim`` and ``Crop.um_per_px`` of the nanowell *row* in a crop whose top-left pixel is at ``(left_um, top_um)``,
    by the rule its cells are placed by (:func:`_cells_in`)."""
    radius = float(row.get("radius_um") or math.nan)
    rim = ((row["well_x_um"] - left_um) / um_per_px - 0.5, (row["well_y_um"] - top_um) / um_per_px - 0.5, radius / um_per_px)
    return {"rim": rim if math.isfinite(radius) else None, "um_per_px": um_per_px}


def site_crops(data, metrics, site, *, pad: float = CROP_PAD, channel: str = "", view: ZView = ZView.MEASURED) -> dict:
    """``timepoint -> Crop`` for the nanowell *site* ``(well, q, r)``, over every timepoint of its well, from the phase
    image or *channel*'s, read at *view* (:func:`crops_for_sites`)."""
    well, q, r = site
    return crops_for_sites(data, metrics, [(well, q, r)], pad=pad, channel=channel, view=view).get((well, q, r), {})


def crops_for_sites(data, metrics, sites, *, pad: float = CROP_PAD, channel: str = "", timepoints=None,
                    view: ZView = ZView.MEASURED) -> dict:
    """``(well, q, r) -> {timepoint: Crop}`` for every nanowell in *sites*, each over every timepoint of its well — or
    only over *timepoints* when given — cut from the phase image or, with *channel*, from that fluorescence channel's
    image.

    *view* is which plane of each owner tile is cut: the page's own (``NanowellState.z_view``), read through
    :func:`tile_read` exactly as the full-resolution layer reads its tiles. A crop is placed by the registered position
    of its tile and the nanowell's well-frame position, neither of which depends on the plane: a stack is acquired without
    lateral motion between planes, so the positions found on each tile's geometry plane hold for every plane, and nothing
    is registered again here.

    The same crops :func:`site_crops` cuts one nanowell at a time, read in one pass: each well's input archive is
    opened once, and the rows are taken in (timepoint, owner tile) order so an owner tile shared by several of
    the nanowells is decoded once and only one tile is held at a time. The Extremes view cuts up to two dozen
    nanowells over every timepoint, which one site at a time would decode the same tiles over and over.
    """
    import tifffile

    wanted = {(str(w), int(q), int(r)) for w, q, r in sites}
    out: dict = {site: {} for site in wanted}
    if not wanted or metrics is None or not len(metrics):
        return out
    keys = list(zip(metrics["well"], metrics["nw_q"], metrics["nw_r"]))
    picked = metrics[[(w, q, r) in wanted for w, q, r in keys]]
    if timepoints is not None:
        only = {str(tp) for tp in timepoints}
        picked = picked[picked["timepoint"].astype(str).isin(only)]
    for well, rows in picked.groupby("well", sort=True):
        records = rows.sort_values("tp_order").to_dict("records")
        # Timepoint first, then owner tile: rows that share a tile at a timepoint come one after another.
        records.sort(key=lambda row: (row["tp_order"], str(row.get("owner") or "")))
        _cut_well(data, str(well), records, pad, out, tifffile, channel, view)
    return out


def _cut_well(data, well: str, records, pad: float, out: dict, tifffile, channel: str = "",
              view: ZView = ZView.MEASURED) -> None:
    """Cut *records* (one well's rows, in timepoint and owner order) into *out*, from *channel*'s images (``""``: the
    phase image), each owner tile read at *view*. A fluorescence crop is never cut from the montage, which is phase only."""
    zf, why_not = None, "the input archive is not beside this dataset"
    archive = Path(data.in_dir) / f"{well}.zip" if data.in_dir is not None else None
    if archive is not None and archive.is_file():
        try:
            zf = zipfile.ZipFile(archive)
        except (OSError, zipfile.BadZipFile) as exc:
            log.warning("Nanowells: %s could not be opened for crops: %s", archive, exc)
            why_not = f"{archive.name} could not be read ({exc})"
    held_cells: dict = {}

    outlines = well_outlines(data, well) if hasattr(data, "cell_tables") else None

    def cells_at(tp):
        """The well's counted cells at *tp* (read once per timepoint); ``None`` when it has no cell table."""
        if tp not in held_cells:
            held_cells[tp] = cell_positions(data, well, tp) if hasattr(data, "cell_tables") else None
        return held_cells[tp]

    tile_held: list = [None, None, ""]       # [(timepoint, owner), decoded tile or None, why it is None]: the one tile held
    montage_held: list = [None, None]        # [timepoint, (Montage | None, why)]
    try:
        names = zf.namelist() if zf is not None else []
        for row in records:
            tp = row["timepoint"]
            site = (well, int(row["nw_q"]), int(row["nw_r"]))
            crops = out[site]
            if not (isinstance(row.get("well_x_um"), float) and math.isfinite(row["well_x_um"])):
                crops[tp] = Crop(None, "", f"No position at {tp} ({row.get('state')}).", channel=channel)
                continue
            half_um = pad * float(row.get("radius_um") or 50.0)
            crop, owner = None, row.get("owner")
            owned = isinstance(owner, str) and owner != ""
            if zf is not None and owned:
                if tile_held[0] != (tp, owner):
                    why_tile: list = []
                    tile_held[:] = [(tp, owner), _owner_tile(zf, names, data, well, tp, owner, tifffile, channel,
                                                              view=view, why=why_tile), "".join(why_tile)]
                crop = _tile_crop(tile_held[1], data, row, owner, half_um, cells_at(tp), channel, outlines)
            if crop is None and channel:
                crops[tp] = Crop(None, "", _no_channel_crop(channel, zf is None, why_not, owned,
                                                            tile_held[2] if tile_held[0] == (tp, owner) else ""),
                                 channel=channel)
                continue
            if crop is None:
                if montage_held[0] != tp:
                    montage_held[:] = [tp, read_montage(data, well, tp)]
                montage, why = montage_held[1]
                if montage is None:
                    crops[tp] = Crop(None, "", why)
                    continue
                cx = (row["well_x_um"] - montage.origin_um[0]) / montage.um_per_px
                cy = (row["well_y_um"] - montage.origin_um[1]) / montage.um_per_px
                cut = _cut_at(montage.image, cx, cy, half_um / montage.um_per_px)
                image = None if cut is None else cut[0]
                note = ("from the montage: " + (why_not if zf is None else
                                                "the nanowell has no owner tile (it is fused or shared)"
                                                if not owned else
                                                (tile_held[2] if tile_held[0] == (tp, owner) else "")
                                                or "the owner tile's image could not be found"))
                at_um = None if cut is None else (montage.origin_um[0] + cut[1] * montage.um_per_px,
                                                  montage.origin_um[1] + cut[2] * montage.um_per_px, montage.um_per_px)
                crop = (Crop(image, "montage", note, **_rim_in(row, *at_um),
                             **_cells_in(cells_at(tp), *at_um, image.shape, site[1:], outlines, is_volume(data)))
                        if image is not None else Crop(None, "", "Off the montage."))
            crops[tp] = crop
    finally:
        if zf is not None:
            zf.close()


def _no_channel_crop(channel: str, no_archive: bool, why_not: str, owned: bool, tile_why: str = "") -> str:
    """Why a fluorescence crop could not be cut. The montage is phase only, so there is no lower-resolution
    fallback to offer. *tile_why* is the reason the owner tile's image was not read, when it says one."""
    if no_archive:
        return f"No {channel} crop: {why_not} (the run's montage is phase only)."
    if not owned:
        return f"No {channel} crop: the nanowell has no owner tile (it is fused or shared)."
    return f"No {channel} crop: {tile_why or f'the archive holds no {channel} image of the owner tile here'}."


def _owner_tile(zf, names, data, well, tp, owner, tifffile, channel: str = "", *, view: ZView = ZView.MEASURED,
                why: list | None = None) -> np.ndarray | None:
    """The image of tile *owner* at *tp* — phase, or *channel*'s — as the input archive holds it, read through the
    decode door at the plane :func:`tile_read` names; ``None`` when it cannot be found or read. A reason the plane
    itself could not be told (the run did not record the one the wells were located on) is appended to *why*, so the
    crop says it instead of showing another plane."""
    member = _member_for(names, data, well, tp, owner, channel)
    if member is None:
        return None
    try:
        read = tile_read(data, well, tp, owner, channel, view)
    except (NotImplementedError, ValueError) as exc:
        # A whole-volume run (not yet shown) or a malformed ``z`` block: said, never a crash and never another plane.
        log.warning("Nanowells: %s (%s at %s)", exc, well, tp)
        if why is not None:
            why.append(str(exc))
        return None
    if read is None:
        sentence = no_plane_sentence(owner)
        log.warning("Nanowells: %s (%s at %s)", sentence, well, tp)
        if why is not None:
            why.append(sentence)
        return None
    try:
        return read_tile(Path(zf.filename), member, read)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, tifffile.TiffFileError) as exc:
        log.warning("Nanowells: could not read %s for a crop: %s", member, exc)
        return None


def no_plane_sentence(tile) -> str:
    """Why a tile's image is not drawn when the plane the wells were located on is not recorded for it."""
    return f"the plane the wells were located on is not recorded for tile {tile}"


def tile_read(data, well: str, tp: str, tile: str, channel: str, view: ZView = ZView.MEASURED) -> ZRead | None:
    """The :class:`ZRead` that *view* means for *tile*'s image at *tp* — the phase image when *channel* is ``""``.

    A view the user chose (a plane, a max, a mean) is :func:`review.domain.z_view.resolve`'s. ``measured`` is:

    * no Z handling, or a well kept from a run that read page 0 of its stacks: page 0;
    * the phase image: the plane the tile was **located** on, which the grid block records per tile
      (``geometry_plane_index``, ``pipeline.nanowell_tiles``). A run with a handling and no such record for the tile
      gives ``None``, never page 0: a caller says so (:func:`no_plane_sentence`);
    * a fluorescence channel: the run's own handling. Under ``best_focus`` the plane is the one the tile's phase image
      was located on (``TileReads.channel`` follows it), so the tile's record stands in as the field's.
    """
    block = getattr(data, "z_block", None) or {"handling": None}
    phase = channel == ""
    if view.kind != "measured":
        return resolve(view, z_block=block, field_record=None, phase=phase, well=well)
    handling = block.get("handling")
    if handling is None or well in (block.get("page0_wells") or []):
        return ZRead("plane", 0)
    grid = ((getattr(data, "grids", None) or {}).get(well) or {}).get(tp) or {}
    row = next((t for t in grid.get("tiles") or [] if isinstance(t, dict) and str(t.get("tile")) == str(tile)), {})
    located = row.get(GEOMETRY_PLANE_KEY)
    if phase:
        read = None if located is None else ZRead("plane", int(located))
    else:
        read = resolve(view, z_block=block, field_record={FOCUS_PLANE_KEY: located}, phase=False, well=well)
    if read is None:
        return None
    # Every index the run recorded is the acquisition's, so the door finds the page holding it (frame_load.measured_read).
    return measured_read(read, getattr(data, "z_kept", None))


def read_tile(archive: Path, member: str, read: ZRead | None) -> np.ndarray:
    """One tile as a 2-D plane in its own dtype, read through Review's decode door (``cache=False``: the nanowell
    stores hold their own pixels and must not evict Review's frames).

    A colour image whose planes are equal is its grey plane and one whose planes differ is refused, as
    :func:`pipeline.nanowell_tiles.read_native` does; an image the door could not decode raises ``ValueError``.
    """
    from pipeline.io import first_2d_plane
    from review.data.image_discovery import ImgRef
    from review.data.image_repository import ImageRepository

    arr = ImageRepository.array(ImgRef(zip_path=Path(archive), zip_member=member), greyscale=False, z=read,
                                cache=False)
    if arr is None:
        raise ValueError(f"{member} could not be decoded")
    if arr.ndim == 3:
        return first_2d_plane(arr, member, axes="YXS")
    return arr


def _tile_crop(image, data, row, owner, half_um, cells=None, channel: str = "", outlines=None) -> Crop | None:
    if image is None:
        return None
    tp = row["timepoint"]
    block = (data.grids.get(row["well"]) or {}).get(tp) or {}
    tile = next((t for t in block.get("tiles") or [] if str(t.get("tile")) == owner), None)
    px = ((data.acquisition or {}).get(tp) or {}).get("pixel_size_um") or {}
    if tile is None or not px.get("x"):
        return None
    # The pipeline places tiles and sites with the x pixel size on both axes (``nanowell_run.locate_timepoint``),
    # so the crop does too: a y size that differed would put the crop off the nanowell the run measured.
    scale = float(px["x"])
    cx = (row["well_x_um"] - float(tile["left_um"])) / scale
    cy = (row["well_y_um"] - float(tile["top_um"])) / scale
    cut = _cut_at(image, cx, cy, half_um / scale)
    if cut is None:
        return None
    pixels, left, top = cut
    at_um = (float(tile["left_um"]) + left * scale, float(tile["top_um"]) + top * scale, scale)
    return Crop(pixels, "tile", f"{owner}, full resolution", channel=channel, **_rim_in(row, *at_um),
                **_cells_in(cells, *at_um, pixels.shape, (int(row["nw_q"]), int(row["nw_r"])), outlines, is_volume(data)))
