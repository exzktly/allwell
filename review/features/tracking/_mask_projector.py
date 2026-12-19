"""The cache projector that carries a well's saved mask edits onto every page's cells (decision D10).

Described in ``_Docs/Markdowns/ARCHITECTURE.md`` §6.2m (*Mask edits on every page*). Review's pages read one frame per well
(``data_loading.get_rows``, ``narrow_rows``); the tracker's `M0 design` chose to put the edited cells **on that frame**,
as a registered cache projector, so a deleted cell disappears from the histogram, a redrawn cell's intensity is the one
measured in its new outline and a drawn cell is a row everywhere, without any page knowing the editor exists.
:mod:`~review.features.tracking.mask_projection_compute` is what is written; this module decides what, and when.

**Where the numbers come from.** ``track_store.load_well_tracks`` is the one place the mask edits are applied to the
archive's label images (tracker §6.2); its ``mask_report`` names the cells removed, reshaped and created. This module
asks it (through ``track_join.load_for``, which memoises per well and per file signature), then re-measures the reshaped
and created cells of each field-frame with :func:`remeasure_field_frame` (the pipeline's own measurement of the effective
label image against the raw frames of ``in/<WELL>.zip``; refused with a named reason when it cannot be the run's). The
result is a :class:`~review.features.tracking.mask_projection_compute.MaskPlan`, kept per well for as long as nothing it
was built from changes: the edit file, the label archive, the raw archive and the run's sidecar (name, size, time) and the
cell sets the store reported. A well with no applied edit costs the store's memo lookup and nothing else.

**Threads.** The projector runs wherever a well is loaded: the dataset loader's worker, the gating worker, a narrow
read, or the window's thread for a lazy ``get_rows``. It builds no widget and touches no Qt object. The expensive part,
the re-measurement (it reads the raw frames and runs the pipeline's quantification), is memoised in :func:`plan_for`,
which the editor calls on a worker before it applies an edit, so a load on the window's thread finds it done; a cold call
simply does the work where it is called. The frame is changed in one block after all of that, and a frame is changed
only while it is the loader's own (``load_and_project`` projects onto a frame it has just built; an already projected
frame is left alone). **Inferred, not observed:** ``load_and_project`` puts the frame in the row cache before it projects,
so a second thread reading that well in that moment can see the frame before or after the rows are appended, as it can
see it before or after any projected column is added; growing the frame does not make that window larger in kind.

**Registered only with the Tracking feature** (``features/registry._register_cache_projectors``), and first, so the
gating, curation and every other verdict see the edited cells and the created rows.
"""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from domain.image_identity import normalize_fov
from review.data import effective_mask, track_store
from review.domain.viewer_state import resolve_pipeline_info_path
from review.features.tracking import _remeasure_reads as reads
from review.features.tracking import _smfish_overlay as smfish_overlay
from review.features.tracking.mask_projection_compute import (
    MASK_PASS,
    REGION_AREA_COLUMN,
    MaskPlan,
    project_mask_edits,
)
from review.persistence.mask_edits import mask_edits_path

_logger = logging.getLogger("review")

NO_FRAME = "the label archive holds no image for this field and timepoint"
CHANGED_UNDER_EDIT = ("the cell table already has a row for this label (the run was repeated after the edit), so the "
                      "created cell is not added")


@dataclass
class _Entry:
    signature: tuple
    plan: MaskPlan
    files: tuple
    """The files' name, size and time the plan was built from (:func:`_files`): what :func:`built_plan` checks."""


_MEMO: dict[tuple[str, str], _Entry] = {}
_LOCK = threading.Lock()
"""Guards ``_MEMO`` and ``_WELL_LOCKS``: every read, write and iteration of either takes it. A well's own lock (below)
serialises only the build, and is never held while waiting for this one inside a build."""
_WELL_LOCKS: dict[tuple[str, str], threading.Lock] = {}


def _stat(path: Path | None) -> tuple | None:
    if path is None:
        return None
    try:
        info = path.stat()
    except OSError:
        return None
    return (str(path), info.st_size, info.st_mtime_ns)


def _fields(ctx) -> tuple[Path, Path | None, dict]:
    dataset = ctx.state.dataset
    in_dir = getattr(dataset, "in_dir", None)
    return Path(dataset.data_dir), (Path(in_dir) if in_dir else None), (dataset.pipeline_info or {})


def _files(ctx, well: str) -> tuple:
    """Name, size and time of every file a well's plan is built from: the edit file, the label archive, the raw archive
    and the run's sidecar. A handful of ``stat`` calls, no read."""
    out_dir, in_dir, _info = _fields(ctx)
    return (
        _stat(mask_edits_path(out_dir, well)), _stat(effective_mask.archive_path(out_dir, well)),
        _stat(reads.well_archive(in_dir, well)), _stat(resolve_pipeline_info_path(out_dir)),
    )


def _signature(ctx, well: str, report) -> tuple:
    """What a well's plan was built from: the cell sets, the files they are measured against and the smFISH threshold the
    edited cells are counted at (the sidecar's own size and time change with it, but the threshold is named here so the
    count cannot be kept past a change of it, whatever the file's stat says)."""
    return (report.removed, report.reshaped, report.created, *_files(ctx, well),
            smfish_overlay.settings_key(_fields(ctx)[0]))


def _labels(ctx, well: str, fov: str, timepoint: str):
    """``(original, effective, "")``: the archive's label image of the field-frame and the same with the saved edits applied,
    or ``(None, None, why)``. A whole-volume run's field-frame is its ``ZYX`` stack of measured planes, each page edited at its
    own acquisition plane (``read_label_stack`` and ``effective_frame``'s *plane_indices*), never one plane of it: the cells a
    plan re-measures are the whole volume's.

    The filename schema and separator are the sidecar's, each falling back to the well's record
    (:func:`effective_mask.filename_parameters`), which is what ``effective_frame`` and the store do.
    """
    out_dir, _in_dir, info = _fields(ctx)
    schema, sep = effective_mask.filename_parameters(out_dir, well, info.get("schema"), info.get("separator"))
    archive = effective_mask.archive_path(out_dir, well)
    if archive is None:
        return None, None, track_store.REASON_MASK_NO_ARCHIVE
    try:
        entry = effective_mask.frame_index(archive, schema=schema, sep=sep).get((normalize_fov(fov), timepoint))
        if entry is None:
            return None, None, NO_FRAME
        original, planes = effective_mask.read_label_stack(archive, entry.member)
    except Exception as exc:
        return None, None, f"the label archive could not be read ({type(exc).__name__}: {exc})"
    result = effective_mask.effective_frame(out_dir, well, fov, timepoint, original, schema=schema, sep=sep,
                                           plane_indices=planes)
    if result.problem:
        return None, None, result.problem
    return original, result.mask, ""


def _normalised(cells) -> frozenset:
    return frozenset((normalize_fov(f), str(t), int(n)) for f, t, n in cells)


def _same(a: object, b: object) -> bool:
    """Equal, with ``NaN`` equal to ``NaN`` and ``None`` to ``None``."""
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return True
    return a == b


def _changed_columns(before: dict, after: dict) -> dict:
    """The keys of *after* whose value differs from *before*'s (``NaN`` equals ``NaN``)."""
    return {k: v for k, v in after.items() if k not in before or not _same(before[k], v)}


def _build_plan(ctx, well: str, report) -> MaskPlan:
    """Re-measure every cell of each edited field-frame and gather the plan. Heavy: reads and measures images.

    The reshaped and created cells take the value measured in the edited label image. Every other cell of the frame is
    measured in the original and in the edited image, and only a column whose value the edit changed is kept (a value
    that reads the whole label image, ``qc_region_area``, moves when an adjacent cell is added or removed).
    """
    out_dir, in_dir, _info = _fields(ctx)
    groups: dict[tuple[str, str], list[int]] = {}
    for fov, tp, label in sorted(report.reshaped | report.created):
        groups.setdefault((fov, str(tp)), []).append(int(label))
    for fov, tp, _label in report.removed:
        groups.setdefault((fov, str(tp)), [])
    touched = {(normalize_fov(f), str(t), int(n)) for f, t, n in (*report.removed, *report.reshaped, *report.created)}
    measured: dict = {}
    unmeasured: dict = {}
    shortfalls: dict = {}
    neighbours: dict = {}
    neighbours_unmeasured: dict = {}
    # the smFISH counts of the edited cells (tracker row M9), at the threshold the last apply-global used; ``None`` when
    # none was applied, and then the column is left as before (blank on an edited cell)
    overlay = smfish_overlay.Overlay.load(out_dir, effective_mask.archive_path(out_dir, well))
    for (fov, tp), labels in groups.items():
        frame = (normalize_fov(fov), tp)
        mine = {(frame[0], tp, label) for label in labels}
        original, mask, why = _labels(ctx, well, fov, tp)
        results = None
        if mask is not None:
            every = [int(i) for i in np.unique(mask) if i != 0]
            results = reads.remeasure_field_frame_images(
                out_dir, in_dir, well, fov, tp, [(mask, every), (original, [int(i) for i in np.unique(original) if i != 0])])
            result, before = results
            why = result.refusal or before.refusal
        if results is None or result.refused or before.refused:
            unmeasured.update({cell: why for cell in mine})
            neighbours_unmeasured[frame] = why
            continue
        shortfalls.update(result.shortfalls)
        spots: dict = {}
        if overlay is not None:
            spots, spot_reasons = overlay.count(fov, tp, mask)
            for column, reason in spot_reasons.items():
                shortfalls.setdefault(column, reason)
        before_by_id = {int(r["nucleus_id"]): r for r in before.rows}
        for record in result.rows:
            cell = (frame[0], tp, int(record["nucleus_id"]))
            if cell in mine:
                measured[cell] = {**record, **{c: by_label[cell[2]] for c, by_label in spots.items() if cell[2] in by_label}}
            elif cell not in touched and int(record["nucleus_id"]) in before_by_id:
                changed = _changed_columns(before_by_id[cell[2]], record)
                if changed:
                    neighbours[cell] = changed
        for label in labels:
            if (frame[0], tp, label) not in measured:
                unmeasured[(frame[0], tp, label)] = "the cell is not in the edited label image"
    return MaskPlan(
        removed=_normalised(report.removed), reshaped=_normalised(report.reshaped), created=_normalised(report.created),
        measured=measured, unmeasured=unmeasured, shortfalls=shortfalls, neighbours=neighbours,
        neighbours_unmeasured=neighbours_unmeasured,
    )


def plan_for(ctx, well: str) -> MaskPlan | None:
    """The plan for *well*, or ``None`` when no mask edit of it applied.

    Memoised until a file or a cell set it was built from changes. **Call it on a worker** before an edit is shown (the
    editor does): the first call for a changed well re-measures, which reads raw frames and runs the pipeline's
    quantification. Safe to call from several threads: one thread measures a well and the others wait for its answer.
    """
    # the store directly, not ``track_join.load_for``: this is a second asker of the memo, beside the track join, not a join
    out_dir_, _in_dir, info = _fields(ctx)
    tracks = track_store.load_well_tracks(out_dir_, well, schema=info.get("schema"), sep=info.get("separator"))
    report = tracks.mask_report
    key = (str(out_dir_), well)
    if report is None or not (report.removed or report.reshaped or report.created):
        forget(out_dir_, well)                  # a plan built for edits that no longer apply must not be described
        return None
    with _LOCK:
        lock = _WELL_LOCKS.setdefault(key, threading.Lock())
    with lock:
        signature = _signature(ctx, well, report)
        with _LOCK:
            hit = _MEMO.get(key)
        if hit is not None and hit.signature == signature:
            return hit.plan
        plan = _build_plan(ctx, well, report)
        with _LOCK:
            _MEMO[key] = _Entry(signature, plan, _files(ctx, well))
        return plan


def prepare(ctx, well: str) -> MaskPlan | None:
    """:func:`plan_for` for the caller that goes on to :func:`refresh_well` with ``keep_plan=True``: builds the plan (call it
    on a worker) and, when no edit of *well* applies any more, drops the memo entry, so a plan built for edits that have
    since been withdrawn is not left for a page to describe."""
    plan = plan_for(ctx, well)
    if plan is None:
        forget(_fields(ctx)[0], well)
    return plan


def forget(out_dir: Path | str | None = None, well: str | None = None) -> None:
    """Drop the memoised plans: all of them, those of one dataset folder, or one well's. For tests and a dataset change."""
    with _LOCK:
        for key in [k for k in _MEMO if (out_dir is None or k[0] == str(out_dir)) and (well is None or k[1] == well)]:
            _MEMO.pop(key, None)


def forget_other_datasets(keep: Path | str | None) -> None:
    """Drop every memoised plan (and well lock) that does not belong to the dataset folder *keep*: a dataset change."""
    keep_text = None if keep is None else str(keep)
    with _LOCK:
        for key in [k for k in _MEMO if k[0] != keep_text]:
            _MEMO.pop(key, None)
        for key in [k for k in _WELL_LOCKS if k[0] != keep_text]:
            _WELL_LOCKS.pop(key, None)


def shortfall_notes(ctx, well: str) -> tuple[str, ...]:
    """In words, what the edited cells of *well* could not be given and why: one sentence per distinct reason.

    Empty when every reshaped and created cell was measured. A page that shows edited cells says these (tracker row M3);
    they come from the memoised plan, so the call is cheap once the plan is built.
    """
    return notes_of(plan_for(ctx, well), well)


def notes_of(plan: MaskPlan | None, well: str) -> tuple[str, ...]:
    """:func:`shortfall_notes` for a plan already in hand (``None``: no edit applied, nothing to say)."""
    if plan is None:
        return ()
    notes: dict[str, int] = {}
    for reason in plan.unmeasured.values():
        notes[reason] = notes.get(reason, 0) + 1
    out = [f"{count} edited cell(s) of {well} have no measurements: {reason}." for reason, count in sorted(notes.items())]
    out.extend(f"The {column} of {well}'s edited cells is not measured: {reason}." for column, reason in plan.shortfalls.items())
    frames: dict[str, int] = {}
    for reason in plan.neighbours_unmeasured.values():
        frames[reason] = frames.get(reason, 0) + 1
    out.extend(
        f"The {REGION_AREA_COLUMN} of the other cells in {count} edited field-frame(s) of {well} is not measured, because an "
        f"edit can change it: {reason}." for reason, count in sorted(frames.items()))
    return tuple(out)


def built_plan(ctx, well: str) -> MaskPlan | None:
    """The plan already built for *well*, without building one: ``None`` when none is held. Never reads an image, so a
    page may call it on every redraw (the projector built it when the well's frame was projected)."""
    if getattr(ctx.state.dataset, "data_dir", None) is None:
        return None
    key = (str(_fields(ctx)[0]), well)
    with _LOCK:
        entry = _MEMO.get(key)
    if entry is None:
        return None
    if entry.files != _files(ctx, well):
        # a file the plan was measured against has changed or gone (the corrections file deleted: decision D5's way back):
        # the plan describes edits the next read will not apply, so it is not shown
        forget(*key)
        return None
    return entry.plan


def apply_mask_edits_to_cache(ctx, label: str | None = None) -> list[str]:
    """Project the saved mask edits onto the cached frame(s); return the wells whose edits could not all be shown.

    With *label* ``None``, every well of ``ctx.state.dataset.cache``. Frames are changed in place. **This never speaks
    to the user** (it also runs on workers); what could not be done is logged against the well and available from
    :func:`shortfall_notes`.
    """
    cache = ctx.state.dataset.cache
    labels = [label] if label is not None else list(cache.keys())
    failed: list[str] = []
    for lbl in labels:
        df = cache.get(lbl)
        if df is None:
            continue
        plan = plan_for(ctx, lbl)
        if plan is None:
            continue
        outcome = project_mask_edits(df, plan)
        problems = []
        if outcome.skipped:
            problems.append(outcome.skipped)
        if outcome.created_present:
            problems.append(f"{len(outcome.created_present)} created cell(s) already have a row ({CHANGED_UNDER_EDIT})")
        if outcome.reshaped_without_row:
            problems.append(f"{len(outcome.reshaped_without_row)} reshaped cell(s) have no row in the cell table")
        if plan.unmeasured:
            problems.append(f"{len(plan.unmeasured)} edited cell(s) could not be re-measured")
        if problems:
            failed.append(lbl)
            _logger.warning("Mask edits of well %s: %s.", lbl, "; ".join(problems))
    return failed


def mask_edit_input_columns(ctx, label: str) -> tuple[str, ...]:
    """The column a narrow read must carry for the projector: the ``MaskEdit_Pass`` verdict a file may already hold.

    Every other column the projector writes is derived from the identity columns every narrow read carries, and it
    overwrites only the measurement columns the narrow frame has.
    """
    return (MASK_PASS,)


def refresh_well(ctx, well: str, *, keep_plan: bool = False) -> Any:
    """Re-project *well* after its mask edits changed (written, withdrawn or the file replaced): the editor's last step.

    The store forgets the well, the plan is dropped, and a held frame is dropped from the row cache and read again, so
    the projector writes onto the original values (an overwritten value cannot be written back to what it was; this is
    also how an undone edit returns the cell's original numbers, decision D5). ``rows_version`` is bumped, since what a
    held frame holds changed. Returns the reloaded frame, or ``None`` when the well was not held. Needs no widget; the
    caller refreshes its pages.

    With *keep_plan* the store and the plan are left as they are: the caller has just built the plan on a worker
    (:func:`plan_for`, which is judged against the files it was built from, so it cannot be stale), and dropping it here
    would re-measure on the thread that called this, which is the window's. Only the held frame is dropped and read again.
    """
    from review.data.data_loading import load_and_project

    dataset = ctx.state.dataset
    out_dir = Path(dataset.data_dir)
    if not keep_plan:
        track_store.invalidate(out_dir, well)
        forget(out_dir, well)
    frame = None
    if well in dataset.cache:
        del dataset.cache[well]
        frame = load_and_project(ctx, well)
    dataset.note_rows_changed()
    return frame
