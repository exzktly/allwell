"""The whole-volume path: one field group planned, loaded, corrected, segmented, linked and quantified as a stack (Qt-free).

``--z_handling volume`` measures every considered plane of a stack and keeps the third axis, where the other handlings
reduce it to one plane first. This module is the one place a volume run is planned and dispatched, so that each engine's
volume row adds its own segmenter here and nowhere else.

What a group goes through, in order, and which function does it:

1. :func:`plan_volume`, once in ``main`` and never per field: which volume method the run uses, and the scale (the
   effective spacing between measured planes and the XY pixel size) every 3-D distance is read against.
2. :func:`load_volume`: every channel's considered planes as one ``ZYX`` array, a ragged channel refused by name.
3. :func:`correct_volume`: the run's 2-D corrections applied plane by plane, by the orchestrator's own corrector.
4. :func:`segment_volume`: each plane segmented in 2-D by the orchestrator's own segmenter, then linked into 3-D objects
   (``pipeline.zstack_link``). A true 3-D segmenter joins the dispatch with its engine's row, by adding the engine to
   :data:`BUILT_3D`.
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
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np

from pipeline.output_policy import DEFAULT_PHASE_OUTPUT, DEFAULT_TOPHAT_DTYPE
from pipeline.zstack_record import OUTPUTS_STACKS

log = logging.getLogger(__name__)

#: The volume method each engine uses when ``--z_volume_method`` is absent. Cellpose is 3-D by definition and StarDist
#: plane-linked by definition, so neither appears. An engine's row flips its entry to ``"3d"`` when it builds its 3-D path.
DEFAULT_VOLUME_METHOD: dict[str, str] = {
    "classical_threshold": "linked",
    "stardist_seeded_watershed_cell": "linked",
}

#: The segmentation methods that have a true 3-D path. Empty until a row builds one; ``--z_volume_method 3d`` is refused
#: for every method not in it.
BUILT_3D: frozenset = frozenset()

#: How many times the bytes of a group's input stacks one worker's peak memory is. Measured as the growth of the process's
#: peak resident size (``resource.getrusage``) over one ``process_image_group`` call with ``--z_handling volume`` and the
#: classical segmenter, on a synthetic group of 11 planes and 4 channels of uint16 random noise (thousands of objects a
#: plane), the default sliding-disk background correction: 14.7 times at 256 x 256, 15.4 at 512 x 512 and 15.3 at 1024 x 1024
#: (92 MB of input stacks); an independent run of the same measurement read 16.4 and 15.6 at the first two, and the highest
#: reading, 16.4, is the one the margin is taken on. The per-cell shape, volume and focus reads add to what the pipeline held
#: before them (13.2 at 1024 x 1024 and 9.6 with no background correction). Rounded up to 20 (the 1.2 margin the earlier
#: figure had) for what a real field adds. A worker holds the float32 copy of every stack, the corrected copies and the label
#: stack with its linking tables at the same moment, which is why it is a multiple of the input and not near one.
#: ``tests/test_zstack_volume.py::test_the_peak_factor_covers_a_measured_group`` repeats the measurement (tracemalloc on a
#: cheaper fixture, scaled to this one's RSS reading) and holds the constant to it from both sides.
VOLUME_PEAK_FACTOR = 20.0

#: The key of ``load_volume``'s acquisition mapping that holds the stored page of each measured plane. It is not a field
#: quality metric: ``process_volume_group`` takes it out before the mapping becomes the group's record.
Z_PAGES = "z_pages"

#: The same, for the acquisition index of each measured plane (the member's own record of the planes it holds applied): what
#: the stacks the group writes say they hold. Taken out beside :data:`Z_PAGES`.
Z_INDICES = "z_indices"

NO_Z_STEP = "no Z step"
NO_PIXEL_SIZE = "no pixel size"


@dataclass(frozen=True)
class VolumeScale:
    """The physical scale of a volume run, in micrometres: the **effective** spacing between measured planes (the stored
    spacing times the planes a stride skips, :func:`effective_spacing`) and the XY pixel size. ``None`` is "not stated",
    never zero."""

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
    #: The physical spacing of one **acquisition** plane index: :attr:`z_step_um` divided by the acquisition planes between
    #: adjacent stored pages (1 for an uncut dataset), so a cell's Z index (on the acquisition axis, the axis the written stacks'
    #: plane tag is on) times it is the same micrometres whether or not the dataset was cut. ``None`` when ``z_step_um`` is.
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
    opts = {**opts, "z_volume_method": plan.volume_method, "smfish_filter_z": plan.smfish_filter_z,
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
    """The Z step and pixel size the run states: ``--z_step_um`` / ``--pixel_size_um`` when given, else the acquisition
    *record*'s. An entered step that differs from the record's by more than :data:`util.acquisition_record.SCALE_TOLERANCE`
    comes with the sentence that says both."""
    from pipeline.zstack_record import z_step_of
    from util.acquisition_record import dataset_pixel_size_um, scales_differ

    recorded = z_step_of(record)
    entered = getattr(args, "z_step_um", None)
    note = ""
    if entered is not None and scales_differ(entered, recorded):
        note = f"Z step {entered:g} µm entered; the acquisition record says {recorded:g} µm."
    pixel = getattr(args, "pixel_size_um", None)
    return StatedScale(entered if entered is not None else recorded,
                       pixel if pixel is not None else dataset_pixel_size_um(record)["x"], note)


def effective_spacing(stored_um: float | None, pages, kept=None) -> tuple[float | None, str | None]:
    """``(step, reason)``: the spacing between the measured planes, from the spacing between adjacent **stored** planes and
    the page each measured plane is on. Evenly spaced pages give the stored step times the gap (a stride of 2 doubles it);
    an uneven selection, a single plane or no stored step give ``None`` and the reason. The rule is
    :func:`util.acquisition_record.effective_z_step`'s, the one the converters' record uses for a cut.

    *kept* is the acquisition index of each stored page when a converter cut the stack: pages that are evenly spaced in the
    file are not evenly spaced in the specimen when the planes behind them are not, and no one number is the spacing then,
    whatever step was entered."""
    from util.acquisition_record import effective_z_step

    even, why = kept_spacing(kept)
    if even is None:
        return None, why
    return effective_z_step(stored_um, list(pages))


def kept_spacing(kept) -> tuple[float | None, str | None]:
    """``(1.0, None)`` when the planes a converter kept are evenly spaced in the specimen (or no cut was made, *kept* ``None``),
    else ``(None, reason)``: the one test of "does one Z step describe this file" that the effective spacing and the Z
    centroid's unit both ask."""
    if kept is None:
        return 1.0, None
    from util.acquisition_record import effective_z_step

    return effective_z_step(1.0, kept)


def _measured_pages(args, record, depth: int | None) -> list[int] | None:
    from pipeline.zstack import ZSpec
    from util.acquisition_record import dataset_z

    z = dataset_z(record)
    depth = depth if depth is not None else z["kept_depth"]
    if not depth:
        return None
    try:
        return ZSpec.from_args(args).with_kept(z["kept"]).pages(int(depth))
    except ValueError:
        return None


def plan_volume(args, record, *, depth: int | None = None) -> VolumePlan:
    """The run's :class:`VolumePlan`, from its arguments and the dataset's acquisition *record* (``None`` for no record).

    *depth* is the plate's depth in pages (the probe of its first well); the record's own held depth stands in when it is
    not given. The method is ``--z_volume_method`` or else the engine's default. A ``3d`` method (asked for or default) with
    no anisotropy to work from falls back to ``linked`` and says so in ``fallbacks``: the reason is the Z step when it is
    missing or cannot be one number, else the pixel size.
    """
    from util.acquisition_record import dataset_z

    engine = str(getattr(args, "segmentation_method", "") or "")
    stated = stated_scale(args, record)
    pages = _measured_pages(args, record, depth)
    z_um, z_reason = ((None, NO_Z_STEP) if pages is None
                      else effective_spacing(stated.z_step_um, pages, dataset_z(record)["kept"]))
    x_um = stated.pixel_size_um
    scale = VolumeScale(z_um, x_um, x_um)
    method = getattr(args, "z_volume_method", None) or DEFAULT_VOLUME_METHOD.get(
        engine, "3d" if "cellpose" in engine else "linked")
    fallbacks: list[dict] = []
    if method == "3d" and scale.anisotropy is None:
        reason = (NO_PIXEL_SIZE if z_um is not None else NO_Z_STEP if stated.z_step_um is None else z_reason)
        fallbacks.append({"option": "volume_method", "asked": "3d", "used": "linked", "reason": reason})
        method = "linked"
    kept = dataset_z(record)["kept"]
    gap = kept_spacing(kept)[0]
    z_step = stated.z_step_um if gap is not None else None
    return VolumePlan(method, "per_plane", scale, tuple(fallbacks), z_step,
                      z_index_um=None if z_step is None else z_step / gap)


def measured_planes(z_spec, depth: int) -> int:
    """How many planes a member of *depth* pages gives the run under *z_spec*."""
    return len(z_spec.planes(depth))


def group_bytes(well_zip, channels: int, z_spec) -> int | None:
    """The bytes of one field group's input stacks (the measured planes of *channels* members, in their own pixel type), read
    from the headers of the first well's deepest-channel image; ``None`` when they cannot be read."""
    import zipfile

    from pipeline.zstack import stack_header
    from pipeline.zstack_record import probe_first_member
    from util.aw_safe import swallow

    size = None
    with swallow(f"sizing a volume group from {well_zip}"):
        name = probe_first_member(well_zip).name
        if name is not None:
            with zipfile.ZipFile(well_zip) as zf, zf.open(name) as fh:
                rows, cols, dtype, depth = stack_header(fh)
            size = rows * cols * dtype.itemsize * channels * measured_planes(z_spec, depth)
    return size


def fit_workers(workers: int, bytes_per_group: int | None, available: int | None = None) -> tuple[int, str]:
    """``(workers, sentence)``: *workers* cut to what memory holds (:func:`pipeline.parallelism.volume_worker_cap`), with the
    log sentence that says so, or that the memory could not be read (the number is then unchanged)."""
    from pipeline.parallelism import volume_worker_cap

    if bytes_per_group is None:
        return workers, "The size of a field group could not be read from its image headers; the number of wells in parallel is unchanged."
    cap = volume_worker_cap(bytes_per_group, available)
    if cap is None:
        return workers, "Memory could not be read; the number of wells in parallel is unchanged."
    if cap < workers:
        return cap, f"Wells in parallel reduced from {workers} to {cap} to fit memory."
    return workers, ""


def resolve_volume_plan(args, input_dir, log_: logging.Logger) -> VolumePlan | None:
    """The run's :class:`VolumePlan`, decided once and early; ``None`` for any other handling.

    Fills ``--z_volume_method``, ``--z_step_um`` and ``--pixel_size_um`` on *args* with the values the run uses. That has to
    be before anything takes the run's settings key (the incremental refusal, the sidecar, the digest), or the key is taken
    over the flags as typed and a second run, which reads the same values from the record, is called a different one. The
    depth comes from the record's held depth, else from a probe of the first well. Logs the entered Z step against the
    record and each fallback.
    """
    if getattr(args, "z_handling", None) != "volume":
        return None
    from pipeline.input_layout import find_well_zips
    from pipeline.zstack_record import plate_depth, read_input_record

    record = read_input_record(input_dir)
    stated = stated_scale(args, record)
    plan = plan_volume(args, record, depth=plate_depth(find_well_zips(Path(input_dir))))
    args.z_volume_method, args.z_step_um, args.pixel_size_um = plan.volume_method, stated.z_step_um, stated.pixel_size_um
    for sentence in (stated.entered_note,
                     *(f"{f['option']}: {f['asked']} asked, {f['used']} used ({f['reason']})." for f in plan.fallbacks)):
        if sentence:
            log_.info("%s", sentence)
    return plan


def fit_volume_workers(plan: VolumePlan | None, shared_kwargs: dict, well_zips, workers: int, channels: int,
                       log_: logging.Logger, *, available: int | None = None) -> int:
    """The number of wells to run at once: *workers* cut to what memory holds for a volume run, unchanged for any other.

    Puts *plan* in *shared_kwargs* for the workers and logs any reduction. Runs once the plate's wells are known, which
    :func:`resolve_volume_plan` does not wait for."""
    if plan is None:
        return workers
    shared_kwargs["volume_plan"] = plan
    size = group_bytes(well_zips[0][1], channels, shared_kwargs["z_spec"]) if well_zips else None
    workers, sentence = fit_workers(workers, size, available)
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
    from pipeline.io import considered_pages, largest_saturation, member_label
    from pipeline.zstack import colour_image_error, open_stack

    open_ = open_image or (lambda p: p)

    def read(path):
        source = open_(path)
        with open_stack(source) as st:
            if st.kind == "colour":
                raise colour_image_error(st)
            _, _, depth, planes, pages = considered_pages(st, z_spec, member_label(source))
            ceiling, sat = largest_saturation(st, pages)
            stack = np.stack([st.plane(i) for i in pages]).astype(np.float32)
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


def correct_volume(correct: Callable, nir_stack, fluor_stacks, **kwargs):
    """The run's 2-D corrections applied to each plane: *correct* (the orchestrator's ``_correct_image_group``) is called
    once per plane with the same arguments as a 2-D run, and its five results are stacked. ``(nir_raw, fluor_raws,
    nir_corr, fluor_tophat, fluor_corr)``, each ``ZYX`` (the fluor entries lists of ``ZYX`` stacks, one per channel).

    The smFISH filter runs inside that call, per plane, exactly as in 2-D: the 3-D filter is a later row's choice."""
    per_plane = [correct(nir_stack[z], [f[z] for f in fluor_stacks], **kwargs) for z in range(len(nir_stack))]
    nir_raw, nir_corr = (np.stack([p[i] for p in per_plane]) for i in (0, 2))
    channels = [[np.stack([p[i][c] for p in per_plane]) for c in range(len(fluor_stacks))] for i in (1, 3, 4)]
    return nir_raw, channels[0], nir_corr, channels[1], channels[2]


def segment_volume(segment: Callable, plan: VolumePlan, segmentation_method: str, nir_corr, fluor_raws, **kwargs):
    """The ``ZYX`` label image of a volume: *segment* (the orchestrator's ``_segment_image_group``) runs on each plane in
    2-D and the plane masks are linked into 3-D objects (:func:`pipeline.zstack_link.link_planes`).

    Only the linked method exists for an engine not in :data:`BUILT_3D`; asking for another is an error here as well as at
    the command line, because a run that returned plane-linked labels as if they were a 3-D segmentation would be a
    substitution nobody was told about."""
    from pipeline.zstack_link import link_planes

    if plan.volume_method != "linked":
        raise ValueError(f"No {plan.volume_method} segmenter is built for {segmentation_method}; use plane linking.")
    planes = [segment(segmentation_method=segmentation_method, nir_corr=nir_corr[z],
                      fluor_raws=[f[z] for f in fluor_raws], **kwargs)[0] for z in range(len(nir_corr))]
    return link_planes(planes)


def process_volume_group(steps: VolumeSteps, *, nuclear_path, fluor_paths, fluor_tokens, nuclear_token, z_spec,
                         open_image=None, volume_plan: VolumePlan | None = None, schema=None, sep="",
                         segmentation_method, cytoplasm_token="", min_nucleus_area_px=50, tophat_nir, tophat_radius_nir,
                         tophat_fluor, tophat_radius_fluor, fft_small_nir=0, fft_small_fluor=None, mesh_ratio=3.0,
                         mesh_sigma=3.0, flatfield_mode="none", flatfield_models=None, background_method="sliding_disk",
                         background_models=None, smfish_tokens=None, cellpose_model="cpsam", cellpose_diameter=0.0,
                         cellpose_flow_threshold=0.4, cellpose_cellprob_threshold=0.0, cellpose_nuclei_channel="",
                         phase_token="", shape_features=None, measure_focus=True, output_dir=None, save_tophat_images=True,
                         phase_output=DEFAULT_PHASE_OUTPUT, tophat_dtype=DEFAULT_TOPHAT_DTYPE, **_not_used) -> tuple[list[dict], dict]:
    """The volume counterpart of ``process_image_group``: ``(records, quality)`` for one field group, from its stacks.

    It is called by ``process_image_group`` itself, with that function's own arguments, so a volume group is reached the
    way every group is (the pool, the checkpoints, the resume). *volume_plan* is the run's plan; a group run without one
    (called directly) takes the engine's default method and no scale. The group's images are written into *output_dir* by
    ``pipeline.output_images.write_processed_images`` as stacks of the measured planes (a group called without an
    *output_dir* writes none), under the same ``--save_tophat_images``, ``--phase_output`` and ``--tophat_dtype`` policies as
    a 2-D run, tagged with the acquisition index of each plane and the effective spacing between planes.
    The records carry the intensity, shape, volume, region, border and focus columns of ``quantify_volume``, which states
    each rule; *shape_features* and *measure_focus* are the 2-D run's own options.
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
        schema=schema, sep=sep, phase_token=phase_token)
    labels = segment_volume(
        steps.segment, plan, segmentation_method, nir_corr, fluor_raws, fluor_tokens=fluor_tokens,
        cytoplasm_token=cytoplasm_token, tophat_radius_fluor=tophat_radius_fluor, min_nucleus_area_px=min_nucleus_area_px,
        cellpose_model=cellpose_model, cellpose_diameter=cellpose_diameter, cellpose_flow_threshold=cellpose_flow_threshold,
        cellpose_cellprob_threshold=cellpose_cellprob_threshold, cellpose_nuclei_channel=cellpose_nuclei_channel)
    indices = acquisition.pop(Z_INDICES)
    acquisition.pop(Z_PAGES)
    if output_dir is not None:
        write_processed_images(
            save_tophat_images=save_tophat_images, nuclear_path=nuclear_path, fluor_paths=fluor_paths,
            fluor_tokens=fluor_tokens, output_dir=output_dir, nir_raw=nir_raw, nir_corr=nir_corr, fluor_tophat=fluor_tophat,
            fluor_corr=fluor_corr, smfish_set=set(smfish_tokens or []), segmentation_method=segmentation_method,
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
        fov=meta.get("fov", ""), timepoint=meta.get("timepoint", ""))
