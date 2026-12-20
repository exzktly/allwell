"""A nanowell well's tiles, read from its archive once.

``pipeline.nanowell_run.run_well`` reads every timepoint's tiles to locate it, and — because every timepoint is
located before any is measured — reads them all again to measure it: about 30 tiles of 8 MB a timepoint, twice, so
8 GB a well of 17 timepoints off the cluster's shared filesystem, in bursts of a whole timepoint at a time. A
fluorescence tile was read twice too, once for its floor level and once for its nanowells' intensities. That
filesystem is also where the app's run heartbeat lands (``services/remote_heartbeat.py``), and a run of six workers
lost its heartbeat to it stalling.

:class:`WellTiles` keeps each tile, decoded in its own dtype, from the time it is first read until its timepoint has
been measured (``run_well(release=…)``), as far as the worker's share of memory allows
(``nanowell_parallel.worker_memory_budget``, ``CACHE_SHARE`` of it: the rest is for the threads locating
timepoints). A tile the cache has no room for is read again, as before. When the cache cannot hold the whole well
and the archive is on a network filesystem, the archive is first copied to the node's own disk
(:func:`local_temp_dir`: ``/scratch``, ``$SLURM_TMPDIR``, ``$TMPDIR``, the system's temporary directory) when that has room for
it, so the reads the cache cannot spare come off local disk. The copy is opened and unlinked at once (Linux, the only
platform that copies), so it is gone the moment the well ends or its worker is killed. A machine that cannot say how
much memory is free (not Linux) keeps nothing in memory and reads every tile in place, as before.

A tile comes back as the float32 array the archive's TIF reads as — a fresh copy each time, as a fresh read was — so
nothing downstream can tell the cache is there except by the time it takes. A member that serves several reads of
different planes (a phase stack under ``plane``: the plane the wells are located on and the named plane they are measured
on) is read from the archive once and every read is taken from those bytes (:meth:`WellTiles.tiles`). What the cache
keeps is each read's own 2-D result, in the member's dtype when that loses nothing (a stored plane, a maximum) and as
float32 for a mean; so what it needs is the members' bytes divided by their depth, once for every read kept of one
(:func:`_kept_bytes`). Stdlib, numpy and tifffile only.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from tifffile import TiffFileError

from pipeline.node_disk import (  # noqa: F401 — re-exported: callers and tests read them here
    MEMORY_FILESYSTEMS, NETWORK_FILESYSTEMS, NODE_SCRATCH_MOUNT, _unescape, filesystem_type, is_network)
from pipeline.file_lock import exclusive_file_lock
from pipeline.io import ReducedFrame, considered_stack, load_2d_reduced
from pipeline.zip_members import ZipMemberReader
from pipeline.zstack import ZSpec, colour_image_error, native_dtype, open_stack, read_page0_2d, stack_header

log = logging.getLogger("process_microscopy")

#: The share of the worker's memory budget the tile cache may fill; the rest is the timepoints being located at once
#: (``nanowell_run._locate_threads``).
CACHE_SHARE = 0.5

#: Free space the node's disk must keep beyond the copies every worker may be making at once.
LOCAL_COPY_HEADROOM = 1 << 30


def local_temp_dir(environ=None) -> Path | None:
    """The node's own disk for a temporary copy: the first of ``/scratch`` (where AWS ParallelCluster mounts a node's
    local NVMe drive), ``$SLURM_TMPDIR``, ``$TMPDIR`` and the system's temporary directory that exists, is
    writable and is neither on a network filesystem nor held in memory (``MEMORY_FILESYSTEMS``); ``None`` when none
    is. The system's temporary directory is acceptable here, unlike for a run's scratch
    (``pipeline.node_disk.node_local_scratch``): the copy is one archive, opened and unlinked at once, and made only
    when the disk has room for it."""
    environ = os.environ if environ is None else environ
    for raw in (NODE_SCRATCH_MOUNT, environ.get("SLURM_TMPDIR"), environ.get("TMPDIR"), tempfile.gettempdir()):
        if not raw:
            continue
        folder = Path(raw)
        if (folder.is_dir() and os.access(folder, os.W_OK) and not is_network(folder)
                and filesystem_type(folder) not in MEMORY_FILESYSTEMS):
            return folder
    return None


def _member_header(zip_path: Path, names, probes: Collection[str] = ()) -> tuple[int, int]:
    """``(planes, itemsize)`` from TIFF headers (no pixel is decoded), through :func:`pipeline.zstack.stack_header`, the
    one header peek: the page count of the first member among *names* in archive order, and the widest pixel among that
    member and the members named in *probes* (one member of each channel: a dataset whose channels differ in pixel type,
    such as an 8-bit brightfield beside 16-bit fluorescence, is sized by its widest). ``(1, 2)`` when the first member
    cannot be read as a TIFF (a 2-D tile of the microscopes this reads: ``uint16``), with a warning."""
    wanted = {Path(n).name for n in names}
    to_probe = {Path(n).name for n in probes} & wanted
    depth = itemsize = None
    with zipfile.ZipFile(zip_path) as archive:
        for info in archive.infolist():
            name = Path(info.filename).name
            if name not in wanted or (depth is not None and name not in to_probe):
                continue
            to_probe.discard(name)
            try:
                with archive.open(info) as member:
                    _rows, _columns, dtype, member_depth = stack_header(member)
            except (ValueError, OSError, zipfile.BadZipFile, TiffFileError):
                if depth is None:
                    log.warning("%s: %s could not be read as a stack to size the tile cache; its tiles are counted as "
                                "single planes", zip_path.name, info.filename, exc_info=True)
                    return 1, 2
                log.warning("%s: %s could not be read to find its pixel size; the tile cache is sized without it",
                            zip_path.name, info.filename, exc_info=True)
                continue
            if depth is None:
                depth = member_depth
            itemsize = max(itemsize or 0, int(dtype.itemsize))
            if not to_probe:
                break
    return (1, 2) if depth is None else (depth, itemsize)


def _member_depths(names, planes, header_depth: int) -> dict[str, int]:
    """``{basename: planes}`` for the members among *names*. *planes* is what the acquisition record states: a mapping of
    basename to depth (a member it names has that depth, whatever another member holds: a dataset whose channels differ in
    depth), an integer for every member, or ``None``. A member the record does not name takes *header_depth*, the page
    count one member's header gave (:func:`_member_header`)."""
    wanted = {Path(n).name for n in names}
    given = {name: planes for name in wanted} if isinstance(planes, int) else {
        name: depth for name, depth in (planes or {}).items() if name in wanted}
    return {name: max(1, given.get(name, header_depth)) for name in wanted}


def _kept_bytes(zip_path: Path, names, depths: dict[str, int] | None = None, reads: Callable | None = None) -> int:
    """What the tile cache keeps of the archive's members among *names* (by basename): each member's uncompressed size
    divided by its own page count, once for every 2-D read kept of it.

    *depths* is :func:`_member_depths`'s result (``None``: every member holds what one member's header says); *reads* is
    ``f(basename) -> int``, how many reads of a member are kept (default one: the geometry read is the measurement read
    under a projection and best focus, and only ``plane`` keeps a second, the named plane, of a phase member).
    """
    if depths is None:
        depths = _member_depths(names, None, _member_header(zip_path, names)[0])
    with zipfile.ZipFile(zip_path) as archive:
        return sum(info.file_size // depths[Path(info.filename).name] * (reads(Path(info.filename).name) if reads else 1)
                   for info in archive.infolist() if Path(info.filename).name in depths)


class WellTiles:
    """One well's archive, opened for its run, and its phase tiles kept between locating and measuring.

    *phase_names* are the members holding the tiles (any path whose basename names one), which size the estimate. *budget* is the bytes
    the cache may hold; ``None`` asks ``nanowell_parallel.worker_memory_budget`` for the worker's share, and a
    machine that cannot say keeps nothing, as before. *local_dir* is where a copy may go (default
    :func:`local_temp_dir`); *workers* is how many workers may be copying at once (default the run's).

    *planes* is how many planes the members hold, as the acquisition record states it: a mapping of basename to depth (the
    channels of one dataset may differ), an integer for every member, or ``None`` (one member's header says; a member a
    mapping leaves out takes that too). *twice* is the basenames of the members of which two reads are kept (a phase stack
    under ``plane``). Both size the estimate (:func:`_kept_bytes`). ``itemsize`` is the bytes a pixel holds in
    the widest of the headers read (*probes*: one member of each channel), which the thread limits' memory counts (``nanowell_run.STACK_WORK_BYTES_PER_PX``).
    """

    def __init__(self, zip_path: Path | str, well: str, phase_names, *, budget: int | None = None,
                 local_dir: Path | None = None, workers: int | None = None, network: bool | None = None,
                 planes: int | Mapping[str, int] | None = None, twice: Collection[str] = (),
                 probes: Collection[str] = ()):
        from pipeline import nanowell_parallel as par

        self.zip_path, self.well = Path(zip_path), well
        if budget is None:
            share = par.worker_memory_budget(workers=workers)
            budget = 0 if share is None else int(share * CACHE_SHARE)
        self.budget = budget
        self._tiles: dict = {}
        self._held = 0
        self._lock = threading.Lock()
        self.kept = self.reread = self.refused = 0
        self._seen: set = set()
        header_depth, self.itemsize = _member_header(self.zip_path, phase_names, probes)
        self.depths = _member_depths(phase_names, planes, header_depth)
        self.planes = max(self.depths.values(), default=1)         # the deepest member's
        doubled = {Path(n).name for n in twice}
        self.estimate = _kept_bytes(self.zip_path, phase_names, self.depths, lambda name: 2 if name in doubled else 1)
        self.copy: Path | None = None             # the node-local copy's path, readable for as long as it is open
        self._copy_fd: int | None = None
        self.copy_note = ""
        network = is_network(self.zip_path) if network is None else network
        if network and self._copy_pays():
            self._copy_locally(local_dir, par.pool_workers() if workers is None else workers)
        self.reader = ZipMemberReader(self.copy or self.zip_path)

    def _copy_pays(self) -> bool:
        """Whether copying the archive reads less off the network than reading it in place: in place, the tiles are
        read once and those the cache has no room for again (``estimate - budget`` more); copied, the whole archive is
        read once, every timepoint's tiles and channels, so an incremental run that wants one timepoint of a long
        well copies nothing."""
        uncached = self.estimate - self.budget
        return uncached > 0 and self.zip_path.stat().st_size < self.estimate + uncached

    def _copy_locally(self, local_dir: Path | None, workers: int) -> None:
        """Copy the archive to *local_dir* (or :func:`local_temp_dir`), one worker at a time on a node (a lock file
        beside the copies), and open it unlinked where the platform allows, so a worker killed mid-well leaves
        nothing on the node's disk: the file lives for as long as it is open."""
        folder = local_dir or local_temp_dir()
        if folder is None:
            self.copy_note = "no node-local disk to copy the archive to"
            return
        size = self.zip_path.stat().st_size
        free = shutil.disk_usage(folder).free
        if free < size * max(1, workers) + LOCAL_COPY_HEADROOM:
            self.copy_note = f"{folder} has {free / 2 ** 30:.1f} GB free, too little to copy it to"
            return
        target = folder / f"allwell_{self.well}_{os.getpid()}_{self.zip_path.name}"
        started = time.monotonic()
        try:
            with exclusive_file_lock(Path(folder) / ".allwell_archive_copy.lock"):
                shutil.copyfile(self.zip_path, target)
        except OSError as exc:
            target.unlink(missing_ok=True)
            self.copy_note = f"copying it to {folder} failed ({exc})"
            return
        self.copy, self.copy_note = target, f"copied to {folder} in {time.monotonic() - started:.0f} s"
        proc_fd = Path("/proc/self/fd")
        if proc_fd.is_dir():
            self._copy_fd = os.open(target, os.O_RDONLY)
            target.unlink()
            self.copy = proc_fd / str(self._copy_fd)          # each open of it is a fresh handle on the same file

    def tile(self, key, member, read: Callable) -> np.ndarray:
        """The float32 tile *key* — ``(timepoint, member)``, so a file read as phase and as a channel is one tile — from
        the cache or read from *member* by *read* (``f(file) -> array``, the TIF decoded in its own dtype), and kept
        when there is room. The one-read form of :meth:`tiles`."""
        return self.tiles(member, {key: read})[key]

    def tiles(self, member, reads: dict) -> dict:
        """``{key: float32 tile}`` for each key of *reads*, which maps a cache key to the ``f(file) -> array`` that reads
        it from *member*: the member is read from the archive **once** for every read the cache does not have, each read
        takes its tile from those bytes, and each result is kept under its key when there is room. A member that serves
        two reads (the geometry plane and the named plane of a phase stack) is therefore one read of the archive, not
        two; a read already kept is not run, and a member all of whose reads are kept is not opened."""
        with self._lock:
            have = {key: self._tiles[key] for key in reads if key in self._tiles}
        missing = [key for key in reads if key not in have]
        if missing:
            source = self.reader.open(member)
            for key in missing:
                source.seek(0)                      # each read opens the member's TIFF from its start
                native = np.asarray(reads[key](source))
                have[key] = native
                self._keep(key, native)
        return {key: np.array(have[key], dtype=np.float32) for key in reads}

    def _keep(self, key, native: np.ndarray) -> None:
        """Count *native*'s read and keep it under *key* when the cache has room (and it holds no tile of that key)."""
        with self._lock:
            if key in self._seen:
                self.reread += 1
            self._seen.add(key)
            if key not in self._tiles:
                if self._held + native.nbytes <= self.budget:
                    self._tiles[key] = native
                    self._held += native.nbytes
                    self.kept += 1
                else:
                    self.refused += 1

    def release(self, timepoint) -> None:
        """Forget *timepoint*'s tiles, every channel's: it has been measured, and nothing reads them again."""
        with self._lock:
            for key in [k for k in self._tiles if k[0] == timepoint]:
                self._held -= self._tiles.pop(key).nbytes
                self._seen.discard(key)

    def summary(self) -> str:
        """One line on how the well's tiles were read, for the run log."""
        stacked = sorted({n for n in self.depths.values() if n > 1})
        stack = (f" (each a reduction of {stacked[0]} planes)" if len(stacked) == 1 else
                 f" (each a reduction of {stacked[0]} to {stacked[-1]} planes)" if stacked else "")
        parts = [f"{self.kept} tile(s) kept in memory between locating and measuring "
                 f"({self.budget / 2 ** 30:.1f} GB allowed for about {self.estimate / 2 ** 30:.1f} GB of tiles{stack})"]
        if self.refused:
            parts.append(f"{self.refused} without room, read again ({self.reread} re-read)")
        if self.copy_note:
            parts.append(f"the archive was {self.copy_note}" if self.copy else f"the archive was read in place: "
                                                                               f"{self.copy_note}")
        return "; ".join(parts)

    def close(self) -> None:
        """Close the archive, forget the tiles and remove the local copy. Idempotent."""
        self.reader.close()
        with self._lock:
            self._tiles.clear()
            self._held = 0
        if self._copy_fd is not None:
            os.close(self._copy_fd)
            self._copy_fd = None
        elif self.copy is not None:
            self.copy.unlink(missing_ok=True)
        self.copy = None


def kept_form(frame, spec, source) -> np.ndarray:
    """The 2-D image of *frame* (the float32 :func:`pipeline.io.load_2d_reduced` returns) in the form the cache keeps it.

    A read that is one stored plane (``frame.plane_index`` is not ``None``: a named plane, a best-focus plane, a phase
    channel's own sharpest plane) and a maximum projection are made of the member's own integers, so they go back to the
    member's dtype, which :func:`pipeline.zstack.native_dtype` does only where the cast loses nothing (an integer plane
    up to 24 bits), and take half the bytes of the float32. A mean is not a stored value and is kept as float32. *source*
    is the open member, whose header says its dtype.
    """
    if frame.plane_index is None and getattr(spec, "handling", None) != "max":
        return frame.image
    source.seek(0)
    return native_dtype(frame.image, stack_header(source)[2])


def read_native(source) -> np.ndarray:
    """One tile as a 2-D plane in its own dtype, from an open binary file, bytes or a path (the cache converts it to float32).

    Read by the shared reader (:func:`pipeline.zstack.read_plane`): a member of several pages gives its first, so
    a tile is never a ``(Z, H, W)`` array in the detector's hands; a colour image whose planes are equal is its
    grey plane, and one whose planes differ is refused with :class:`pipeline.zstack.ColourImageError`.
    """
    return read_page0_2d(source, getattr(source, "name", "a nanowell tile"))


# ── Geometry is split from measurement (a Z-stack run) ───────────────────────────────────────────────────────────────
#: The grid block's key naming the image the wells were located on, and its two values. Written only when a Z handling
#: is set (a 2-D run's record is unchanged), so an absent key means ``page0``.
GEOMETRY_IMAGE_KEY = "geometry_image"
GEOMETRY_PAGE0 = "page0"
GEOMETRY_PHASE_BEST_FOCUS = "phase_best_focus"
#: Each tile row of the grid block's ``tiles``: the stored plane (0-based, ``_index`` as everywhere) its phase image was
#: located on, and whether that is the first or last of the planes the run considered.
GEOMETRY_PLANE_KEY = "geometry_plane_index"
GEOMETRY_EDGE_KEY = "geometry_plane_edge"


def geometry_rule(z_spec) -> str:
    """The image every tile is located on: page 0 with no Z handling, else the phase channel's best-focus plane.

    Every handling locates on the best-focus plane, ``plane`` included: one rule for every handling is what lets a
    located well be compared with another run's, and reused, at all.
    """
    return GEOMETRY_PAGE0 if getattr(z_spec, "handling", None) is None else GEOMETRY_PHASE_BEST_FOCUS


def geometry_spec(z_spec) -> ZSpec | None:
    """The ``ZSpec`` the geometry read takes: best focus among the planes the run was asked to consider (its range and
    its stride), or ``None`` with no handling."""
    if getattr(z_spec, "handling", None) is None:
        return None
    return ZSpec("best_focus", None, z_spec.range_index, z_spec.step_every, z_spec.kept)


def tile_read_key(z_spec, *, phase: bool, focus_index: int | None) -> tuple:
    """What a tile cache key holds after the timepoint and the member: everything that makes two reads of one member
    different images, and nothing else, so two reads that give the same image share one entry.

    A phase read under ``max``, ``mean`` and ``best_focus`` is the geometry read (the phase channel takes its own best
    plane under all three), so its key is the geometry read's by construction; under ``plane`` it is the named plane.
    A fluorescence read is keyed on its reduction and, under ``best_focus``, on the plane the phase tile chose.
    """
    handling = getattr(z_spec, "handling", None)
    if handling is None:
        return (GEOMETRY_PAGE0,)
    window = (z_spec.range_index, z_spec.step_every)
    if phase:
        return ("phase", "plane", z_spec.plane_index, *window) if handling == "plane" else ("phase", "geometry", *window)
    if handling == "plane":
        return ("channel", "plane", z_spec.plane_index, *window)
    if handling == "best_focus":
        return ("channel", "best_focus", focus_index, *window)
    return ("channel", handling, *window)


def considered_planes(z_spec, frame: ReducedFrame) -> list[int]:
    """The acquisition indices of the planes the geometry read considered on *frame*'s member: the run's range and stride
    over its depth (its own ``kept`` planes), or ``[0]`` for a 2-D member."""
    if frame.planes_total <= 1:
        return [0]
    return geometry_spec(z_spec).with_kept(frame.kept).planes(frame.planes_total)


def geometry_frame(source, z_spec, *, name="") -> ReducedFrame:
    """The image a tile is located on, read from *source* (an open file, bytes or a path): page 0 with no handling, else
    the phase channel's best-focus plane among the planes the run considers (:func:`geometry_spec`).

    One function for the run (:class:`TileReads`) and for a preview that reads files rather than a :class:`WellTiles`
    cache, so Test detection locates on the image the run does. With no handling the frame holds the page-0 plane in its
    own dtype (:func:`read_native`) and nothing else.
    """
    spec = geometry_spec(z_spec)
    if spec is None:
        return ReducedFrame(read_native(source), None, None, None, 1)
    return load_2d_reduced(source, spec, phase=True, name=name)


def measure_phase_frame(source, z_spec, *, geometry: ReducedFrame | None, name="") -> ReducedFrame:
    """The phase image a tile is measured on (§8 Q9): the named plane under ``plane``, else the geometry frame itself
    (*geometry*, the frame already read, or read here when it is ``None``): under a projection and ``best_focus`` the
    phase channel is measured on the plane it was located on, and under no handling both are page 0."""
    if getattr(z_spec, "handling", None) == "plane":
        return load_2d_reduced(source, z_spec, phase=True, name=name)
    return geometry if geometry is not None else geometry_frame(source, z_spec, name=name)


def volume_stack_of(source, z_spec, *, name="") -> np.ndarray:
    """The planes the run considers on *source* (its range and stride) as one float32 ``(Z, Y, X)`` stack: what a Whole
    volume run measures a tile on. One function for the run (:meth:`TileReads.volume_stack`) and for a preview that reads
    files rather than a :class:`WellTiles` cache."""
    with open_stack(source) as st:
        if st.kind == "colour":
            raise colour_image_error(st)
        return considered_stack(st, z_spec, name)[0]


def tile_planes(z_spec, frame: ReducedFrame) -> tuple[list[int], int]:
    """``(the planes the geometry read considered on *frame*'s member, the plane it located on)``, both acquisition indices
    (:func:`considered_planes`; the plane is page 0 for a member with no reduction). The one rule of the two, for the run
    (:meth:`TileReads._record`) and for a preview that reads files."""
    return considered_planes(z_spec, frame), frame.plane_index if frame.plane_index is not None else 0


def volume_planes_of(considered: list[int], plane: int) -> tuple[list[int], int]:
    """``(the acquisition index of each plane of a tile's volume stack, the position of the plane the tile was located on
    in that list)``: the one rule of :meth:`TileReads.volume_planes`, which a preview shares. The position is not the
    plane's index: with a range or a stride the stack's first plane is not plane 0. *considered* and *plane* are
    :func:`tile_planes`'s; the plane is chosen among the considered ones, so its absence is an error."""
    return list(considered), considered.index(plane)


@dataclass(frozen=True)
class GeometrySource:
    """What ``run_well`` locates on: ``load(timepoint, tile)`` the geometry image and ``stamp(timepoint, grid)`` the
    grid block with the rule and the tile's plane written into it."""

    load: Callable
    stamp: Callable


@dataclass(frozen=True)
class VolumeSource:
    """What ``run_well`` measures a Whole volume run's tiles on: ``load(timepoint, tile)`` the tile's phase stack and
    ``planes(timepoint, tile)`` its ``(the acquisition index of each plane, the position of the locating plane)``."""

    load: Callable
    planes: Callable


class TileReads:
    """Which plane of each tile every read takes: one place, so the run's locating and measuring cannot disagree.

    *index* is ``(timepoint, fov) -> (phase member, [fluorescence members])`` (``nanowell_task._tile_index``). Locating
    reads :meth:`geometry`, each tile's sharpest phase plane among the planes the run considers; measuring reads
    :meth:`phase` (the same image under a projection, the named plane under ``plane``) and :meth:`channel` (the
    fluorescence, which follows the phase tile's plane under ``best_focus``: the plane is chosen once, on the
    segmentation channel, which a nanowell run's phase channel is). With no handling every read is page 0, as it was.
    A plane the stack does not have raises :class:`pipeline.io.PlaneRequestError` naming the member, so the well fails
    with its traceback rather than a tile going missing as if it had not been acquired.
    """

    def __init__(self, tiles: WellTiles, index: dict, z_spec=None):
        self.tiles, self.index, self.z_spec = tiles, index, z_spec
        self.handling = getattr(z_spec, "handling", None)
        self.planes: dict = {}                 # (timepoint, tile) -> stored plane index the geometry read took
        self.edges: dict = {}                  # (timepoint, tile) -> whether it is the first or last considered plane
        self.considered: dict = {}             # (timepoint, tile) -> the acquisition indices the geometry read considered

    # -- reads ---------------------------------------------------------------------------------------------------
    def _member(self, tp, tile, which: int | None) -> str | None:
        found = self.index.get((tp, tile))
        if found is None:
            return None
        if which is None:
            return found[0]
        return found[1][which] if which < len(found[1]) else None

    def _read(self, tp, member, spec, *, phase: bool, focus_index: int | None = None, record: tuple | None = None,
              frame_of: Callable | None = None):
        """``(cache key, read)`` of the tile read under *spec*: the key is the read's own (so the geometry read, which is
        a best-focus read, never answers for the named plane a ``plane`` run measures the phase on), and the read takes
        the open member and returns the 2-D image in the form the cache keeps it (:func:`kept_form`). *frame_of*
        ``(source, name) -> ReducedFrame`` is the module's own read of the image (:func:`geometry_frame`,
        :func:`measure_phase_frame`), so a preview reading files takes the same one; :func:`kept_form` is applied to
        the frame it returns."""
        key = (tp, Path(member).name, *tile_read_key(spec, phase=phase, focus_index=focus_index))

        def read(source):
            frame = (frame_of(source, member) if frame_of is not None else
                     load_2d_reduced(source, spec, phase=phase, focus_index=focus_index, name=member))
            if record is not None:
                self._record(record, frame)
            return kept_form(frame, spec, source)

        return key, read

    def _tile(self, tp, member, spec, *, phase: bool, focus_index: int | None = None, record: tuple | None = None,
              frame_of: Callable | None = None):
        """The tile read under *spec*, cached under the key of that read."""
        key, read = self._read(tp, member, spec, phase=phase, focus_index=focus_index, record=record,
                               frame_of=frame_of)
        return self.tiles.tile(key, member, read)

    def _geometry_of(self, source, name) -> ReducedFrame:
        return geometry_frame(source, self.z_spec, name=name)

    def _named_of(self, source, name) -> ReducedFrame:
        return measure_phase_frame(source, self.z_spec, geometry=None, name=name)

    def _record(self, tile_key, frame) -> None:
        considered, plane = tile_planes(self.z_spec, frame)
        self.planes[tile_key] = plane
        self.considered[tile_key] = considered
        self.edges[tile_key] = frame.planes_total > 1 and plane in (considered[0], considered[-1])

    def geometry(self, tp, tile) -> np.ndarray | None:
        """The image the tile is located on: page 0 with no handling, else its sharpest phase plane."""
        member = self._member(tp, tile, None)
        if member is None:
            return None
        if self.handling is None:
            return self.tiles.tile((tp, Path(member).name, *tile_read_key(None, phase=True, focus_index=None)),
                                   member, read_native)
        spec = geometry_spec(self.z_spec)
        if self.handling != "plane" or (tp, tile) in self.planes:
            return self._tile(tp, member, spec, phase=True, record=(tp, tile), frame_of=self._geometry_of)
        # Under ``plane`` the phase member is read twice, the plane the wells are located on now and the named plane they
        # are measured on later: both come from one read of the member from the archive.
        key, geometry = self._read(tp, member, spec, phase=True, record=(tp, tile), frame_of=self._geometry_of)
        named_key, named = self._read(tp, member, self.z_spec, phase=True, frame_of=self._named_of)
        return self.tiles.tiles(member, {key: geometry, named_key: named})[key]

    def phase(self, tp, tile) -> np.ndarray | None:
        """The phase image the tile is measured on (§8 Q9): the geometry image under a projection and ``best_focus``
        (one read), the named plane under ``plane``."""
        if self.handling == "volume":                     # MUTATION: page 0
            stack = self.volume_stack(tp, tile)
            return None if stack is None else stack[0]
        if self.handling != "plane":
            return self.geometry(tp, tile)
        member = self._member(tp, tile, None)
        if member is None:
            return None
        return self._tile(tp, member, self.z_spec, phase=True, frame_of=self._named_of)

    def plane_of(self, tp, tile) -> int | None:
        """The plane the tile was located on, reading the geometry image first when it is not yet known."""
        if (tp, tile) not in self.planes and self.handling is not None:
            self.geometry(tp, tile)
        return self.planes.get((tp, tile))

    def volume_stack(self, tp, tile, position: int | None = None) -> np.ndarray | None:
        """The tile's planes the run considers (its range and stride) as one float32 ``(Z, Y, X)`` stack: the phase channel
        (*position* ``None``) or fluorescence channel *position*. For a Whole volume run, whose measurements read every
        plane; the geometry image (:meth:`geometry`) stays the one plane the wells are located on, and
        :meth:`volume_planes` says which of the stack's planes that is. The member is read once for the stack, from the
        same cache every other read of it is kept in. ``None`` when the tile has no such member."""
        member = self._member(tp, tile, position)
        if member is None:
            return None
        key = (tp, Path(member).name, "volume", self.z_spec.range_index, self.z_spec.step_every)

        return self.tiles.tile(key, member, lambda source: volume_stack_of(source, self.z_spec, name=member))

    def volume_planes(self, tp, tile) -> tuple[list[int], int] | None:
        """``(the acquisition index of each plane of the tile's volume stacks, the position among them of the plane the
        tile was located on)``; ``None`` when the tile has no phase member. Reads the geometry image first when it is not
        yet known."""
        plane = self.plane_of(tp, tile)
        if plane is None:
            return None
        considered = self.considered[(tp, tile)]
        return volume_planes_of(considered, plane)

    def channel(self, position: int) -> Callable:
        """The loader of fluorescence channel *position*: ``f(timepoint, tile) -> image | None``; in a Whole volume run
        the channel's ``(Z, Y, X)`` stack (:meth:`volume_stack`), since the run measures every plane of it."""
        def load(tp, tile) -> np.ndarray | None:
            member = self._member(tp, tile, position)
            if member is None:
                return None
            if self.handling == "volume":
                return self.volume_stack(tp, tile, position)
            if self.handling is None:
                return self.tiles.tile((tp, Path(member).name, *tile_read_key(None, phase=False, focus_index=None)),
                                       member, read_native)
            if member == self._member(tp, tile, None):
                # The phase channel quantified as a channel of its own (``PHASE_integrated``...) is read as the phase
                # image the tile is measured on, never reduced as fluorescence: a projection of brightfield is not an
                # image anyone reads (§8 Q9, ``pipeline.io.load_2d_reduced``'s phase rule), and it is the same read.
                return self.phase(tp, tile)
            follow = self.plane_of(tp, tile) if self.handling == "best_focus" else None
            return self._tile(tp, member, self.z_spec, phase=False, focus_index=follow)
        return load

    # -- the record ----------------------------------------------------------------------------------------------
    def stamp(self, tp, grid: dict) -> dict:
        """*grid* with the rule at block level and each tile row's plane and edge flag, written in place and returned.

        A run with no handling, and a grid with nothing in it (a timepoint that was not located: ``run_well`` tells it
        by the empty dict), come back unchanged.
        """
        if self.handling is None or not grid:
            return grid
        grid[GEOMETRY_IMAGE_KEY] = geometry_rule(self.z_spec)
        for row in grid.get("tiles") or ():
            key = (tp, row.get("tile"))
            row[GEOMETRY_PLANE_KEY] = self.planes.get(key)
            row[GEOMETRY_EDGE_KEY] = self.edges.get(key)
        return grid

    def geometry_source(self) -> GeometrySource:
        return GeometrySource(self.geometry, self.stamp)

    def volume_source(self) -> VolumeSource | None:
        """The run's :class:`VolumeSource` when it measures a Whole volume, else ``None``."""
        return VolumeSource(self.volume_stack, self.volume_planes) if self.handling == "volume" else None
