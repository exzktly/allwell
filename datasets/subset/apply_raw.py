"""Qt-free execution of a Subset plan whose source holds only ``in/`` — into a new folder, or in place.

A raw dataset is its per-well archives plus what sits beside them in ``in/``: the acquisition record
(``acquisition.json``), the nanowell anchors set by hand, and at the root the converters' record of short wells
(``INCOMPLETE_WELLS.txt``). Each of those describes the images, so each is cut to the images kept — the record
through ``util.acquisition_record.filter_record_to_archives``, which reads the archives as written rather than
trusting the filter, and the anchors and the short-well record by well (and the anchors by timepoint). Nothing
is written under ``out/``: a subset of an unanalysed plate is an unanalysed plate.

**In place** the archives are the source's own. Each kept well is rewritten alone — its kept members copied to
a hidden staging file in ``in/``, which then replaces the archive by an atomic rename — so the extra space an
edit needs at any moment is the size of the wells being rewritten then, never a second copy of the dataset, and
nothing removed is kept anywhere. A well left with no image is deleted; a well every member of which is kept is
not touched. :data:`~datasets.subset.subset_compute.IN_PLACE_MARKER` is written before the first archive changes
and removed after the record is cut, so an interrupted edit is visible, is refused by a copy, and finishes when
the same edit is run again: every archive is then either untouched or already cut, and cutting a cut archive
again changes nothing.

A filter that cuts **Z-planes** (``SubsetFilter.plane_indices``) also rewrites the stacks it keeps: each kept
well then goes through :func:`_cut_planes` even when every member is kept, since what a member holds changes.
"""

from __future__ import annotations

import io
import os
import threading
import zipfile
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from datasets.core.cancellation import CancelledText
from datasets.core.concurrency import pick_workers
import numpy as np

from datasets.core.containers import (
    MemberRewrite,
    WellFraction,
    clear_destination,
    copy_container_members,
)
from datasets.core.convert_marker import DONE_MARKER, read_gap_notes, read_gap_record, read_gap_unreadable, write_gap_record
from datasets.core.nanowell_anchors_carry import AnchorSource, carry_anchors
from datasets.subset.archive_checks import ArchiveProblem, read_back
from datasets.subset.subset_compute import (
    IN_PLACE_MARKER,
    IN_PROGRESS_MARKER,
    SubsetError,
    SubsetPlan,
    in_containers,
    member_matches,
    read_in_place_marker,
    this_process,
    timepoint_kept,
)
from pipeline import zstack
from util.acquisition_record import (
    AcquisitionRecordError,
    effective_z_step,
    filter_record_to_archives,
    filter_record_to_planes,
    read_record,
    write_record,
)
from util.aw_safe import swallow
from util.image_exts import is_run_input_member
from util.json_write import write_json_atomic
from util.nanowell_anchors import anchors_path
from util.well_token import canonical_well_label
from util.zip_write import TMP_PREFIX

#: The suffix of a well archive being rewritten in place. Hidden and not ``.zip``, so no scan of ``in/`` reads
#: a half-written one as a well (``util.dir_scan.zip_files_in`` skips both), and the next run can sweep it.
STAGING_SUFFIX = ".subset-staging"


def _images(names) -> int:
    return sum(1 for name in names if not name.endswith("/") and is_run_input_member(name))


def _keep_fn(plan: SubsetPlan):
    def keep(_container: Path, name: str) -> str | None:
        if member_matches(name, schema=plan.schema, channels=plan.channels, filt=plan.filt):
            return name
        return None
    return keep


def _cut_planes(plan: SubsetPlan) -> MemberRewrite | None:
    """The per-member rewrite that cuts every stack to ``plan.filt.plane_indices``, or ``None`` for a filter that does not.

    A stack is cut **by the original plane indices it records**, never by position: a stack an earlier cut
    already wrote holds, say, planes 1, 3 and 5 as its pages 0, 1 and 2, and asking it for plane 3 must find
    page 1. A member holding every plane asked for (an identical second cut) is returned as it came, which
    ``copy_container_members`` then moves untouched; a 2-D member is never rewritten, so a brightfield channel
    is always kept. The step the cut stack records is the one its pages are now apart
    (:func:`~util.acquisition_record.effective_z_step`).
    """
    wanted = plan.filt.plane_indices
    if wanted is None:
        return None
    # The source's own spacing, when its record states one (the same for every timepoint): the step of a cut
    # stack is then computed from the original indices it keeps, which is right even when the stack it is cut
    # from was unevenly spaced and so records no step of its own.
    acquired_steps = {m.get("z_step_acquired_um")
                      for m in ((plan.raw_source.record or {}).get("timepoints") or {}).values()
                      if isinstance(m, dict) and m.get("z_step_acquired_um") is not None}
    acquired = next(iter(acquired_steps)) if len(acquired_steps) == 1 else None

    def rewrite(container, name: str, data: bytes) -> bytes:
        if not name.lower().endswith((".tif", ".tiff")) or not is_run_input_member(name):
            return data
        try:
            with zstack.open_stack(data) as st:
                recorded = st.plane_indices
                if st.kind == "colour" or (st.kind == "plane" and recorded is None):
                    return data
                held = recorded if recorded is not None else list(range(st.depth))
                positions = [pos for pos, index in enumerate(held) if index in wanted]
                if len(positions) == len(held):
                    return data
                if not positions:
                    raise SubsetError(
                        f"{name} in {Path(container).name} holds {zstack.plane_words(held)}, and none of them is among "
                        f"the Z-planes to keep ({zstack.plane_words(sorted(wanted))}), so the cut would leave it no "
                        "image. Nothing was changed in this well.")
                kept = np.stack([st.plane(pos) for pos in positions])
                if acquired is not None:
                    step, _reason = effective_z_step(acquired, [held[pos] for pos in positions])
                else:
                    step, _reason = effective_z_step(st.z_step_um, positions)
        except ValueError as exc:
            raise SubsetError(f"{name} in {Path(container).name} can't be cut by Z-plane: {exc}") from exc
        out = io.BytesIO()
        zstack.write_stack(out, kept, z_step_um=step, plane_indices=[held[pos] for pos in positions])
        return out.getvalue()

    return rewrite


def _sweep_staging(in_dir: Path) -> None:
    # The second pattern is what a process killed while it wrote the staging file leaves (``util.zip_write.staging_path``).
    for leftover in [*in_dir.glob(f".*{STAGING_SUFFIX}"), *in_dir.glob(f"{TMP_PREFIX}.*{STAGING_SUFFIX}.pid*")]:
        with swallow(f"remove the interrupted rewrite {leftover.name}"):
            leftover.unlink()


def _cut_in_place(plan: SubsetPlan, well: str, archive: Path, progress) -> tuple[int, int]:
    """Cut one archive of the source to the filter; ``(images kept, images removed)``."""
    try:
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
    except (OSError, zipfile.BadZipFile) as exc:
        raise SubsetError(f"Well {well}'s archive {archive.name} can't be read ({exc}); nothing in it was "
                          "changed.") from exc
    names = [info.filename for info in infos]
    keep = _keep_fn(plan)
    kept = [name for name in names if keep(archive, name) is not None]
    before, after = _images(names), _images(kept)
    rewrite = _cut_planes(plan)
    if len(kept) == len(names) and rewrite is None:
        progress(1, 1)
        return after, 0
    if after == 0:
        archive.unlink()
        progress(1, 1)
        return 0, before
    staging = archive.with_name(f".{archive.name}{STAGING_SUFFIX}")
    staging.unlink(missing_ok=True)
    expected = {info.filename: (info.CRC, info.file_size) for info in infos
                if info.filename in kept and not info.is_dir()}

    def noted(container, name: str, data: bytes) -> bytes:
        out = rewrite(container, name, data)
        expected[name] = (zlib.crc32(out), len(out))
        return out

    copy_container_members(staging, [archive], keep, progress=progress, durable=True, verify=False,
                           rewrite=noted if rewrite else None)
    try:
        read_back(staging, expected)        # nothing else holds these images once it has taken the archive's place
    except ArchiveProblem as exc:
        with swallow(f"remove the unusable {staging.name}"):
            staging.unlink(missing_ok=True)
        raise SubsetError(f"Well {well}'s archive {archive.name} was not replaced and is as it was: what was written to take its "
                          f"place did not read back whole ({exc}). The disk may be failing or full. Run the same edit again to "
                          "finish it.") from exc
    os.replace(staging, archive)
    return after, before - after


def _copy_well(plan: SubsetPlan, well: str, container: Path, progress) -> int:
    dest = plan.dest.in_dir / f"{well}.zip"
    written, _dropped = copy_container_members(dest, [container], _keep_fn(plan), progress=progress,
                                               rewrite=_cut_planes(plan))
    kept = _images(written)
    if not kept and dest.exists():
        # Only an archive's non-image members (a folder entry, a sidecar) matched: that is not a well.
        dest.unlink()
    return kept


def _carry_sidecars(plan: SubsetPlan, record, kept_wells: set[str], emit: Callable[[str], None]) -> None:
    """Cut the acquisition record, the anchors and the short-well record to what the destination holds."""
    if record is not None:
        info = plan.raw_source.info
        try:
            cut = filter_record_to_archives(plan.dest.root, record, schema=info["schema"], sep=info["separator"])
            if plan.filt.cuts_planes:
                cut = filter_record_to_planes(cut, plan.filt.plane_indices)
            write_record(plan.dest.root, cut)
        except AcquisitionRecordError as exc:
            raise SubsetError(f"The acquisition record could not be cut to the images kept: {exc}") from exc
        emit("Cut the acquisition record (in/acquisition.json) to the images kept.")
        if plan.filt.cuts_planes:
            emit("Recorded the Z-planes kept (and the spacing between them) in the acquisition record.")
    had_anchors = anchors_path(plan.src.in_dir).exists()
    try:
        carried = carry_anchors(
            [AnchorSource(plan.src.in_dir, well=lambda w: w if w in kept_wells else None,
                          timepoint=lambda tp: tp if timepoint_kept(tp, plan.filt) else None)],
            plan.dest.in_dir, emit)
    except ValueError as exc:
        raise SubsetError(str(exc)) from exc
    if plan.in_place and had_anchors and not carried:
        anchors_path(plan.dest.in_dir).unlink(missing_ok=True)
    gaps = read_gap_record(plan.src.root)
    notes = read_gap_notes(plan.src.root)
    unreadable = read_gap_unreadable(plan.src.root)
    if not gaps and not notes:
        return
    # The counts and the per-member notes are both cut to the wells kept. The record is written whole
    # (``converted`` unset), so a well the subset removed loses its notes as well as its count, and an empty
    # result removes the file: in place that is the source's own record, in a copy there is none to leave.
    write_gap_record(plan.dest.root, {w: n for w, n in gaps.items() if w in kept_wells},
                     notes={w: lines for w, lines in notes.items() if w in kept_wells},
                     unreadable={w: n for w, n in unreadable.items() if w in kept_wells})
    if plan.filt.axes:
        emit("Note: INCOMPLETE_WELLS.txt still describes what each well was short of before the subset; "
             "some of it may have been in what was removed.")


def execute_raw_plan(
    plan: SubsetPlan,
    emit: Callable[[str], None],
    cancelled: Callable[[], bool],
    report: Callable[[str, str], None],
    report_fraction: Callable[[str, int, int], None],
    workers: int = 0,
) -> str:
    """Carry out a raw *plan* (``plan.raw``); see the module docstring. Returns a summary line."""
    try:
        return _execute(plan, emit, cancelled, report, report_fraction, workers)
    except BaseException:
        if plan.in_place:
            _no_longer_at_it(plan.dest.root)
        raise


def _no_longer_at_it(root: Path) -> None:
    """Take this process out of the marker of an edit it gave up, which another one may then finish while this one lives on."""
    with swallow(f"noting that the edit of {root} was given up"):
        marker = read_in_place_marker(root)
        if marker and marker.pop("process", None):
            write_json_atomic(root / IN_PLACE_MARKER, marker)


def _execute(
    plan: SubsetPlan,
    emit: Callable[[str], None],
    cancelled: Callable[[], bool],
    report: Callable[[str, str], None],
    report_fraction: Callable[[str, int, int], None],
    workers: int,
) -> str:
    record = None
    try:
        record = read_record(plan.src.root)
    except AcquisitionRecordError as exc:
        raise SubsetError(f"The acquisition record (in/acquisition.json) can't be read: {exc}") from exc

    root = plan.dest.root
    if plan.in_place:
        write_json_atomic(root / IN_PLACE_MARKER, {
            "schema": plan.raw_source.info.get("schema", ""),
            "separator": plan.raw_source.info.get("separator", ""),
            "filter": plan.filt.as_json(),
            "process": this_process(),
        })
        _sweep_staging(plan.src.in_dir)
        emit("Resuming the interrupted in-place edit." if plan.in_place_resume
             else f"Editing {root} in place. Removed images are not kept anywhere.")
    else:
        if plan.dest_is_restart:
            emit("Destination has leftover files from an earlier attempt — clearing.")
            clear_destination(plan.dest, sources=(plan.src,))
        root.mkdir(parents=True, exist_ok=True)
        (root / IN_PROGRESS_MARKER).write_text("")
        plan.dest.in_dir.mkdir(parents=True, exist_ok=True)

    containers = in_containers(plan.src)
    lock = threading.Lock()

    def one(well: str) -> tuple[str, int, int]:
        if cancelled():
            raise SubsetError(CancelledText("Cancelled — run the same subset again to finish it."
                                            if plan.in_place else
                                            "Cancelled — the in-progress destination was left in place to resume later."))
        with lock:
            emit(f"  {well}…")
            report(well, "copying")
        fraction = WellFraction(report_fraction, well, 1)
        container = containers[well]
        if plan.in_place:
            kept, removed = _cut_in_place(plan, well, container, fraction.slice_progress())
        else:
            kept, removed = _copy_well(plan, well, container, fraction.slice_progress()), 0
        fraction.finish()
        return well, kept, removed

    kept_by_well: dict[str, int] = {}
    removed = 0
    with ThreadPoolExecutor(max_workers=pick_workers(workers, len(plan.wells_kept))) as ex:
        for fut in as_completed([ex.submit(one, well) for well in plan.wells_kept]):
            well, kept, gone = fut.result()
            kept_by_well[well] = kept
            removed += gone
            report(well, "done" if kept else "empty")

    dropped_wells = sorted(set(containers) - set(plan.wells_kept)) if plan.in_place else []
    for well in dropped_wells:
        archive = containers[well]
        with swallow(f"count the images of {archive.name} before deleting it"):
            with zipfile.ZipFile(archive) as zf:
                removed += _images(zf.namelist())
        archive.unlink()
    if dropped_wells:
        emit(f"Deleted the archives of {len(dropped_wells)} well(s): {', '.join(dropped_wells)}.")

    if not plan.in_place and not sum(kept_by_well.values()):
        raise SubsetError("Nothing in the source matched the requested filter, so no image was copied.")

    kept_wells = {canonical_well_label(w) or w for w, n in kept_by_well.items() if n}
    _carry_sidecars(plan, record, kept_wells, emit)
    if plan.in_place:
        if plan.filt.axes or plan.filt.cuts_planes:
            # The converters' record of the settings that built this folder lets a later conversion add wells to
            # it. With timepoints, fields or channels gone, a well added that way would hold what the others no
            # longer do, so the folder is no longer that conversion's to extend.
            with swallow(f"remove {DONE_MARKER}"):
                (root / DONE_MARKER).unlink(missing_ok=True)
        (root / IN_PLACE_MARKER).unlink(missing_ok=True)
        emptied = sorted(w for w, n in kept_by_well.items() if not n)
        note = f"; {len(emptied)} well(s) left with no image were deleted" if emptied else ""
        return (f"Edited {root} in place: removed {removed:,} image(s), kept {sum(kept_by_well.values()):,} "
                f"in {len(kept_wells)} well(s){note}.")
    (root / IN_PROGRESS_MARKER).unlink(missing_ok=True)
    return f"Subset written to {root} ({len(kept_wells)} well(s), {sum(kept_by_well.values()):,} image(s))."
