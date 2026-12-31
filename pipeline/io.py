"""The pipeline's file IO: atomic output writers, and the one image reader.

Extracted from ``process_microscopy.py`` so the "write outputs to disk" helpers
live in one cohesive, Qt-free module: atomic image/text writes (tmp → fsync →
rename, so an interrupted worker never leaves partial bytes a later zip-up step
would pack into a corrupt archive), the per-well CSV writers, the completeness
check, the boundary overlay, and the scratch-base + staging-directory lifecycle
(``scratch_base_for`` / ``remove_directory`` / the stale sweeps / the staging
commit) that decides *which volume* all of that lands on.
Every caller imports these names from here; ``process_microscopy`` imports the
ones it calls, and re-exports none of them.

``load_2d_gray`` is the one reader here, and it is here rather than in a module
of its own because it is the counterpart of the writers beside it: every frame
the pipeline measures comes through it, so a second spelling of "open a TIFF as
2-D float32" is the kind of drift this file exists to prevent. The Playground
imports it from here too, which is what makes an interactive preview read a
frame exactly as a batch run does.

Depends only on numpy + tifffile/imageio/scikit-image + stdlib — no
``process_microscopy`` internals — so there is no import cycle.
"""

from __future__ import annotations

import contextlib
import errno
import io
import logging
import os
import shutil
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from util.well_token import safe_well

import numpy as np
from tifffile import imwrite

# imageio and scikit-image are imported where they are used, not here: this module is imported when the app
# launches, and their ~90 compiled extensions are each a DLL load that Windows scans on every launch
# (tests/test_launch_loads_no_analysis_library.py).

from util.aw_safe import swallow, swallowed
from util.retry_io import retry_io
from util.state_dir import (
    SCRATCH_DIR_ENV, SCRATCH_FALLBACK_ENV, default_scratch_dir, default_scratch_label, on_the_desktop,
)
from util.image_exts import GROUP_IMAGE_EXTS
from util.zip_write import atomic_zip, fsync_path, staging_path

# The colour-or-stack rule lives with the rest of the Z-stack code; first_2d_plane applies it, and callers
# have always imported both names from here.
from pipeline.zstack import (  # noqa: F401
    ColourImageError,
    ZSpec,
    best_focus_index,
    colour_or_stack,
    middle_plane,
    open_stack,
    plane_number,
    read_page0_2d,
    reduce_stack,
)
from pipeline import field_quality as _field_quality
from pipeline.run_report import note_page0_read

# Disk-capacity accounting (what the run needs, what is left, and how to say so
# when a volume fills anyway) lives in its own Qt-free module. The preflight
# names are re-exported because ``process_microscopy`` and the tests reach for
# them through this module's public surface.
from pipeline.capacity import (  # noqa: F401
    OutputCapacityMonitor,
    enospc_message,
    estimate_group_scratch_bytes,
    free_bytes as _free_bytes,
    preflight_scratch_for_run,
    preflight_scratch_space,
)

# Log under the pipeline logger name so worker-log output is unchanged.
log = logging.getLogger("process_microscopy")


# The default scratch location is ``scratch`` in the app's own folder
# (``util.state_dir.default_scratch_dir``): ``%LOCALAPPDATA%\\allwell\\scratch``
# on Windows, ``~/.allwell/scratch`` on macOS and Linux — and on a remote host,
# which keeps ``~/.allwell/scratch`` whatever the platform rules say (no desktop mark).
# Deliberately a dedicated subdirectory: ``_sweep_stale_scratch_dirs`` globs
# ``_tmp_extract_*`` / ``_tmp_images_*`` under the scratch base and *deletes*
# what it finds, so pointing the base at a directory the user also keeps their
# own files in would be destructive. Everything below it is transient per-run
# working state (it is NOT a cache — deleting it mid-run discards the per-FOV
# checkpoints a restart resumes from).


def first_2d_plane(img: np.ndarray, name: object = "", *, axes: str | None = None) -> np.ndarray:
    """The one 2-D plane the pipeline measures from whatever a reader returned.

    A multi-page stack ``(Z, H, W)`` gives its first page. An image with a
    trailing colour axis ``(H, W, 3)`` or ``(H, W, 4)`` is a different thing —
    taking index 0 of it yields the image's first *row*, a ``(W, 3)`` strip that
    every later step then treats as a frame. So it is recognised and handled:

    * all colour planes equal (a grey image a program exported as RGB, the usual
      way one arrives) — that plane, which is exactly the grey image; an alpha
      plane is ignored;
    * planes that differ — :class:`ColourImageError`. There is no one grey value
      of a coloured pixel (luminance weights, the brightest plane and the sum
      each give a different intensity), so the run stops on that frame and the
      error names it, instead of measuring a number nobody chose.

    A trailing axis counts as colour only when the other two are both longer
    than 4, which keeps a ``(3, H, W)`` stack — and a degenerate 3-pixel-wide
    one — on the stack rule.

    With ``axes`` (the file's series axes, see :func:`colour_or_stack`) the
    metadata decides instead: a planar-RGB page (``SYX``) is colour even though
    its shape is ``(3, H, W)``, and a ``(3, H, W)`` array of ``ZYX`` is a stack.
    """
    if axes is not None:
        kind, arr = colour_or_stack(img, axes)
        if kind == "plane":
            return arr
        if kind == "stack":
            return arr[0]
    else:
        arr = np.asarray(img)
        while arr.ndim > 3:
            arr = arr[0]
    if arr.ndim == 3 and arr.shape[-1] in (3, 4) and (axes is not None or min(arr.shape[:2]) > 4):
        first = arr[..., 0]
        if all(np.array_equal(first, arr[..., c]) for c in range(1, min(3, arr.shape[-1]))):
            return first
        raise ColourImageError(
            f"{name or 'an input image'} is a color image "
            f"({arr.shape[1]} x {arr.shape[0]}, {arr.shape[-1]} planes that differ). "
            "The pipeline measures one grey plane per channel; export each "
            "channel as its own greyscale image."
        )
    while arr.ndim > 2:
        arr = arr[0]
    return arr


def load_2d_gray(path: Path) -> np.ndarray:
    """Load a TIFF (or other format) as a 2-D float32 array."""
    return load_2d_gray_with_ceiling(path)[0]


def load_2d_gray_with_ceiling(path) -> tuple[np.ndarray, float | None]:
    """:func:`load_2d_gray`, plus the sensor maximum the file was stored at.

    The array is identical — this calls the same reader and the same cast, and
    :func:`load_2d_gray` is now a wrapper over this, so the two cannot drift.
    What it adds is the number the cast destroys.

    **Saturation is only knowable before the array becomes float.** A camera
    writes integers with a hard ceiling (4095, 65535); the unconditional
    ``float32`` cast above erases it, and "at the maximum" then means "at
    3.4e38", which is identically zero for every field of every plate, for
    ever — a number stored where nothing was measured. So the ceiling comes
    back with the array and the caller passes it to
    :func:`pipeline.field_quality.saturated_fraction`.

    ``None`` for a float source, where there genuinely is no sensor ceiling to
    report, and ``None`` is how that subsystem spells "nobody could say".

    Comparing the float32 array against the *integer* ceiling is exact for the
    dtypes a microscope actually writes: float32 carries 24 bits of mantissa,
    so every ``uint8`` and ``uint16`` value round-trips. It would not be exact
    for ``uint32`` or ``int64``, which no camera emits here; those are still
    reported, and a value one ULP below the ceiling would read as saturated.
    """
    # A path, or an open binary file — a zip-mode well hands over a member it
    # read from the archive in place (pipeline.zip_members). Opened and decoded by the shared reader, one page:
    # the series axes say plane, colour or stack, and a missing codec is named as an install problem there (E0).
    img, ceiling, _depth = _load_page0(path)
    return img, ceiling


def _load_page0(path) -> tuple[np.ndarray, float | None, int]:
    """:func:`load_2d_gray_with_ceiling`'s body, which also says how many planes the member held."""
    name = getattr(path, "name", path)
    with open_stack(path if hasattr(path, "read") else str(path)) as stack:
        depth, kind = stack.depth, stack.kind
        img = read_page0_2d(stack, name)   # colour: equal planes, or ColourImageError
    if kind == "stack":
        # No Z handling is asked of this reader: it measures plane 0. Say so (H2).
        note_page0_read(Path(str(name)).name, int(depth))
    ceiling: float | None = None
    dt = np.asarray(img).dtype
    if np.issubdtype(dt, np.integer):
        ceiling = float(np.iinfo(dt).max)
    elif np.issubdtype(dt, np.bool_):
        ceiling = 1.0
    return img.astype(np.float32), ceiling, int(depth)


class PlaneRequestError(ValueError):
    """The Z handling asks for a plane or range the member does not have (the message names the member)."""


@dataclass(frozen=True)
class ReducedFrame:
    """One input frame after the run's Z handling: the image, and what is only knowable while the planes are still apart.

    ``plane_index`` is the plane the frame *is* (0-based, its **acquisition** index, which on a member that kept only some
    planes is not its page; ``kept`` is the acquisition index of each page of the member, ``None`` when it holds every
    plane) when the handling names one (``plane``, ``best_focus``, or a
    phase channel's own best plane) and ``None`` for a projection or when no handling is asked; ``planes_total`` is
    the member's depth (1 for a 2-D member); ``sat_frac_planes`` is the fraction of pixels at the sensor ceiling:
    for a maximum projection that of the projection itself (the union of the planes' saturated pixels), for every other
    handling the largest per-plane fraction over the planes considered; ``None`` when no handling is asked or the type
    has no ceiling.
    """

    image: np.ndarray
    ceiling: float | None
    sat_frac_planes: float | None
    plane_index: int | None
    planes_total: int
    kept: tuple[int, ...] | None = None


def _ceiling_of(dtype) -> float | None:
    dt = np.dtype(dtype)
    if np.issubdtype(dt, np.integer):
        return float(np.iinfo(dt).max)
    if np.issubdtype(dt, np.bool_):
        return 1.0
    return None


def member_label(source, name: object = "") -> object:
    """What to call an input member in a refusal: *name*, else the source's own name, else its path, else "an input image"."""
    return name or getattr(source, "name", None) or (source if isinstance(source, (str, Path)) else "an input image")


def considered_pages(st, z_spec, label) -> tuple:
    """``(spec, held, depth, planes, pages)`` of an opened stack *st* under *z_spec*: the spec with the member's own record
    of the acquisition planes its pages hold (the one that describes it), those planes (:meth:`ZSpec.held`), the member's
    depth, the acquisition indices the spec considers, and the page of each. A plane or range the member does not hold is
    refused as :class:`PlaneRequestError` naming *label*. The one place a run turns a ``ZSpec`` and a member into pages,
    shared by the 2-D reduction (:func:`load_2d_reduced`) and the whole-volume load (``pipeline.zstack_volume``)."""
    depth = st.depth
    try:
        own = st.plane_indices
    except ValueError as exc:
        raise PlaneRequestError(f"{Path(str(label)).name}: {exc}") from exc
    spec = z_spec if own is None else z_spec.with_kept(own)
    held = spec.held(depth)
    handling = getattr(z_spec, "handling", None)
    try:
        if depth == 1:
            if handling == "plane":
                spec.planes(1)
            planes = [held[0]]
        else:
            planes = spec.planes(depth)
    except ValueError as exc:
        raise PlaneRequestError(f"{Path(str(label)).name}: {exc}") from exc
    if not planes:
        raise PlaneRequestError(f"{Path(str(label)).name}: no planes are left to measure.")
    pages = [0] if depth == 1 else [held.index(i) for i in planes]
    return spec, held, depth, planes, pages


def considered_stack(st, z_spec, label) -> tuple:
    """``(stack, depth, planes, pages)`` of an opened stack *st* under *z_spec*: the considered planes
    (:func:`considered_pages`) as one ``ZYX`` float32 array, with the member's depth, the acquisition index of each plane and
    the stored page of each. The one place a whole-volume read turns a ``ZSpec`` into pixels, shared by
    ``pipeline.zstack_volume.load_volume`` (a field group) and ``pipeline.nanowell_tiles.TileReads.volume_stack`` (a tile)."""
    _, _, depth, planes, pages = considered_pages(st, z_spec, label)
    return np.stack([st.plane(i) for i in pages]).astype(np.float32), depth, planes, pages


def largest_saturation(st, pages) -> tuple[float | None, float | None]:
    """``(ceiling, sat)``: the integer ceiling of the stack's type (``None`` for a float) and the largest fraction of any one
    of *pages* at that ceiling, read plane by plane (the mean of a clipped and an unclipped plane is not at the ceiling, so
    averaging would read as unsaturated). ``sat`` is ``None`` when the type has no ceiling."""
    ceiling = None
    sat: float | None = None
    for i in pages:
        plane = st.plane(i)
        if ceiling is None:
            ceiling = _ceiling_of(plane.dtype)
        frac = _field_quality.saturated_fraction(plane, dtype_max=ceiling)
        if frac is not None:
            sat = frac if sat is None else max(sat, frac)
    return ceiling, sat


def load_2d_reduced(source, z_spec, *, phase: bool = False, focus_index: int | None = None,
                    name: object = "", blank: bool = False) -> ReducedFrame:
    """Load one input member as the single 2-D frame the run measures, reducing a stack as ``z_spec`` asks.

    With no handling (``z_spec`` is ``None`` or its handling is ``None``) this is exactly
    :func:`load_2d_gray_with_ceiling`: page 0, byte for byte.

    With a handling the member is opened as a stack and its considered planes (``z_spec.planes(depth)``) are reduced
    by :func:`pipeline.zstack.reduce_stack`. A 2-D member comes back as it is under every handling, except that
    ``plane`` naming a plane past the stack fails; a range or plane past a stack's depth raises :class:`ValueError`
    naming the member and the planes in plane *numbers*, so the field group fails loudly instead of measuring something
    else.

    * ``phase=True`` (a phase or brightfield channel) takes its own best-focus plane under ``max``, ``mean`` and
      ``best_focus`` (a projection of brightfield is not an image anyone reads), and the named plane under ``plane``.
    * ``focus_index`` is the plane (acquisition index) chosen on the segmentation channel, which every other channel follows under
      ``best_focus``; when none is given the plane is chosen on this stack.
    * ``volume`` (a whole-volume run) keeps every plane and has no single frame, so it raises :class:`ValueError` here.
      The one caller that needs a frame under it, an empty-well or BaSiC sample, reads it through
      ``pipeline.empty_well._load_image_source``, which reads it as ``mean`` (a phase channel's own best-focus plane).
    * ``blank=True`` is an empty-well frame: it has no nuclei to be sharp on, so under ``best_focus`` it takes the
      middle of the considered planes (the upper middle when their number is even) instead of a sharpest one.

    ``sat_frac_planes`` is measured on each considered plane before the reduction (the largest fraction), because the mean
    of a clipped and an unclipped plane is not at the ceiling and would read as unsaturated; under ``max`` it is the
    fraction of the projection, because a maximum is at the ceiling exactly where some plane is.
    """
    handling = getattr(z_spec, "handling", None)
    if handling is None:
        img, ceiling, depth = _load_page0(source)
        return ReducedFrame(img, ceiling, None, None, depth)
    if handling == "volume":
        raise ValueError("A whole-volume run keeps every plane, so it has no single 2-D frame to load; "
                         "an empty-well or BaSiC frame is reduced by pipeline.empty_well._load_image_source.")
    label = member_label(source, name)
    with open_stack(source if hasattr(source, "read") or isinstance(source, (bytes, bytearray)) else str(source)) as st:
        if st.kind == "colour":
            if handling == "plane":
                try:
                    z_spec.planes(1)
                except ValueError as exc:
                    raise PlaneRequestError(f"{Path(str(label)).name}: {exc}") from exc
            plane0 = read_page0_2d(st, label)
            return ReducedFrame(plane0.astype(np.float32), _ceiling_of(plane0.dtype), None,
                                0 if handling == "plane" else None, 1)
        spec, held, depth, planes, pages = considered_pages(st, z_spec, label)
        ceiling, sat = largest_saturation(st, pages)
        chosen: int | None = None
        if depth > 1 and handling in ("max", "mean", "best_focus") and (phase or handling == "best_focus"):
            if phase or focus_index is None:
                chosen = middle_plane(planes) if blank and not phase else held[best_focus_index(st, pages)]
            else:
                chosen = focus_index
            spec = replace(spec, handling="best_focus")
        elif handling == "plane":
            chosen = z_spec.plane_index if depth > 1 else held[0]
        try:
            image = reduce_stack(st, spec, focus_index=chosen)
        except ValueError as exc:
            raise PlaneRequestError(f"{Path(str(label)).name}: {exc}") from exc
    if spec.handling == "max":
        # A maximum is at the ceiling wherever *any* considered plane is, so what it reports is the saturated pixels of
        # the projection itself (the union across planes): the same number a plate max-projected at import reports.
        sat = _field_quality.saturated_fraction(image, dtype_max=ceiling)
    return ReducedFrame(np.asarray(image).astype(np.float32), ceiling, sat, chosen, depth,
                        spec.kept if spec.kept is not None and len(spec.kept) == depth else None)


def default_scratch_base() -> Path | None:
    """``scratch`` in the app's folder, created on demand, or None if unusable.

    ``%LOCALAPPDATA%\\allwell\\scratch`` on Windows, ``~/.allwell/scratch``
    elsewhere — see :func:`util.state_dir.default_scratch_dir`.
    """
    return default_scratch_dir()


def publish_scratch_args(scratch_dir: Path | None, fallback_dir: Path | None) -> None:
    """Put ``--scratch_dir`` / ``--scratch_fallback_dir`` where :func:`scratch_base_for` and the spawned workers
    (which inherit the environment, not argv) read them. Called before the first :func:`scratch_base_for`."""
    if scratch_dir is not None:
        os.environ[SCRATCH_DIR_ENV] = str(scratch_dir)
    if fallback_dir is not None:
        os.environ[SCRATCH_FALLBACK_ENV] = str(fallback_dir)


_NODE_LOCAL_DECIDED = False
#: The node-local folder this process chose (:func:`_node_local_scratch_once`), so the scratch preflight can tell it
#: from a folder the run was given; ``None`` in a worker, which inherits the choice rather than making it.
_NODE_LOCAL_FOLDER: Path | None = None

#: Set by the process that decided a Slurm job's scratch stays off the node's own disk. The workers it spawns
#: inherit the environment but not this module's state, so without it each would decide again, against a disk whose
#: free space has changed since, and the run's scratch would be split between the parent's folder and theirs.
NODE_SCRATCH_DECLINED_ENV = "ALLWELL_NODE_SCRATCH_DECLINED"


def _node_local_scratch_once() -> Path | None:
    """The node-local scratch for this Slurm job, decided and logged once per run; ``None`` when there is none.

    A folder found is written to ``$ALLWELL_SCRATCH_DIR``, which every later :func:`scratch_base_for` reads first
    and every worker process inherits; no folder is written to :data:`NODE_SCRATCH_DECLINED_ENV`, which the workers
    inherit just the same. Either way a run never splits its scratch across two disks."""
    global _NODE_LOCAL_DECIDED, _NODE_LOCAL_FOLDER
    if _NODE_LOCAL_DECIDED or os.environ.get(NODE_SCRATCH_DECLINED_ENV, "").strip():
        return None
    _NODE_LOCAL_DECIDED = True
    from pipeline.node_disk import node_local_scratch

    folder, reason = node_local_scratch()
    if folder is not None:
        os.environ[SCRATCH_DIR_ENV] = str(folder)
        _NODE_LOCAL_FOLDER = folder
        log.info("Scratch on %s — a Slurm job with no scratch folder set; set the host's scratch folder in "
                 "Remotes to choose another", reason)
        return folder
    if reason:
        os.environ[NODE_SCRATCH_DECLINED_ENV] = "1"
        log.info("Scratch stays on the shared default: %s", reason)
    return None


def scratch_base_for(output_dir: Path) -> Path:
    """Directory that holds per-well working files (zip extraction + temp images).

    Resolution order:

    1. ``$ALLWELL_SCRATCH_DIR`` — the redirectable-scratch env the GUI sets from
       its "Scratch disk" field and the remote runner already uses.
    2. Inside a Slurm job, the node's own disk (:func:`pipeline.node_disk.node_local_scratch`: ``/scratch``, where
       AWS ParallelCluster mounts the node's NVMe drive, then ``$SLURM_TMPDIR``). Chosen once per process and
       written to ``$ALLWELL_SCRATCH_DIR``, so every later call — and every worker the run starts — takes the same
       folder even as the disk fills; a run that finds none writes :data:`NODE_SCRATCH_DECLINED_ENV`, so its workers
       do not find one either when the disk frees up later. On a cluster the next rule's home folder is a network filesystem shared by
       every node; scratch traffic there stalled the app's run heartbeat (``services/remote_heartbeat.py``).
    3. ``$ALLWELL_SCRATCH_FALLBACK_DIR`` (``--scratch_fallback_dir``) — what the remote runner passes: the run's
       own output folder in the host's staging area, so a remote run without a node-local disk keeps the scratch
       it always had rather than moving to the home folder's small quota.
    4. ``scratch`` in the app's folder — ``%LOCALAPPDATA%\\allwell\\scratch``
       on Windows, ``~/.allwell/scratch`` on macOS and Linux
       (:func:`default_scratch_base`).
    5. *output_dir* — last-resort fallback when none of the above can be
       created, so an unwritable home never fails the run outright.

    **Why local per-user storage is the default.** This scratch carries the whole
    run's transient I/O: every extracted input TIF, every intermediate image
    (~6 per FOV-group, each written tmp → fsync → rename, so three filesystem
    operations apiece), and a JSON checkpoint per FOV-group. It used to default
    to *output_dir*, which put tens of thousands of file operations from every
    worker process onto whatever volume the user chose for results. When that is
    a network mount the load is enough to drop the session, and macOS's SMB
    client does not re-open server-side handles across a reconnect — every
    descriptor opened before the drop then fails with ``OSError: [Errno 9] Bad
    file descriptor``, killing whichever wells had files open. Keeping the churn
    on local storage leaves only the two per-well result writes (the CSV and the
    ``<well>_out.zip``) on the network volume.

    The temps tolerate a separate filesystem: nothing is renamed across the
    boundary.
    """
    override = os.environ.get(SCRATCH_DIR_ENV, "").strip()
    if override:
        try:
            p = Path(override).expanduser()
            p.mkdir(parents=True, exist_ok=True)
            return p
        except OSError as exc:
            log.warning("Scratch dir %s unusable (%s); falling back.", override, exc)
    local = _node_local_scratch_once()
    if local is not None:
        return local
    return _shared_scratch_base(output_dir)


def _shared_scratch_base(output_dir: Path) -> Path:
    """:func:`scratch_base_for`'s rules 3 to 5: where the scratch goes when no folder is set and no node-local disk
    is taken."""
    fallback = os.environ.get(SCRATCH_FALLBACK_ENV, "").strip()
    if fallback:
        try:
            p = Path(fallback).expanduser()
            p.mkdir(parents=True, exist_ok=True)
            return p
        except OSError as exc:
            log.warning("Scratch fallback dir %s unusable (%s); falling back.", fallback, exc)
    home = default_scratch_base()
    if home is not None:
        return home
    # Off the desktop (a remote host) this is the same line as before the
    # scratch default followed the app's folder: "Home scratch dir
    # (~/.allwell/scratch) unusable; ...".
    log.warning(
        "%s scratch dir (%s) unusable; using the output dir %s for per-well "
        "working files. On a network-mounted output dir this is the "
        "configuration that causes 'Bad file descriptor' well failures — set "
        "ALLWELL_SCRATCH_DIR (Analyze → Scratch disk) to a local path.",
        "Default" if on_the_desktop() else "Home", default_scratch_label(), output_dir,
    )
    return output_dir


def _node_local_alternative(output_dir: Path) -> tuple[Path, Callable[[], None]] | None:
    """``(base, move)`` when this run's scratch is the node-local disk this process chose: where the scratch would
    go without it, and a callable that moves it there for this process and every worker it starts. ``None`` when
    the scratch is a folder the run was given, or anything else this process did not choose.

    The node-local choice is made against a fixed floor at the first :func:`scratch_base_for`, before the run's own
    estimate exists; the scratch preflight, which has the estimate and runs before any well writes to the scratch,
    uses this to leave a disk too small for the run (``pipeline.capacity._leave_a_disk_too_small``)."""
    chosen = _NODE_LOCAL_FOLDER
    if chosen is None or os.environ.get(SCRATCH_DIR_ENV, "").strip() != str(chosen):
        return None

    def _move() -> None:
        global _NODE_LOCAL_FOLDER
        os.environ.pop(SCRATCH_DIR_ENV, None)
        os.environ[NODE_SCRATCH_DECLINED_ENV] = "1"
        _NODE_LOCAL_FOLDER = None

    return _shared_scratch_base(output_dir), _move


def preflight_run_scratch(output_dir: Path, input_dir: Path, **kwargs) -> None:
    """:func:`pipeline.capacity.preflight_scratch_for_run` on this run's scratch base, told the two things only this
    module knows: whether that base is a node-local disk this process chose and may give up
    (:func:`_node_local_alternative`), and whether the run was sent from the app to a host — the one caller of
    ``--scratch_fallback_dir`` (:data:`SCRATCH_FALLBACK_ENV`) is the remote runner — whose scratch is set in Remotes,
    not in the Analyze tab."""
    preflight_scratch_for_run(
        scratch_base_for(output_dir), input_dir, output_dir=output_dir,
        alternative=lambda: _node_local_alternative(output_dir),
        sent_to_a_host=bool(os.environ.get(SCRATCH_FALLBACK_ENV, "").strip()), **kwargs)


# ---------------------------------------------------------------------------
# Staging-directory lifecycle
#
# The per-well staging dirs live under the scratch base above, so their
# create / sweep / commit lifecycle belongs next to it rather than in the
# orchestrator. ``process_microscopy`` re-exports all four names, so its call
# sites (and the remote worker) are unchanged.
# ---------------------------------------------------------------------------

#: The name every directory :func:`remove_directory` may remove starts with.
_REMOVABLE_PREFIX = "_tmp_"


def remove_directory(path: Path, *, retries: int = 4, backoff: float = 0.5) -> None:
    """Remove *path* and all its contents, with retries for remote filesystems.

    Networked / remote filesystems (SMB / NFS / AppleShare) routinely fail
    ``shutil.rmtree`` on the first attempt because:

    * The OS hasn't yet released file handles that backed recently-written
      files (lazy close on the server side).
    * macOS Finder reinjects ``.DS_Store`` sidecars and ``._<file>``
      AppleDouble metadata into the directory while it's being deleted.
    * Server-side indexers and antivirus scanners briefly hold scanned
      files open.

    The previous implementation logged a single warning and gave up,
    leaving stale ``_tmp_extract_*`` / ``_tmp_images_*``
    directories behind on every pipeline run. The retry loop here:

    1. Strips the read-only bit on individual files that raise
       ``PermissionError`` and retries that file.
    2. Sleeps with a linear backoff between full ``rmtree`` attempts so
       the kernel / server has time to release lazy handles.
    3. Logs at WARNING only after every attempt fails — so a transient
       remote-FS hiccup no longer pollutes the GUI log.
    """
    import stat as _stat

    path = Path(path)
    if not os.path.lexists(path):
        return
    # Every directory this is for is one the pipeline named itself (``_tmp_extract_*``, ``_tmp_images_*``), so a
    # path with any other name, or a link, is a caller's mistake and is refused rather than removed.
    if not path.name.startswith(_REMOVABLE_PREFIX) or os.path.islink(path):
        log.error("Refused to remove %s: only the pipeline's own %s* folders are removed here, and never a link.",
                  path, _REMOVABLE_PREFIX)
        return

    def _on_rm_error(func, target, exc_info):
        # ``onerror`` runs per-file. PermissionError typically means a
        # read-only attribute set (common on Windows / SMB shares); flip
        # it and retry. Anything else: propagate so the outer attempt
        # falls through to the retry/backoff path.
        exc = exc_info[1] if exc_info else None
        if isinstance(exc, PermissionError):
            try:
                os.chmod(target, _stat.S_IWRITE | _stat.S_IREAD)
                func(target)
                return
            except OSError:
                swallowed("chmod-and-retry failed; re-raising the original rmtree error")
        if exc is not None:
            raise exc
        raise OSError(f"unknown rmtree error on {target!r}")

    last_exc: Exception | None = None
    for attempt in range(max(1, retries)):
        try:
            shutil.rmtree(path, onerror=_on_rm_error)
            if attempt > 0:
                log.info(
                    "Removed %s after %d retry(ies) (remote-FS lazy release).",
                    path, attempt,
                )
            else:
                log.debug("Removed temporary directory: %s", path)
            return
        except Exception as exc:  # every Errno → keep trying
            last_exc = exc
            if attempt + 1 < retries:
                time.sleep(backoff * (attempt + 1))

    if last_exc is not None:
        log.warning(
            "Could not remove %s after %d attempts: %s — leftover files "
            "can be removed manually.",
            path, retries, last_exc,
        )


#: How long a working folder that belongs to no plate this run can name must
#: sit untouched before a run's sweep removes it. The scratch base is shared:
#: every run on the machine (or, remotely, on the host) uses the same one unless
#: its scratch is set per job, so a folder that is not this plate's may be a
#: live run's in another app instance, a second remote job, or a parallel test
#: worker. A live well writes into its folders every few seconds, so a day of
#: silence is an abandoned run, never a slow one.
FOREIGN_SCRATCH_IDLE_S = 24 * 3600

#: How long another run's FOV checkpoints may sit untouched on a node-local disk this run chose for itself
#: (:func:`_node_local_scratch_once`) before its sweep removes them. Elsewhere checkpoints are kept whoever owns
#: them, for a resume. On a node's own disk that resume only ever happens on the same node — the next run may be
#: placed on another, and the folder is gone with the node — while the disk is shared with other people's jobs,
#: so a stopped well's staging (up to the whole well's intermediates) would otherwise stay there for as long as the
#: node does. A week keeps a resume after a weekend; this plate's own checkpoints are never removed by age.
NODE_CHECKPOINT_IDLE_S = 7 * 24 * 3600


def _idle_seconds(path: Path, now: float) -> float:
    """Seconds since anything in *path* last changed: the newest mtime of the
    directory and everything under it. A file vanishing mid-walk, or a folder
    that cannot be read, counts as in use (0), because a sweep that cannot tell
    must not delete."""
    try:
        newest = path.stat().st_mtime
        for dirpath, dirnames, filenames in os.walk(path):
            for name in dirnames + filenames:
                newest = max(newest, os.stat(os.path.join(dirpath, name)).st_mtime)
    except OSError:
        return 0.0
    return max(0.0, now - newest)


def _sweep_stale_scratch_dirs(root: Path, *, extra_extract: bool,
                              own_stamp: str = "", now: float | None = None,
                              checkpoint_idle_s: float | None = None) -> None:
    """Remove stale ``_tmp_*`` working folders under *root*.

    A folder named for this plate (``_tmp_extract_<own_stamp>_*`` /
    ``_tmp_images_<own_stamp>_*``) is this plate's left-over and goes now. Any
    other — another plate's, or a name from before folders carried a plate stamp
    — goes only once untouched for :data:`FOREIGN_SCRATCH_IDLE_S`, because it
    may belong to a run that is going at this moment: two remote jobs on one
    host, or two app instances on one machine, share this directory, and
    sweeping every folder at each batch start deleted the other run's images and
    staging mid-well. A ``_tmp_images_*`` folder holding ``.fov_*.done``
    checkpoint markers is kept whoever owns it, so a stopped well resumes from
    them (:func:`pipeline.fov_checkpoint.prune_superseded_staging` removes this
    plate's own superseded ones) — unless *checkpoint_idle_s* is given, when
    another plate's checkpoint folder untouched for that long goes too
    (:data:`NODE_CHECKPOINT_IDLE_S`). *extra_extract* also sweeps the zip-mode
    ``_tmp_extract_*`` folders.
    """
    now = time.time() if now is None else now

    def _removable(folder: Path, kind: str) -> bool:
        if own_stamp and folder.name.startswith(f"_tmp_{kind}_{own_stamp}_"):
            return True
        return _idle_seconds(folder, now) >= FOREIGN_SCRATCH_IDLE_S

    kept_live = 0
    if extra_extract:
        for _stale in sorted(root.glob("_tmp_extract_*")):
            if not _stale.is_dir():
                continue
            if not _removable(_stale, "extract"):
                kept_live += 1
                continue
            log.warning("Removing stale temporary directory from previous run: %s", _stale.name)
            remove_directory(_stale)
    for _stale in sorted(root.glob("_tmp_images_*")):
        if not _stale.is_dir():
            continue
        if any(_stale.glob(".fov_*.done")):
            n_done = sum(1 for _ in _stale.glob(".fov_*.done"))
            own = bool(own_stamp) and _stale.name.startswith(f"_tmp_images_{own_stamp}_")
            idle = None if own or checkpoint_idle_s is None else _idle_seconds(_stale, now)
            if idle is None or idle < checkpoint_idle_s:
                log.info(
                    "Keeping checkpoint dir %s (%d FOV(s) already done)",
                    _stale.name, n_done,
                )
                continue
            log.warning("Removing another run's checkpoint dir %s (%d FOV(s) done), untouched for %d days on this "
                        "node's own disk, which other jobs share", _stale.name, n_done, idle // 86400)
            remove_directory(_stale)
            continue
        if not _removable(_stale, "images"):
            kept_live += 1
            continue
        log.warning("Removing stale temporary directory from previous run: %s", _stale.name)
        remove_directory(_stale)
    if kept_live:
        log.info("Leaving %d working folder(s) in %s that another run may be using "
                 "(removed once untouched for %d h).",
                 kept_live, root, FOREIGN_SCRATCH_IDLE_S // 3600)


def _sweep_stale_scratch_dirs_all(output_dir: Path, *, extra_extract: bool,
                                  own_stamp: str = "") -> None:
    """Sweep stale staging dirs from both the scratch base and *output_dir*.

    The scratch base is where staging lives now. ``output_dir`` is swept too
    (when it differs) because runs from before the scratch default moved to
    ``~/.allwell/scratch`` left their ``_tmp_images_*`` / ``_tmp_extract_*``
    dirs there, and nothing else would ever clean them up. *own_stamp* names
    this plate's folders (:func:`_sweep_stale_scratch_dirs`).
    """
    base = scratch_base_for(output_dir)
    node_local = _NODE_LOCAL_FOLDER is not None and base == _NODE_LOCAL_FOLDER
    _sweep_stale_scratch_dirs(base, extra_extract=extra_extract, own_stamp=own_stamp,
                              checkpoint_idle_s=NODE_CHECKPOINT_IDLE_S if node_local else None)
    if base.resolve() != output_dir.resolve():
        _sweep_stale_scratch_dirs(output_dir, extra_extract=extra_extract,
                                  own_stamp=own_stamp)


# One definition of "make these bytes durable", shared with the well-archive
# writer in ``util.zip_write`` (which the pipeline, ``services`` and the GUI all
# go through). Kept under the private name the image/CSV writers below have
# always called.
_fsync_path = fsync_path


# Retry budget for the image write. ``tifffile`` writes the pixel buffer with
# ``ndarray.tofile``, which raises the cryptic ``OSError: <N> requested and 0
# written`` whenever the underlying ``fwrite`` comes back short. The error is at
# the *write* stage (the file already opened), so with free disk space available
# it is not "disk full" — the usual culprits on a local volume are a transient
# filesystem/I-O hiccup, a backup / anti-virus / indexing process momentarily
# holding the freshly-created file, or (macOS APFS) space that ``df`` reports
# free but that isn't yet writable. All of those clear on their own, so the right
# response is to back off and retry; only when the volume is genuinely out of
# room (free space below the image size) is retrying futile and we say so
# outright. If the retries are exhausted the caller still sees a failure — with
# an honest, actionable diagnostic rather than the raw numpy message — so the FOV
# is marked failed instead of emitting a truncated image. ``_RETRY_BASE_DELAY_S``
# is patched to 0 in tests. Mirrors the GUI-side shield in
# ``review/persistence/_io.py``.
_WRITE_MAX_ATTEMPTS = 5
_RETRY_BASE_DELAY_S = 0.5

# Tail of the exhausted-budget message for a pipeline-side write. Phrased for
# someone reading the run log: it names the pipeline's own knobs (``--workers``,
# ``--incremental``), which is what makes it worth keeping separate from the
# generic advice in ``util.retry_io``.
_PIPELINE_WRITE_ADVICE = (
    "A repeated failure here usually means the destination volume is "
    "unreliable under parallel load — on a network mount (SMB/NFS) a dropped "
    "session invalidates open file handles and every subsequent write fails. "
    "Point the output at local storage, or reduce --workers, and re-run with "
    "--incremental to resume."
)


def retry_write(fn, *, what: str, cleanup=None, path: Path | None = None):
    """Run *fn*, retrying on ``OSError`` with the ``_safe_imwrite`` backoff.

    The image writer has been retry-shielded for a while; the per-well CSV and
    the ``<well>_out.zip`` were not, so a transient filesystem fault on those
    two writes failed the whole well with the bare errno. That is what surfaces
    as ``OSError: [Errno 9] Bad file descriptor`` on a network-mounted output
    dir: macOS's SMB client invalidates open handles when the session drops and
    reconnects, and both of those writes happen on the output volume even when
    the scratch churn has been moved off it.

    *fn* must be **idempotent** — every caller stages to a ``__aw_tmp_`` file
    and commits with ``os.replace``, so re-running it is safe. *cleanup* (if
    given) removes the partial staging file between attempts.

    Non-``OSError`` exceptions are never retried. Once the budget is exhausted
    the failure propagates as an enriched ``OSError`` naming the target and the
    attempt count, so the caller marks the well failed with an actionable
    message instead of a bare errno.

    The retry loop itself is :func:`util.retry_io.retry_io`, shared with the
    remote client in ``services/`` — which stages the plate off the user's input
    volume and writes every fetched well back onto the output volume, and so
    needs the same shield without being able to import this module (it must stay
    free of the imaging stack). The budget and the pipeline's own wording stay
    here: ``_WRITE_MAX_ATTEMPTS`` / ``_RETRY_BASE_DELAY_S`` are read at call time
    so a test can patch them on this module.

    *path* is the file being written. It buys nothing on the retry path — it is
    what lets a genuine ``ENOSPC`` name the volume that filled and how much is
    left on it, instead of the bare ``[Errno 28] No space left on device`` that
    sends the user off to check the volume holding their inputs.
    """
    return retry_io(
        fn,
        what=what,
        cleanup=cleanup,
        attempts=_WRITE_MAX_ATTEMPTS,
        base_delay=_RETRY_BASE_DELAY_S,
        advice=_PIPELINE_WRITE_ADVICE,
        path=path,
    )


def _safe_imwrite(out_path: Path | str, data: np.ndarray) -> None:
    """Atomic image write: tmp file → fsync → rename, with retry on OSError.

    Routes ``.tif/.tiff`` through tifffile and ``.png`` through imageio v3.
    Other extensions fall back to tifffile. Cleans up the temp file on
    failure so the well's output directory never carries partial bytes
    that a later zip-up step would pack into a corrupt archive.

    An ``OSError`` from the codec (notably numpy's cryptic ``<N> requested and 0
    written`` short-write) is retried up to ``_WRITE_MAX_ATTEMPTS`` times with
    exponential backoff — such failures are usually transient (filesystem/I-O
    blip, backup/AV holding the file, macOS APFS purgeable space) and clear on
    a retry; the partial tmp is unlinked between attempts. Two exits skip the
    remaining retries: a genuinely full volume (free space below the image
    size), which cannot be fixed by retrying, is reported immediately; and once
    the budget is exhausted the final failure propagates as an enriched
    ``OSError`` (original message + free space + likely causes + how to resume)
    so the caller marks the FOV failed rather than emitting a truncated image.
    Non-``OSError`` exceptions (e.g. ``KeyboardInterrupt``) are never retried.

    The tmp file is named ``__aw_tmp_<stem>.pid<N><ext>`` — a unique
    prefix the zip-up step's listers explicitly exclude. The trailing
    original extension is preserved so the codec auto-detects the
    format from the path.
    """
    suffix = Path(out_path).suffix.lower()

    def _write(tmp: Path) -> None:
        if suffix == ".png":
            import imageio.v3 as iio

            iio.imwrite(str(tmp), data)
        else:
            imwrite(str(tmp), data)

    _atomic_write(out_path, int(getattr(data, "nbytes", 0) or 0), _write)


def _safe_imwrite_stack(out_path: Path | str, stack: np.ndarray, *, z_step_um: float | None,
                        plane_indices=None) -> None:
    """:func:`_safe_imwrite` for a ``ZYX`` stack: the same atomic write and retries
    (:func:`_atomic_write`), the bytes made by :func:`pipeline.zstack.write_stack`, so the file is minisblack pages with
    the plane indices and the spacing in its metadata and never the RGB page tifffile guesses for a 3- or 4-plane stack.

    *z_step_um* is the **effective** spacing between the planes the stack holds (the stack holds only the measured
    planes, so a stride widens it); it is not the acquisition record's stored-plane spacing."""
    from pipeline.zstack import write_stack

    arr = np.asarray(stack)
    _atomic_write(out_path, int(arr.nbytes),
                  lambda tmp: write_stack(tmp, arr, z_step_um=z_step_um, plane_indices=plane_indices))


def _atomic_write(out_path: Path | str, need: int, write: Callable[[Path], None]) -> None:
    """The write loop of :func:`_safe_imwrite`: *write* puts the bytes at the temp path it is handed, *need* is the bytes
    the file will hold (for the full-volume check). Everything the docstring of ``_safe_imwrite`` says of retries, the
    temp name and clean-up is this function's."""
    out_path = Path(out_path)
    # `__aw_tmp_` prefix is unique enough that the scratch-file
    # exclusion can match on it without false positives from user
    # filenames (a TIF named `exp.pidgin.A01.tif` previously matched
    # the `.pid` substring check below).
    tmp = out_path.with_name(
        f"__aw_tmp_{out_path.stem}.pid{os.getpid()}{out_path.suffix}"
    )

    def _cleanup_tmp() -> None:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            swallowed("could not remove a staged temp file")

    for attempt in range(_WRITE_MAX_ATTEMPTS):
        try:
            write(tmp)
            _fsync_path(tmp)
            os.replace(str(tmp), str(out_path))
            return
        except OSError as exc:
            _cleanup_tmp()
            free = _free_bytes(out_path)
            # Genuinely out of room → retrying cannot help; say so plainly.
            # Either the codec said so outright (ENOSPC) or the volume cannot
            # hold this image; the second case catches codecs that report a
            # short write instead of the errno.
            if getattr(exc, "errno", None) == errno.ENOSPC or (
                    free is not None and free < need):
                raise OSError(
                    errno.ENOSPC,
                    enospc_message(out_path.name, out_path, need=need),
                ) from exc
            if attempt + 1 >= _WRITE_MAX_ATTEMPTS:
                free_str = (f"{free:,} byte(s) free" if free is not None
                            else "free space unknown")
                raise OSError(
                    f"Failed to write {out_path.name} after "
                    f"{_WRITE_MAX_ATTEMPTS} attempts ({exc}); {free_str} on "
                    f"{out_path.parent}. A zero-byte write with space available "
                    f"usually means a transient filesystem/I-O error, a backup / "
                    f"anti-virus / indexing process holding the file, or (macOS "
                    f"APFS) space df reports free but that is not yet writable. "
                    f"Re-run with --incremental to resume the unfinished "
                    f"FOV-groups."
                ) from exc
            log.warning(
                "imwrite %s failed (%s); retry %d/%d after backoff",
                out_path.name, exc, attempt + 1, _WRITE_MAX_ATTEMPTS - 1,
            )
            time.sleep(_RETRY_BASE_DELAY_S * (2 ** attempt))
        except BaseException:
            _cleanup_tmp()
            raise


def _safe_atomic_text_write(out_path: Path | str) -> _AtomicTextHandle:
    """Return a context manager that yields a file handle for atomic text writing.

    On clean exit the buffered bytes are fsynced and the temp file is renamed
    over ``out_path``. On exception the temp file is removed and the
    exception propagates so callers see the original error.
    """
    return _AtomicTextHandle(Path(out_path))


class _AtomicTextHandle:
    def __init__(self, out_path: Path) -> None:
        self._out_path = out_path
        self._tmp = out_path.with_name(f"__aw_tmp_{out_path.name}.pid{os.getpid()}")
        self._fh: io.TextIOBase | None = None

    def __enter__(self):
        # newline="" matches csv.writer's expectation; the sole text-write
        # call site (_write_single_csv) needs that, and it does no harm to
        # other text content.
        self._fh = open(self._tmp, "w", newline="")
        return self._fh

    def __exit__(self, exc_type, exc_val, exc_tb):
        # ``flush()`` and ``close()`` used to run unguarded here, so an OSError
        # from either (an EBADF on a reconnected SMB mount is the common one)
        # escaped straight out of the caller as a bare errno. Capture it
        # instead: it must NOT be swallowed — a failed flush means the tmp file
        # is short, and renaming that over the target would silently truncate
        # the CSV — but it must not mask an exception already in flight either.
        close_exc: OSError | None = None
        try:
            if self._fh is not None:
                try:
                    self._fh.flush()
                    try:
                        os.fsync(self._fh.fileno())
                    except OSError:
                        # fsync isn't supported on every filesystem; the replace
                        # below is still atomic without it.
                        swallowed("fsync unsupported here; the replace still orders the write")
                finally:
                    try:
                        self._fh.close()
                    except OSError as exc:
                        close_exc = exc
        except OSError as exc:
            close_exc = exc
        finally:
            self._fh = None

        if exc_type is not None or close_exc is not None:
            try:
                if self._tmp.exists():
                    self._tmp.unlink()
            except OSError:
                swallowed("could not remove the staged CSV temp file")
            if exc_type is not None:
                return False        # propagate the caller's original exception
            raise close_exc         # our own failure — surface it to the retry
        os.replace(str(self._tmp), str(self._out_path))
        return False


def _verify_files_complete(paths: list[Path], min_size: int = 1) -> list[Path]:
    """Return only paths that exist and have ``stat.st_size >= min_size``.

    Skipped paths are warned to the worker log so a partial/zero-length file
    doesn't get silently packed into an output archive that downstream tools
    will then refuse to open. The minimum size is intentionally tiny — we
    only want to catch the empty / zero-byte case where a write was started
    but never delivered any bytes; legitimate single-pixel TIFs are still
    far above this threshold.
    """
    ok: list[Path] = []
    for p in paths:
        try:
            st = p.stat()
        except OSError as exc:
            log.warning("Skipping unreadable file: %s (%s)", p, exc)
            continue
        if not p.is_file():
            log.warning("Skipping non-file path: %s", p)
            continue
        if st.st_size < min_size:
            log.warning(
                "Skipping zero/short file (size=%d): %s",
                st.st_size, p,
            )
            continue
        ok.append(p)
    return ok


# Re-exported from util.well_token so pipeline.io stays its historical home
# for this name while the implementation sits somewhere an imaging-stack-free
# caller can reach.
_safe_well = safe_well


def _write_single_csv(records: list[dict], out_path: Path) -> None:
    import csv
    fieldnames = list(records[0].keys())

    # Atomic write: tmp → fsync → rename. Without this a downstream consumer
    # (the GUI's CSV-loader, the Bar / Line plot tabs, or the next pipeline
    # run with --force) can pick up a half-written file when the worker is
    # interrupted or when the OS hasn't flushed the page cache before the
    # follow-up rename / read. Retried because this is one of only two writes
    # that must land on the (possibly network-mounted) output volume.
    def _write() -> None:
        with _safe_atomic_text_write(out_path) as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(records)

    retry_write(_write, what=Path(out_path).name, path=Path(out_path))


def compress_well_csv(csv_path: Path | str) -> Path:
    """Gzip a finished well's CSV in place and return the path now holding it.

    Per-well CSVs get very large on a big plate, and they are written once, when
    the well finishes. Failure to compress is logged and the plain file is left
    as it is — a larger CSV, not a wrong one — and every reader accepts both
    spellings (:mod:`util.csv_gz`). Returns the plain path unchanged when there
    is nothing to compress or compression failed.
    """
    from util.csv_gz import gzip_csv

    path = Path(csv_path)
    if not path.is_file():
        return path
    try:
        gz = gzip_csv(path)
    except OSError as exc:
        log.warning("Could not compress %s (%s); leaving it uncompressed.",
                    path.name, exc)
        return path
    log.info("Compressed %s -> %s", path.name, gz.name)
    return gz


def write_well_csv(records: list[dict], csv_path: Path) -> Path:
    """Write a finished well's CSV and gzip it; return the path that holds it."""
    _write_single_csv(records, csv_path)
    return compress_well_csv(csv_path)


def merge_well_records(csv_path: Path | str, records: list[dict]) -> int:
    """Merge *records* into a finished well's CSV, leaving it gzipped. Returns rows added."""
    return merge_records_into_gz_csv(csv_path, records)


_MERGE_KEY_FIELDS = ("well", "fov", "timepoint", "nucleus_id")


def merge_records_into_gz_csv(
    csv_path: Path | str,
    new_records: list[dict],
    *,
    key_fields: tuple[str, ...] = _MERGE_KEY_FIELDS,
) -> int:
    """:func:`merge_records_into_csv`'s rows and dedup, written straight to ``<well>.csv.gz``.

    A finished well's CSV is gzipped and runs to gigabytes, and this is what a remote incremental run does for
    every well it downloads. Rewriting it — every row parsed into a dict, written out plain beside the archive, then
    compressed again — took long enough on a large well that the download sat at 99% with the plain temp file
    in the output folder, and the Fetcher, which does one well at a time, held every later well's download (and its
    remote copy) behind it. So:

    * the existing file is scanned once with ``csv.reader`` for its header and the key columns only — no dicts,
      memory the key set;
    * when the new rows bring no new column, the existing ``.csv.gz`` is **copied byte for byte** and the new rows
      are appended as one more gzip member. A gzip stream may hold several members and every reader here
      (``gzip``, ``util.csv_gz``, pandas) reads them as one file, so nothing is decompressed or recompressed;
    * otherwise (a new column, or a plain existing file) the file is rewritten — streamed, straight into gzip.

    Atomic either way: written to a hidden sibling, fsynced, renamed over ``.csv.gz``; a plain copy is removed only
    after. Never plain on disk. Raises on an unreadable existing file, as :func:`merge_records_into_csv` does —
    an unreadable target is not an empty one.
    """
    import csv
    import gzip

    from util.csv_gz import existing_csv, gz_path, open_csv_text, plain_path

    path = plain_path(csv_path)
    gz = gz_path(path)
    existing = existing_csv(path)
    if not new_records:
        return 0

    header: list[str] = []
    seen: set[tuple] = set()
    if existing is not None:
        with open_csv_text(existing) as fh:
            reader = csv.reader(fh)
            header = next(reader, [])
            # DictReader's own answers, kept so the dedup cannot drift from merge_records_into_csv's: a column the
            # header lacks reads "" (``row.get(f, "")``), a short row's missing cell reads "None" (its restval).
            index = [header.index(f) if f in header else None for f in key_fields]
            for row in reader:
                if not row:
                    continue
                seen.add(tuple("" if i is None else (row[i] if i < len(row) else "None") for i in index))

    def _key(rec: dict) -> tuple:
        return tuple(str(rec.get(f, "")) for f in key_fields)

    to_add: list[dict] = []
    for rec in new_records:
        k = _key(rec)
        if k not in seen:
            seen.add(k)
            to_add.append(rec)
    if not to_add and existing is not None:
        if existing != gz:
            compress_well_csv(existing)
        return 0

    fieldnames = list(header) or list(new_records[0].keys())
    for rec in to_add:
        for col in rec:
            if col not in fieldnames:
                fieldnames.append(col)
    append_only = existing == gz and fieldnames == header
    tmp = gz.with_name(f".{gz.name}.merge{os.getpid()}")

    def _write() -> None:
        try:
            with open(tmp, "wb") as raw:
                if append_only:
                    with open(gz, "rb") as src:
                        shutil.copyfileobj(src, raw, 1 << 22)
                with gzip.GzipFile(filename=path.name, mode="wb", fileobj=raw, compresslevel=6) as zf:
                    text = io.TextIOWrapper(zf, encoding="utf-8", newline="")
                    writer = csv.DictWriter(text, fieldnames=fieldnames, restval="", extrasaction="ignore")
                    if not append_only:
                        writer.writeheader()
                        if existing is not None:
                            with open_csv_text(existing) as src_text:
                                writer.writerows(csv.DictReader(src_text))
                    writer.writerows(to_add)
                    text.flush()
                    text.detach()
                raw.flush()
                os.fsync(raw.fileno())
            os.replace(tmp, gz)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise

    retry_write(_write, what=gz.name, path=gz)
    if path.is_file():
        path.unlink()                    # the plain copy the merged archive now replaces
    return len(to_add)


def write_csvs_per_well(
    all_records: list[dict],
    output_dir: Path,
    csv_prefix: str,
) -> None:
    """Write one CSV per well, partitioned by the 'well' metadata field."""
    if not all_records:
        log.warning("No records to write; no per-well CSVs produced.")
        return

    from collections import defaultdict
    by_well: dict[str, list[dict]] = defaultdict(list)
    for rec in all_records:
        well = rec.get("well") or "unknown_well"
        by_well[well].append(rec)

    for well, records in sorted(by_well.items()):
        safe_well = _safe_well(well)
        out_path  = output_dir / f"{csv_prefix}_{safe_well}.csv"
        write_well_csv(records, out_path)
        log.info("Well %-12s -> %s  (%d rows)", well, out_path.name, len(records))


# ---------------------------------------------------------------------------
# Incremental (FOV-level) merge helpers
#
# These let an ``--incremental`` run absorb only newly-added FOV-groups into an
# already-processed well without re-segmenting the FOVs already on disk: the
# done-set is read from the prior per-well CSV, the new rows are merged into that
# CSV, and the new output images are merged into the existing ``<well>_out.zip``.
# All three are atomic (tmp → fsync → rename) and de-dup so a re-run is a no-op.
# ---------------------------------------------------------------------------

# ── the input archive, and the output archive ───────────────────────────────
#
# The reader and the writer for a well's own ``.zip``, here rather than in
# ``process_microscopy`` because ``merge_images_into_zip`` below and
# ``_verify_files_complete`` above are the same job, and a second spelling of
# "which members of an archive are images" is exactly the drift this module
# exists to prevent. ``process_microscopy`` re-exports both names.


def extract_zip(
    zip_path: Path,
    dest_dir: Path,
    members_to_extract: set[str] | None = None,
) -> int:
    """
    Extract image members of *zip_path* flat into *dest_dir*.

    When *members_to_extract* is provided, only those base filenames are
    extracted. This allows zip-mode processing to pull only the channel files
    required by discovered image groups instead of unpacking every image.

    CSV files and other non-image files inside the zip are skipped so
    that outputs from a previous run packaged back into the input zip
    cannot interfere with the current run or end up re-zipped in output.

    Returns the number of image files extracted.
    """
    image_exts = set(GROUP_IMAGE_EXTS)
    wanted = set(members_to_extract or [])
    dest_dir.mkdir(parents=True, exist_ok=True)
    skipped: list[str] = []
    extracted = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            # Strip any directory structure inside the zip; extract flat.
            member_name = Path(member.filename).name
            if not member_name:          # skip directory entries
                continue
            if member_name.startswith("."):
                skipped.append(member_name)
                continue
            if Path(member_name).suffix.lower() not in image_exts:
                skipped.append(member_name)
                continue
            if wanted and member_name not in wanted:
                continue
            target = dest_dir / member_name
            with zf.open(member) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted += 1
    if skipped:
        log.debug(
            "Skipped %d non-image file(s) in %s: %s",
            len(skipped), zip_path.name, ", ".join(skipped),
        )
    if wanted:
        log.info("Extracted %d selected image(s) from %s -> %s", extracted, zip_path.name, dest_dir)
    else:
        log.info("Extracted %s  ->  %s", zip_path.name, dest_dir)
    return extracted


def compress_images_to_zip(image_dir: Path, out_zip: Path) -> int:
    """
    Compress all image files (TIF/TIFF/PNG) found in *image_dir* into
    *out_zip*.  Returns the number of files added.
    CSV files and any other non-image files are explicitly excluded.

    Stray ``.tmp`` files left by a crashed atomic-write are skipped, and any
    zero-byte file is logged + dropped so a partial / never-flushed write
    can't be packaged into a corrupt archive.
    """
    return len(_compress_images_to_zip(image_dir, out_zip))


def _compress_images_to_zip(image_dir: Path, out_zip: Path) -> list[Path]:
    """The body of :func:`compress_images_to_zip`, returning the files packed.

    A caller that then removes *image_dir* needs to know *which* files the
    archive took, not how many: the extension filter, the ``.tmp`` skip and
    :func:`_verify_files_complete` between them can all leave a file behind,
    and deleting the directory takes those with it. The public function keeps
    its count return for the call sites that only report a number.
    """
    include_exts = {".tif", ".tiff", ".png"}  # aw-image-exts-ok: what we write
    candidate_files = sorted(
        p for p in image_dir.iterdir()
        if p.is_file()
        and p.suffix.lower() in include_exts
        and not p.name.endswith(".tmp")
        # Stale _safe_imwrite / _AtomicTextHandle scratch files. The
        # `__aw_tmp_` prefix is unique enough that user filenames
        # don't false-positive (the old `.pid` substring would drop
        # e.g. `exp.pidgin.A01.tif`).
        and not p.name.startswith("__aw_tmp_")
    )
    image_files = _verify_files_complete(candidate_files)

    if not image_files:
        log.warning("No image files found in %s to compress.", image_dir)
        return []

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    # Build the zip via the same atomic-rename pattern the imwrite helper
    # uses: stage at __aw_tmp_<out_zip>.pid<N>, fsync, verify, replace. Any
    # caller that sees *out_zip* gets either the complete archive or the
    # previous one — see util.zip_write.
    tmp_zip = staging_path(out_zip)

    def _cleanup_tmp() -> None:
        try:
            if tmp_zip.exists():
                tmp_zip.unlink()
        except OSError:
            swallowed("could not remove a staged temp archive")

    def _build() -> None:
        try:
            with atomic_zip(out_zip) as zf:
                for img_path in image_files:
                    zf.write(img_path, arcname=img_path.name)
        except BaseException:
            _cleanup_tmp()
            raise

    # The out.zip is one of only two writes that must land on the output volume
    # (the other is the per-well CSV), so it carries the same retry shield the
    # image writer has always had — a transient fault here used to fail the
    # whole well with a bare errno. Safe to re-run: staged to __aw_tmp_ and
    # committed with os.replace.
    retry_write(_build, what=out_zip.name, cleanup=_cleanup_tmp, path=out_zip)

    log.info(
        "Compressed %d image(s)  ->  %s", len(image_files), out_zip.name
    )
    return image_files


# Image extensions packed into an output well-zip (mirrors compress_images_to_zip
# in process_microscopy). Kept here so merge_images_into_zip is self-contained
# and pipeline.io carries no process_microscopy import (no cycle).
_OUTPUT_IMAGE_EXTS = {".tif", ".tiff", ".png"}  # aw-image-exts-ok: output side, not input


# The stdlib-only ``(fov, timepoint)`` done-key readers were extracted to
# ``pipeline.incremental_keys`` (audit A2) so the imaging-stack-free remote
# client can share one implementation instead of hand-copying twins — importing
# this module drags in numpy/tifffile/skimage, which the client must avoid.
# Re-exported here so existing ``pipeline.io`` importers keep working.
from pipeline.incremental_keys import (  # noqa: F401 (re-export, audit A2)
    fov_tp_from_name as _fov_tp_from_name,
    incremental_done_fov_keys,
    read_done_fov_keys,
    read_done_fov_keys_from_folder,
    read_done_fov_keys_from_zip,
)


def merge_records_into_csv(
    out_path: Path | str,
    new_records: list[dict],
    *,
    key_fields: tuple[str, ...] = ("well", "fov", "timepoint", "nucleus_id"),
) -> int:
    """Append *new_records* to an existing per-well CSV, skipping duplicate keys.

    Existing rows are preserved verbatim (and their column order kept); records
    whose ``key_fields`` tuple already appears — in the file or earlier in
    *new_records* — are dropped, so a re-run that re-processes the same FOV is
    idempotent. New columns absent from the old header are appended to the
    field order. The write is atomic (tmp → fsync → rename). When the target
    doesn't exist this is a plain fresh write. Returns the number of rows added.
    """
    import csv

    from util.csv_gz import existing_csv, open_csv_text, plain_path

    # The target is named by its plain spelling; the file holding it may be the
    # gzipped one (a finished well's CSV is compressed). Rows are read from
    # whichever exists and the merged file is written plain — the caller
    # compresses it again once the well is done, replacing the old archive.
    path = plain_path(out_path)
    existing_path = existing_csv(path)
    if not new_records:
        return 0

    def _key(row: dict) -> tuple:
        return tuple(str(row.get(f, "")) for f in key_fields)

    # Streamed, never held. The existing CSV is read twice — once for its header and keys, once while it is
    # copied into the merged file — rather than loaded whole: a finished well's CSV runs to gigabytes, and holding
    # every row as a dict took many times that in memory, so on a large well the merge after a remote download
    # spent its time swapping while the download sat at 99% and the temp file did not grow. The bytes written
    # are the same as before (the rows go through the same DictReader → DictWriter); only peak memory changes.
    fieldnames: list[str] = []
    seen: set[tuple] = set()
    if existing_path is not None:
        # A target that exists and cannot be read is **not** the same as no
        # target. Treating the two alike meant one transient OSError — an EIO
        # on an SMB or NFS output volume — silently rewrote the file with the
        # new rows alone. Atomically, so there was no partial file to notice;
        # the caller logged "+N row(s), merged" with N being the whole of what
        # survived; and because `done_keys` unions the CSV with the well's
        # record of finished groups (or its `_out.zip`, which still held every
        # image), the well went on reporting complete. The lost timepoints were unrecoverable short of --force.
        #
        # Note that a *corrupt* CSV already failed the well loudly here —
        # UnicodeDecodeError and csv.Error were never caught — so an unreadable
        # one truncating silently was also the two failures disagreeing.
        with open_csv_text(existing_path) as fh:
            reader = csv.DictReader(fh)
            fieldnames = list(reader.fieldnames or [])
            for row in reader:
                seen.add(_key(row))

    to_add: list[dict] = []
    for rec in new_records:
        k = _key(rec)
        if k in seen:
            continue
        seen.add(k)
        to_add.append(rec)

    if not to_add and existing_path is not None:
        return 0

    # Union the field order: existing header first, then any new columns.
    if not fieldnames:
        fieldnames = list(new_records[0].keys())
    for rec in to_add:
        for col in rec.keys():
            if col not in fieldnames:
                fieldnames.append(col)

    def _write() -> None:
        with _safe_atomic_text_write(path) as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames, restval="",
                                    extrasaction="ignore")
            writer.writeheader()
            if existing_path is not None:
                with open_csv_text(existing_path) as src:
                    writer.writerows(csv.DictReader(src))
            writer.writerows(to_add)

    retry_write(_write, what=path.name, path=path)
    return len(to_add)



def merge_fetched_csvs(tmp_csv_dir: Path | str, target_dir: Path | str, *,
                       log_fn=None, failed: list[str] | None = None) -> int:
    """Merge every partial per-well CSV in *tmp_csv_dir* into *target_dir*.

    Used by an incremental remote run, whose fetch brings back each well's rows
    as a partial CSV beside the plate's real one. New rows are appended and
    duplicates skipped, by :func:`merge_records_into_csv`.

    A failure is per file and never stops the loop — and "a failure" means any
    of the three ways a CSV refuses to be read, not just the one that is an
    ``OSError``. A file whose bytes are not UTF-8 raises ``UnicodeDecodeError``
    and a malformed one raises ``csv.Error``; catching only ``OSError`` let
    either abort the whole loop, so one damaged partial stopped every well
    after it from merging. The two failures are
    reported differently because they mean different things. An unreadable
    *fetched* partial is a transfer that did not land: nothing local is at risk
    and the next fetch can bring it again. An unreadable *target* is the
    dangerous one — `merge_records_into_csv` used to treat it as "there is no
    target" and rewrite the file with the fetched rows alone, discarding every
    row the plate already had. It now raises, and this leaves the existing CSV
    untouched, which is the recoverable state: the well's rows are still on the
    remote and still inside its ``_out.zip``.

    Returns how many rows were added across every file. A caller that must not
    treat the well as fetched when one of its files did not merge passes
    *failed*, a list this appends the name of every partial that was not merged
    or placed to. The return value alone cannot say it: "0 rows added" is also
    the answer for a partial that held no new rows, and the incremental fetch
    used to read the log line "the new rows were not added" and then mark the
    well fetched and delete its remote copy anyway (tracker row A6).
    """
    import csv as _csv

    from util.csv_gz import GZ_READ_ERRORS, existing_csv, glob_csvs, open_csv_text, plain_name

    tmp_csv_dir, target_dir = Path(tmp_csv_dir), Path(target_dir)
    total = 0
    for partial in glob_csvs(tmp_csv_dir):
        # The remote gzips each well's CSV before it is fetched, so a partial
        # normally arrives as ``.csv.gz``; the target is named by its plain
        # spelling and recompressed after the merge.
        target = target_dir / plain_name(partial.name)
        if existing_csv(target) is None:
            # Nothing local to merge with — a well new to this run. The download *is* the well's CSV: moved into
            # place as it arrived (gzipped), not parsed and rewritten.
            placed = _place_fetched_csv(partial, target_dir, log_fn=log_fn)
            if placed is None:
                if failed is not None:
                    failed.append(partial.name)
                continue
            total += placed
            continue
        try:
            with open_csv_text(partial) as fh:
                rows = list(_csv.DictReader(fh))
        except (OSError, *GZ_READ_ERRORS, UnicodeDecodeError, _csv.Error) as exc:
            if log_fn:
                log_fn(f"[remote] warn: reading fetched CSV {partial.name} "
                       f"failed: {exc}\n")
            if failed is not None:
                failed.append(partial.name)
            continue
        if not rows:
            continue
        try:
            added = merge_records_into_gz_csv(target, rows)
        except GZ_READ_ERRORS as exc:
            # The local archive does not read to its end — a download a Stop cut off part-way, which is all that
            # can leave one. Its readable rows are the well's earlier field groups, and on an incremental fetch the
            # download holds only the new ones, so they are kept (whole groups only) and the download merged onto
            # them; the cut-off file is set aside, never deleted. An OSError is the other case below — a volume
            # that would not read — where the existing file is left exactly as it is.
            total += _merge_onto_cut_csv(target, rows, exc, log_fn=log_fn)
            continue
        except (OSError, UnicodeDecodeError, _csv.Error) as exc:
            if log_fn:
                log_fn(f"[remote] warn: merging into {partial.name} failed "
                       f"({exc}); the existing CSV is unchanged and this "
                       f"well's new rows were not added\n")
            if failed is not None:
                failed.append(partial.name)
            continue
        total += added
        if log_fn:
            log_fn(f"[remote] merge: {partial.name} \u2192 +{added} new row(s) "
                   f"into {target_dir.name}/\n")
    return total

def _salvage_cut_csv(path: Path) -> tuple[list[dict], tuple[str, str] | None]:
    """The rows a CSV cut short still holds, in whole field groups, and the ``(fov, timepoint)`` the cut fell in.

    Every complete line is readable; the line the cut fell in is not. The group that line belonged to may have lost
    rows after it too, so its rows are dropped rather than kept short — a group missing from the CSV is a gap
    Validate & Repair names, while a group with a few cells fewer is a wrong number nothing would ever flag. The
    rows are assumed grouped, as the pipeline writes them: one group's rows, then the next's.
    """
    import csv as _csv
    import io as _io

    from util.csv_gz import GZ_READ_ERRORS, open_csv_text

    lines: list[str] = []
    try:
        with open_csv_text(path) as fh:
            for line in fh:
                lines.append(line)
    except (OSError, *GZ_READ_ERRORS, UnicodeDecodeError):
        pass                                     # the cut: everything before it is in `lines`
    if lines and not lines[-1].endswith("\n"):
        lines.pop()
    rows = list(_csv.DictReader(_io.StringIO("".join(lines))))
    if not rows:
        return [], None
    cut = (str(rows[-1].get("fov", "")), str(rows[-1].get("timepoint", "")))
    return [r for r in rows if (str(r.get("fov", "")), str(r.get("timepoint", ""))) != cut], cut


def _merge_onto_cut_csv(target: Path, fetched: list[dict], exc: BaseException, *, log_fn=None) -> int:
    """Rebuild a well's CSV whose local copy is cut short: its readable whole groups plus the fetched rows.

    The shortfall is written to ``errors/`` beside the run's own failure records as well as logged, because the
    well's ``<well>_out.zip`` still lists the dropped group as done (``pipeline.incremental_keys``), so no
    incremental run will ever compute it again — only a forced re-run of the well restores it, and a log line
    scrolls away. Returns how many fetched rows were added.
    """
    from util.csv_gz import csv_stem, existing_csv

    existing = existing_csv(target)
    salvaged, cut = _salvage_cut_csv(existing) if existing is not None else ([], None)
    aside = existing.with_name(f".{existing.name}.truncated") if existing is not None else None
    if existing is not None:
        os.replace(existing, aside)
    added = merge_records_into_gz_csv(target, salvaged + list(fetched)) - len(salvaged)
    well = csv_stem(target.name).rpartition("_")[2] or csv_stem(target.name)
    kept = (f"the local {target.name} was cut short ({type(exc).__name__}: {exc}). Kept its {len(salvaged)} "
            f"readable row(s) in whole field groups and merged the download onto them; the cut-off file is kept "
            f"as {aside.name if aside else '(none)'}.")
    if cut is None or cut in {(str(r.get("fov", "")), str(r.get("timepoint", ""))) for r in fetched}:
        if log_fn:                               # the download carries the group the cut fell in: nothing lost
            log_fn(f"[remote] {well}: {kept}\n")
        return max(0, added)
    message = (f"{kept} Dropped the group the cut fell in (fov {cut[0]} timepoint {cut[1]}) rather than keep it "
               f"short. The well's out.zip still lists that group as done, so an incremental run will not "
               f"recompute it: re-run well {well} with --force (Force in Analyze) to restore it.")
    with swallow(f"recording the cut-short CSV of {well}"):
        from pipeline.error_records import write_note
        write_note(target.parent, well, f"{well}_local_csv_cut_short.txt", message,
                   exception_type=type(exc).__name__)
    if log_fn:
        log_fn(f"[remote] WARNING {well}: {message}\n")
    return max(0, added)


def _place_fetched_csv(partial: Path, target_dir: Path, *, log_fn=None) -> int | None:
    """Move a fetched CSV with no local counterpart into *target_dir* as it is (gzipping a plain one); return its
    row count, for the merge tally, or ``None`` when it could not be placed — which is not "a CSV of no rows"."""
    from util.csv_gz import GZ_READ_ERRORS, gzip_csv, is_gz_csv_name, open_csv_text

    try:
        with open_csv_text(partial) as fh:
            rows = max(0, sum(1 for _ in fh) - 1)
        dest = target_dir / partial.name
        try:
            os.replace(partial, dest)
        except OSError:
            part = dest.with_name(f".{dest.name}.part")
            shutil.copyfile(partial, part)
            os.replace(part, dest)
        if not is_gz_csv_name(dest.name):
            gzip_csv(dest)
    except (OSError, *GZ_READ_ERRORS, UnicodeDecodeError) as exc:
        if log_fn:
            log_fn(f"[remote] warn: placing fetched CSV {partial.name} failed: {exc}\n")
        return None
    if log_fn:
        log_fn(f"[remote] {partial.name}: no local CSV to merge with — placed as downloaded\n")
    return rows


def merge_images_into_zip(out_zip: Path | str, image_dir: Path | str) -> int:
    """Add the new images in *image_dir* to *out_zip*, keeping existing members.

    Members already present in the zip win on an arcname collision (matches the
    "keep existing, skip incoming" rule used elsewhere), so re-running is a
    no-op. Existing members are copied across into a fresh archive and the write
    goes through :func:`util.zip_write.atomic_zip` — the same crash-safety
    contract as ``compress_images_to_zip``, since zip append-mode is not
    crash-safe. When the target doesn't exist this is a plain fresh compress.
    Returns images added.
    """
    out_zip = Path(out_zip)
    image_dir = Path(image_dir)

    candidates = sorted(
        p for p in image_dir.iterdir()
        if p.is_file()
        and p.suffix.lower() in _OUTPUT_IMAGE_EXTS
        and not p.name.endswith(".tmp")
        and not p.name.startswith("__aw_tmp_")
    ) if image_dir.is_dir() else []
    images = _verify_files_complete(candidates)

    existing_names: set[str] = set()
    readable = False
    if out_zip.exists():
        try:
            with zipfile.ZipFile(out_zip, "r") as zf:
                existing_names = set(zf.namelist())
            readable = True
        except (OSError, zipfile.BadZipFile):
            # A truncated archive (a Stop part-way through a download leaves one) holds nothing recoverable; it is
            # replaced by what this call writes rather than read again below, where it would raise.
            existing_names = set()

    to_add = [p for p in images if p.name not in existing_names]
    if not to_add:
        # Nothing new. When the zip already exists this is the "re-running is a
        # no-op" case; when it doesn't, the well simply produced no images and
        # must not leave behind a member-less archive (unexpandable in Finder,
        # and indistinguishable from a well whose images were lost).
        return 0

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = staging_path(out_zip)

    def _cleanup_tmp() -> None:
        try:
            if tmp_zip.exists():
                tmp_zip.unlink()
        except OSError:
            swallowed("could not remove a staged temp archive")

    def _build() -> None:
        try:
            with atomic_zip(out_zip) as zf:
                if readable:
                    with zipfile.ZipFile(out_zip, "r") as src:
                        for name in src.namelist():
                            zf.writestr(src.getinfo(name), src.read(name))
                for p in to_add:
                    zf.write(p, arcname=p.name)
        except BaseException:
            # Non-OSError (e.g. KeyboardInterrupt) isn't retried, so clean up
            # here too rather than relying on retry_write's cleanup hook.
            _cleanup_tmp()
            raise

    # Retried for the same reason as the per-well CSV: this lands on the output
    # volume, and staging to __aw_tmp_ + os.replace makes it safe to re-run.
    retry_write(_build, what=out_zip.name, cleanup=_cleanup_tmp, path=out_zip)
    return len(to_add)


def _write_outline_png(grey_source: np.ndarray, outline: np.ndarray, out_path: Path) -> None:
    """Write the one 8-bit RGB overlay PNG: *grey_source* (``YX``) scaled min to max onto 0-255 (all zero when flat), three
    channels, and the pixels of the boolean *outline* mask painted red. The one place an overlay's grey, stack and red are made,
    shared by :func:`save_overlay` and :func:`save_volume_overlay`."""
    mn, mx = grey_source.min(), grey_source.max()
    grey = ((grey_source - mn) / (mx - mn) * 255).astype(np.uint8) if mx > mn \
           else np.zeros_like(grey_source, dtype=np.uint8)
    rgb = np.stack([grey, grey, grey], axis=-1)
    rgb[outline, 0] = 255
    rgb[outline, 1] = 0
    rgb[outline, 2] = 0
    _safe_imwrite(out_path, rgb)


def save_overlay(nir_raw: np.ndarray, labels: np.ndarray, out_path: Path) -> None:
    """Save an 8-bit RGB PNG with nucleus boundaries drawn in red."""
    from skimage.segmentation import find_boundaries

    _write_outline_png(nir_raw, find_boundaries(labels, mode="outer"), out_path)


def save_volume_overlay(nir_raw_stack: np.ndarray, labels: np.ndarray, out_path: Path) -> None:
    """Save the overlay of a whole-volume field as the one 8-bit RGB PNG a 2-D run writes.

    The grey image is the maximum projection of the nuclear stack before background subtraction (*nir_raw_stack*, ``ZYX``;
    flat-fielded when the run asked for a flat-field). The red outlines are
    :func:`pipeline.zstack_cells.footprint_outlines` of *labels* (``ZYX``): the union of each cell's footprint boundary, so
    two cells stacked one above the other in Z, whose footprints overlap, are both outlined, which a boundary drawn from
    the maximum-projected labels would not do.
    """
    from pipeline.zstack_cells import footprint_outlines

    _write_outline_png(np.asarray(nir_raw_stack).max(axis=0), footprint_outlines(np.asarray(labels)), out_path)
