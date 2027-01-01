"""How many worker processes a run uses, how many CPU threads each gets, and
whether Cellpose has a GPU to use.

Extracted from ``process_microscopy.main`` so the run's parallelism is one
decision with one home, testable without starting a run.

**CPU (StarDist and the rest of the per-field work).** StarDist inference has
its sweet spot at about 4 threads on modern x86 — L3 bandwidth saturates past
that for typical microscopy frames — so the default is ``available // 4``
workers of 4 threads each, every core owned by exactly one worker. One core is
reserved for the main process (orchestration, CSV writing, pool management);
without it the workers saturate every core and the OS time-slices the main
process in. On macOS StarDist runs on the Metal GPU, so the worker *count*
scales with cores on a small per-worker budget instead.

**Cellpose and the GPU.** Cellpose runs in Torch, independently of
TensorFlow, so the pipeline's "hide the GPU from TF" policy never applied to
it — but the model was built CPU-only, so a node with a GPU still segmented on
CPU at tens of seconds per field. :func:`pipeline.cellpose._cellpose_device`
now puts each worker's model on a CUDA device when Torch can see one. This
module decides how many workers share the GPUs: every worker holds its own CUDA
context and model, so letting the CPU formula's worker count (often a dozen or
more on a compute node) all land on one GPU wastes its memory and serialises on
it. :data:`CELLPOSE_WORKERS_PER_GPU` per visible GPU is the cap — two, so one
worker's CPU-side work (correction, quantification, writing) overlaps the
other's inference — and the cores freed by the cap go to each worker's thread
budget. ``--workers`` still wins.

The GPU count is read **without importing Torch** in the main process: from
``CUDA_VISIBLE_DEVICES`` when it is set (Slurm sets it for a ``--gres=gpu``
allocation), otherwise from ``nvidia-smi -L``. It is a planning estimate; the
device each worker actually loaded on is what the workers log.

``--cpu_only`` does **not** reach Cellpose. It has always been StarDist's
switch (its help says so), and a remote host's ``cpu_only`` is written by the
bootstrap from whether TensorFlow saw a GPU on the *login* node — false on most
clusters, whose GPUs are on the compute nodes — so honouring it here would keep
Cellpose off exactly the GPU node a ``--gres=gpu`` launcher asked for. A
Cellpose run that should not touch a GPU should not request one.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import os
import subprocess
import sys
from dataclasses import dataclass

from pipeline.slurm_node import node_specs_line
from util.bounded_run import run_bounded

#: The segmentation methods that run Cellpose (mirrors ``_CELLPOSE_METHODS`` in
#: ``process_microscopy``, restated so this module imports nothing from it).
CELLPOSE_METHODS = ("cellpose", "cellpose_labelfree")

#: Workers allowed per visible GPU when Cellpose runs on it.
CELLPOSE_WORKERS_PER_GPU = 2

#: The environment variable the run sets, before its worker pool spawns, to the number of workers that share each
#: GPU (``ParallelPlan.gpu_sharers``). A worker sizes its Cellpose network batch to its share of the GPU's memory
#: (``pipeline.cellpose._network_batch``); it cannot count the other workers itself.
GPU_SHARERS_ENV = "ALLWELL_CELLPOSE_WORKERS_PER_DEVICE"


@dataclass(frozen=True)
class ParallelPlan:
    cpu_count: int
    available: int
    tf_threads: int
    workers: int
    threads_per_worker: int
    workers_override: bool
    device_str: str
    #: One line saying where Cellpose will run and why; empty for other methods.
    cellpose_note: str = ""
    #: Workers sharing each GPU when Cellpose runs on one (workers spread over the GPUs, rounded up); 0 otherwise.
    gpu_sharers: int = 0


def visible_gpu_count() -> int:
    """NVIDIA GPUs this process may use, without importing Torch.

    ``CUDA_VISIBLE_DEVICES`` is authoritative when set: Slurm sets it to the
    allocated devices, and an empty value, ``-1`` or ``NoDevFiles`` means none.
    Unset, ``nvidia-smi -L`` is asked; a host without the tool or a driver has
    no GPU this run can use.
    """
    env = os.environ.get("CUDA_VISIBLE_DEVICES")
    if env is not None:
        ids = [d.strip() for d in env.split(",") if d.strip()]
        if not ids or ids[0] in ("-1", "NoDevFiles"):
            return 0
        return len(ids)
    try:
        # Explicit UTF-8: the pipeline cannot import services.subprocess_text,
        # and a GPU name must not be decoded with a Windows code page.
        out = run_bounded(["nvidia-smi", "-L"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace",
                             timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return 0
    if out.returncode != 0:
        return 0
    return sum(1 for line in out.stdout.splitlines() if line.startswith("GPU "))


def visible_gpu_free_bytes() -> list[int]:
    """The free memory in bytes of each NVIDIA GPU this process may use, without importing Torch; ``[]`` when there is none
    or it cannot be read.

    ``nvidia-smi --query-gpu=memory.free`` is asked, for the devices ``CUDA_VISIBLE_DEVICES`` names when it is set (an
    empty value, ``-1`` or ``NoDevFiles`` means none). Torch's ``cuda.mem_get_info`` would answer the same, but this runs in
    the main process, which keeps Torch out (the module's header)."""
    ask = ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"]
    env = os.environ.get("CUDA_VISIBLE_DEVICES")
    if env is not None:
        ids = [d.strip() for d in env.split(",") if d.strip()]
        if not ids or ids[0] in ("-1", "NoDevFiles"):
            return []
        ask += ["-i", ",".join(ids)]
    try:
        out = run_bounded(ask, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    if out.returncode != 0:
        return []
    free: list[int] = []
    for line in out.stdout.splitlines():
        try:
            free.append(int(float(line.strip()) * 2**20))     # reported in MiB
        except ValueError:
            continue
    return free


def _cpu_count() -> int:
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return mp.cpu_count()


def _cellpose_plan(method: str, workers: int, available: int,
                   workers_override: bool, n_gpu: int | None = None) -> tuple[int, int | None, str]:
    """``(workers, threads_per_worker or None, note)`` for a Cellpose run. *n_gpu* is the GPU count when the caller has it."""
    if method not in CELLPOSE_METHODS:
        return workers, None, ""
    n_gpu = visible_gpu_count() if n_gpu is None else n_gpu
    if n_gpu == 0:
        visible = os.environ.get("CUDA_VISIBLE_DEVICES")
        why = (f"CUDA_VISIBLE_DEVICES={visible!r}" if visible is not None
               else "nvidia-smi reports no GPU")
        return workers, None, f"CPU — no GPU visible on this node ({why})"
    cap = n_gpu * CELLPOSE_WORKERS_PER_GPU
    if workers_override or workers <= cap:
        return workers, None, (
            f"GPU — {n_gpu} visible, {workers} worker(s) share it; each worker "
            f"logs the device its model loaded on")
    return cap, max(1, available // cap), (
        f"GPU — {n_gpu} visible; workers capped at {cap} "
        f"({CELLPOSE_WORKERS_PER_GPU} per GPU) so they do not all hold a CUDA "
        f"context on one device; each worker logs the device its model loaded on")


def expected_workers(cpu_count: int, n_gpu: int, method: str, *, workers: int = 0, tf_threads: int = 0) -> int:
    """How many workers :func:`plan_parallelism` will start on a Linux node with *cpu_count* CPUs and *n_gpu* visible
    GPUs, for a run asking for *workers* / *tf_threads* (``0`` = the default) — worked out before the run, by the app,
    which has neither the node nor its ``args``.

    The same arithmetic as :func:`plan_parallelism` and :func:`_cellpose_plan` (one core kept back, ``tf_threads``
    threads a worker, an explicit ``--workers`` clamped to the core budget, Cellpose capped at
    :data:`CELLPOSE_WORKERS_PER_GPU` a GPU unless ``--workers`` was given);
    ``tests/test_batch_size_follows_the_workers.py`` holds the two to the same answer. The remote batch size uses it
    when the Analyze tab's Batch size is 0 (``services.remote_batch_auto``)."""
    available = max(1, cpu_count - 1)
    threads = min(tf_threads, available) if tf_threads > 0 else min(4, available)
    count = max(1, available // threads)
    override = workers > 0
    if override:
        count = max(1, min(workers, available))
    if method in CELLPOSE_METHODS and n_gpu > 0 and not override:
        count = min(count, n_gpu * CELLPOSE_WORKERS_PER_GPU)
    return count


def slurm_cpu_shortfall(cpu_count: int, *, node_cpus: int | None = None,
                        env: dict | None = None) -> str:
    """A warning when a Slurm job was given one or two of a bigger node's CPUs.

    A scheduler command with no CPU request (no ``--cpus-per-task``) gets
    Slurm's minimum, one core — one or two CPUs — however large the node, and
    the worker pool is sized from the CPUs the job has, so such a run quietly
    used one worker on a 16-core node and clamped ``--workers 6`` to one. The
    run log is the only place the user sees the job from the inside, so it says
    what happened and what to add. Returns "" outside Slurm, when the job has
    more than two CPUs, or when the node has no more to give.
    """
    env = os.environ if env is None else env
    if not env.get("SLURM_JOB_ID"):
        return ""
    node = node_cpus if node_cpus is not None else (os.cpu_count() or cpu_count)
    if cpu_count > 2 or node <= cpu_count:
        return ""
    asked = str(env.get("SLURM_CPUS_PER_TASK") or "").strip()
    why = (f"the scheduler command asks for --cpus-per-task={asked}" if asked
           else "the scheduler command asks for no CPUs, so Slurm gave the job its "
                "minimum")
    return (f"Slurm gave this job {cpu_count} of the node's {node} CPUs — {why}. "
            f"The run has one worker, and --workers cannot raise that. Add "
            f"--cpus-per-task=<number of cores> to the scheduler command in the "
            f"remote's settings (up to {node} on this node).")


def plan_parallelism(args, log: logging.Logger, *, n_gpu: int | None = None) -> ParallelPlan:
    """The run's worker count, threads per worker and device notes, from *args*. *n_gpu* is the visible GPU count when the caller
    already has it (the form, which must not run ``nvidia-smi`` on the interface thread); ``None`` reads it."""
    cpu_count = _cpu_count()
    available = max(1, cpu_count - 1)
    shortfall = slurm_cpu_shortfall(cpu_count)
    if shortfall:
        log.warning("%s", shortfall)
    # What the node is, for the app's Slurm-job indicator ("" outside Slurm).
    specs = node_specs_line()
    if specs:
        log.info("%s", specs)
    # Pinning applies whenever workers share cores, --cpu_only or not: an
    # unpinned TF worker takes every core and the workers contend. The default
    # is clamped to the core budget so a 2-core host does not run 4 threads on
    # its one spare core.
    tf_threads = (min(args.tf_threads, available) if args.tf_threads > 0
                  else min(4, available))
    workers = max(1, available // tf_threads)
    on_mac = sys.platform == "darwin"
    if on_mac and not args.cpu_only:
        tf_threads = min(args.tf_threads, available) if args.tf_threads > 0 else 2
        workers = max(2, available // tf_threads)

    workers_override = args.workers > 0
    if workers_override:
        workers = max(1, min(args.workers, available))
        if workers != args.workers:
            log.warning(
                "Requested --workers=%d exceeds available CPU budget (%d); using %d.",
                args.workers, available, workers)

    workers, threads, note = _cellpose_plan(
        str(args.segmentation_method or ""),
        workers, available, workers_override, n_gpu)
    if threads is not None:
        tf_threads = threads
    method = str(args.segmentation_method or "")
    n_gpu = (visible_gpu_count() if n_gpu is None else n_gpu) if method in CELLPOSE_METHODS else 0
    sharers = -(-workers // n_gpu) if n_gpu else 0

    if method in CELLPOSE_METHODS:
        # The lines below are TensorFlow's, for StarDist, which a Cellpose run never loads: its device is the
        # Cellpose line's, and --cpu_only (StarDist's switch) does not keep it off a GPU.
        device_str = "Cellpose — the GPU when one is visible (see the Cellpose line)" + (
            "; --cpu_only is StarDist's and does not apply" if args.cpu_only else "")
    elif args.cpu_only:
        device_str = "CPU only (--cpu_only)"
    elif on_mac:
        device_str = "Metal GPU (macOS) if tensorflow-metal installed, else CPU"
    else:
        device_str = "CPU only (non-macOS)"
    return ParallelPlan(cpu_count, available, tf_threads, workers, tf_threads,
                        workers_override, device_str, note, sharers)


def host_worker_cap(bytes_per_group: int, available: int | None = None, peak_key: str = "linked",
                    extra_bytes: int = 0) -> int | None:
    """How many wells the host's memory holds, or ``None`` when it cannot be read.

    A worker holds one field group's stacks and the corrected, segmented and linked copies made from them, which is
    ``pipeline.zstack_volume.VOLUME_PEAK_FACTOR[peak_key]`` times the bytes of the stacks it read (*bytes_per_group*), plus
    *extra_bytes* (Cellpose's resampled 3-D volume, ``pipeline.zstack_volume.cellpose_extra_bytes``). The workers share
    ``nanowell_parallel.MEMORY_SHARE`` of what is available (:func:`pipeline.nanowell_parallel.memory_available`, or *available*
    when given), the rest being the main process's and the operating system's. At least one well always runs."""
    # cycle: parallelism -> nanowell_parallel -> parallelism
    from pipeline.nanowell_parallel import MEMORY_SHARE, memory_available
    # heavy: would load numpy
    from pipeline.zstack_volume import VOLUME_PEAK_FACTOR

    available = memory_available() if available is None else available
    if available is None:
        return None
    return max(1, int(available * MEMORY_SHARE // max(1.0, bytes_per_group * VOLUME_PEAK_FACTOR[peak_key] + extra_bytes)))


def gpu_worker_cap(peak_key: str, gpu_free) -> int | None:
    """How many wells the GPUs hold for a key that uses one, or ``None`` for a key that does not or when no GPU was read.

    The workers are spread round-robin over the visible GPUs (``pipeline.cellpose._cellpose_device``), so the busiest GPU is the
    one with the least free memory: ``len(gpu_free) x floor(smallest free memory / the key's GPU peak)``, never below one."""
    # heavy: would load numpy
    from pipeline.zstack_volume import VOLUME_GPU_PEAK_BYTES

    peak = VOLUME_GPU_PEAK_BYTES.get(peak_key)
    free = list(gpu_free or ())
    if not peak or not free:
        return None
    return max(1, len(free) * int(min(free) // peak))


def volume_worker_cap(bytes_per_group: int | None, available: int | None = None, peak_key: str = "linked",
                      gpu_free=None, extra_bytes: int = 0) -> int | None:
    """How many wells a whole-volume run can process at once without running the host out of memory, or ``None`` when the
    memory cannot be read (the plan is then left as it was).

    The host's cap (:func:`host_worker_cap`), and for a key that holds GPU memory too (``VOLUME_GPU_PEAK_BYTES``: Cellpose) the GPUs'
    (:func:`gpu_worker_cap`): the smaller of the two. *gpu_free* is each GPU's free bytes; ``None`` reads them with
    :func:`visible_gpu_free_bytes`, which runs ``nvidia-smi`` and so is for a caller off the interface thread (the form passes
    what its input scan read). With none read the GPU sets no cap and the host's stands. One cap, used by the run and by the form's
    preflight, so the two cannot disagree."""
    # heavy: would load numpy
    from pipeline.zstack_volume import VOLUME_GPU_PEAK_BYTES

    host = None if bytes_per_group is None else host_worker_cap(bytes_per_group, available, peak_key, extra_bytes)
    if peak_key not in VOLUME_GPU_PEAK_BYTES:
        return host
    gpu = gpu_worker_cap(peak_key, visible_gpu_free_bytes() if gpu_free is None else gpu_free)
    caps = [c for c in (host, gpu) if c is not None]
    return min(caps) if caps else None


def export_gpu_sharers(plan: ParallelPlan, environ=None) -> None:
    """Tell the workers about to spawn how many share each GPU (``GPU_SHARERS_ENV``) and how many there are in all
    (``nanowell_parallel.POOL_WORKERS_ENV``, so each plans on its share of the node's memory), since spawned processes
    inherit the environment; a plan with no GPU removes any GPU count an earlier run in this process left."""
    # cycle: parallelism -> nanowell_parallel -> parallelism
    from pipeline.nanowell_parallel import POOL_WORKERS_ENV

    environ = os.environ if environ is None else environ
    environ[POOL_WORKERS_ENV] = str(max(1, int(plan.workers)))
    if plan.gpu_sharers:
        environ[GPU_SHARERS_ENV] = str(plan.gpu_sharers)
    else:
        environ.pop(GPU_SHARERS_ENV, None)
