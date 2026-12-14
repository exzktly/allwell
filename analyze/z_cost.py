"""What a whole-volume run will cost, said on the Z stack card before Run (the plane cost module N2 and N7 extend).

Qt-free, in the shape of :func:`analyze.nanowell_preflight.nanowell_input_report`: ``(problems, warnings)``, each a list of
sentences. A whole-volume run holds every measured plane of a field group in memory at once, so it runs fewer wells in
parallel than a flat plate does and writes whole stacks. The numbers are the run's own: the worker count is cut by
:func:`pipeline.zstack_volume.fit_workers`, which asks :func:`pipeline.parallelism.volume_worker_cap` (the very call the run
makes, so the form cannot promise a figure the run will not keep), the group's size is read the way the run reads it
(:func:`pipeline.zstack_volume.group_bytes`'s header read, made once by the input scan and carried on the probe), and the
output is sized by :func:`pipeline.capacity.estimate_well_output_bytes`.
"""

from __future__ import annotations

from types import SimpleNamespace

from pipeline.zstack_volume import (
    MEASURED_ON_GPU, NATIVE_3D_SECONDS_PER_TILE, PEAK_KEY_3D, STITCHED_SECONDS_PER_MEGAPIXEL_PLANE, VOLUME_GPU_PEAK_BYTES,
    VOLUME_PEAK_FACTOR, VolumePlan, VolumeScale, cellpose_3d_tiles, cellpose_extra_bytes, fit_workers, measured_pages, peak_key,
    plan_volume)
from util.settings_digest import CELLPOSE_METHODS


def _plan(method: str) -> VolumePlan:
    return VolumePlan(method, None, VolumeScale(None, None, None))


def _bytes(n: int) -> str:
    from core.local_storage import format_bytes

    return format_bytes(int(n))


def _duration(seconds: float) -> tuple[float, str]:
    """*seconds* as ``(number, unit)`` in the largest unit that keeps it above one: seconds, minutes or hours."""
    if seconds < 90:
        return max(1.0, round(seconds)), "seconds"
    if seconds < 5400:
        return round(seconds / 60), "minutes"
    return round(seconds / 3600, 1), "hours"


def _span(low: float, high: float) -> str:
    """``about 5 to 15 minutes``-style words for a range of seconds, the unit named once when both ends share it."""
    (lo, lo_unit), (hi, hi_unit) = _duration(low), _duration(high)
    return f"{lo:g} to {hi:g} {hi_unit}" if lo_unit == hi_unit else f"{lo:g} {lo_unit} to {hi:g} {hi_unit}"


def _range_args(opts: dict) -> SimpleNamespace:
    """The arguments that decide which planes a whole-volume run keeps (``ZSpec.from_args`` reads them)."""
    return SimpleNamespace(z_handling="volume", z_range_index=opts.get("z_range_index"), z_step_every=opts.get("z_step_every"))


def measured_page_count(opts: dict, record: dict) -> int:
    """How many planes a whole-volume run over *record* measures under the card's range and stride (*opts*), the kept
    planes of a cut dataset applied (:func:`pipeline.zstack_volume.measured_pages`); ``0`` when the depth is not stated or the
    range is one the run would refuse."""
    from util.acquisition_record import timepoint_depth

    depth = max((timepoint_depth(meta) or 1 for meta in (record.get("timepoints") or {}).values()), default=0)
    return len(measured_pages(_range_args(opts), record, depth) or ()) if depth else 0


def nanowell_volume_sentence(cost) -> str:
    """The sentence a nanowell run in *Whole volume* is told before Run: the segmentation time over the record's wells (and
    timepoints, said when there is more than one) and the memory one batch of crops holds. *cost* is
    :class:`pipeline.nanowell_parallel.NanowellVolumeCost`, the very figures the run's GPU limit reads. The host memory is said
    as :func:`cellpose_cost_sentence` says it, when Cellpose in 3-D holds any."""
    number, unit = _duration(cost.seconds)
    wells = f"{cost.wells} well" + ("" if cost.wells == 1 else "s")
    over = f" over {cost.timepoints} timepoints" if cost.timepoints > 1 else ""
    held = f"{_bytes(cost.gpu_bytes)} of GPU memory"
    if cost.host_bytes:
        held = f"{_bytes(cost.host_bytes)} of memory and " + held
    return (f"About {number:g} {unit} for {wells}{over} ({cost.tiles} tiles \u00d7 {cost.planes} planes) and about {held} "
            f"per batch of {cost.batch}.")


def cellpose_cost_sentence(native: bool, planes: int, shape: tuple[int, int], anisotropy: float | None, diameter,
                           group_bytes_held: int | None) -> str:
    """What one field costs a Cellpose volume run, from the Z-stack measurements M2 and M8: the time (a range, on the GPU they were
    measured on), the GPU memory one worker holds, and the host memory when the group's size is known.

    Native 3-D's time is seconds per network tile over the tiles of the volume Cellpose resamples the field to
    (``cellpose_3d_tiles``: it is not linear in the planes); the stitched planes' is seconds per megapixel of plane. The memory
    key and the factors are the run's own (``pipeline.zstack_volume``), so the sentence and the worker cap cannot differ."""
    rows, cols = shape
    if native:
        tiles = cellpose_3d_tiles(planes, rows, cols, anisotropy or 1.0, diameter)
        seconds = (NATIVE_3D_SECONDS_PER_TILE[0] * tiles, NATIVE_3D_SECONDS_PER_TILE[1] * tiles)
    else:
        megapixel_planes = planes * rows * cols / 1e6
        seconds = tuple(per * megapixel_planes for per in STITCHED_SECONDS_PER_MEGAPIXEL_PLANE)
    key = "cellpose_3d" if native else "cellpose_stitched"
    held = f"{_bytes(VOLUME_GPU_PEAK_BYTES[key])} of GPU memory"
    if group_bytes_held:
        host = group_bytes_held * VOLUME_PEAK_FACTOR[key] + cellpose_extra_bytes(key, planes, rows, cols, anisotropy, diameter)
        held = f"{_bytes(host)} of memory and " + held
    what = "Cellpose in 3-D" if native else "Cellpose on each plane, stitched,"
    return (f"{what} takes about {_span(*seconds)} for each field on {MEASURED_ON_GPU}, and holds about {held} at a time.")


def volume_cost_report(probe, opts: dict, *, available: int | None, cpu_workers: int,
                       this_computer: bool = True) -> tuple[list[str], list[str]]:
    """``(problems, warnings)`` for a whole-volume run over *probe*'s plate under the form's *opts*.

    *opts* holds the card's run options (``z_range_index``, ``z_step_every``, ``z_volume_method``), the form's
    ``segmentation_method`` and ``channels`` (how many channels a field group holds). *available* is the memory the run
    may use (``None`` where it cannot be read) and *cpu_workers* the wells in parallel the run would start with. Both are this
    computer's figures, so with ``this_computer=False`` (the run is on a remote host) the worker and memory sentence is left out
    rather than stated of the wrong machine; the planes held and the output size do not depend on the host.
    Nothing is reported for a plate whose stacks are not known to be deep, nor for a range the run would refuse (a plane
    the stack does not hold, a first plane after the last).
    """
    from pipeline.capacity import estimate_well_output_bytes
    problems: list[str] = []
    warnings: list[str] = []
    depth = int(probe.planes) if probe is not None and probe.planes else 0
    if depth < 2:
        return problems, warnings
    args = _range_args(opts)
    record = getattr(probe, "record", None)
    pages = measured_pages(args, record, depth)   # the run's own: the kept planes, ``None`` on a range it refuses
    if not pages:
        return problems, warnings       # the range typed so far is not one the run accepts; the card's own checks say why
    held = len(pages)
    planes = f"{held} plane" + ("" if held == 1 else "s")
    warnings.append(f"Whole volume holds {planes} per image in memory.")
    member = getattr(probe, "member_bytes", None)
    engine = str(opts.get("segmentation_method") or "")
    method = str(opts.get("z_volume_method") or "linked")
    key = peak_key(_plan(method), engine, str(opts.get("classical_seeds") or "") or None) if method != "3d" or engine in PEAK_KEY_3D else "linked"
    shape = getattr(probe, "plane_shape", None)
    gpu_free = tuple(getattr(probe, "gpu_free", ()) or ())      # read by the input scan: nvidia-smi never runs on this thread
    channels = max(1, int(opts.get("channels") or 1))
    size = member * channels * held // depth if member else None
    extra = 0
    if engine in CELLPOSE_METHODS and shape:
        plan = plan_volume(SimpleNamespace(**vars(args), segmentation_method=engine, z_volume_method=method,
                                           z_step_um=opts.get("z_step_um"), pixel_size_um=opts.get("pixel_size_um")),
                           record, depth=depth)
        native = plan.volume_method == "3d"
        diameter = opts.get("cellpose_diameter")
        warnings.append(cellpose_cost_sentence(native, held, tuple(shape), plan.scale.anisotropy, diameter, size))
        extra = cellpose_extra_bytes(key, held, shape[0], shape[1], plan.scale.anisotropy, diameter)
    if member:
        if this_computer:
            _workers, sentence = fit_workers(max(1, int(cpu_workers)), size, available, key, gpu_free, extra)
            if sentence:
                warnings.append(sentence)
        warnings.append(f"Each field group's output takes about "
                        f"{_bytes(estimate_well_output_bytes(member * held // depth, 1, planes=held, keeps_planes=True))}.")
    return problems, warnings
