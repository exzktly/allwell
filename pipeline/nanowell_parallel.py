"""Threads inside one nanowell worker, and what a worker may hold in memory.

A nanowell run on a GPU node runs few worker processes — each holds a Cellpose model on the GPU, and more than two
on one card earlier lost the run's heartbeat to a shared filesystem they all read from — and gives each the node's
remaining cores as threads (``pipeline.parallelism``, ``OMP_NUM_THREADS``). Almost none of a well's work used them:
locating a timepoint and measuring a tile are numpy, scipy and scikit-image calls run one after another. This module
is what lets :func:`pipeline.nanowell_run.run_well` spread that work over the worker's threads:

* :func:`ordered_map` runs independent items — a well's timepoints while they are located, a timepoint's tiles while
  they are measured — on a thread pool and returns the results **in the items' order**, so everything the caller
  builds from them (dict order, notes, cell rows) is what a serial loop builds. With one thread it *is* the serial
  loop.
* :func:`serialised` puts a segmenter behind the worker's one lock, so a worker never has two Cellpose calls in
  flight: threads overlap each other's CPU work with one thread's GPU work, not GPU work with GPU work.
* :func:`thread_budget` and :func:`memory_available` say how many threads a worker has and how much memory it may
  count on, both read without importing anything heavy.

Qt-free and in the remote manifest, as the rest of ``pipeline/`` the run imports.
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from collections.abc import Callable, Iterable, Iterator
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from itertools import islice

#: Overrides the threads a nanowell worker uses (a positive integer). Unset, a worker uses its ``OMP_NUM_THREADS``,
#: which ``process_microscopy._worker_init`` sets from the run's plan; ``1`` runs every step serially, as before.
THREADS_ENV = "ALLWELL_NANOWELL_THREADS"

#: The run's worker count, which the main process sets before its pool spawns (``parallelism.export_gpu_sharers``),
#: so a worker can take its share of the node's memory rather than all of it.
POOL_WORKERS_ENV = "ALLWELL_POOL_WORKERS"

#: The share of the memory available when a well starts that its worker plans to fill, split among the workers.
#: The rest is for the other processes on the node and for what the estimates below do not see.
MEMORY_SHARE = 0.6

#: The worker's lock around its segmenter (:func:`serialised`): one per process, since each worker holds one model.
#: Re-entrant, so a segmenter wrapped twice, or one that calls back into itself, does not wait on itself.
_SEGMENTER_LOCK = threading.RLock()

#: The process's thread pool for a well's items (:func:`ordered_results`) and its one background thread (:func:`ahead`),
#: made once and kept for the worker's life: a pool per timepoint started fresh threads for every timepoint, each of
#: which opened its own handles and, calling Cellpose, its own Torch state.
_POOL: ThreadPoolExecutor | None = None
_POOL_SIZE = 0
_AHEAD: ThreadPoolExecutor | None = None
_POOL_LOCK = threading.Lock()
_POOL_PREFIX = "nanowell"


def _positive_int(raw) -> int | None:
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _usable_cpus() -> int:
    """The CPUs this process may run on: its affinity mask where the platform has one (a Slurm job's), else all."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, os.cpu_count() or 1)


def thread_budget(environ=None) -> int:
    """Threads this worker may use: ``THREADS_ENV`` when set, else ``OMP_NUM_THREADS``, else 1; never more than the
    CPUs the process may run on."""
    environ = os.environ if environ is None else environ
    for name in (THREADS_ENV, "OMP_NUM_THREADS"):
        value = _positive_int(environ.get(name, ""))
        if value is not None:
            return max(1, min(value, _usable_cpus()))
    return 1


def pool_workers(environ=None) -> int:
    """The run's worker processes (``POOL_WORKERS_ENV``); 1 when not told (Test detection, a caller outside a run)."""
    environ = os.environ if environ is None else environ
    return _positive_int(environ.get(POOL_WORKERS_ENV, "")) or 1


#: The attribute ``pipeline.cellpose`` sets on each model it loads: whether it loaded on a GPU.
ON_GPU_ATTR = "allwell_on_gpu"


def _loaded_segmenter_on_gpu() -> bool | None:
    """Whether the Cellpose models this process has loaded are on a GPU, read from ``pipeline.cellpose``'s model
    cache (each model carries :data:`ON_GPU_ATTR`) without importing it; ``None`` when none has loaded."""
    import sys

    cellpose = sys.modules.get("pipeline.cellpose")
    models = getattr(cellpose, "_CELLPOSE_MODELS", None) or {}
    found = [flag for m in models.values() if (flag := getattr(m, ON_GPU_ATTR, None)) is not None]
    return any(found) if found else None


def release_cellpose_gpu_cache() -> None:
    """At the end of a well, hand back the GPU memory this worker's Cellpose keeps cached
    (``pipeline.cellpose.release_cached_gpu_memory``), so a worker still waiting for room to load its model gets it.
    Nothing unless a Cellpose model of this process is on a GPU: a StarDist worker never imports Cellpose or Torch,
    and must not start to here."""
    if not _loaded_segmenter_on_gpu():
        return
    import sys

    sys.modules["pipeline.cellpose"].release_cached_gpu_memory()


def gpu_in_use(environ=None) -> bool:
    """Whether this worker's Cellpose is on a GPU. Without one, Cellpose runs on the CPU on Torch's own threads, and
    threads of ours beside it would only compete with them for the same cores.

    Once the worker's model has loaded, the device it loaded on (:func:`_loaded_segmenter_on_gpu`): only Torch in the
    worker knows whether it can use the GPU, and a node whose GPU this Torch cannot reach (a CPU-only build, a driver
    too old) was otherwise treated as a GPU node (review tracker L10). Before that — and with *environ* given — the
    main process's plan: it exports how many workers share each GPU (``parallelism.GPU_SHARERS_ENV``) only when it
    found one."""
    from pipeline.parallelism import GPU_SHARERS_ENV

    if environ is None:
        loaded = _loaded_segmenter_on_gpu()
        if loaded is not None:
            return loaded
    environ = os.environ if environ is None else environ
    return _positive_int(environ.get(GPU_SHARERS_ENV, "")) is not None


def _read_int(path: str) -> int | None:
    try:
        with open(path, encoding="ascii") as handle:
            text = handle.read().strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None        # "max" (no limit) and anything unreadable: none


_log = logging.getLogger(__name__)
_WARNED_NO_STAT: set[str] = set()                                       # folders whose missing memory.stat was reported


def _stat_value(path: str, key: str) -> int | None:
    """The value of the line *key* in a ``memory.stat`` file, or ``None`` where the file or the line is missing."""
    try:
        with open(path, encoding="ascii") as handle:
            for line in handle:
                name, _, value = line.partition(" ")
                if name == key and value.strip().isdigit():
                    return int(value)
    except OSError:
        return None
    return None


def _usage_without_cache(folder: str, usage: int, key: str) -> int:
    """*usage* less the reclaimable page cache of the cgroup at *folder* (the line *key*, ``inactive_file`` or
    ``total_inactive_file``, of its ``memory.stat``), or *usage* unchanged, with a one-time warning naming the folder,
    where that line cannot be read: the old reading, which over-counts, is better than none."""
    inactive = _stat_value(os.path.join(folder, "memory.stat"), key)
    if inactive is None:
        if folder not in _WARNED_NO_STAT:
            _WARNED_NO_STAT.add(folder)
            _log.warning("%s has no readable memory.stat (%s): its usage is counted with page cache, so the memory "
                         "headroom may be under-estimated", folder, key)
        return usage
    return max(0, usage - inactive)


#: A cgroup v1 limit at or above this is the kernel's "unlimited" (a page-rounded LONG_MAX).
_V1_UNLIMITED = 1 << 60


def cgroup_headroom(proc_cgroup: str = "/proc/self/cgroup", root: str = "/sys/fs/cgroup") -> int | None:
    """Bytes this process's cgroups still allow before the kernel kills inside them — the least ``limit - usage`` over
    its memory cgroup and every ancestor that sets a limit (a Slurm job, step or container sets one; ``/proc/meminfo``
    shows the whole node regardless) — or ``None`` when no limit is set or none can be read.

    Usage is the cgroup's *working set*, not its raw counter: ``memory.current`` (v2) and ``memory.usage_in_bytes`` (v1)
    count page cache, which the kernel gives back under pressure, so a run that had merely read many files looked
    full (a 93 MB field was skipped as over a 40 MB limit while ``MemAvailable`` said 11.9 GB). The cache subtracted
    is ``inactive_file`` (v2 ``memory.stat``) / ``total_inactive_file`` (v1), not all file cache: the active list
    holds pages in recent use that reclaim takes back only at a cost, and ``usage - inactive_file`` is the kernel's
    own working-set definition (the one cAdvisor reports). Where ``memory.stat`` cannot be read the raw usage is
    used, and :func:`_usage_without_cache` logs that once."""
    try:
        with open(proc_cgroup, encoding="utf-8") as handle:
            lines = [ln.strip().split(":", 2) for ln in handle if ln.strip()]
    except OSError:
        return None
    least = None
    for parts in lines:
        if len(parts) != 3:
            continue
        _hier, controllers, path = parts
        if controllers == "":                                              # cgroup v2
            files, base, stat_key = ("memory.max", "memory.current"), root, "inactive_file"
        elif "memory" in controllers.split(","):                           # cgroup v1
            files, base, stat_key = ("memory.limit_in_bytes", "memory.usage_in_bytes"), os.path.join(root, "memory"), "total_inactive_file"
        else:
            continue
        here = path.strip("/")
        while True:
            folder = os.path.join(base, here) if here else base
            limit, usage = _read_int(os.path.join(folder, files[0])), _read_int(os.path.join(folder, files[1]))
            if limit is not None and limit < _V1_UNLIMITED and usage is not None:
                room = max(0, limit - _usage_without_cache(folder, usage, stat_key))
                least = room if least is None else min(least, room)
            if not here:
                break
            here = os.path.dirname(here)
    return least


def slurm_allocation(environ=None) -> int | None:
    """Bytes Slurm gave this job on the node (``SLURM_MEM_PER_NODE``, or ``SLURM_MEM_PER_CPU`` times the job's CPUs on
    it, both in MB), or ``None`` outside Slurm or when it set neither. An upper bound: what is already used counts
    against it, which :func:`cgroup_headroom` sees where Slurm enforces the limit with a cgroup."""
    environ = os.environ if environ is None else environ
    per_node = _positive_int(environ.get("SLURM_MEM_PER_NODE", ""))
    if per_node is not None:
        return per_node << 20
    per_cpu = _positive_int(environ.get("SLURM_MEM_PER_CPU", ""))
    cpus = _positive_int(environ.get("SLURM_CPUS_ON_NODE", "")) or _positive_int(environ.get("SLURM_CPUS_PER_TASK", ""))
    if per_cpu is not None and cpus is not None:
        return (per_cpu * cpus) << 20
    return None


def memory_available(meminfo: str = "/proc/meminfo", *, proc_cgroup: str = "/proc/self/cgroup",
                     cgroup_root: str = "/sys/fs/cgroup", environ=None) -> int | None:
    """Bytes this process can still be given without being killed or swapping: the least of the kernel's
    ``MemAvailable``, what its cgroups still allow (:func:`cgroup_headroom`) and what Slurm allocated
    (:func:`slurm_allocation`); ``None`` where none of them can be read (not Linux), and the caller then plans as it
    did before it could ask."""
    found = [value for value in (_meminfo_available(meminfo), cgroup_headroom(proc_cgroup, cgroup_root),
                                 slurm_allocation(environ)) if value is not None]
    return min(found) if found else None


def _meminfo_available(meminfo: str) -> int | None:
    """``MemAvailable`` from *meminfo* in bytes; ``None`` where the file cannot be read or holds no such line."""
    try:
        with open(meminfo, encoding="ascii") as handle:
            for line in handle:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def worker_memory_budget(available: int | None = None, workers: int | None = None) -> int | None:
    """Bytes this worker may plan to hold: ``MEMORY_SHARE`` of the memory available, over the run's workers; ``None``
    when the available memory cannot be read."""
    available = memory_available() if available is None else available
    if available is None:
        return None
    return int(available * MEMORY_SHARE / max(1, pool_workers() if workers is None else workers))


def _pool(size: int) -> ThreadPoolExecutor:
    """The process's pool, grown to *size* threads if it is smaller (never shrunk: :func:`ordered_results` bounds how
    many of its threads one call uses)."""
    global _POOL, _POOL_SIZE
    with _POOL_LOCK:
        if _POOL is None or _POOL_SIZE < size:
            old, _POOL, _POOL_SIZE = _POOL, ThreadPoolExecutor(max_workers=size, thread_name_prefix=_POOL_PREFIX), size
            if old is not None:
                old.shutdown(wait=False)
        return _POOL


def ahead() -> ThreadPoolExecutor:
    """The process's one background thread, for work that runs beside the pool (the next timepoint's preparation)."""
    global _AHEAD
    with _POOL_LOCK:
        if _AHEAD is None:
            _AHEAD = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"{_POOL_PREFIX}-ahead")
        return _AHEAD


def _on_pool_thread() -> bool:
    return threading.current_thread().name.startswith(_POOL_PREFIX)


def ordered_results(fn: Callable, items: Iterable, threads: int) -> Iterator:
    """``fn(item)`` for each item, at most *threads* at a time on the process's pool when there is more than one item,
    yielded in the items' order as each becomes available, so a caller can report progress while later items still
    run. The first exception a call raises is raised from the iteration that reaches it, as a loop would have. When
    the iteration ends early — that exception, or the caller raising or stopping — the items not yet started are
    cancelled and the ones running are waited for, so nothing is still running once it returns. Called from one of
    the pool's own threads it runs serially, since a pool waiting on itself can deadlock."""
    items = list(items)
    if threads <= 1 or len(items) <= 1 or _on_pool_thread():
        for item in items:
            yield fn(item)
        return
    pool = _pool(threads)
    pending: deque = deque()
    rest = iter(items)
    try:
        for item in islice(rest, threads):
            pending.append(pool.submit(fn, item))
        while pending:
            result = pending.popleft().result()
            following = next(rest, _END)
            if following is not _END:
                pending.append(pool.submit(fn, following))
            yield result
    finally:
        for future in pending:
            future.cancel()
        wait(pending)


_END = object()


def ordered_map(fn: Callable, items: Iterable, threads: int) -> list:
    """``[fn(item) for item in items]`` by :func:`ordered_results`."""
    return list(ordered_results(fn, items, threads))


def serialised(segment, lock=None):
    """*segment* (a :func:`pipeline.nanowell_measure.cellpose_segmenter`, or a stand-in with the same shape) with each
    call — and each ``segment_many`` call — made under *lock* (the worker's own by default), keeping the attributes
    :func:`pipeline.nanowell_measure.segment_sites` reads."""
    lock = _SEGMENTER_LOCK if lock is None else lock

    def call(*args, **kwargs):
        with lock:
            return segment(*args, **kwargs)

    for name in ("accepts_range", "accepts_size_cap", "is_volume"):
        if hasattr(segment, name):
            setattr(call, name, getattr(segment, name))
    many = getattr(segment, "segment_many", None)
    if many is not None:
        def many_call(*args, **kwargs):
            with lock:
                return many(*args, **kwargs)
        call.segment_many = many_call
    return call


def synchronised(fn: Callable | None) -> Callable | None:
    """*fn* behind a lock of its own (a progress counter called from several threads); ``None`` stays ``None``."""
    if fn is None:
        return None
    lock = threading.Lock()

    def call(*args, **kwargs):
        with lock:
            return fn(*args, **kwargs)
    return call


# ── what a Whole volume run costs (tracker N7) ────────────────────────────────────────────────────────────────────────
#
# One function, :func:`nanowell_volume_cost`, serves the Analyze form's preflight sentence and the run's GPU limit
# (:func:`volume_gpu_cap`, read by ``nanowell_run._tile_threads_why``), so the two cannot disagree.
#
# **It is built on Cellpose's tile model (``pipeline.zstack_volume``: ``cellpose_3d_tiles`` and ``NATIVE_3D_SECONDS_PER_TILE``)
# and not on a per-plane constant.** M8 measured 32 nanowell crops of 160 px on an NVIDIA L4: 17.3 s a crop at 5 planes and
# 18.2 s a crop at 11. Those are 3.46 s and 1.65 s per crop-plane, so no one seconds-per-crop-plane figure fits both ends. The
# network tiles Cellpose runs for the crops (335 at 5 planes, 353 at 11, at anisotropy 3) reproduce both readings at 0.0516 s a
# tile, which is why the time follows the tiles and the planes only enter through them. The GPU memory is the one
# ``VOLUME_GPU_PEAK_BYTES`` states for the same engine (M8 read 1.5 GB for a batch of 32 crops at 160 px, below the 4.5 GB
# that table holds for a 2048 x 2048 field, so the figure is an upper bound for a crop batch).

@dataclass(frozen=True)
class NanowellVolumeCost:
    """What a Whole volume nanowell run costs, the totals over the record's wells and timepoints.

    *seconds* is the segmentation time (the slower end of the measured seconds a network tile takes), *gpu_bytes* the GPU
    memory one batch of *batch* crops holds and *host_bytes* the host memory Cellpose holds for one crop of the volume.
    *wells*, *tiles* (the most any well and timepoint holds), *planes*, *timepoints* and *crops* say what the figures were
    made of; *native_3d* whether Cellpose follows flows in three axes (else it stitches planes)."""
    seconds: float
    gpu_bytes: int
    host_bytes: int
    wells: int
    tiles: int
    planes: int
    timepoints: int
    crops: int
    batch: int
    native_3d: bool


def plate_pitch_diameter(plate_format: str, opts: dict | None = None) -> tuple[float, float]:
    """The format's nominal ``(pitch, diameter)`` in micrometres; a custom format's from the form's fields (*opts*)."""
    from pipeline.nanowell_run import CUSTOM_FORMAT, PLATE_FORMATS

    if plate_format == CUSTOM_FORMAT:
        return float(str(opts["nanowell_pitch_um"])), float(str(opts["nanowell_diameter_um"]))
    return PLATE_FORMATS[plate_format]


def nanowells_per_tile(tile_px: dict, pixel_um: dict, pitch_um: float) -> int:
    """How many nanowells of a hexagonal lattice of *pitch_um* a tile of *tile_px* (``{"x", "y"}``) at *pixel_um* holds when
    the array fills it: the tile's area over the area one nanowell takes (``pitch**2 * sqrt(3) / 2``), rounded up. Tiles
    overlap, so a plate's total from this is an upper bound (a nanowell on a seam is measured once)."""
    import math

    area = (int(tile_px["x"]) * float(pixel_um["x"])) * (int(tile_px["y"]) * float(pixel_um["y"]))
    return max(1, math.ceil(area / (pitch_um ** 2 * math.sqrt(3) / 2)))


def crop_side_px(diameter_um: float, pixel_um: float) -> int:
    """The side in pixels of the crop :func:`pipeline.nanowell_measure.crop_window` takes round a nanowell of *diameter_um*:
    twice ``CROP_REACH`` radii."""
    from pipeline.nanowell_measure import CROP_REACH

    return max(1, round(2 * CROP_REACH * diameter_um / 2 / pixel_um))


def _volume_args(opts: dict):
    from types import SimpleNamespace

    return SimpleNamespace(z_handling="volume", z_range_index=opts.get("z_range_index"), z_step_every=opts.get("z_step_every"),
                           segmentation_method=str(opts.get("segmentation_method") or "cellpose"),
                           z_volume_method=opts.get("z_volume_method") or None, z_step_um=opts.get("z_step_um"),
                           pixel_size_um=opts.get("pixel_size_um"))


def volume_gpu_key(native_3d: bool) -> str:
    """The ``VOLUME_GPU_PEAK_BYTES`` entry of a Whole volume nanowell run: native 3-D Cellpose or its plane stitching."""
    return "cellpose_3d" if native_3d else "cellpose_stitched"


def native_3d(plan) -> bool:
    """Whether a Whole volume *plan* has Cellpose follow flows in three axes: the plan's method is ``3d`` and it has an
    anisotropy to work with. The one test the cost and the run's GPU limit share."""
    return plan.volume_method == "3d" and plan.scale.anisotropy is not None


def volume_gpu_cap(native: bool, gpu_free=None) -> int | None:
    """How many batches of crops the visible GPUs hold at once (:func:`pipeline.parallelism.gpu_worker_cap` of this run's key),
    ``None`` when no GPU was read. *gpu_free* is each GPU's free bytes; ``None`` reads them (``nvidia-smi``: off the
    interface thread only)."""
    from pipeline.parallelism import gpu_worker_cap, visible_gpu_free_bytes

    return gpu_worker_cap(volume_gpu_key(native), visible_gpu_free_bytes() if gpu_free is None else gpu_free)


def nanowell_volume_cost(record: dict, opts: dict, *, planes: int) -> NanowellVolumeCost | None:
    """What segmenting *record*'s nanowells in a Whole volume run of *planes* planes costs under the form's *opts*, or ``None``
    when the record does not say enough (no tile sizes, no pixel size, no format). Reads no image.

    The unit of work is a crop (:func:`crop_side_px` square, ``planes`` deep), ``CROP_BATCH`` of them to a segmenter call; a
    well and timepoint holds its tiles times :func:`nanowells_per_tile` of them. Native 3-D Cellpose takes the slower of
    ``NATIVE_3D_SECONDS_PER_TILE`` for each of ``cellpose_3d_tiles`` network tiles; plane stitching (no Z step to work an
    anisotropy from, or asked for) takes the slower of ``STITCHED_SECONDS_PER_MEGAPIXEL_PLANE`` for each megapixel of plane.
    The method and anisotropy are the run's own (``plan_volume``)."""
    from pipeline.nanowell_measure import CROP_BATCH
    from pipeline.zstack_volume import (
        NATIVE_3D_SECONDS_PER_TILE, STITCHED_SECONDS_PER_MEGAPIXEL_PLANE, VOLUME_GPU_PEAK_BYTES, cellpose_3d_tiles,
        cellpose_extra_bytes, plan_volume)

    plate_format = str(opts.get("nanowell_format") or "")
    try:
        pitch, diameter = plate_pitch_diameter(plate_format, opts)
        cell_um = float(str(opts.get("nanowell_cell_diameter_um") or 15.0))
    except (KeyError, ValueError):
        return None
    per_group: dict[tuple, int] = {}
    crops = 0
    for tile in record.get("tiles") or ():
        per_group[(tile["well"], tile["timepoint"])] = per_group.get((tile["well"], tile["timepoint"]), 0) + 1
    side = 0
    pixel = 0.0
    for (well, tp), tiles in per_group.items():
        meta = (record.get("timepoints") or {}).get(tp) or {}
        try:
            crops += tiles * nanowells_per_tile(meta["tile_size_px"], meta["pixel_size_um"], pitch)
            side = max(side, crop_side_px(diameter, float(meta["pixel_size_um"]["x"])))
            pixel = float(meta["pixel_size_um"]["x"])
        except (KeyError, TypeError, ValueError):
            return None
    if not per_group or not crops or planes < 1:
        return None
    resize = str(opts.get("nanowell_resize") or "cell").strip() != "none"
    cell_px = cell_um / pixel if resize else 0.0
    plan = plan_volume(_volume_args(opts), record, depth=None)
    anisotropy = plan.scale.anisotropy
    native = native_3d(plan)
    if native:
        seconds_per_crop = NATIVE_3D_SECONDS_PER_TILE[1] * cellpose_3d_tiles(planes, side, side, anisotropy, cell_px)
        host = cellpose_extra_bytes("cellpose_3d", planes, side, side, anisotropy, cell_px)
    else:
        seconds_per_crop = STITCHED_SECONDS_PER_MEGAPIXEL_PLANE[1] * planes * side * side / 1e6
        host = 0
    return NanowellVolumeCost(
        seconds=seconds_per_crop * crops, gpu_bytes=VOLUME_GPU_PEAK_BYTES[volume_gpu_key(native)], host_bytes=host,
        wells=len({well for well, _tp in per_group}), tiles=max(per_group.values()), planes=planes,
        timepoints=len({tp for _well, tp in per_group}), crops=crops, batch=CROP_BATCH, native_3d=native)
