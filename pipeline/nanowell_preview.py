"""Test detection: one well at one timepoint, run end to end, so the addresses can be looked at before a plate is.

Qt-free. This is the analysis ``nanowell_task.process_well_zip`` runs for every timepoint, run for one, with
the pieces a person wants to look at kept instead of written: the montage, every site with its address and
state, how the origin was found, the measured overlap against the one a nanowell needs, and a few
rim-suppressed crops beside their segmentation. It writes nothing under the output folder.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from pipeline import nanowell_run as nr
from pipeline import nanowell_task as nt
from pipeline import nanowell_tiles as ntl
from util.nanowell_address import coordinate_text

log = logging.getLogger(__name__)


@dataclass
class PreviewResult:
    status: str                                   # a ``nanowell_run`` status, or ``"error"``
    reason: str = ""
    well: str = ""
    timepoint: str = ""
    montage: np.ndarray | None = None             # uint8
    um_per_px: float | None = None                # one montage pixel
    origin_um: tuple[float, float] = (0.0, 0.0)   # the well-frame position of montage pixel (0, 0)
    sites: list[dict] = field(default_factory=list)
    origin_method: str | None = None
    origin_agreement: str | None = None
    pitch_um: float | None = None
    angle_deg: float | None = None
    overlap_um: tuple = (None, None)
    overlap_needed_um: float | None = None
    diameter_um: float | None = None              # the nanowell diameter the run measured and sized everything from
    tile_count: int = 0
    crops: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    #: Whether cells were counted. ``False`` when the segmenter could not be loaded (Cellpose not installed or not
    #: importable): the nanowells, their addresses and states stand, and no site carries a count.
    counted: bool = True
    #: Under a Z handling: each tile's stored plane (0-based, its acquisition index) the wells were located on; empty
    #: with no handling. ``geometry_image`` is ``pipeline.nanowell_tiles.geometry_rule``'s name of that image.
    geometry_planes: dict[str, int] = field(default_factory=dict)
    geometry_image: str = ntl.GEOMETRY_PAGE0

    def counts(self) -> dict[str, int]:
        """Sites per state, with ``fused`` counted beside the states (it is a flag on a measured site)."""
        out: dict[str, int] = {}
        for site in self.sites:
            # Without counting, a seen site says so rather than adding to the sites "measured" with cells counted.
            # Only then: a fused site is counted from a blended crop in an ordinary preview, as on a tile.
            state = "not counted" if not self.counted and site["state"] == "measured" else site["state"]
            out[state] = out.get(state, 0) + 1
            if site["fused"]:
                out["fused"] = out.get("fused", 0) + 1
        return out


def _missing_import(exc: BaseException) -> str | None:
    """Why the segmenter could not be loaded at all, as text, when that is what *exc* is; otherwise ``None``.

    The chain is walked for an ``ImportError`` (``pipeline.cellpose`` itself missing from a feature-subset build, or
    an older one raising ``RuntimeError`` from the import) or for ``pipeline.cellpose.CellposeUnavailable``, marked by
    its ``segmenter_unavailable`` attribute: Cellpose or Torch failing to import for any reason — a Torch library
    that will not load raises ``OSError``, which was reported as a measuring failure that drew no nanowell at all —
    or its model failing to build. A segmenter that loaded and then failed on the image is none of these, and is
    still a measuring failure.
    """
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if getattr(exc, "segmenter_unavailable", False):
            cause = exc.__cause__
            return str(exc) if cause is None else f"{type(cause).__name__}: {cause}"
        if isinstance(exc, ImportError):
            return f"{type(exc).__name__}: {exc}"
        exc = exc.__cause__ or exc.__context__
    return None


def _tile_segmented(owner: str, measured, images: dict, located, template, segment, px: float,
                    segment_on: str = "rim", segment_scope: str = "tile", segment_scale: str = "tile",
                    volume: nr.VolumeInputs | None = None, settings: nr.NanowellSettings | None = None):
    """``(the tile the segmenter was given, labels)`` for *owner* exactly as the run made them: the tile as imaged
    (*segment_on* ``raw``) or every site the tile owns, at the level the run brought it to, divided by the template
    (``rim``), and the segmenter called once on the whole tile.

    In a Whole volume run (*volume*, with the run's *settings*) the tile is the stack as the run gives the segmenter it
    (:func:`pipeline.nanowell_run._volume_tile`: the rim is not divided out), and what is returned is the locating plane
    as stored, the cells' footprints painted into one ``YX`` label image, and the boolean image of every footprint's
    outline (two cells stacked in Z are both outlined). A 2-D run's fourth element is ``None``.

    The crops are cut from this rather than segmented on their own, because Cellpose scales each image by its own
    brightest and darkest pixels: a crop holding one nanowell is scaled differently from the tile holding a hundred,
    so its outlines were not the run's, and a crop could outline a cell the run did not count (tracker L3)."""
    from pipeline import nanowell_measure as nm
    from pipeline.nanowell_detect import SiteGeometry

    left, top = located.positions[owner]
    local = [SiteGeometry(i, (row["well_x_um"] - left, row["well_y_um"] - top), row["radius_um"], row["geometry"])
             for i, row in enumerate(measured.sites) if row["owner"] == owner and i in measured.levels]
    fit, _too_large = nm.fits_template(template, local, pixel_size_um=px)
    if volume is not None:
        return _volume_tile_segmented(owner, volume, settings, images[owner], px, fit, segment, segment_scope)
    rim = nm.rim_suppress(images[owner], px, template, fit, levels=measured.levels)
    seen, lowhigh = nm.segmenter_scale(nm.segmenter_input(images[owner], rim, segment_on), px, fit, segment_scale)
    labels = (nm.segment_sites(seen, px, fit, segment, lowhigh=lowhigh) if segment_scope == "nanowells"
              else nm.segment_tile(seen, segment, lowhigh=lowhigh))
    return seen, labels, lowhigh, None


def _volume_tile_segmented(owner: str, volume: nr.VolumeInputs, settings: nr.NanowellSettings, locating_image, px: float,
                           fit, segment, segment_scope: str):
    """:func:`_tile_segmented` of a Whole volume run: the tile's stack as the run makes it (``nr._volume_tile``) segmented as
    ``nr._tile_contents`` segments it. ``(the locating plane as stored, the footprints painted into one YX label image, the
    stack's range, the footprints' outlines)``."""
    from pipeline import nanowell_measure as nm
    from pipeline.zstack_cells import cell_footprints, footprint_outlines

    vol = nr._volume_tile(owner, volume, settings, px, fit)
    labels = (nm.segment_sites(vol.seen, px, fit, segment, lowhigh=vol.lowhigh) if segment_scope == "nanowells"
              else nm.segment_tile(vol.seen, segment, lowhigh=vol.lowhigh))
    painted = np.zeros(labels.shape[1:], dtype=labels.dtype)
    for cell, (ys, xs, footprint) in cell_footprints(labels).items():
        painted[ys, xs][footprint] = cell
    return locating_image, painted, vol.lowhigh, footprint_outlines(labels)


def _crop_for(site: dict, tile, located, px: float, half_um: float) -> dict | None:
    """A rim-suppressed crop of one site and the run's segmentation of it, cut from its owner tile's *tile*
    (:func:`_tile_segmented`), with the tile's scale as the segmenter normalised it (``scale``)."""
    from pipeline import nanowell_measure as nm

    owner = site["owner"]
    if owner is None or tile is None:
        return None
    rim, labels, lowhigh, outlines = tile
    left, top = located.positions[owner]
    cx, cy = (site["well_x_um"] - left) / px - 0.5, (site["well_y_um"] - top) / px - 0.5
    half = int(np.ceil(half_um / px))
    x0, y0 = max(int(round(cx)) - half, 0), max(int(round(cy)) - half, 0)
    window = rim[y0:y0 + 2 * half + 1, x0:x0 + 2 * half + 1]
    if window.size == 0:
        return None
    # The tile's own 1st-99th percentiles, which Cellpose scales the whole tile by: drawn on them, a crop shows the
    # contrast the segmenter saw, where a crop stretched to its own range would make every nanowell look alike.
    finite = rim[np.isfinite(rim)]
    scale = (tuple(float(v) for v in lowhigh) if lowhigh is not None else
             tuple(float(v) for v in np.percentile(finite, nm.SEGMENTER_PERCENTILES)) if finite.size else None)
    crop = {"label": site["address"], "n_cells": site["n_cells"], "rim": window.astype(np.float32),
            "labels": labels[y0:y0 + 2 * half + 1, x0:x0 + 2 * half + 1], "scale": scale}
    if outlines is not None:       # a Whole volume run: the image is the locating plane, the outlines each cell's footprint
        crop["outlines"] = outlines[y0:y0 + 2 * half + 1, x0:x0 + 2 * half + 1]
        crop["plane"] = "locating"
    return crop


def preview_timepoint(zip_path, well: str, timepoint: str, settings: nr.NanowellSettings, *, grouper, parse, schema,
                      sep: str, phase_token: str, scratch: Path, segmenter=None, n_crops: int = 4,
                      pattern: dict | None = None, z_spec=None, plan_notes=()) -> PreviewResult:
    """Locate, measure and describe one (well, timepoint). Never raises on bad data: a refusal is the result's status.

    *z_spec* is the form's Z handling (``None``: page 0, as ever). Each phase member is read once with the run's own
    reads (:func:`pipeline.nanowell_tiles.geometry_frame`, which the wells are located on, and
    :func:`~pipeline.nanowell_tiles.measure_phase_frame`, which they are measured and their crops cut from), so the
    preview finds the wells where the run will. A stack that lacks the plane asked for is a refusal naming the member.

    Under ``volume`` (*z_spec*, with ``settings.volume_plan`` set) it measures as a Whole volume run does: each tile's
    planes are read once more as the run's stack (:func:`pipeline.nanowell_tiles.volume_stack_of`), the cells are counted
    by the run's 3-D segmenter, and each crop shows the locating plane as stored with every cell's footprint outlined.
    *plan_notes* are the sentences the plan's resolution says (an entered Z step against the record's, a fallback and why),
    put first among the notes."""
    from pipeline.io import extract_zip
    from util.acquisition_record import read_record_file

    zip_path = Path(zip_path)
    result = PreviewResult("error", well=well, timepoint=timepoint)
    try:
        record = nt._placing_record(read_record_file(zip_path.parent / "acquisition.json"), well, pattern)
    except nt.NanowellInputError as exc:
        result.reason = str(exc)
        return result
    if record is None and not pattern:
        result.reason = f"There is no acquisition record next to {zip_path.name}, and no tile grid was given."
        return result
    groups, needed = grouper(zip_path, phase_token, [], scratch, schema=schema, sep=sep)
    index = nt._tile_index(groups, parse, schema, sep)
    described = record is None
    if described:                                       # placed from the described grid, as the run would be
        record = nt._pattern_record(well, zip_path, index, pattern)
    wanted = {Path(nuclear).name for (tp, _fov), (nuclear, _fl) in index.items() if tp == timepoint}
    if not wanted:
        result.reason = f"{zip_path.name} holds no {phase_token} image at timepoint {timepoint!r}."
        return result
    extract_zip(zip_path, scratch, members_to_extract=wanted & set(needed))
    try:
        frames, measured_frames = _read_phase_tiles(index, timepoint, z_spec)
    except ValueError as exc:                       # a plane the stack does not have (``PlaneRequestError``)
        result.reason = str(exc)
        return result
    if getattr(z_spec, "handling", None) is not None:
        result.geometry_image = ntl.geometry_rule(z_spec)
        result.geometry_planes = {fov: f.plane_index for fov, f in frames.items() if f.plane_index is not None}
        result.notes = [_z_note(z_spec, frames)]
    volume = _volume_inputs(index, timepoint, z_spec, frames) if getattr(z_spec, "handling", None) == "volume" else None
    if volume is not None:
        if settings.volume_plan is None:
            result.reason = "A Whole volume preview needs its volume plan (the Z step and pixel size it measures at)."
            return result
        result.notes = [*plan_notes, *result.notes]
    z_notes = list(result.notes)
    geometry = {fov: f.image.astype(np.float32, copy=False) for fov, f in frames.items()}
    images = {fov: f.image.astype(np.float32, copy=False) for fov, f in measured_frames.items()}
    try:
        manual = nt._well_manual_anchors(zip_path.parent, well)[0].get(timepoint)   # as the run would use it
    except nt.NanowellInputError as exc:
        result.reason = str(exc)
        return result
    located = nr.locate_timepoint(timepoint, record, well, geometry, settings,
                                  expected_shape=tuple(pattern["grid"]) if described else None,
                                  manual_anchor_um=manual)
    result.status, result.reason = located.status, located.reason
    result.tile_count = len(geometry)
    # Everything below is sized from the diameter the run measured, as the run sizes it: the overlap a nanowell
    # needs, the crops and the roster's coverage test read the format's otherwise (review F21a).
    if located.diameter_um is not None:
        settings = replace(settings, diameter_override_um=located.diameter_um)
    result.diameter_um = settings.diameter_um
    plan = located.plan
    if plan is not None:
        result.overlap_um = tuple(plan.overlap_um)
    result.overlap_needed_um = settings.diameter_um + 2 * settings.margin
    if located.montage is not None:
        result.montage, result.um_per_px = located.montage.image, located.montage.um_per_px
        result.origin_um = tuple(located.montage.origin_um)
    if located.fit is not None:
        result.pitch_um, result.angle_deg = located.fit.pitch, located.fit.angle_deg
    result.origin_method, result.origin_agreement = located.origin_method, located.origin_agreement
    if located.status not in (nr.OK, nr.UNADDRESSED) or (located.boundary is None and located.array_sites is None):
        return result
    px = located.pixel_size_um
    segment = segmenter or nr._production_segmenter(settings, px, volume)
    missing = None
    try:
        radius, own = nr.own_array_model(located, settings)
        try:
            measured = nr.measure_timepoint(located, images, settings, radius, roster=own, segmenter=segment,
                                            volume=volume)
        except Exception as exc:
            missing = _missing_import(exc)
            if missing is None:
                raise
            # Finding the nanowells needs no segmenter, only counting the cells in them does: measure again without
            # counting, so the array is still shown, and say why no site has a count.
            log.warning("Test detection: the segmenter could not be loaded (%s); measuring without counting", missing)
            measured = nr.measure_timepoint(located, images, settings, radius, roster=own, count_cells=False, volume=volume)
            result.counted, segment = False, None
    except Exception as exc:          # the location above is still worth showing; the reason goes with it (X27)
        log.warning("Test detection: measuring %s %s failed", well, timepoint, exc_info=True)
        result.notes = [*z_notes, f"Measuring failed ({type(exc).__name__}: {exc}); the lattice and addresses above stand."]
        return result
    result.notes = [*z_notes, *measured.notes]
    if volume is not None:
        result.notes.insert(len(z_notes), _volume_note(volume, frames))
    if not result.counted:
        result.notes.insert(0, f"Cells were not counted: Cellpose could not be loaded ({missing}). The nanowells, "
                               "their addresses and states are found without it; a run needs it to count cells, so "
                               "install it (see requirements) before starting one.")
    if not settings.infer:
        # What one timepoint shows of the rim, not what a run will keep (tracker X35a-R5): a run decides it over
        # every timepoint, and a dataset analysed before keeps the roster it was analysed with.
        result.notes.append("The nanowells at the rim are the ones this timepoint's image supports; a run decides them "
                            "over all of the well's timepoints, and adding to an analysed dataset keeps its roster")
    note = reference_input_note(settings, well) if result.counted else None
    if note:
        result.notes.append(note)
    for row in measured.sites:
        result.sites.append({**row, "address": coordinate_text(row["nw_q"], row["nw_r"])})
    if segment is not None:
        result.crops = _sample_crops(result.sites, measured, images, located, segment, px,
                                     0.75 * settings.diameter_um, n_crops, settings.segment_on, settings.segment_scope,
                                     settings.segment_scale, volume, settings)
    return result


def _read_phase_tiles(index: dict, timepoint: str, z_spec) -> tuple[dict, dict]:
    """``(geometry frames, measurement frames)`` of the timepoint's phase members, by tile: each member read once by the
    run's own two reads (:func:`pipeline.nanowell_tiles.geometry_frame`, :func:`~pipeline.nanowell_tiles.measure_phase_frame`).
    A member lacking the plane asked for raises :class:`pipeline.io.PlaneRequestError`, which names it."""
    frames, measured = {}, {}
    for (tp, fov), (member, _fl) in index.items():
        if tp != timepoint:
            continue
        frames[fov] = ntl.geometry_frame(member, z_spec, name=member)
        measured[fov] = ntl.measure_phase_frame(member, z_spec, geometry=frames[fov], name=member)
    return frames, measured


def _z_note(z_spec, frames: dict) -> str:
    """What the preview says of the Z handling: the planes it located on (plane *numbers*, as a person reads them) and,
    under ``plane``, the one it counted on."""
    from pipeline.zstack import plane_number
    from util.z_words import plane_list

    considered = {i for frame in frames.values() for i in ntl.considered_planes(z_spec, frame)}
    total = max((f.planes_total for f in frames.values()), default=1)
    numbers = plane_list(plane_number(i) for i in considered) or plane_list([1])
    note = f"Located on each tile's sharpest phase plane ({numbers} of {total})"
    if z_spec.handling == "plane":
        note += f"; cells counted on plane {plane_number(z_spec.plane_index)}"
    return note


def reference_input_note(settings: nr.NanowellSettings, well: str) -> str | None:
    """What Test detection says when its rim-removed crops are not the image a run would count on, or ``None``.

    Test detection works from the input archives alone, so it has no empty reference well's template to divide by
    and divides by this well's own. A run with an empty reference well named divides every other well's rim-removed
    input by the reference's template instead (``nanowell_run._segmenter_rim``), so on a loaded well the run's
    counts can differ from these crops' outlines; the difference is said, not left for the user to find."""
    from pipeline import nanowell_reference as nref

    reference = nref.reference_well(settings)
    if settings.segment_on != "rim" or reference is None or nref.same_well(well, reference):
        return None
    return (f"These crops are divided by {well}'s own picture of an empty nanowell. A run divides the rim-removed "
            f"image by the empty reference well {reference}'s instead, so on a loaded well its outlines can differ "
            "from these")


def _sample_crops(sites: list, measured, images: dict, located, segment, px: float, half_um: float,
                  n_crops: int, segment_on: str = "rim", segment_scope: str = "tile",
                  segment_scale: str = "tile", volume: nr.VolumeInputs | None = None,
                  settings: nr.NanowellSettings | None = None) -> list:
    """Up to *n_crops* crops: the most loaded measured sites, then one empty one, each cut from its owner tile
    segmented as the run segments it (:func:`_tile_segmented`; *volume* and *settings* for a Whole volume run)."""
    template = measured.template.get("_object")
    ranked = sorted((s for s in sites if s["state"] == "measured" and (s["n_cells"] or 0) > 0 and not s["fused"]),
                    key=lambda s: -(s["n_cells"] or 0))
    empty = next((s for s in sites if s["state"] == "empty" and not s["fused"]), None)
    wanted = ranked[:max(n_crops - 1, 0)] + ([empty] if empty is not None and n_crops else [])
    crops: dict = {}                               # id(site) -> its crop, so they keep the order chosen
    for owner in dict.fromkeys(s["owner"] for s in wanted):
        if owner is None or template is None or owner not in images:
            continue
        # One tile segmented at a time and dropped once its crops are cut: a full sensor's tile and labels are a
        # couple of hundred megabytes.
        tile = _tile_segmented(owner, measured, images, located, template, segment, px, segment_on, segment_scope,
                               segment_scale, volume, settings)
        for site in (s for s in wanted if s["owner"] == owner):
            crop = _crop_for(site, tile, located, px, half_um)
            if crop is not None:
                crop["input"] = segment_on              # which image "rim" holds: the one the segmenter was given
            crops[id(site)] = crop
        del tile
    return [crops[id(s)] for s in wanted if crops.get(id(s)) is not None]


def _volume_inputs(index: dict, timepoint: str, z_spec, frames: dict) -> nr.VolumeInputs:
    """The timepoint's tiles as a Whole volume run measures them (:class:`pipeline.nanowell_run.VolumeInputs`): each tile's
    stack (:func:`pipeline.nanowell_tiles.volume_stack_of`) and its planes (:func:`~pipeline.nanowell_tiles.volume_planes_of`
    of the planes its geometry read considered and the one it chose), from the files the geometry frames came from."""
    members = {fov: member for (tp, fov), (member, _fl) in index.items() if tp == timepoint}

    def planes(fov) -> tuple[list[int], int] | None:
        frame = frames.get(fov)
        if frame is None:
            return None
        plane = frame.plane_index if frame.plane_index is not None else 0
        return ntl.volume_planes_of(ntl.considered_planes(z_spec, frame), plane)

    return nr.VolumeInputs(lambda fov: ntl.volume_stack_of(members[fov], z_spec, name=members[fov])
                           if fov in members else None, planes)


def _volume_note(volume: nr.VolumeInputs, frames: dict) -> str:
    """What the preview says of its 3-D count: the planes the cells were segmented over (plane *numbers*) and what the
    outlines are."""
    from pipeline.zstack import plane_number
    from util.z_words import plane_list

    considered = {i for fov in frames for i in volume.planes(fov)[0]}
    return f"Cells segmented in 3-D over {plane_list(plane_number(i) for i in considered)}; outlines are each cell's footprint"
