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
nothing downstream can tell the cache is there except by the time it takes. Stdlib, numpy and tifffile only.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from pipeline.node_disk import (  # noqa: F401 — re-exported: callers and tests read them here
    MEMORY_FILESYSTEMS, NETWORK_FILESYSTEMS, NODE_SCRATCH_MOUNT, _unescape, filesystem_type, is_network)
from pipeline.file_lock import exclusive_file_lock
from pipeline.io import ReducedFrame, load_2d_reduced
from pipeline.zip_members import ZipMemberReader
from pipeline.zstack import ZSpec, read_page0_2d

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


def _phase_bytes(zip_path: Path, names) -> int:
    """The uncompressed size of the archive's members among *names* (by basename): about what they decode to."""
    wanted = {Path(n).name for n in names}
    with zipfile.ZipFile(zip_path) as archive:
        return sum(info.file_size for info in archive.infolist() if Path(info.filename).name in wanted)


class WellTiles:
    """One well's archive, opened for its run, and its phase tiles kept between locating and measuring.

    *phase_names* are the members holding the tiles (any path whose basename names one), which size the estimate. *budget* is the bytes
    the cache may hold; ``None`` asks ``nanowell_parallel.worker_memory_budget`` for the worker's share, and a
    machine that cannot say keeps nothing, as before. *local_dir* is where a copy may go (default
    :func:`local_temp_dir`); *workers* is how many workers may be copying at once (default the run's).
    """

    def __init__(self, zip_path: Path | str, well: str, phase_names, *, budget: int | None = None,
                 local_dir: Path | None = None, workers: int | None = None, network: bool | None = None):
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
        self.estimate = _phase_bytes(self.zip_path, phase_names)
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
        when there is room."""
        with self._lock:
            native = self._tiles.get(key)
        if native is None:
            native = np.asarray(read(self.reader.open(member)))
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
        return np.array(native, dtype=np.float32)

    def release(self, timepoint) -> None:
        """Forget *timepoint*'s tiles, every channel's: it has been measured, and nothing reads them again."""
        with self._lock:
            for key in [k for k in self._tiles if k[0] == timepoint]:
                self._held -= self._tiles.pop(key).nbytes
                self._seen.discard(key)

    def summary(self) -> str:
        """One line on how the well's tiles were read, for the run log."""
        parts = [f"{self.kept} tile(s) kept in memory between locating and measuring "
                 f"({self.budget / 2 ** 30:.1f} GB allowed for about {self.estimate / 2 ** 30:.1f} GB of tiles)"]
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


def read_native(source) -> np.ndarray:
    """One tile as a 2-D plane in its own dtype, from an open binary file, bytes or a path (what
    ``nanowell_task._read_tif`` converts to float32).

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


@dataclass(frozen=True)
class GeometrySource:
    """What ``run_well`` locates on: ``load(timepoint, tile)`` the geometry image and ``stamp(timepoint, grid)`` the
    grid block with the rule and the tile's plane written into it."""

    load: Callable
    stamp: Callable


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

    # -- reads ---------------------------------------------------------------------------------------------------
    def _member(self, tp, tile, which: int | None) -> str | None:
        found = self.index.get((tp, tile))
        if found is None:
            return None
        if which is None:
            return found[0]
        return found[1][which] if which < len(found[1]) else None

    def _tile(self, tp, member, spec, *, phase: bool, focus_index: int | None = None, record: tuple | None = None,
              frame_of: Callable | None = None):
        """The tile read under *spec*, cached under the key of that read (so the geometry read, which is a best-focus
        read, never answers for the named plane a ``plane`` run measures the phase on). *frame_of* ``(source, name) ->
        ReducedFrame`` is the module's own read of the image (:func:`geometry_frame`, :func:`measure_phase_frame`), so
        a preview reading files takes the same one."""
        key = (tp, Path(member).name, *tile_read_key(spec, phase=phase, focus_index=focus_index))

        def read(source):
            frame = (frame_of(source, member) if frame_of is not None else
                     load_2d_reduced(source, spec, phase=phase, focus_index=focus_index, name=member))
            if record is not None:
                self._record(record, frame)
            return frame.image

        return self.tiles.tile(key, member, read)

    def _record(self, tile_key, frame) -> None:
        considered = geometry_spec(self.z_spec).with_kept(frame.kept).planes(frame.planes_total) if frame.planes_total > 1 else [0]
        plane = frame.plane_index if frame.plane_index is not None else 0
        self.planes[tile_key] = plane
        self.edges[tile_key] = frame.planes_total > 1 and plane in (considered[0], considered[-1])

    def geometry(self, tp, tile) -> np.ndarray | None:
        """The image the tile is located on: page 0 with no handling, else its sharpest phase plane."""
        member = self._member(tp, tile, None)
        if member is None:
            return None
        if self.handling is None:
            return self.tiles.tile((tp, Path(member).name, *tile_read_key(None, phase=True, focus_index=None)),
                                   member, read_native)
        return self._tile(tp, member, geometry_spec(self.z_spec), phase=True, record=(tp, tile),
                          frame_of=lambda source, name: geometry_frame(source, self.z_spec, name=name))

    def phase(self, tp, tile) -> np.ndarray | None:
        """The phase image the tile is measured on (§8 Q9): the geometry image under a projection and ``best_focus``
        (one read), the named plane under ``plane``."""
        if self.handling != "plane":
            return self.geometry(tp, tile)
        member = self._member(tp, tile, None)
        if member is None:
            return None
        return self._tile(tp, member, self.z_spec, phase=True,
                          frame_of=lambda source, name: measure_phase_frame(source, self.z_spec, geometry=None, name=name))

    def plane_of(self, tp, tile) -> int | None:
        """The plane the tile was located on, reading the geometry image first when it is not yet known."""
        if (tp, tile) not in self.planes and self.handling is not None:
            self.geometry(tp, tile)
        return self.planes.get((tp, tile))

    def channel(self, position: int) -> Callable:
        """The loader of fluorescence channel *position*: ``f(timepoint, tile) -> image | None``."""
        def load(tp, tile) -> np.ndarray | None:
            member = self._member(tp, tile, position)
            if member is None:
                return None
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
