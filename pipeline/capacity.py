"""Disk-capacity accounting for a run: what it will need, and what it has left.

A run touches two volumes, and neither of them is measured by looking at the
inputs:

* **Scratch** (``pipeline.io.scratch_base_for``) carries the transient working
  set — the extracted input TIFs plus roughly six intermediate images per
  FOV-group, written as float32 — for as many wells as ``--workers`` runs at
  once. It defaults to ``scratch`` in the app's folder (``~/.allwell/scratch``,
  ``%LOCALAPPDATA%\\allwell\\scratch`` on Windows) — the *system* volume, which
  is usually not the volume holding the dataset.
* **The output volume** carries the durable results: a ``<well>_out.zip`` and a
  per-well CSV for every well, and those accumulate for the whole plate rather
  than being reclaimed between wells.

The inputs are compressed archives of 16-bit pixels; everything above is
uncompressed float32 while it is being written. "There are gigabytes free next
to my data" therefore says very little about whether the run can finish, and a
plate can exhaust a volume tens of times the size of its own input. This module
is the one place that turns that into numbers the run can act on:

* :func:`sample_image_bytes` reads one image's *uncompressed* size out of the
  dataset — from a loose TIF, or from a well archive's central directory, which
  costs one open and no extraction.
* :func:`preflight_scratch_space` sizes the transient working set and the
  durable plate output against the free space on the volume(s) that hold them,
  before a single image is read.
* :class:`OutputCapacityMonitor` replaces the up-front estimate with a
  measurement as soon as the first well lands: it projects the remaining plate
  from the output already written and warns while there is still time to act.
* :func:`enospc_message` turns a bare ``[Errno 28]`` into a sentence naming the
  volume, its free space, and the fact that the scratch churn may be sharing it.

Stdlib-only and Qt-free: the pipeline imports this on the remote worker, so it
must not pull in the imaging stack (``pipeline.io`` imports *this*, not the
other way round).
"""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path
import sys as _sys

from util.image_exts import is_run_input_member
from util.disk_space import (
    directory_bytes,
    free_bytes,
    same_volume,
    space_message as enospc_message,
)

__all__ = [
    "ALLOW_LOW_DISK_HELP",
    "OutputCapacityMonitor",
    "directory_bytes",
    "enospc_message",
    "estimate_group_scratch_bytes",
    "estimate_well_output_bytes",
    "free_bytes",
    "preflight_scratch_for_run",
    "preflight_scratch_space",
    "project_output_shortfall",
    "sample_image_bytes",
    "sample_image_planes",
]

_log = logging.getLogger(__name__)

_GIB = float(1 << 30)


def _gib(n: float) -> str:
    """*n* bytes as a GiB string, for a log line a user has to act on."""
    return f"{n / _GIB:.1f} GiB"


# ── Sizing the dataset ──────────────────────────────────────────────────────

def _largest_member(input_dir: Path, image_exts):
    """The input image :func:`sample_image_bytes` sizes the run from, as ``(size, where, member)``.

    For a loose image *where* is its path and *member* is ``None``; for a well archive *where* is the zip and
    *member* the chosen member's name; ``(0, None, None)`` when nothing can be measured. One function chooses the
    member, so the byte size and the plane count (:func:`sample_image_planes`) can never describe two different
    images.
    """
    input_dir = Path(input_dir)
    exts = {e.lower() for e in image_exts}
    # The largest, as :func:`sample_image_bytes` says — the loose branch used to
    # return the *first* in sorted order, which is not the same thing and on a
    # macOS-copied plate is not even close. `._Plate_A01_F1.tif` is an
    # AppleDouble sidecar of a few kilobytes and its name sorts before every
    # real image, so a plate whose frames are 112 MB was sized from 4 KB: a
    # 27,000-fold under-estimate, in the one check that exists to stop a run
    # filling the volume. `is_run_input_member` is what excludes it; the max is
    # what makes the sentence true for a thumbnail that is not a sidecar.
    loose, loose_path = 0, None
    for f in sorted(input_dir.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in exts:
            continue
        if not is_run_input_member(f.name):
            continue
        try:
            size = f.stat().st_size
        except OSError:
            continue
        if size > loose:
            loose, loose_path = size, f
    if loose:
        return loose, loose_path, None
    # Any case of `.zip`, as `input_layout.find_well_zips` reads them: `A01.ZIP` is a well the run processes.
    for zip_path in sorted(p for p in (input_dir.iterdir() if input_dir.is_dir() else ())
                           if p.suffix.lower() == ".zip" and p.is_file()):
        try:
            with zipfile.ZipFile(zip_path) as zf:
                # The same filter as the loose branch. A zip written on a Mac
                # carries `__MACOSX/._<name>` beside every member, and those
                # have an image suffix and a tiny `file_size`.
                members = [
                    info for info in zf.infolist()
                    if not info.is_dir()
                    and Path(info.filename).suffix.lower() in exts
                    and is_run_input_member(info.filename)
                ]
        except (OSError, zipfile.BadZipFile):
            continue
        if members:
            best = max(members, key=lambda info: info.file_size)
            return best.file_size, zip_path, best.filename
    return 0, None, None


def sample_image_bytes(input_dir: Path, image_exts) -> int:
    """Uncompressed bytes of one input image, or 0 when none can be measured.

    Loose images are stat'ed. A zip-mode dataset — ``in/<WELL>.zip``, which is
    the layout the pipeline actually segments from — is read from the archive's
    central directory instead, so the number is the *uncompressed* member size
    without extracting anything. That distinction is the whole point: the
    archives are the only compressed copy in the run, and every byte the
    pipeline writes is uncompressed pixels derived from them.

    The largest member wins rather than the first: a well archive routinely
    carries a thumbnail or a single-channel snapshot alongside its full frames,
    and sizing the run from that would under-estimate the need this exists to
    catch. For a Z stack the member's size is every plane's; see
    :func:`sample_image_planes` for how many that is.
    """
    return _largest_member(input_dir, image_exts)[0]


def sample_image_planes(input_dir: Path, image_exts) -> int:
    """How many planes the member :func:`sample_image_bytes` sized from holds: 1 for a 2-D image, a non-TIFF, or
    anything that cannot be read.

    Only the TIFF's header and page directory are read (``zstack.page_count`` decodes no pixel). The preflight is
    best-effort, so a read error is logged at debug and counts one plane, never raised.
    """
    _size, where, member = _largest_member(input_dir, image_exts)
    if where is None:
        return 1
    try:
        # heavy: would load numpy, tifffile
        from pipeline import zstack          # numpy and tifffile: imported when a plane count is asked for
        if member is None:
            return max(1, int(zstack.page_count(where)))
        with zipfile.ZipFile(where) as zf, zf.open(member) as fh:
            return max(1, int(zstack.page_count(fh)))
    except Exception as exc:                 # best-effort: any failure to read a header is one plane
        _log.debug("Plane count of %s%s unreadable (%s); counting one plane", where,
                   f"::{member}" if member else "", exc)
        return 1


#: Said whenever a free-space figure is quoted back to a user, because the
#: number will not match the one their file manager shows. ``statvfs`` reports
#: what is claimable *now*; macOS counts caches and local snapshots as
#: purgeable and includes them in Finder's "available", so the gap is routinely
#: several GB. Without this the check looks broken to anyone who cross-checks it.
_FREE_IS_CLAIMABLE_NOW = (
    "The free figure is what the filesystem reports as immediately available, "
    "which on macOS reads lower than Finder's — Finder counts purgeable caches "
    "and snapshots that are not claimable until something asks for the space."
)

#: Why the override exists, worded once. Both the CLI flag's ``--help`` and the
#: Analyze checkbox's tooltip read from here, so the explanation of when it is
#: safe to overrule the check cannot say two different things.
ALLOW_LOW_DISK_HELP = (
    "Start the run even when the disk check estimates it will not fit.\n\n"
    "That estimate is rough. It sizes from the largest image in the plate and "
    "gives no credit for compression, which overshoots; it also models a flat "
    "number of intermediates per FOV-group when several of them are written "
    "per channel, which undershoots on a plate with many channels. And the "
    "free-space figure it is compared against is what the filesystem reports "
    "as claimable right now, which on macOS reads lower than Finder's (Finder "
    "counts purgeable caches and snapshots). So the check can refuse a run "
    "that would have finished.\n\n"
    "It exists because a run that fills its volume part-way dies with an "
    "unexplained 'No space left on device' after hours of work, so leave this "
    "off unless a refusal looks wrong. Moving the scratch directory or "
    "lowering the worker count is the better fix when the volume really is "
    "tight."
)

# Intermediates written per FOV-group (corrected + top-hat per channel, the
# label image, the overlay). Deliberately conservative — under-estimating the
# need is the failure this exists to prevent.
_INTERMEDIATES_PER_GROUP = 6
# float32 intermediates against 16-bit inputs.
_INTERMEDIATE_WIDENING = 2.0


def _intermediate_sample(sample: int, planes: int, keeps_planes: bool) -> int:
    """The bytes one intermediate image is sized from: the member's own size when every plane is kept (a volume
    run, whose intermediates are whole volumes) or the member is one plane, else one plane of it (under every
    reduction the top-hat, labels and corrected images are one plane each)."""
    return sample if keeps_planes else sample // max(1, int(planes))


def estimate_group_scratch_bytes(sample_image_bytes: int, n_channels: int, *, planes: int = 1,
                                 keeps_planes: bool = False) -> int:
    """Transient scratch one FOV-group needs: its inputs plus its intermediates.

    The inputs are the whole member per channel, every plane, because the whole member is staged. The
    intermediates are one plane each when the member holds *planes* planes and the run reduces them, and whole
    volumes when *keeps_planes* (a volume run)."""
    sample = max(0, int(sample_image_bytes))
    inputs = sample * max(1, int(n_channels))
    per_image = _intermediate_sample(sample, planes, keeps_planes)
    intermediates = int(per_image * _INTERMEDIATE_WIDENING * _INTERMEDIATES_PER_GROUP)
    return inputs + intermediates


def estimate_well_output_bytes(
    sample_image_bytes: int, groups_per_well: int, *, planes: int = 1, keeps_planes: bool = False
) -> int:
    """Durable output one well leaves on the output volume.

    ``<well>_out.zip`` holds the same intermediates the scratch staging did, so
    the estimate is the staging's intermediate half — with **no credit for
    deflate**. Compressed microscopy pixels are close to incompressible and the
    achieved ratio varies by orders of magnitude between a sparse mask and a
    dense fluorescence frame, so any assumed ratio would be a number invented
    here rather than measured. Over-estimating is why the output half of
    :func:`preflight_scratch_space` only ever warns, and why
    :class:`OutputCapacityMonitor` replaces this with a measurement as soon as
    the first well has actually been written.
    """
    sample = _intermediate_sample(max(0, int(sample_image_bytes)), planes, keeps_planes)
    per_group = int(sample * _INTERMEDIATE_WIDENING * _INTERMEDIATES_PER_GROUP)
    return per_group * max(1, int(groups_per_well))


# ── Up-front preflight ──────────────────────────────────────────────────────

#: How to move the scratch, by who is reading. A run on this computer (the
#: desktop app, or a command line) is moved by ``ALLWELL_SCRATCH_DIR`` or the
#: Analyze tab's field. A run the app sent to a host never receives that field
#: (``RemoteRunner._build_remote_argv`` drops ``--scratch_dir``); its scratch is
#: the host's *Remote scratch dir*, exported as ``ALLWELL_SCRATCH_DIR``.
_MOVE_IT = {
    False: ("Scratch is not the dataset volume: set ALLWELL_SCRATCH_DIR (or the "
            "Analyze tab's Scratch folder, under Advanced) to move it."),
    True: ("Scratch is not the dataset volume: set the host's Remote scratch dir "
           "(Remotes, under Advanced (remote paths)) to move it — the Analyze "
           "tab's Scratch folder is for runs on this computer and is not sent "
           "to a host."),
}


def _scratch_needs(sample_image_bytes: int, n_channels: int, groups_per_well: int,
                   concurrent_wells: int, *, planes: int = 1,
                   keeps_planes: bool = False) -> tuple[int, int, int]:
    """``(per FOV-group, per well, the whole run at once)`` bytes of transient scratch."""
    per_group = estimate_group_scratch_bytes(sample_image_bytes, n_channels, planes=planes,
                                             keeps_planes=keeps_planes)
    per_well = per_group * max(1, int(groups_per_well))
    return per_group, per_well, per_well * max(1, int(concurrent_wells))


def _room(base: Path, per_well: int, need: int) -> int:
    """How much of the run *base* holds: 0 not one well (the refusal), 1 one well but not every well at once (the
    warning), or nothing known; 2 all of it."""
    free = free_bytes(Path(base) / "probe")
    if free is None:
        return 1
    return 0 if free < per_well else 1 if free < need else 2


def _leave_a_disk_too_small(scratch_base: Path, alternative, *, per_well: int, need: int,
                            concurrent: int, groups: int, log) -> Path:
    """The scratch base the run checks: *scratch_base*, or the one *alternative* offers when that holds more of the
    run's estimated working set (:func:`_room`).

    *alternative* is ``None`` or a callable giving ``None`` or ``(base, move)``: where the scratch would go instead,
    and a callable that moves it there. ``pipeline.io`` offers one only for a node-local disk the run chose for
    itself against a fixed floor (:data:`pipeline.node_disk.LOCAL_SCRATCH_MIN_FREE`), before this estimate existed —
    never for a folder the run was given. A disk that cleared the floor but cannot hold the run would otherwise
    refuse, or warn about, a run the shared default had room for. When neither holds more, the node's disk stays:
    it is off the shared filesystem the run's heartbeat goes through."""
    offer = alternative() if alternative is not None else None
    if offer is None:
        return scratch_base
    other, move = offer
    if _room(other, per_well, need) <= _room(scratch_base, per_well, need):
        return scratch_base
    move()
    here = free_bytes(Path(scratch_base) / "probe")
    log.info("Scratch moves off the node's own disk %s (%s free) to %s: the run needs about %s of scratch "
             "(%d well(s) at once, %d FOV-group(s) each)", scratch_base,
             "unknown" if here is None else _gib(here), other, _gib(need), concurrent, groups)
    return other


def preflight_scratch_space(
    scratch_base: Path,
    *,
    sample_image_bytes: int,
    n_channels: int,
    groups_per_well: int,
    concurrent_wells: int,
    output_dir: Path | None = None,
    n_wells: int = 0,
    sent_to_a_host: bool = False,
    planes: int = 1,
    keeps_planes: bool = False,
) -> tuple[bool, str]:
    """Is there room for this run? ``(ok, message)``.

    ``ok`` is False only when the scratch volume cannot hold even a single
    well's staging — a run that starts there cannot finish, and saying so now
    beats thousands of dropped FOV-groups. Everything else returns True with a
    warning, because the estimates are deliberately rough and refusing to start
    on a heuristic would be worse than the risk they guard.

    When *output_dir* is given the durable plate output is checked too. The two
    needs are summed against one free figure when scratch and output share a
    volume — the default configuration, where the default scratch and an
    output directory under the home volume compete for the same bytes, and
    checking either alone says the run fits when it does not.

    *sent_to_a_host* names the setting that moves the scratch of a run the app
    sent to a remote host — the host's scratch folder in Remotes — rather than
    the Analyze tab's, which is never sent there (:data:`_MOVE_IT`).

    *planes* and *keeps_planes* are the Z-stack arguments of :func:`estimate_group_scratch_bytes`.
    """
    free = free_bytes(scratch_base / "probe")
    if free is None:
        return True, ""
    per_group, per_well, scratch_need = _scratch_needs(
        sample_image_bytes, n_channels, groups_per_well, concurrent_wells,
        planes=planes, keeps_planes=keeps_planes)
    move_it = _MOVE_IT[bool(sent_to_a_host)]
    where = (
        f"{_gib(free)} free on {scratch_base} — the run needs about "
        f"{_gib(scratch_need)} there ({concurrent_wells} well(s) at once, "
        f"{groups_per_well} FOV-group(s) each). {move_it}"
    )
    if free < per_well:
        # Quote the figure this test actually used. The sentence above
        # describes ``scratch_need`` — every well staging at once — so pairing
        # it with "even one well" reported the whole-run figure as the
        # shortfall, when what failed the comparison was the per-well one — a
        # number ``--workers`` times smaller, never shown — and left
        # the one remedy that would have fixed it (fewer workers is irrelevant
        # here; a bigger volume is not) unstated.
        return False, (
            f"Not enough scratch space to process even one well: "
            f"{_gib(free)} free on {scratch_base}, and one well needs about "
            f"{_gib(per_well)} of transient staging ({groups_per_well} "
            f"FOV-group(s) at {_gib(per_group)} each). The whole run would "
            f"want about {_gib(scratch_need)} with {concurrent_wells} well(s) "
            f"staging at once. {move_it} "
            f"{_FREE_IS_CLAIMABLE_NOW} "
            # Both audiences in one sentence: this module has no idea which one
            # is reading it. A CLI run sees a flag it can pass and a
            # parenthesised note about where the same switch lives in the GUI;
            # a GUI run sees the control it can tick, named exactly as the form
            # labels it, and the flag it corresponds to.
            f"To start anyway, pass --allow_low_disk on the command line, or "
            f"in Analyze tick Advanced → “Start even if the disk looks "
            f"too small”."
        )

    output_need = 0
    shared = False
    if output_dir is not None and int(n_wells) > 0:
        output_need = estimate_well_output_bytes(
            sample_image_bytes, groups_per_well, planes=planes,
            keeps_planes=keeps_planes) * int(n_wells)
        shared = same_volume(Path(scratch_base), Path(output_dir))

    if shared and free < scratch_need + output_need:
        return True, (
            f"Disk space is tight and the run may stop part-way with 'No space "
            f"left on device': {_gib(free)} free on the volume holding BOTH the "
            f"scratch staging ({scratch_base}) and the output ({output_dir}). "
            f"The run needs about {_gib(scratch_need)} of transient staging plus "
            f"roughly {_gib(output_need)} of results for {n_wells} well(s) — the "
            f"results accumulate for the whole plate and are not reclaimed "
            f"between wells. {move_it}"
        )
    if free < scratch_need:
        return True, f"Scratch space is tight and FOV-groups may fail part-way: {where}"
    if output_need:
        out_free = free_bytes(Path(output_dir) / "probe")
        if out_free is not None and out_free < output_need:
            return True, (
                f"The output volume may fill before the plate finishes: "
                f"{_gib(out_free)} free on {output_dir}, and {n_wells} well(s) of "
                f"results are roughly {_gib(output_need)}. Results accumulate for "
                f"the whole plate — nothing is reclaimed between wells."
            )
    return True, ""


def preflight_scratch_for_run(
    scratch_base: Path,
    input_dir: Path,
    *,
    n_wells: int,
    n_channels: int,
    workers: int,
    image_exts,
    count_groups,
    log,
    output_dir: Path | None = None,
    allow_low_disk: bool = False,
    alternative=None,
    sent_to_a_host: bool = False,
    z_handling: str | None = None,
) -> None:
    """Warn — or refuse to start — when the run cannot fit on its volumes.

    Sized from this dataset rather than a constant: :func:`sample_image_bytes`
    gives the per-image byte size (from a loose TIF *or* a well archive's
    central directory), *count_groups* (the run's own field × timepoint
    enumeration) gives the FOV-groups per well, and *workers* gives how many
    wells stage at once. Exits only when there is not room for a single well,
    which cannot succeed; everything else warns.

    *allow_low_disk* downgrades that refusal to a warning. Both sides of the
    comparison lean the same way: the estimate takes the *largest* member and
    gives no credit for deflate, while the free figure is ``statvfs``-available,
    which on APFS excludes purgeable space and so reads well under what the
    machine will actually hand over — one Mac measured at 14.3 GB in Finder
    reported 6.0 GiB here. Two conservative numbers meeting at a hard exit can
    refuse a
    run that would have finished, and no heuristic should be able to lock
    someone out of their own data with no way past it.

    *alternative* lets the check move the run off a node-local disk it chose
    for itself (:func:`_leave_a_disk_too_small`); *sent_to_a_host* is
    :func:`preflight_scratch_space`'s.

    A Z stack is sized per plane for the intermediates (:func:`sample_image_planes`), unless *z_handling* is a
    volume run (``zstack.EVERY_PLANE``), whose intermediates are whole volumes.
    """
    log.info("Scratch  : %s", scratch_base)
    if n_wells <= 0:
        return
    sample = sample_image_bytes(input_dir, image_exts)
    if sample <= 0:
        return                       # nothing measurable in the input
    try:
        groups_per_well = int(count_groups())
    except Exception:
        groups_per_well = 1
    groups, concurrent = max(1, groups_per_well), max(1, min(workers, n_wells))
    planes = sample_image_planes(input_dir, image_exts)
    # heavy: would load numpy, tifffile
    from pipeline import zstack
    keeps_planes = z_handling in zstack.EVERY_PLANE
    if planes > 1:
        log.info("Sized from a stack of %d planes (%s).", planes,
                 "whole volumes per intermediate" if keeps_planes else "one plane per intermediate")
    _per_group, per_well, need = _scratch_needs(sample, n_channels, groups, concurrent,
                                                planes=planes, keeps_planes=keeps_planes)
    scratch_base = _leave_a_disk_too_small(scratch_base, alternative, per_well=per_well, need=need,
                                           concurrent=concurrent, groups=groups, log=log)
    ok, message = preflight_scratch_space(
        scratch_base,
        sample_image_bytes=sample,
        n_channels=n_channels,
        groups_per_well=groups,
        concurrent_wells=concurrent,
        output_dir=output_dir,
        n_wells=n_wells,
        sent_to_a_host=sent_to_a_host,
        planes=planes,
        keeps_planes=keeps_planes,
    )
    if not ok and allow_low_disk:
        log.warning("%s Continuing anyway (--allow_low_disk).", message)
        return
    if not ok:
        log.error("%s Exiting before processing anything.", message)
        _sys.exit(2)
    if message:
        log.warning("%s", message)


# ── Mid-run projection ──────────────────────────────────────────────────────

def project_output_shortfall(
    *,
    written: int,
    wells_done: int,
    wells_total: int,
    free: int | None,
    output_dir: Path,
) -> str | None:
    """Warning text when the wells still to come will not fit, else ``None``.

    The per-well figure is *measured* — the output actually on disk divided by
    the wells that produced it — so unlike the up-front estimate it carries the
    real compression ratio, the real FOV count, and the real channel set.
    """
    if free is None or wells_done <= 0 or wells_total <= wells_done or written <= 0:
        return None
    per_well = written / wells_done
    remaining = wells_total - wells_done
    need = per_well * remaining
    if need <= free:
        return None
    return (
        f"The output volume will not hold the rest of this plate: {_gib(free)} "
        f"free on {output_dir}, and the {remaining} well(s) still to run need "
        f"about {_gib(need)} at the {_gib(per_well)} per well measured from the "
        f"{wells_done} already written. The run will start failing wells with "
        f"'No space left on device'. Free space now — the wells already written "
        f"are complete, and re-running with --incremental resumes the rest."
    )


class OutputCapacityMonitor:
    """Projects the plate's remaining output need from the wells already written.

    Fed one call per completed well by the worker pool. It walks the output
    directory (a few dozen entries, once per well) rather than trusting an
    estimate, and warns at most once — the point is to reach the user while
    there is still room to act, not to repeat itself for every remaining well.

    The measurement is the bytes this run has *added* to the output directory,
    not the directory's total. The directory routinely holds output this run
    did not write — earlier batches of a batched plate, the wells an
    incremental re-run skips, a previous run's results — and dividing all of
    that by the wells finished so far turned one well of a 12-well batch into
    "187.1 GiB per well" on a plate whose wells each wrote about 4 GB, and a
    warning that the plate would not fit when it fitted comfortably. So the directory is sized once
    when the monitor is built and every projection is taken from the growth
    since then.
    """

    def __init__(self, output_dir: Path, total_wells: int, *, log) -> None:
        self._output_dir = Path(output_dir)
        self._total = max(0, int(total_wells))
        self._log = log
        self._done = 0
        self._warned = False
        # Only worth a directory walk when a projection could ever be made.
        self._baseline = directory_bytes(self._output_dir) if self._total > 1 else 0

    def well_done(self) -> None:
        """Record a finished well and warn if the remainder will not fit."""
        self._done += 1
        if self._warned or self._done >= self._total:
            return
        message = project_output_shortfall(
            # Clamped: an incremental re-run rewrites archives in place and a
            # remote Fetcher deletes them as they download, so the directory
            # can shrink. A negative growth is "nothing measured yet", which
            # projects nothing rather than a nonsense figure.
            written=max(0, directory_bytes(self._output_dir) - self._baseline),
            wells_done=self._done,
            wells_total=self._total,
            free=free_bytes(self._output_dir / "probe"),
            output_dir=self._output_dir,
        )
        if message:
            self._warned = True
            self._log.warning("%s", message)
