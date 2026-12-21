"""The inspector's read, one function: everything the figure needs about one cell, made without a window.

It decodes a whole field (about 92 MB a channel) and runs marching cubes, so the card calls it through
``core.worker_bridge.run_off_thread`` and a result for a cell no longer shown is dropped; the headless report and a PowerPoint
export call it on their own thread, which is why it takes ``ctx`` and touches no widget."""

from __future__ import annotations

from dataclasses import dataclass

from review.features.cell_inspector import collect
from review.features.cell_inspector import inspector_compute as ic


@dataclass(frozen=True)
class Loaded:
    data: ic.CellData
    mesh: ic.Mesh | None
    #: The touching cells' meshes; empty unless the read was asked for them (*Show neighbours* on).
    neighbours: tuple[ic.Mesh, ...]
    left_out: int
    #: ``[(fov, tp, nucleus_id | None)]`` over the cell's track, a gap's id ``None``; ``None`` for a cell in no track.
    track: tuple | None
    track_index: int | None
    #: The track's last frame is before the movie's last timepoint (``tracking.track_frames``).
    ends_early: bool = False
    #: Whether the neighbours were read (a read without them is redone when *Show neighbours* is turned on).
    with_neighbours: bool = True
    #: The Stage the cell was read at (the page's when it was asked for): what a saved picture of it records, never the
    #: page's Stage at the moment of saving.
    stage: str = "raw"
    #: The brightness window the read was asked for (:func:`collect.read_cell`'s *lut*): the card compares it with the page's
    #: window when the read lands, and draws the crop again in the page's if it moved meanwhile.
    lut: object = collect.PAGE_WINDOW


#: A neighbour is drawn as a wireframe, so a coarser mesh than the cell's own is enough.
NEIGHBOUR_FACES = 600


def _index_in(frames, cell) -> int | None:
    from domain.image_identity import normalize_fov, normalize_tp

    here = [i for i, (f, t, n) in enumerate(frames)
            if n == cell.nucleus_id and normalize_fov(f) == normalize_fov(cell.fov) and normalize_tp(t) == normalize_tp(cell.tp)]
    return here[0] if here else None


def track_of(ctx, cell) -> tuple[tuple | None, bool]:
    """``(frames, ends_early)`` of *cell*'s track from Tracking's services, ``(None, False)`` when this build has no Tracking,
    the cell is in no track or the track has no frames. Reads the well's tracks (files): worker thread."""
    track_id = ctx.features.query("tracking.track_of", ctx, cell.well, cell.fov, cell.tp, cell.nucleus_id, default=None)
    if track_id is None:
        return None, False
    got = ctx.features.query("tracking.track_frames", ctx, cell.well, track_id, default=None)
    if not got or not got[0]:
        return None, False
    frames, ends_early = got
    return tuple(frames), bool(ends_early)


def load(ctx, cell, channel: str, *, stage: str = "raw", with_track: bool = True, flat: tuple | None = None,
         neighbours: bool = True, track: tuple | None = None, lut=collect.PAGE_WINDOW) -> Loaded | str:
    """The cell's data, surface, neighbours and track, or the sentence saying why it cannot be shown.

    *neighbours* false skips meshing the touching cells (up to six marching cubes) when *Show neighbours* is off. *track*, a
    ``(frames, ends_early)`` already read for this cell's track (the card's step along it), is used as it is rather than read
    again from the well's files; the cell's place on it is found afresh. *lut* is :func:`collect.read_cell`'s."""
    data = collect.read_cell(ctx, cell, channel, stage=stage, flat=flat, lut=lut)
    if isinstance(data, str):
        return data
    mesh = ic.mesh_of(data.mask, data.um_per_px, data.um_per_plane)
    ids, left_out = ic.neighbour_ids(data.mask, data.others)
    meshes = tuple(m for m in (ic.mesh_of(data.others == i, data.um_per_px, data.um_per_plane, max_faces=NEIGHBOUR_FACES)
                               for i in ids) if m is not None) if neighbours else ()
    if track is None and with_track:
        track = track_of(ctx, cell)
    frames, ends_early = track if track is not None else (None, False)
    index = _index_in(frames, cell) if frames else None
    return Loaded(data, mesh, meshes, left_out, frames, index, ends_early, neighbours, stage, lut)
