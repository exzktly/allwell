"""The whole-volume path: one field group planned, loaded, corrected, segmented, linked and quantified as a stack (Qt-free).

``--z_handling volume`` measures every considered plane of a stack and keeps the third axis, where the other handlings
reduce it to one plane first. This module is the one place a volume run is planned and dispatched, so that each engine's
volume row adds its own segmenter here and nowhere else.

What a group goes through, in order, and which function does it:

1. :func:`plan_volume`, once in ``main`` and never per field: which volume method the run uses, and the scale (the
   effective spacing between measured planes and the XY pixel size) every 3-D distance is read against.
2. :func:`load_volume`: every channel's considered planes as one ``ZYX`` array, a ragged channel refused by name.
3. :func:`correct_volume`: the run's 2-D corrections applied plane by plane, by the orchestrator's own corrector, with one
   2-D flat-field per channel for every plane and the smFISH filter per plane or in 3-D.
4. :func:`segment_volume`: each plane segmented in 2-D by the orchestrator's own segmenter, then linked into 3-D objects
   (``pipeline.zstack_link``); or, for an engine in :data:`BUILT_3D`, its own 3-D segmenter (the classical watershed, the
   seeded watershed's, Cellpose's native 3-D). Cellpose's other choice is its own plane stitching (``linked``), which it does
   itself (``pipeline.cellpose.segment_volume``) and so is not the orchestrator's segmenter plus ``link_planes``. A 3-D
   segmenter joins the dispatch with its engine's row, by adding the engine to :data:`BUILT_3D`.
5. ``pipeline.zstack_quantify.quantify_volume``: each object's intensity over its voxels, its shape on its footprint, its
   volume, Z centroid and extent, its region area, its border flags and its focus on its centre plane.

The orchestrator's corrector, segmenter and filename parser arrive as arguments (:class:`VolumeSteps`), because
``pipeline/`` never imports ``process_microscopy``.

6. ``pipeline.output_images.write_processed_images``, handed the ``ZYX`` arrays: ``_labels``, ``_tophat`` and the other
   TIFFs are written as stacks of the measured planes, each tagged with the stored plane it came from and the effective
   spacing between planes, and the overlay is one PNG, the maximum projection of the nuclear stack with each cell's
   footprint outlined. The well's ``_out.zip`` is built from them as for any run.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np

from pipeline import correction_shortfall
from pipeline.background import DEFAULT_BACKGROUND_METHOD
from pipeline.output_policy import DEFAULT_PHASE_OUTPUT, DEFAULT_TOPHAT_DTYPE
from pipeline.smfish_filter import apply_smfish_log, filter_volume, smfish_sigma
from pipeline.zstack_record import OUTPUTS_STACKS
from util.settings_digest import CELLPOSE_METHODS

log = logging.getLogger(__name__)

#: The volume method each engine uses when ``--z_volume_method`` is absent. StarDist is plane-linked by definition, so it
#: does not appear. Cellpose's default is its native 3-D; an engine's row adds its entry as ``"3d"`` when it builds its 3-D path.
DEFAULT_VOLUME_METHOD: dict[str, str] = {
    "classical_threshold": "3d",
    "stardist_seeded_watershed_cell": "3d",
    "cellpose": "3d",
    "cellpose_labelfree": "3d",
}

#: The segmentation methods that have a true 3-D path; ``--z_volume_method 3d`` is refused for every method not in it. The
#: classical segmenter's is :func:`pipeline.classical_segment.segment_classical_3d`; the seeded watershed's is one 3-D
#: watershed of the cytoplasm from linked nuclei (:func:`pipeline.stardist.segment_seeded_volume`); Cellpose's is its native
#: 3-D mode (:func:`pipeline.cellpose.segment_volume`).
BUILT_3D: frozenset = frozenset({"classical_threshold", "stardist_seeded_watershed_cell", "cellpose", "cellpose_labelfree"})

#: How many times the bytes of a group's input stacks one worker's peak memory is, for each way of segmenting a volume.
#: A worker holds the float32 copy of every stack, the corrected copies and the label stack at the same moment, which is why
#: each is a multiple of the input and not near one. ``tests/test_zstack_volume.py::test_the_peak_factor_covers_a_measured_group``
#: repeats each measurement (``tracemalloc``, 256 x 256, the synthetic field of ``_field_of_cells``) and holds each constant to
#: it from both sides.
#:
#: ``linked``: measured as the growth of the process's peak resident size (``resource.getrusage``) over one
#: ``process_image_group`` call with ``--z_handling volume`` and the classical segmenter, on a synthetic group of 11 planes and
#: 4 channels of uint16 random noise (thousands of objects a plane), the default sliding-disk background correction: 14.7 times
#: at 256 x 256, 15.4 at 512 x 512 and 15.3 at 1024 x 1024 (92 MB of input stacks); an independent run of the same measurement
#: read 16.4 and 15.6 at the first two, and the highest reading, 16.4, is the one the margin is taken on. The per-cell shape,
#: volume and focus reads add to what the pipeline held before them (13.2 at 1024 x 1024 and 9.6 with no background
#: correction). Rounded up to 20 (a 1.2 margin) for what a real field adds (more objects to label and link).
#:
#: ``classical_3d_spacing`` and ``classical_3d_h_maxima``, one for each seed rule (the rule's registry entry names its key,
#: ``pipeline.classical_segment.SeedMethod.volume_peak_key``, and :func:`peak_key` reads it): the same call with the 3-D watershed, in the development container: 12.0 times at 1024 x 1024 with 4
#: channels (rss) and 13.3 at 256 x 256 (tracemalloc), but 18.6 for a nuclear and one fluorescence channel (two 16-bit channels,
#: 4 bytes a voxel), because ``scipy.ndimage.distance_transform_edt`` costs the same 50 bytes a voxel whatever the group holds
#: (measured by ``tracemalloc`` over the whole of ``segment_classical_3d`` and over the transform alone, on an
#: ``(11, 1024, 1024)`` volume: 50.0 bytes a voxel for each, so the transform is the whole of the segmenter's peak; a
#: ``(11, 2048, 2048)`` volume is 2.3 GB). That was the ``spacing`` seed rule's peak (18.5 to 18.6), rounded up to 24 (a 1.3 margin). The default ``h_maxima`` rule
#: (``skimage.morphology.h_maxima`` on the distance map, in float32) adds a transient of about 87 bytes a voxel after the
#: transform's working arrays are freed, and the same group peaked at 30.8 to 31.1 times (tracemalloc, 11 x 256 x 256, a nuclear and
#: one fluorescence channel; 36.9 with the distance in float64). Rounded up to 40. A run is sized on the rule it uses, so a run
#: that chooses ``spacing`` fits the wells that rule's 24 allows and not the 40 of the rule it did not choose.
#:
#: ``seeded_3d``: the same call with the seeded watershed's 3-D path (StarDist stood in for by a threshold-and-label of each
#: plane), a nuclear and one fluorescence channel at 256 x 256 (tracemalloc): 21.5 times, against 18.5 for the classical 3-D
#: watershed on the same group and 10.6 for plane linking on a group of three channels, because the seeded path holds the
#: per-plane nuclei, their linked copy, the marker volume, the top-hat stack and the mask beside the same
#: ``distance_transform_edt`` and the watershed's own working arrays (not itemised; the figure is the measurement). Rounded up to 26, which leaves room for the objects a real field adds; its linked path
#: (2-D watersheds from linked nuclei) measures within plane linking's 16.
#:
#: **Provisional, both ``seeded_3d`` (26) and the 16 the seeded watershed's linked path shares with plane linking, which
#: is the figure for both StarDist engines.** Every one of these was measured with StarDist replaced by an Otsu-style
#: threshold-and-label of each plane, so none includes StarDist/TensorFlow's own memory: the model's fixed per-worker cost,
#: and the transient of ``predict_instances`` (a probability map and 32 ray distances, about 132 bytes a pixel of one plane).
#: A measurement with the real model would replace these numbers.
#:
#: ``cellpose_3d`` and ``cellpose_stitched``: the group's own copies, as plane linking's (20), **plus** what Cellpose holds for the
#: volume it segments (:data:`CELLPOSE_3D_BYTES_PER_VOXEL`, :func:`cellpose_extra_bytes`), which is not a multiple of the input
#: but of the volume Cellpose resamples it to. ``cellpose_stitched`` has no such term measured: the ``m2`` measurement recorded no host peak for it
#: (it ran after the 3-D case in the same process, so the ceiling is the 3-D case's), so it is held to plane linking's 20.
VOLUME_PEAK_FACTOR: dict[str, float] = {"linked": 20.0, "classical_3d_spacing": 24.0, "classical_3d_h_maxima": 40.0, "seeded_3d": 26.0,
                                        "cellpose_3d": 20.0, "cellpose_stitched": 20.0, "cellpose_3d_crops": 20.0}

#: Host bytes Cellpose 4 holds for each voxel of the volume it segments in 3-D, measured by M2 (``_Docs/Markdowns/Z_STACK_TRACKER.md`` §4; an NVIDIA L4,
#: 2026-12-14): 18.7 GB of peak resident memory on an 11-plane, 2048 x 2048 stack at anisotropy 3, whose resampled
#: volume is 33 x 2048 x 2048 voxels, is 18.7e9 / (33 x 2048^2) = 135. Cellpose resizes Z to ``planes x anisotropy x rescale``
#: (``rescale = 30 / diameter`` when a diameter is set) and holds float32 flows of shape ``(planes x anisotropy, Y, X, 4)``, which
#: is why the term follows the resampled volume and not the stored bytes.
CELLPOSE_3D_BYTES_PER_VOXEL = 135.0

#: Seconds Cellpose's 3-D mode spends on each network tile, as ``(quickest, slowest)`` over every case ``m2`` and ``m8`` measured on the
#: NVIDIA L4 (:func:`cellpose_3d_tiles` counts the tiles; the readings are 0.0491 to 0.0521): the 11 x 2048 x 2048 plate stack
#: (2,304 s over 44,260 tiles), the CHO stack 5 x 443 x 512 at anisotropy 4.95 (151.8 s, 3,081 tiles) and the 32 nanowell crops of
#: 160 px (17.3 s a crop at 5 planes over 335 tiles, 18.2 s at 11 planes over 353). The time follows the tiles because the
#: network runs each of the three axes' slices as tiles, which is not linear in the planes held.
NATIVE_3D_SECONDS_PER_TILE = (0.049, 0.052)
#: Seconds Cellpose took for each megapixel of plane when it stitches planes, ``(quickest, slowest)`` of ``m2``'s two stacks: the plate
#: stack (67.2 s over 46.1 megapixel-planes) and CHO (2.89 s over 1.13); linear in the planes because each plane is its own image.
STITCHED_SECONDS_PER_MEGAPIXEL_PLANE = (1.46, 2.55)
#: Cellpose's own plane stitching threshold (intersection over union at which a mask continues one on the next plane): ``m2``'s value.
STITCH_THRESHOLD = 0.5
#: The GPU ``m2`` and ``m8`` measured on, named in the preflight sentence so a time is not read as any machine's.
MEASURED_ON_GPU = "an NVIDIA L4"

#: The GPU memory one Cellpose worker holds for a volume, in bytes, for the keys that use the GPU (``m2``, as above: the peak
#: allocated memory of the case, 3.4 GB in 3-D and 1.5 GB stitched on the 11 x 2048 x 2048 stack; the CHO stack's 3-D case
#: read 1.5 GB). The caching allocator reserves more than it has allocated, so each is rounded up by 1.3 (4.5 GB and 2.0 GB).
#: A field larger than 2048 x 2048 is not covered. :func:`pipeline.parallelism.volume_worker_cap` caps the wells in
#: parallel by the free memory of the GPUs against it.
VOLUME_GPU_PEAK_BYTES: dict[str, int] = {"cellpose_3d": 4_500_000_000, "cellpose_stitched": 2_000_000_000,
                                         "cellpose_3d_crops": 2_350_000_000}
#: The key of a nanowell run that segments crops (``--nanowell_segment_scope nanowells``) in native 3-D: a crop is far smaller than a
#: field, and the GPU holds one crop at a time (``segment_many`` loops over them). ``m8`` (NVIDIA L4) read 1,506 MB of peak
#: allocated memory for a crop of 160 x 160 at 5 and at 11 planes alike, but loading the model peaked higher, at 2,345 MB,
#: and every worker loads it before its first crop; so the figure is the load's, 2.35 GB, which the crops never exceed. A tile scope
#: segments whole tiles and keeps ``cellpose_3d``'s field figure.
NANOWELL_CROPS_KEY = "cellpose_3d_crops"


def nanowell_crops_key(key: str, nanowell_spec: dict | None) -> str:
    """*key* for a run: ``NANOWELL_CROPS_KEY`` in place of ``cellpose_3d`` when the run is a nanowell run that segments crops
    (*nanowell_spec* is the run's ``_nanowell`` options, ``None`` outside nanowell mode). The one choice the worker cap
    (:func:`fit_volume_workers`) and the form's preflight (``nanowell_parallel.nanowell_volume_cost``) both make."""
    if key != "cellpose_3d" or not nanowell_spec:
        return key
    # The run's options leave segment_scope out for the default whole-tile scope (``nanowell_options_from_args``), so an
    # absent key is the tile scope, as ``nanowell_run.LEGACY_SEGMENT_SCOPE`` says; only a crop scope takes the crop figure.
    from pipeline.nanowell_run import LEGACY_SEGMENT_SCOPE
    if (nanowell_spec.get("segment_scope") or LEGACY_SEGMENT_SCOPE) == "tile":
        return key
    return NANOWELL_CROPS_KEY

#: The key of ``load_volume``'s acquisition mapping that holds the stored page of each measured plane. It is not a field
#: quality metric: ``process_volume_group`` takes it out before the mapping becomes the group's record.
Z_PAGES = "z_pages"

#: The same, for the acquisition index of each measured plane (the member's own record of the planes it holds applied): what
#: the stacks the group writes say they hold. Taken out beside :data:`Z_PAGES`.
Z_INDICES = "z_indices"

#: Logged when a Cellpose volume run's worker count could not be held to GPU memory because no GPU's free memory was read.
NO_GPU_MEMORY = "No GPU memory could be read; the number of wells in parallel is fitted to host memory alone."

NO_Z_STEP = "no Z step"
NO_PIXEL_SIZE = "no pixel size"
#: The reason a 3-D method fell back when the Z step is known but the planes the run measures are not: the stack's depth could
#: not be read (no probe of the plate and a record that holds no depth), so the spacing between the measured planes is unknown.
NO_DEPTH = "the stack depth could not be read"
#: The reason when the depth is known but the run's Z range does not fit inside it, so no measured planes can be named.
NO_PLANES = "the Z range does not fit the stack"
#: The ``fallbacks`` reason when a nanowell run was given ``--pixel_size_um`` and measures at another pixel size: the one its
#: tiles are placed with (the acquisition record's, else ``--nanowell_pixel_size_um``), which its areas and positions use too.
NANOWELL_PIXEL_SIZE = "a nanowell run measures at the pixel size its tiles are placed with"


@dataclass(frozen=True)
class VolumeScale:
    """The physical scale of a volume run, in micrometres: the **effective** spacing between measured planes (the micrometres
    per original plane index times the gap between them, :func:`util.acquisition_record.effective_z_step`) and the XY pixel
    size. ``None`` is "not stated", never zero."""

    z_um: float | None
    y_um: float | None
    x_um: float | None

    @property
    def anisotropy(self) -> float | None:
        """How many pixels deep one plane step is: ``z_um / x_um``, ``None`` when either is not known."""
        if self.z_um is None or self.x_um is None:
            return None
        return self.z_um / self.x_um


@dataclass(frozen=True)
class VolumePlan:
    """What a volume run decided, once: the method, the smFISH filter's dimension and the scale, and each substitution it
    made (``{"option", "asked", "used", "reason"}``, the shape the ``z`` block records)."""

    volume_method: str
    smfish_filter_z: str | None
    scale: VolumeScale
    fallbacks: tuple[dict, ...] = ()
    #: The Z step between adjacent **stored** pages as the run states it (entered, else the record's), ``None`` when not stated or
    #: when the converter kept planes that are not evenly spaced (no one number is then the spacing). It is the *stored-plane*
    #: spacing: a cut dataset's record holds the acquired step times the gap between the kept planes.
    z_step_um: float | None = None
    #: The physical spacing of one **acquisition** plane index, :func:`util.acquisition_record.um_per_plane_index` (the
    #: record's acquired step, else an entered one divided by the gap between kept planes): the one conversion the cell table,
    #: the 3-D scale and the track tables share, so a cell's Z index (on the acquisition axis, the axis the written stacks'
    #: plane tag is on) times it is the same micrometres whether or not the dataset was cut, even evenly or not.
    #: ``None`` when neither the record nor an entered step gives one.
    z_index_um: float | None = None
    #: What the run writes of images, as its ``z`` block records it: ``"stacks"`` (``pipeline.zstack_record.OUTPUTS_STACKS``),
    #: the masks and corrected images as stacks and the overlay as a projection.
    outputs: str = OUTPUTS_STACKS


def block_arguments(args, plan: VolumePlan | None, input_dir) -> tuple[dict, dict]:
    """``(opts, extra)`` for ``merge_z_block``: the run's options and the keyword arguments that say what the ``z`` block
    records. For a volume run the options carry the resolved method and smFISH filter, the pixel size used and what
    images the run writes, and *extra* the Z step the run used (the one entered, else the record's) and the plan's fallbacks;
    for any other run the options as they are and the record's Z step."""
    from pipeline.zstack_record import recorded_z_step

    opts = vars(args)
    if plan is None:
        return opts, {"z_step_um": recorded_z_step(input_dir)}
    sigma = smfish_sigma(plan.scale) if plan.smfish_filter_z == "3d" else None
    opts = {**opts, "z_volume_method": plan.volume_method, "smfish_filter_z": plan.smfish_filter_z, "smfish_sigma": sigma,
            "pixel_size_um": plan.scale.x_um, "outputs": plan.outputs}
    return opts, {"z_step_um": args.z_step_um, "fallbacks": plan.fallbacks}


class StatedScale(NamedTuple):
    """The scale a run states: the stored Z step and XY pixel size, each as entered or else as the record has it, and the
    sentence for an entered Z step the record contradicts (``""`` when it does not)."""

    z_step_um: float | None
    pixel_size_um: float | None
    entered_note: str


class VolumeSteps(NamedTuple):
    """The orchestrator's own functions the volume path calls: ``correct`` (``_correct_image_group``), ``segment``
    (``_segment_image_group``), ``parse`` (``parse_filename``) and ``begin`` (what a group announces before its work)."""

    correct: Callable
    segment: Callable
    parse: Callable
    begin: Callable


def stated_scale(args, record) -> StatedScale:
    """The Z step and pixel size the run states. The Z step is the acquisition *record*'s whenever it states one and
    ``--z_step_um`` only when it states none (:func:`util.acquisition_record.um_per_plane_index`, the one rule for it); a
    different one entered comes with the sentence that says so (:func:`util.acquisition_record.entered_z_step_note`). The
    pixel size is ``--pixel_size_um`` when given, else the record's ``x`` (:func:`util.acquisition_record.recorded_pixel_size_um`),
    except in a nanowell run, which measures at :func:`nanowell_pixel_size_um` whatever ``--pixel_size_um`` says."""
    from pipeline.zstack_record import z_step_of
    from util.acquisition_record import (
        entered_z_step_note, pixel_size_um_in_force, recorded_pixel_size_um, um_per_plane_index,
    )

    recorded = z_step_of(record)
    entered = getattr(args, "z_step_um", None)
    states_a_step = recorded is not None or um_per_plane_index(record) is not None
    pixel = (nanowell_pixel_size_um(args, record) if is_nanowell(args)
             else pixel_size_um_in_force(getattr(args, "pixel_size_um", None), recorded_pixel_size_um(record)))
    return StatedScale(recorded if states_a_step else entered, pixel, entered_z_step_note(record, entered))


def is_nanowell(args) -> bool:
    """Whether *args* are a nanowell run's (``--nanowell_format`` given)."""
    return bool(getattr(args, "nanowell_format", None))


def nanowell_pixel_size_um(args, record) -> float | None:
    """The XY pixel size a nanowell run places its tiles with and measures its cells at: the acquisition *record*'s ``x``
    (:func:`util.acquisition_record.recorded_pixel_size_um`), else ``--nanowell_pixel_size_um`` (the described grid's, for a
    dataset whose record states none), ``None`` when neither does. ``--pixel_size_um`` plays no part: the run's areas, positions
    and crop windows are all read at this size (``pipeline.nanowell_task``), so its volumes and the 3-D anisotropy are too."""
    from util.acquisition_record import pixel_size_um_in_force, recorded_pixel_size_um

    recorded = recorded_pixel_size_um(record)
    return recorded if recorded is not None else pixel_size_um_in_force(getattr(args, "nanowell_pixel_size_um", None), None)


def at_pixel_size(plan: VolumePlan, pixel_size_um: float | None) -> VolumePlan:
    """*plan* with its XY scale set to *pixel_size_um*, the size one tile of a nanowell run is measured at (its timepoint's
    record entry, or the described grid's), so a cell's area, its volume and the segmenter's anisotropy are read at **one**
    pixel size. *plan* as it is when its scale states no pixel size (its volumes are then in voxels, and the columns say so
    for every row alike) or when *pixel_size_um* is not given or already the plan's."""
    from dataclasses import replace

    scale = plan.scale
    if scale.x_um is None or not pixel_size_um or float(pixel_size_um) == scale.x_um:
        return plan
    px = float(pixel_size_um)
    return replace(plan, scale=VolumeScale(scale.z_um, px, px))


def kept_spacing(kept) -> tuple[float | None, str | None]:
    """``(1.0, None)`` when the planes a converter kept are evenly spaced in the specimen (or no cut was made, *kept* ``None``),
    else ``(None, reason)``: the one test of "does one Z step describe this file" that the effective spacing and the Z
    centroid's unit both ask."""
    if kept is None:
        return 1.0, None
    from util.acquisition_record import effective_z_step

    return effective_z_step(1.0, kept)


def measured_pages(args, record, depth: int | None) -> list[int] | None:
    """The page numbers the run measures: *args*' Z range and stride cut to the planes the dataset kept (*record*'s ``kept``),
    ``None`` when the depth is unknown or the range is refused. Use this for what a run reads; :func:`measured_planes` counts
    from a bare spec and does not honour the kept planes."""
    return _measured(args, record, depth, "pages")


def measured_indices(args, record, depth: int | None) -> list[int] | None:
    """The **acquisition** (original plane) indices the run measures: :func:`measured_pages`' planes, named by the index each page
    holds instead of its page number. Distances between them in micrometres are the indices' difference times
    :func:`util.acquisition_record.um_per_plane_index`."""
    return _measured(args, record, depth, "planes")


def _measured(args, record, depth: int | None, what: str) -> list[int] | None:
    """:meth:`pipeline.zstack.ZSpec.pages` (*what* ``"pages"``) or ``.planes`` of the run's spec cut to the record's kept planes."""
    from pipeline.zstack import ZSpec
    from util.acquisition_record import dataset_z

    z = dataset_z(record)
    depth = depth if depth is not None else z["kept_depth"]
    if not depth:
        return None
    try:
        spec = ZSpec.from_args(args).with_kept(z["kept"])
        return getattr(spec, what)(int(depth))
    except ValueError:
        return None


def volume_args(opts: dict, *, segmentation_method: str | None = None, z_volume_method: str | None = None):
    """The arguments :func:`plan_volume` and :func:`measured_pages` read, taken from a form's run options (*opts*): the Z range and
    stride, the engine and the volume method, the Z step and the pixel size. The one place the Analyze preflights build them
    (``analyze.z_cost``, ``nanowell_parallel.nanowell_volume_cost``); *segmentation_method* and *z_volume_method* override *opts*'."""
    from types import SimpleNamespace

    return SimpleNamespace(
        z_handling="volume", z_range_index=opts.get("z_range_index"), z_step_every=opts.get("z_step_every"),
        segmentation_method=str(segmentation_method or opts.get("segmentation_method") or "cellpose"),
        z_volume_method=(z_volume_method or opts.get("z_volume_method")) or None, z_step_um=opts.get("z_step_um"),
        pixel_size_um=opts.get("pixel_size_um"), nanowell_format=opts.get("nanowell_format") or None,
        nanowell_pixel_size_um=_number(opts.get("nanowell_pixel_size_um")))


def _number(value) -> float | None:
    """*value* (a form's text or a number) as a float, ``None`` when it is blank or not a number."""
    try:
        return float(str(value).strip()) if value is not None and str(value).strip() else None
    except ValueError:
        return None


def plan_volume(args, record, *, depth: int | None = None) -> VolumePlan:
    """The run's :class:`VolumePlan`, from its arguments and the dataset's acquisition *record* (``None`` for no record).

    *depth* is the plate's depth in pages (the probe of its first well); the record's own held depth stands in when it is
    not given. The method is ``--z_volume_method`` or else the engine's default. A ``3d`` method (asked for or default) with
    no anisotropy to work from falls back to ``linked`` and says so in ``fallbacks``: the reason is the Z step when it is
    missing or cannot be one number, the depth (:data:`NO_DEPTH`) or the Z range (:data:`NO_PLANES`) when the step is known but
    the measured planes cannot be named, else the pixel size. A nanowell run's pixel size is :func:`nanowell_pixel_size_um`;
    a ``--pixel_size_um`` it does not use is a ``fallbacks`` entry too (option ``pixel_size_um``, reason
    :data:`NANOWELL_PIXEL_SIZE`), so the run's log and its ``z`` block say which size it measured at. The smFISH filter is chosen the same way, ``--smfish_filter_z`` or
    else ``3d``, falling back to ``per_plane`` with the same reason; a run with no ``--smfish_tokens`` has no spot filter,
    so ``smfish_filter_z`` is ``None`` and nothing is substituted.
    """
    from util.acquisition_record import effective_z_step, um_per_plane_index

    engine = str(getattr(args, "segmentation_method", "") or "")
    stated = stated_scale(args, record)
    indices = measured_indices(args, record, depth)
    per_index = um_per_plane_index(record, getattr(args, "z_step_um", None))
    # the spacing between the measured planes is the micrometres per original index times their gap in original indices
    z_um, z_reason = (None, _unnamed_planes(record, depth)) if indices is None else effective_z_step(per_index, indices)
    x_um = stated.pixel_size_um
    scale = VolumeScale(z_um, x_um, x_um)
    method = getattr(args, "z_volume_method", None) or DEFAULT_VOLUME_METHOD.get(
        engine, "3d" if "cellpose" in engine else "linked")
    reason = NO_PIXEL_SIZE if z_um is not None else NO_Z_STEP if per_index is None else z_reason
    fallbacks: list[dict] = []
    typed = getattr(args, "pixel_size_um", None)
    if is_nanowell(args) and isinstance(typed, (int, float)) and typed > 0 and x_um is not None and float(typed) != x_um:
        fallbacks.append({"option": "pixel_size_um", "asked": float(typed), "used": x_um, "reason": NANOWELL_PIXEL_SIZE})
    if method == "3d" and scale.anisotropy is None:
        fallbacks.append({"option": "volume_method", "asked": "3d", "used": "linked", "reason": reason})
        method = "linked"
    smfish = None
    if getattr(args, "smfish_tokens", None):
        smfish = getattr(args, "smfish_filter_z", None) or "3d"
        if smfish == "3d" and scale.anisotropy is None:
            fallbacks.append({"option": "smfish_filter_z", "asked": "3d", "used": "per_plane", "reason": reason})
            smfish = "per_plane"
    return VolumePlan(method, smfish, scale, tuple(fallbacks),
                      stated.z_step_um if per_index is not None else None, z_index_um=per_index)


def _unnamed_planes(record, depth: int | None) -> str:
    """Why :func:`measured_indices` named no planes: :data:`NO_DEPTH` when no depth was given and *record* holds none, else
    :data:`NO_PLANES` (the Z range was refused against the depth)."""
    from util.acquisition_record import dataset_z

    return NO_PLANES if (depth if depth is not None else dataset_z(record)["kept_depth"]) else NO_DEPTH


def measured_planes(z_spec, depth: int) -> int:
    """How many planes a member of *depth* pages gives the run under *z_spec*, with no kept planes applied (for those use
    :func:`measured_pages`, which takes the dataset's record)."""
    return len(z_spec.planes(depth))


def group_shape(well_zip) -> tuple[int, int, np.dtype, int] | None:
    """``(rows, columns, dtype, depth)`` of the first well's deepest-channel image, read from its header; ``None`` when it
    cannot be read. The one header read a volume run's sizing and the form's preflight both make."""
    import zipfile

    from pipeline.zstack import stack_header
    from pipeline.zstack_record import probe_first_member
    from util.aw_safe import swallow

    shape = None
    with swallow(f"sizing a volume group from {well_zip}"):
        name = probe_first_member(well_zip).name
        if name is not None:
            with zipfile.ZipFile(well_zip) as zf, zf.open(name) as fh:
                shape = stack_header(fh)
    return shape


def group_bytes(well_zip, channels: int, z_spec) -> int | None:
    """The bytes of one field group's input stacks (the measured planes of *channels* members, in their own pixel type), read
    from the headers of the first well's deepest-channel image; ``None`` when they cannot be read."""
    from util.aw_safe import swallow

    size = None
    with swallow(f"sizing a volume group from {well_zip}"):
        shape = group_shape(well_zip)
        if shape is not None:
            rows, cols, dtype, depth = shape
            size = rows * cols * dtype.itemsize * channels * measured_planes(z_spec, depth)
    return size


#: The :data:`VOLUME_PEAK_FACTOR` entry of each engine's ``3d`` method. An engine's row adds its own, measured.
#: The classical segmenter's is the default seed rule's; :func:`peak_key` takes the run's own rule from the seed registry.
PEAK_KEY_3D: dict[str, str] = {"classical_threshold": "classical_3d_h_maxima", "stardist_seeded_watershed_cell": "seeded_3d",
                               "cellpose": "cellpose_3d", "cellpose_labelfree": "cellpose_3d"}


def cellpose_rescale(diameter) -> float:
    """The factor Cellpose resizes an image by before it runs: ``30 / diameter`` for a diameter in pixels above zero, else 1
    (Cellpose's model scale is 30 px, as ``pipeline.cellpose._segment_cellpose`` says)."""
    try:
        d = float(diameter or 0)
    except (TypeError, ValueError):
        return 1.0
    return 30.0 / d if d > 0 else 1.0


def cellpose_resampled(planes: int, rows: int, cols: int, anisotropy: float, diameter=None) -> tuple[int, int, int]:
    """``(Z, Y, X)`` of the volume Cellpose's 3-D mode runs on, truncated as Cellpose 4.1.1 does (``models.py``:
    ``int(Lz * anisotropy * rescale)``, ``int(L * rescale)``)."""
    rescale = cellpose_rescale(diameter)
    return int(planes * anisotropy * rescale), int(rows * rescale), int(cols * rescale)


def _tiles_along(length: float) -> int:
    """How many network tiles cover a side of *length* (Cellpose's 256-pixel tile with its 10% overlap, rounded up)."""
    import math

    return 1 if length <= 256 else math.ceil(1.2 * length / 256)


def cellpose_3d_tiles(planes: int, rows: int, cols: int, anisotropy: float, diameter=None) -> int:
    """The network tiles Cellpose's 3-D mode runs for a volume: the resampled ``(Z, Y, X)`` volume is run through the network along
    each axis, Z slices of ``Y x X`` tiles, X slices of ``Z x Y`` and Y slices of ``Z x X``. Reproduces ``m2``'s and ``m8``'s counts (see
    :data:`NATIVE_3D_SECONDS_PER_TILE`)."""
    z, y, x = cellpose_resampled(planes, rows, cols, anisotropy, diameter)
    return int(z * _tiles_along(y) * _tiles_along(x) + x * _tiles_along(z) * _tiles_along(y) + y * _tiles_along(z) * _tiles_along(x))


def cellpose_extra_bytes(key: str, planes: int, rows: int, cols: int, anisotropy: float | None, diameter=None) -> int:
    """The host bytes a worker holds beyond :data:`VOLUME_PEAK_FACTOR` times its group, for a run of *key*: Cellpose's 3-D volume
    (:data:`CELLPOSE_3D_BYTES_PER_VOXEL` of each resampled voxel) for ``cellpose_3d``, nothing for any other key. The run
    (:func:`fit_volume_workers`) and the preflight both call it with the plan's anisotropy."""
    if key != "cellpose_3d" or anisotropy is None:
        return 0
    z, y, x = cellpose_resampled(planes, rows, cols, anisotropy, diameter)
    return int(CELLPOSE_3D_BYTES_PER_VOXEL * z * y * x)


def peak_key(plan: VolumePlan, segmentation_method: str, classical_seeds: str | None = None) -> str:
    """The :data:`VOLUME_PEAK_FACTOR` entry a run's plan is held to: ``linked`` for plane linking, the engine's own for ``3d``
    (for the classical segmenter, the seed rule's: *classical_seeds*, ``None`` being the default rule, which a volume run, always
    knowing its scale, uses). A ``3d`` plan for an engine with no measured entry is an error, never plane linking's factor: that
    would size the workers on a memory figure that is not the method's."""
    if plan.volume_method != "3d":
        return "cellpose_stitched" if segmentation_method in CELLPOSE_METHODS else "linked"
    if segmentation_method not in PEAK_KEY_3D:
        raise ValueError(f"No memory factor is measured for a 3d run of {segmentation_method}.")
    if segmentation_method == "classical_threshold":
        from pipeline.classical_segment import DEFAULT_SEEDS, SEED_METHODS

        return SEED_METHODS[classical_seeds or DEFAULT_SEEDS].volume_peak_key
    return PEAK_KEY_3D[segmentation_method]


def fit_workers(workers: int, bytes_per_group: int | None, available: int | None = None,
                key: str = "linked", gpu_free=None, extra_bytes: int = 0) -> tuple[int, str]:
    """``(workers, sentence)``: *workers* cut to what memory holds, with the log sentence that says so (and, for a key that holds
    GPU memory, whether the host's or the GPUs' memory bound it), or that the memory could not be read (the number is then
    unchanged). The host's cap is :func:`pipeline.parallelism.host_worker_cap` and the GPUs' :func:`pipeline.parallelism.gpu_worker_cap`.
    *gpu_free* is each visible GPU's free bytes when the caller has read them (``None``: read here, for the run only; the form
    passes what its input scan read, never ``None``). The GPUs' cap applies even when the group's size could not be read."""
    from pipeline import parallelism

    host = gpu = None
    if key in VOLUME_GPU_PEAK_BYTES:
        gpu = parallelism.gpu_worker_cap(key, parallelism.visible_gpu_free_bytes() if gpu_free is None else gpu_free)
        if bytes_per_group is not None:
            host = parallelism.host_worker_cap(bytes_per_group, available, key, extra_bytes)
        cap = min([c for c in (host, gpu) if c is not None], default=None)
    else:
        cap = None if bytes_per_group is None else parallelism.volume_worker_cap(bytes_per_group, available, key)
        host = cap
    if bytes_per_group is None and cap is None:
        return workers, "The size of a field group could not be read from its image headers; the number of wells in parallel is unchanged."
    if cap is None:
        return workers, "Memory could not be read; the number of wells in parallel is unchanged."
    if cap < workers:
        bound = "GPU memory" if gpu is not None and gpu == cap and (host is None or gpu < host) else "memory"
        return cap, f"Wells in parallel reduced from {workers} to {cap} to fit {bound}."
    return workers, ""


def resolve_volume_plan(args, input_dir, log_: logging.Logger) -> VolumePlan | None:
    """The run's :class:`VolumePlan`, decided once and early; ``None`` for any other handling.

    Fills ``--z_volume_method``, ``--smfish_filter_z``, ``--z_step_um`` and ``--pixel_size_um`` on *args* with the values the run uses. That has to
    be before anything takes the run's settings key (the incremental refusal, the sidecar, the digest), or the key is taken
    over the flags as typed and a second run, which reads the same values from the record, is called a different one. The
    depth comes from the record's held depth, else from a probe of the first well. Logs the entered Z step against the
    record and each fallback.
    """
    plan, sentences = resolve_volume_plan_with_notes(args, input_dir)
    for sentence in sentences:
        log_.info("%s", sentence)
    return plan


def fallback_sentence(fallback: dict, engine) -> str:
    """The sentence a run's log (and Test detection's notes) says for one of a plan's ``fallbacks``, whatever the engine.

    The 3-D method that needed the Z step and did not have it is told in the words of what the engine then does: a Cellpose
    engine segments each plane and stitches the planes into 3-D cells, any other links the planes' cells. Every other
    fallback keeps the plain ``option: asked, used (reason)`` form. The machine-readable record (``fallbacks`` itself) is
    unchanged. A nanowell run's unused ``--pixel_size_um`` says the size it measured at instead."""
    if fallback["option"] == "pixel_size_um":
        return (f"The nanowell run measures at its tiles' pixel size, {float(fallback['used']):g} µm, not the "
                f"{float(fallback['asked']):g} µm entered as the pixel size: its areas, volumes and 3-D segmentation all use the one size.")
    if fallback["option"] == "volume_method" and fallback["reason"] == NO_Z_STEP:
        if "cellpose" in str(engine or ""):
            return "Cellpose in 3-D needs the Z step, so each plane was segmented and stitched into 3-D cells."
        return "The 3-D watershed needs the Z step, so each plane was segmented and the planes linked into 3-D cells."
    return f"{fallback['option']}: {fallback['asked']} asked, {fallback['used']} used ({fallback['reason']})."


def resolve_volume_plan_with_notes(args, input_dir) -> tuple[VolumePlan | None, list[str]]:
    """``(plan, sentences)``: :func:`resolve_volume_plan` without the logging, for a caller that shows the sentences itself
    (Test detection puts them in its notes). The sentences are the entered Z step set against the record's and each
    fallback with its reason, in the order the run logs them; empty for any other handling."""
    if getattr(args, "z_handling", None) != "volume":
        return None, []
    from pipeline.input_layout import find_well_zips
    from pipeline.zstack_record import plate_depth, read_input_record

    record = read_input_record(input_dir)
    stated = stated_scale(args, record)
    plan = plan_volume(args, record, depth=plate_depth(find_well_zips(Path(input_dir))))
    args.z_volume_method, args.z_step_um, args.pixel_size_um = plan.volume_method, stated.z_step_um, stated.pixel_size_um
    args.smfish_filter_z = plan.smfish_filter_z
    sentences = [stated.entered_note,
                 *(fallback_sentence(f, getattr(args, "segmentation_method", None)) for f in plan.fallbacks)]
    return plan, [sentence for sentence in sentences if sentence]


def run_classical_seeding(args, input_dir, plan: VolumePlan | None = None,
                          log_: logging.Logger | None = None) -> tuple[float | None, dict | None]:
    """``(pixel_size_um, record)`` for a run: the XY pixel size the classical segmenter converts its seed spacing and smoothing
    with, and the ``classical_seeding`` block the sidecar states (``pipeline.classical_segment.ClassicalSeeding.record``).

    The pixel size is ``--pixel_size_um`` (which a volume run's :func:`resolve_volume_plan` has already filled in) else the
    acquisition record's, by :func:`stated_scale`, the one rule for it; ``None`` when none is stated, and the segmenter then
    keeps 5 pixels and no smoothing. The block states the run's foreground method (``--classical_foreground``) and seed rule (``--classical_seeds``, ``None`` being the default for the pixel size) and nucleus diameter (``--expected_nucleus_um``) too. A whole-volume run with the ``3d`` method (*plan*) states the Z reach and sigma too.
    ``(None, None)`` for another engine: it has no seeding to state.

    The block is also set on *args* as ``classical_seeding``, so that the run's settings key (``util.settings_digest``), which
    reads the namespace, names the seeding the run uses and not only the flags as typed: the record's pixel size is in no flag,
    and a plate first run with no record and then with one would otherwise be called one configuration."""
    from pipeline.classical_segment import DEFAULT_FOREGROUND, DEFAULT_NUCLEUS_UM, classical_seeding, classical_seeding_3d
    from pipeline.zstack_record import read_input_record

    if getattr(args, "segmentation_method", None) != "classical_threshold":
        return None, None
    pixel = stated_scale(args, read_input_record(input_dir)).pixel_size_um
    foreground = getattr(args, "classical_foreground", None) or DEFAULT_FOREGROUND
    seeds = getattr(args, "classical_seeds", None) or None
    nucleus = getattr(args, "expected_nucleus_um", None) or DEFAULT_NUCLEUS_UM
    if plan is not None and plan.volume_method == "3d" and plan.scale.anisotropy is not None:
        seeding = classical_seeding_3d(plan.scale, foreground, seeds, nucleus)
    else:
        seeding = classical_seeding(pixel, foreground, seeds, nucleus)
    args.classical_seeding = record = seeding.record()
    if log_ is not None:
        if seeding.seeds_reason is not None:
            log_.info("  classical:   the pixel size is not stated, so touching nuclei are split by minimum spacing (%d pixels), "
                      "as a depth in micrometres cannot be scaled; state it with --pixel_size_um or the acquisition record to split by "
                      "the depth of the dip", seeding.seed_spacing_px)
        elif seeding.seeds == "h_maxima" and seeding.h_um is None:
            log_.info("  classical:   the pixel size is not stated, so the split by the depth of the dip uses a depth of 1 pixel, "
                      "not one scaled to the nucleus diameter; the plate may be over-segmented")
    return pixel, record


def resolve_background_radius(args, input_dir) -> dict:
    """The background radii the run uses, filled in on *args* and returned as the ``background_radius`` block the sidecar states.

    ``--tophat_radius_nir`` and ``--tophat_radius_fluor`` are absent unless a person gave them. An absent one becomes
    :func:`pipeline.background.default_background_radius` of the run's method and pixel size (``--pixel_size_um``, else the
    acquisition record's, by :func:`stated_scale`); one given is left exactly as given. It is filled in on *args* so the run's
    settings key (``util.settings_digest``, which keys both radii) names the radius used: a second run whose record states a
    different pixel size scales to a different radius and is called a different configuration, naming ``--tophat_radius_*``.
    The block is also set on *args* as ``background_radius``."""
    from pipeline.background import default_background_radius
    from pipeline.zstack_record import read_input_record

    method = getattr(args, "background", None)
    pixel = stated_scale(args, read_input_record(input_dir)).pixel_size_um if method == "robust_mesh" else None
    default_px, from_um = default_background_radius(method, pixel)
    block: dict = {"method": method, "pixel_size_um": pixel if from_um is not None else None}
    for name in ("nir", "fluor"):
        attr = f"tophat_radius_{name}"
        given = getattr(args, attr, None)
        scaled = given is None and from_um is not None
        setattr(args, attr, default_px if given is None else given)
        block[name] = {"radius_px": getattr(args, attr), "source": "scaled" if scaled else ("default" if given is None else "typed"),
                       "radius_um": from_um if scaled else None}
    args.background_radius = block
    return block


def derive_run_settings(args, input_dir, log_: logging.Logger) -> tuple[VolumePlan | None, float | None, dict | None]:
    """``(plan, pixel_size_um, seeding_record)``: everything the run's settings key reads that is not a flag as typed, filled in
    on *args* in the one order the pipeline uses (:func:`resolve_volume_plan`, then :func:`run_classical_seeding`).

    ``process_microscopy.main`` calls it, and so does every caller that must derive the key the pipeline will record from the
    run's flags alone (``pipeline.cli_args.run_options_from_argv``): the remote client's finished-well split, its refusal to mix
    settings under ``--incremental`` and its checkpoint stamps. Without it the client's key lacks the pixel size and the seeding
    taken from the acquisition record (read here from *input_dir*, which is the client's own folder), and is a different key from
    the host's for the same run."""
    plan = resolve_volume_plan(args, input_dir, log_)
    pixel, record = run_classical_seeding(args, input_dir, plan, log_)
    resolve_background_radius(args, input_dir)
    return plan, pixel, record


def fit_volume_workers(plan: VolumePlan | None, shared_kwargs: dict, well_zips, workers: int, channels: int,
                       log_: logging.Logger, *, segmentation_method: str, available: int | None = None,
                       classical_seeds: str | None = None) -> int:
    """The number of wells to run at once: *workers* cut to what memory holds for a volume run, unchanged for any other.

    Puts *plan* in *shared_kwargs* for the workers and logs any reduction. The memory factor is the plan's method's
    (:func:`peak_key` of *plan* and *segmentation_method*). Runs once the plate's wells are known, which
    :func:`resolve_volume_plan` does not wait for."""
    if plan is None:
        return workers
    shared_kwargs["volume_plan"] = plan
    size = group_bytes(well_zips[0][1], channels, shared_kwargs["z_spec"]) if well_zips else None
    key = nanowell_crops_key(peak_key(plan, segmentation_method, classical_seeds), shared_kwargs.get("_nanowell"))
    gpu_free = None
    extra = 0
    if key in VOLUME_GPU_PEAK_BYTES:
        from pipeline.parallelism import visible_gpu_free_bytes

        gpu_free = visible_gpu_free_bytes()
        if not gpu_free:
            log_.info("%s", NO_GPU_MEMORY)
        shape = group_shape(well_zips[0][1]) if well_zips else None
        if shape is not None:
            extra = cellpose_extra_bytes(key, measured_planes(shared_kwargs["z_spec"], shape[3]), shape[0], shape[1],
                                         plan.scale.anisotropy, shared_kwargs.get("cellpose_diameter"))
    workers, sentence = fit_workers(workers, size, available, key, gpu_free, extra)
    if sentence:
        log_.info("%s", sentence)
    return workers


def load_volume(nuclear_path, fluor_paths, fluor_tokens, open_image, z_spec):
    """``(nir_stack, fluor_stacks, acquisition, ceilings)`` of one field group: each channel's considered planes as a
    ``ZYX`` float32 array, the pre-correction acquisition metrics, and each file's integer ceiling (the nuclear frame's
    first, ``None`` for a float input).

    The acquisition mapping also holds, under :data:`Z_PAGES` and :data:`Z_INDICES`, the stored page and the acquisition index
    of each measured plane (the nuclear member's).

    Every channel must hold the same planes as the nuclear one: a channel of another depth, or one holding other planes, is
    refused with a ``ValueError`` naming the member and both depths, never cropped to fit. ``sat_frac`` is the **largest**
    per-plane saturated fraction of the nuclear channel, because one clipped plane must not be averaged away by its
    neighbours; ``dyn_range`` is read over the whole stack, before correction, as the 2-D path reads its frame.
    """
    from pipeline import field_quality as _field_quality
    from pipeline.io import considered_stack, largest_saturation, member_label
    from pipeline.zstack import colour_image_error, open_stack

    open_ = open_image or (lambda p: p)

    def read(path):
        source = open_(path)
        with open_stack(source) as st:
            if st.kind == "colour":
                raise colour_image_error(st)
            stack, depth, planes, pages = considered_stack(st, z_spec, member_label(source))
            ceiling, sat = largest_saturation(st, pages)
        return Path(str(getattr(source, "name", path))).name, stack, depth, planes, ceiling, sat, pages

    name, nir, depth, planes, nuclear_ceiling, sat, pages = read(nuclear_path)
    indices = list(planes)
    stacks, ceilings = [], [nuclear_ceiling]
    for path in fluor_paths:
        member, stack, member_depth, member_planes, ceiling, _, _ = read(path)
        if member_depth != depth or member_planes != planes:
            raise ValueError(
                f"{member} holds {member_depth} plane(s) and the nuclear channel ({name}) holds {depth}: a whole-volume "
                "run needs every channel to hold the same planes.")
        if stack.shape != nir.shape:
            raise ValueError(f"Shape mismatch: nuclear {nir.shape} vs {member} {stack.shape}")
        stacks.append(stack)
        ceilings.append(ceiling)
    acquisition = {"sat_frac": sat, "dyn_range": _field_quality.dynamic_range(nir), "z_planes": depth, Z_PAGES: pages,
                   Z_INDICES: indices}
    return nir, stacks, acquisition, ceilings


def _gaussian_fields(nuclear_token, fluor_tokens, nir_stack, fluor_stacks) -> dict:
    """token -> the one 2-D Gaussian flat-field of that channel: estimated from the mean of its measured planes, so the field a
    cell is divided by does not change from plane to plane (a per-plane estimate would reshape the cell's profile through Z)."""
    from pipeline.flatfield import estimate_gaussian_flatfield

    channels = zip((nuclear_token, *fluor_tokens), (nir_stack, *fluor_stacks))
    return {token: estimate_gaussian_flatfield(stack.mean(axis=0)) for token, stack in channels}


def correct_volume(correct: Callable, nir_stack, fluor_stacks, *, plan: VolumePlan | None = None, **kwargs):
    """The run's 2-D corrections applied to each plane: *correct* (the orchestrator's ``_correct_image_group``) is called
    once per plane with the same arguments as a 2-D run, and its five results are stacked. ``(nir_raw, fluor_raws,
    nir_corr, fluor_tophat, fluor_corr)``, each ``ZYX`` (the fluor entries lists of ``ZYX`` stacks, one per channel).

    Corrections are per plane with 2-D fields. Background (sliding disk, top-hat, mesh, FFT) is the 2-D call on each plane.
    A Gaussian flat-field is estimated once per channel from the mean of the measured planes and that one field is given to
    every plane (``flatfield_override``); an empty-well field is one per channel and timepoint already, read from blanks
    reduced by the mean of the measured planes (``pipeline.io.load_2d_reduced``).

    A whole-volume run passes its smFISH tokens (``process_volume_group``), so the filter below runs for each smFISH channel and
    its result is the fifth value returned.

    The smFISH filter is not run inside the per-plane call (``smfish_tokens=()``, or the channel would be filtered twice).
    It runs here on each smFISH channel's background-corrected stack, as *plan* chose: ``3d`` is one
    :func:`pipeline.smfish_filter.filter_volume` over the stack with the plan's scale, ``per_plane`` (and a *plan* that is
    absent or states none, which is a direct call) is :func:`pipeline.smfish_filter.apply_smfish_log` on each plane, exactly
    as in 2-D. The two are on different scales; see ``SMFISH_LOG_SIGMA_PX``."""
    smfish = set(kwargs.pop("smfish_tokens", None) or ())
    tokens = kwargs.get("fluor_tokens", ())
    fields = (_gaussian_fields(kwargs["nuclear_token"], tokens, nir_stack, fluor_stacks)
              if kwargs.get("flatfield_mode") == "gaussian" else None)
    per_plane = [correct(nir_stack[z], [f[z] for f in fluor_stacks], smfish_tokens=(), flatfield_override=fields, **kwargs)
                 for z in range(len(nir_stack))]
    nir_raw, nir_corr = (np.stack([p[i] for p in per_plane]) for i in (0, 2))
    channels = [[np.stack([p[i][c] for p in per_plane]) for c in range(len(fluor_stacks))] for i in (1, 3)]
    tophat = channels[1]
    fluor_corr = list(tophat)
    for i, token in enumerate(tokens):
        if token in smfish:
            if plan is not None and plan.smfish_filter_z == "3d":
                fluor_corr[i] = filter_volume(tophat[i], plan.scale)
            else:
                fluor_corr[i] = np.stack([apply_smfish_log(plane) for plane in tophat[i]])
    return nir_raw, channels[0], nir_corr, tophat, fluor_corr


def segment_volume(segment: Callable, plan: VolumePlan, segmentation_method: str, nir_corr, fluor_raws,
                   classical_foreground: str | None = None, classical_seeds: str | None = None,
                   expected_nucleus_um: float | None = None, **kwargs):
    """The ``ZYX`` label image of a volume. The classical segmenter's ``3d`` method segments the whole corrected volume at
    once (:func:`pipeline.classical_segment.segment_classical_3d`, at the plan's scale, no *segment* call). The ``linked``
    method has *segment* (the orchestrator's ``_segment_image_group``) run on each plane in 2-D, given the plan's pixel size for
    the classical segmenter's seed spacing and foreground method (*classical_foreground*, ``None`` for the default), and links the plane masks into
    3-D objects (:func:`pipeline.zstack_link.link_planes`).

    Only the linked method exists for an engine not in :data:`BUILT_3D`; asking for another is an error here as well as at
    the command line, because a run that returned plane-linked labels as if they were a 3-D segmentation would be a
    substitution nobody was told about."""
    from pipeline.classical_segment import DEFAULT_FOREGROUND, DEFAULT_NUCLEUS_UM, segment_classical_3d
    from pipeline.zstack_link import link_planes

    if segmentation_method in CELLPOSE_METHODS:
        return segment_cellpose_volume(plan, nir_corr, fluor_raws, **{k: v for k, v in kwargs.items()
                                                                       if k in _CELLPOSE_VOLUME_ARGS})
    foreground, seeds = classical_foreground or DEFAULT_FOREGROUND, classical_seeds
    nucleus = expected_nucleus_um or DEFAULT_NUCLEUS_UM
    if plan.volume_method == "3d" and segmentation_method == "classical_threshold":
        return segment_classical_3d(nir_corr, plan.scale, foreground, seeds, nucleus)
    if plan.volume_method != "linked":
        raise ValueError(f"No {plan.volume_method} segmenter is built for {segmentation_method}; use plane linking.")
    planes = [segment(segmentation_method=segmentation_method, nir_corr=nir_corr[z], fluor_raws=[f[z] for f in fluor_raws],
                      pixel_size_um=plan.scale.x_um, classical_foreground=foreground, classical_seeds=seeds,
                      expected_nucleus_um=nucleus, **kwargs)[0] for z in range(len(nir_corr))]
    return link_planes(planes)


#: The arguments of ``segment_volume`` that :func:`segment_cellpose_volume` takes.
_CELLPOSE_VOLUME_ARGS = ("fluor_tokens", "cellpose_model", "cellpose_diameter", "cellpose_flow_threshold",
                         "cellpose_cellprob_threshold", "cellpose_nuclei_channel")


def segment_cellpose_volume(plan: VolumePlan, nir_corr, fluor_raws, *, fluor_tokens=(), cellpose_model="cpsam",
                            cellpose_diameter=0.0, cellpose_flow_threshold=0.4, cellpose_cellprob_threshold=0.0,
                            cellpose_nuclei_channel="") -> np.ndarray:
    """The ``ZYX`` labels of a volume segmented by Cellpose: its native 3-D mode under the plan's ``3d`` method, the
    anisotropy being the plan's scale (the effective Z spacing, a stride in it, over the XY pixel size); under ``linked``,
    Cellpose's own stitching of each plane's masks. The nucleus channel is the one ``--cellpose_nuclei_channel`` names, as
    in 2-D. A ``3d`` plan with no scale never arrives: :func:`plan_volume` has already fallen back to ``linked`` and recorded
    it."""
    from pipeline import cellpose

    started = time.perf_counter()
    native = plan.volume_method == "3d"
    labels = cellpose.segment_volume(
        nir_corr, anisotropy=plan.scale.anisotropy if native else None, native_3d=native, model_type=cellpose_model,
        diameter=cellpose_diameter, flow_threshold=cellpose_flow_threshold, cellprob_threshold=cellpose_cellprob_threshold,
        nucleus_stack=cellpose.nucleus_channel(cellpose_nuclei_channel, fluor_tokens, fluor_raws))
    log.info("  cellpose:    %.1f s  (%d objects over %d planes; %s; model=%s)", time.perf_counter() - started,
             len(np.unique(labels)) - 1 if labels.size else 0, len(labels),
             "native 3-D" if native else "each plane stitched", cellpose_model)
    return labels


SEEDED_ENGINE = "stardist_seeded_watershed_cell"


def segment_seeded_group(plan: VolumePlan, nir_corr, fluor_raws, *, fluor_tokens, cytoplasm_token, tophat_radius_fluor,
                         min_nucleus_area_px) -> tuple[np.ndarray, int | None]:
    """``(labels, seeds_outside_mask)`` of a seeded-watershed volume: the 3-D watershed of the cytoplasm from linked nuclei
    under the ``3d`` method, and under ``linked`` the nuclei linked and each plane's cytoplasm grown in 2-D from them
    (:mod:`pipeline.stardist`). Neither links cytoplasm outlines by overlap, which is where touching cells merge; the
    cytoplasm channel is the one ``--cytoplasm_token`` names, as in 2-D.

    The second value is how many seeded nuclei grew no cell on any plane (their seed fell outside the cytoplasm mask), a
    per-nucleus count under both methods, which the field record keeps as ``seeds_outside_mask``."""
    from pipeline import stardist

    index = stardist.cytoplasm_index(SEEDED_ENGINE, cytoplasm_token, fluor_tokens)
    radius = tophat_radius_fluor[index]
    if plan.volume_method == "3d":
        labels, _, _, _, seeded = stardist.segment_seeded_volume(
            nir_corr, fluor_raws[index], radius, min_nucleus_area_px, plan.scale)
    else:
        labels, _, _, _, seeded = stardist.segment_seeded_linked(nir_corr, fluor_raws[index], radius, min_nucleus_area_px)
    return labels, stardist.nuclei_without_a_cell(seeded, labels)


def process_volume_group(steps: VolumeSteps, *, nuclear_path, fluor_paths, fluor_tokens, nuclear_token, z_spec,
                         open_image=None, volume_plan: VolumePlan | None = None, schema=None, sep="",
                         segmentation_method, cytoplasm_token="", min_nucleus_area_px=50, tophat_nir, tophat_radius_nir,
                         tophat_fluor, tophat_radius_fluor, fft_small_nir=0, fft_small_fluor=None, mesh_ratio=3.0,
                         mesh_sigma=3.0, flatfield_mode="none", flatfield_models=None, background_method=DEFAULT_BACKGROUND_METHOD,
                         background_models=None, smfish_tokens=None, cellpose_model="cpsam", cellpose_diameter=0.0,
                         cellpose_flow_threshold=0.4, cellpose_cellprob_threshold=0.0, cellpose_nuclei_channel="",
                         phase_token="", shape_features=None, measure_focus=True, output_dir=None, save_tophat_images=True,
                         phase_output=DEFAULT_PHASE_OUTPUT, tophat_dtype=DEFAULT_TOPHAT_DTYPE, classical_foreground=None, classical_seeds=None,
                         expected_nucleus_um=None) -> tuple[list[dict], dict]:
    """The volume counterpart of ``process_image_group``: ``(records, quality)`` for one field group, from its stacks.

    It is called by ``process_image_group`` itself, which names each argument, so a volume group is reached the
    way every group is (the pool, the checkpoints, the resume). *volume_plan* is the run's plan; a group run without one
    (called directly) takes the engine's default method and no scale. The group's images are written into *output_dir* by
    ``pipeline.output_images.write_processed_images`` as stacks of the measured planes (a group called without an
    *output_dir* writes none), under the same ``--save_tophat_images``, ``--phase_output`` and ``--tophat_dtype`` policies as
    a 2-D run, tagged with the acquisition index of each plane and the effective spacing between planes.
    The records carry the intensity, shape, volume, region, border and focus columns of ``quantify_volume``, which states
    each rule; *shape_features* and *measure_focus* are the 2-D run's own options.

    An smFISH channel's filtered stack (``correct_volume``'s fifth result, filtered as *volume_plan* chose) is written as the
    ``_smfish`` image, one page per measured plane like every other stack, because Review's spot counts read it
    (``review.data.smfish_frames.spot_counts`` and ``spot_counts_3d`` over the whole stack).
    """
    from pipeline import field_quality as _field_quality
    from pipeline.field_quality_record import FOCUS_COLUMN
    from pipeline.output_images import write_processed_images
    from pipeline.zstack_quantify import quantify_volume

    plan = volume_plan or plan_volume(SimpleNamespace(segmentation_method=segmentation_method), None)
    log.info("Processing %s as a volume (%d fluor channel(s): %s)", nuclear_path.name, len(fluor_paths),
             ", ".join(fluor_tokens))
    steps.begin(nuclear_path)
    nir_stack, fluor_stacks, acquisition, ceilings = load_volume(nuclear_path, fluor_paths, fluor_tokens, open_image, z_spec)
    nir_raw, fluor_raws, nir_corr, fluor_tophat, fluor_corr = correct_volume(
        steps.correct, nir_stack, fluor_stacks, nuclear_path=nuclear_path, nuclear_token=nuclear_token,
        fluor_tokens=fluor_tokens, tophat_nir=tophat_nir, tophat_radius_nir=tophat_radius_nir, tophat_fluor=tophat_fluor,
        tophat_radius_fluor=tophat_radius_fluor, fft_small_nir=fft_small_nir, fft_small_fluor=fft_small_fluor,
        flatfield_mode=flatfield_mode, flatfield_models=flatfield_models, background_method=background_method,
        background_models=background_models, smfish_tokens=smfish_tokens, mesh_ratio=mesh_ratio, mesh_sigma=mesh_sigma,
        schema=schema, sep=sep, phase_token=phase_token, plan=plan,
        segmented_tokens=correction_shortfall.segmentation_reads(
            segmentation_method, cytoplasm_token, cellpose_nuclei_channel))
    seeds_outside = None
    if segmentation_method == SEEDED_ENGINE:
        labels, seeds_outside = segment_seeded_group(
            plan, nir_corr, fluor_raws, fluor_tokens=fluor_tokens, cytoplasm_token=cytoplasm_token,
            tophat_radius_fluor=tophat_radius_fluor, min_nucleus_area_px=min_nucleus_area_px)
    else:
        labels = segment_volume(
            steps.segment, plan, segmentation_method, nir_corr, fluor_raws, fluor_tokens=fluor_tokens,
            cytoplasm_token=cytoplasm_token, tophat_radius_fluor=tophat_radius_fluor,
            min_nucleus_area_px=min_nucleus_area_px, cellpose_model=cellpose_model, cellpose_diameter=cellpose_diameter,
            cellpose_flow_threshold=cellpose_flow_threshold, cellpose_cellprob_threshold=cellpose_cellprob_threshold,
            cellpose_nuclei_channel=cellpose_nuclei_channel, classical_foreground=classical_foreground,
            classical_seeds=classical_seeds, expected_nucleus_um=expected_nucleus_um)
    indices = acquisition.pop(Z_INDICES)
    acquisition.pop(Z_PAGES)
    if output_dir is not None:
        write_processed_images(
            save_tophat_images=save_tophat_images, nuclear_path=nuclear_path, fluor_paths=fluor_paths,
            fluor_tokens=fluor_tokens, output_dir=output_dir, nir_raw=nir_raw, nir_corr=nir_corr, fluor_tophat=fluor_tophat,
            fluor_corr=fluor_corr, smfish_set=set(smfish_tokens or ()), segmentation_method=segmentation_method,
            nuclear_points=None, cytoplasm_tophat=None, cytoplasm_binary_mask=None, labels=labels,
            background_method=background_method, nuclear_token=nuclear_token, phase_token=phase_token,
            phase_output=phase_output, tophat_dtype=tophat_dtype, nuclear_ceiling=ceilings[0], fluor_ceilings=ceilings[1:],
            plane_indices=indices, z_step_um=plan.scale.z_um)
    meta = steps.parse(nuclear_path, schema=schema, sep=sep)
    records = quantify_volume(labels, fluor_tophat, fluor_tokens, meta=meta, nir_corr=nir_corr,
                              shape_features=shape_features, measure_focus=measure_focus, scale=plan.scale,
                              z_index_um=plan.z_index_um, indices=indices)
    log.info("  volume:      %d objects over %d planes", len(records), len(labels))
    return records, _field_quality.group_record(
        acquisition=acquisition, labels=labels, corrected_image=nir_corr, areas=_field_quality.record_areas(records),
        cell_focus=[r.get(FOCUS_COLUMN) for r in records] if measure_focus else None,
        fov=meta.get("fov", ""), timepoint=meta.get("timepoint", ""), seeds_outside_mask=seeds_outside)
