"""Qt-free execution of a Concatenate Datasets :class:`MergePlan`.

Kept separate from :mod:`~datasets.concatenate.worker` (the ``QThread`` wrapper)
so the whole file-merging behaviour — copying per-well inputs, re-packing
dataset 2's archives with remapped timepoint tokens, stitching CSVs and QC
zips, carrying over cell overrides, verifying the result, and writing the
merged sidecar — is unit-testable on ``tmp_path`` fixtures without a Qt event
loop. Progress is reported through a plain ``log`` callback the worker routes
to a queued signal.

Every measurement row carries three timepoint-derived values (label string,
numeric hours, source filename) and every zip member's *name* carries a
fourth — all four are kept in lock-step for dataset-2 rows/members here; see
the module docstring in :mod:`~datasets.concatenate.concatenate_compute` for
why that matters.
"""

from __future__ import annotations

import csv
import json
import math
import threading
import zipfile
from datasets.core.cancellation import CancelledText
from datasets.core.dataset_paths import dataset_wells
from datasets.core.nanowell_tables import carry_nanowell_tables
from datasets.core.track_files import TRACKS_NOT_CARRIED, wells_with_track_files, with_tracking_block
from datasets.concatenate.nanowell_link import MONTAGE_SUFFIX, carry_linked_tables, counted_cells
from datasets.core.containers import MemberProgress, container_dest, publish_container
from util.json_write import write_json_atomic
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from util.timepoint import parse_hours
from util.well_token import canonical_well_label
from util.aw_safe import swallow
from domain.tp_match import tp_close
from datasets.core.concurrency import pick_workers
from datasets.core.inclusion_carry import InclusionSource, carry_inclusion
from datasets.core.nanowell_anchors_carry import AnchorSource, carry_anchors
from datasets.core.provenance import record_derivation
from util.csv_gz import open_csv_text
from datasets.core.containers import (
    FILENAME_COLUMN as _FILENAME_COLUMN,
    OVERRIDES_FILENAME as _OVERRIDES_FILENAME,
    OVERRIDES_SCHEMA_VERSION as _OVERRIDES_SCHEMA_VERSION,
    TIMEPOINT_COLUMN as _TIMEPOINT_COLUMN,
    TIMEPOINT_HOURS_COLUMN as _TIMEPOINT_HOURS_COLUMN,
    WellFraction,
    clear_destination,
    copy_container_members,
    restamp_overrides,
    unstamped_note,
)
from datasets.core.member_names import is_os_junk_member
from util.acquisition_record import (
    AcquisitionRecordError, concatenate_records, read_record, validate_against_archives,
    write_record,
)
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP
from util.image_exts import is_run_input_member
from datasets.concatenate.concatenate_compute import (
    IN_PROGRESS_MARKER,
    ConcatError,
    MergePlan,
    format_gap,
    in_containers,
    out_csvs,
    out_zips,
    remap_timepoint_label,
    rewrite_member_name,
)
from util.timepoint import hours_label


# A no-op progress sink, so callers that don't care can omit one.
def _null_log(_message: str) -> None:
    return None


def _null_cancelled() -> bool:
    return False


def _null_progress(_well: str, _stage: str) -> None:
    return None


def _null_sub_progress(_well: str, _done: int, _total: int) -> None:
    return None


# Merging one well is two passes over files: the raw input, then the QC
# ``<WELL>_out.zip``. Each is a single publish that draws on both datasets'
# archives at once — ``copy_container_members`` moves each member's bytes
# straight from whichever source holds it, rather than decoding both into
# lists and re-encoding the concatenation. :class:`WellFraction` fuses the two
# into a single 0 → 100% dial per well, so the well's dashboard cell fills
# once rather than twice over.
_INPUT_SLICES = 1
_QC_SLICES = 1
_SLICES_PER_WELL = _INPUT_SLICES + _QC_SLICES


def _detached_fraction(well: str) -> WellFraction:
    """A :class:`WellFraction` that reports nowhere — for a direct call to
    :func:`merge_input` / :func:`merge_qc_zip` that has no dashboard behind
    it (both are called with a real one by :func:`execute_plan`)."""
    return WellFraction(_null_sub_progress, well, _SLICES_PER_WELL)


# ── container IO ─────────────────────────────────────────────────────────────
# read_members / write_zip / copy_container_members live in
# datasets.core.containers — see the import block above.
class _MemberRename:
    """The per-member rename :func:`copy_container_members` applies to a well.

    Dataset 1's members pass through untouched; dataset 2's carry a shifted
    timepoint field. Renaming costs nothing at the byte level — the name lives
    in the member's headers, not in its compressed data — which is why a merge
    can move both archives across without decoding either.

    **On a well both datasets hold, dataset 2's operating-system debris is
    left out** rather than carried. A ``.DS_Store`` names no data, so its name
    is the only thing it has, and both datasets have the same one as soon as
    either folder has been opened in Finder — which is the normal state of a
    plate someone has looked at. Carried through, the two copies collided in
    the merged archive, one was dropped by first-write-wins, and ``_verify``
    read that drop as dataset 2's data failing to survive the merge and
    refused to publish: two ordinary plates could not be concatenated at all,
    for files neither the pipeline nor Review has ever read.

    The skip is conditioned on there *being* a dataset-1 side (*passthrough*
    is not ``None``) for exactly that reason — it resolves a conflict, it does
    not clean up. On a well only dataset 2 has, nothing can collide, so
    dropping its debris would simply delete a file the user still has in the
    source, and would leave a well whose archive held nothing else with no
    destination archive at all.

    Nor is it a loosening of the collision check: that check exists for
    members which *carry data*, and a collision between two of those still
    fails it. Only :func:`is_os_junk_member`'s narrow, explicitly-named set is
    skipped, so a file a user put in an archive on purpose still counts as
    real and still conflicts.

    :attr:`unmatched` counts dataset-2 members that didn't match the filename
    schema and were therefore kept under their original name (see
    :func:`rewrite_member_name`); the caller surfaces a non-zero count rather
    than treating a silently un-offset member as a clean merge.
    """

    def __init__(self, plan: MergePlan, passthrough: Path | None) -> None:
        self._plan = plan
        self._passthrough = passthrough
        self.unmatched = 0
        self.junk_skipped = 0

    def __call__(self, container: Path, name: str) -> str | None:
        if self._passthrough is not None and container == self._passthrough:
            return name
        if self._passthrough is not None and is_os_junk_member(name):
            # Only when dataset 1 holds this well too. On a well dataset 2
            # owns alone there is nothing to collide with and nothing to
            # prefer, so skipping would just delete the user's file.
            self.junk_skipped += 1
            return None
        if self._plan.nanowell_link is not None and name.endswith(MONTAGE_SUFFIX):
            return self._montage(name)
        new_name, rewrote = rewrite_member_name(
            name, schema=self._plan.schema, channels=self._plan.channels,
            offset_hours=self._plan.offset_hours, tp_format=self._plan.tp_format,
        )
        if not rewrote:
            self.unmatched += 1
        return new_name

    def _montage(self, name: str) -> str | None:
        """A nanowell montage, ``<well>_<timepoint>_montage.png``: named for dataset 2's renamed timepoint, or left
        out with that timepoint when it is set aside for Analyze (whose run draws it again)."""
        well, _sep, token = name[: -len(MONTAGE_SUFFIX)].partition("_")
        try:
            timepoint = remap_timepoint_label(token, self._plan.offset_hours, self._plan.tp_format)
        except ConcatError:
            self.unmatched += 1
            return name
        if self._plan.nanowell_link.sets_aside(well, timepoint):
            return None
        return f"{well}_{timepoint}{MONTAGE_SUFFIX}"


def _copy_container_as_is(src: Path, dest_in_dir: Path, well: str, progress: MemberProgress | None = None) -> None:
    """Taken for a well only one of the two datasets holds — the common case
    for two plates that were imaged separately. Staged and renamed by
    ``publish_container``, like the member-by-member path beside it, and named
    for the well by ``container_dest``, like every other branch here."""
    publish_container(src, container_dest(src, dest_in_dir, well), progress=progress)


def merge_input(
    plan: MergePlan, well: str, c1: Path | None, c2: Path | None,
    *, fraction: WellFraction | None = None,
) -> tuple[int, frozenset[str] | None, frozenset[str], int]:
    """Merge a well's raw-input container into the destination ``in/``.

    Returns ``(unmatched_member_count, written_names, dropped_names,
    junk_skipped)`` —
    *written_names* is ``None`` when the well came only from dataset 1 (a pure
    byte-copy, so there's nothing dataset-2-derived to check filenames
    against). *dropped_names* is the set of member names that collided and
    were silently skipped by :func:`copy_container_members` — nonzero here
    means real data never made it into the merged archive and must not be
    treated as success (see :func:`execute_plan` and :func:`_verify`).
    *junk_skipped* counts dataset-2 members deliberately left out as
    operating-system debris (see :class:`_MemberRename`); it is reported in the
    run log so the behaviour is discoverable, and is emphatically **not** part
    of *dropped_names* — nothing was lost.

    *fraction* owns this well's dashboard dial; this pass claims its first
    :data:`_INPUT_SLICES` slices. A pass with no work (the well is on neither
    side) is closed out with
    ``skip`` rather than left unclaimed, so a well that is in fact finished
    doesn't leave its dial short.
    """
    frac = fraction if fraction is not None else _detached_fraction(well)
    dest_zip = plan.dest.in_dir / f"{well}.zip"
    if c1 and not c2:
        progress = frac.slice_progress()
        _copy_container_as_is(c1, plan.dest.in_dir, well, progress)
        progress(1, 1)
        return 0, None, frozenset(), 0
    if c2 and not c1:
        rename = _MemberRename(plan, passthrough=None)
        written, dropped = copy_container_members(
            dest_zip, [c2], rename, progress=frac.slice_progress(),
        )
        return rename.unmatched, written, dropped, rename.junk_skipped
    if c1 and c2:
        # Dataset 1 first: a same-named member from dataset 2 must never
        # displace it (see copy_container_members' first-write-wins).
        rename = _MemberRename(plan, passthrough=c1)
        written, dropped = copy_container_members(
            dest_zip, [c1, c2], rename, progress=frac.slice_progress(),
        )
        return rename.unmatched, written, dropped, rename.junk_skipped
    frac.skip(_INPUT_SLICES)
    return 0, None, frozenset(), 0


def merge_qc_zip(
    plan: MergePlan, well: str, z1: Path | None, z2: Path | None,
    *, fraction: WellFraction | None = None,
) -> tuple[int, frozenset[str], int]:
    """Merge a well's ``<WELL>_out.zip`` QC archive into the destination
    ``out/``. Returns ``(unmatched_member_count, dropped_names, junk_skipped)`` (see
    :func:`merge_input`, whose *fraction* contract this mirrors — this pass
    claims the well's remaining :data:`_QC_SLICES` slices)."""
    frac = fraction if fraction is not None else _detached_fraction(well)
    dest_zip = plan.dest.out_dir / f"{well}_out.zip"
    if z1 and not z2:
        progress = frac.slice_progress()
        publish_container(z1, dest_zip, progress=progress)
        progress(1, 1)
        return 0, frozenset(), 0
    if z2 and not z1:
        rename = _MemberRename(plan, passthrough=None)
        _written, dropped = copy_container_members(
            dest_zip, [z2], rename, progress=frac.slice_progress(),
        )
        return rename.unmatched, dropped, rename.junk_skipped
    if z1 and z2:
        rename = _MemberRename(plan, passthrough=z1)
        _written, dropped = copy_container_members(
            dest_zip, [z1, z2], rename, progress=frac.slice_progress(),
        )
        return rename.unmatched, dropped, rename.junk_skipped
    frac.skip(_QC_SLICES)
    return 0, frozenset(), 0


# ── CSV row merge ─────────────────────────────────────────────────────────────
def _read_csv(path: Path) -> tuple[list[dict], list[str]]:
    with open_csv_text(path) as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fieldnames = list(reader.fieldnames or [])
    return rows, fieldnames


def _ensure_hours_column(fieldnames: list[str]) -> list[str]:
    """Guarantee ``timepoint_hours`` is in *fieldnames* — the plotting key
    every viewer module reads — inserting it right after ``timepoint`` when
    that's present, else appending it."""
    if _TIMEPOINT_HOURS_COLUMN in fieldnames:
        return fieldnames
    if _TIMEPOINT_COLUMN in fieldnames:
        idx = fieldnames.index(_TIMEPOINT_COLUMN) + 1
        return fieldnames[:idx] + [_TIMEPOINT_HOURS_COLUMN] + fieldnames[idx:]
    return fieldnames + [_TIMEPOINT_HOURS_COLUMN]


def _backfill_hours(rows: list[dict]) -> None:
    """Fill a missing/blank ``timepoint_hours`` from the ``timepoint`` string.

    Applied to rows we otherwise leave untouched (dataset 1, and dataset 2
    rows before remapping) — a legacy CSV written before the pipeline emitted
    this column would otherwise carry a blank cell, which ``load_well_csv``
    coerces to NaN and every viewer module treats as unplottable.
    """
    for row in rows:
        current = str(row.get(_TIMEPOINT_HOURS_COLUMN, "") or "").strip()
        if current and current.lower() != "nan":
            continue
        tp = row.get(_TIMEPOINT_COLUMN)
        if tp is None:
            continue
        hours = parse_hours(tp)
        if hours is not None and math.isfinite(hours):
            row[_TIMEPOINT_HOURS_COLUMN] = str(hours)


def _remap_ds2_rows(plan: MergePlan, rows: list[dict]) -> int:
    """Rewrite dataset-2 rows' ``timepoint``, ``timepoint_hours``, and
    ``filename`` columns in place. Returns the count of rows whose
    ``filename`` didn't match the schema and was left unchanged."""
    unmatched = 0
    for row in rows:
        old_tp = row.get(_TIMEPOINT_COLUMN)
        if old_tp is None or str(old_tp).strip() == "":
            raise ConcatError("A dataset-2 measurement row is missing its 'timepoint' value.")
        new_label = remap_timepoint_label(old_tp, plan.offset_hours, plan.tp_format)
        row[_TIMEPOINT_COLUMN] = new_label
        row[_TIMEPOINT_HOURS_COLUMN] = str(parse_hours(new_label))
        fname = row.get(_FILENAME_COLUMN)
        if fname:
            new_name, rewrote = rewrite_member_name(
                fname, schema=plan.schema, channels=plan.channels,
                offset_hours=plan.offset_hours, tp_format=plan.tp_format,
            )
            if rewrote:
                row[_FILENAME_COLUMN] = new_name
            else:
                unmatched += 1
    return unmatched


def _write_rows(dest: Path, fieldnames: list[str], rows: list[dict]) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open_csv_text(dest, "w") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, restval="", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _row_hours(row: dict) -> float | None:
    raw = row.get(_TIMEPOINT_HOURS_COLUMN)
    if raw is None or str(raw).strip() == "":
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


@dataclass
class WellCsvStats:
    rows_ds1: int = 0
    rows_ds2: int = 0
    hours_ds1: set = field(default_factory=set)
    hours_ds2: set = field(default_factory=set)  # already offset-shifted
    unmatched_filenames: int = 0
    filename_mismatches: list = field(default_factory=list)
    tp_mismatches: list = field(default_factory=list)  # (timepoint, timepoint_hours)


def merge_measurements(
    plan: MergePlan, well: str, c1: Path | None, c2: Path | None,
    *, ds2_in_names: frozenset[str] | None,
) -> WellCsvStats:
    """Merge a well's measurements CSV into the destination ``out/``.

    *ds2_in_names* is the set of member names :func:`merge_input` actually
    wrote into the destination ``in/<WELL>.zip`` for this well (``None`` if
    dataset 2 contributed nothing) — used to verify every dataset-2 row's
    ``filename`` column actually points at a file that exists in the merged
    archive.
    """
    stats = WellCsvStats()
    if c1 is None and c2 is None:
        return stats

    rows1, fields1 = _read_csv(c1) if c1 else ([], [])
    rows2, fields2 = _read_csv(c2) if c2 else ([], [])

    if rows1:
        _backfill_hours(rows1)
    if rows2:
        stats.unmatched_filenames = _remap_ds2_rows(plan, rows2)
        if plan.nanowell_link is not None:
            # A nanowell timepoint left for Analyze takes its cells with it: rows here with no grid block or site
            # rows behind them would read as measured.
            rows2 = [r for r in rows2 if not plan.nanowell_link.sets_aside(well, str(r.get(_TIMEPOINT_COLUMN)))]
        if ds2_in_names is not None:
            for row in rows2:
                fname = row.get(_FILENAME_COLUMN)
                if fname and fname not in ds2_in_names:
                    stats.filename_mismatches.append(fname)

    fieldnames = fields1 + [f for f in fields2 if f not in fields1]
    fieldnames = _ensure_hours_column(fieldnames)
    dest_name = c1.name if c1 else c2.name
    _write_rows(plan.dest.out_dir / dest_name, fieldnames, rows1 + rows2)

    stats.rows_ds1 = len(rows1)
    stats.rows_ds2 = len(rows2)
    stats.hours_ds1 = {h for h in (_row_hours(r) for r in rows1) if h is not None}
    stats.hours_ds2 = {h for h in (_row_hours(r) for r in rows2) if h is not None}
    for row in rows1 + rows2:
        tp, hours = row.get(_TIMEPOINT_COLUMN), _row_hours(row)
        if tp is None or hours is None:
            continue
        parsed = parse_hours(tp)
        if parsed is None or not math.isfinite(parsed) or not tp_close(parsed, hours):
            stats.tp_mismatches.append((well, tp, hours))
    return stats


# ── restart cleanup ───────────────────────────────────────────────────────────
# clear_destination now lives in datasets.core.containers — see the import
# block above.


# ── cell overrides carry-over ─────────────────────────────────────────────────
def _shifted_or_none(plan: MergePlan, tp: str) -> str | None:
    """Dataset 2's timepoint label *tp* shifted into the merged dataset's, or ``None`` when it cannot be read as a
    time — the caller then counts the record it belongs to as left behind rather than carrying a wrong label."""
    try:
        return remap_timepoint_label(tp, plan.offset_hours, plan.tp_format)
    except ConcatError:
        return None


def _merge_cell_overrides(plan: MergePlan, emit: Callable[[str], None]) -> None:
    """Carry ``cell_overrides.json`` (Segmentation-tab include/exclude
    patches) from both source datasets into the merged destination.

    Dataset-2 entries have their ``tp`` key remapped through the same offset
    as everything else; a malformed entry (unparseable ``tp``) is dropped
    rather than carried over with a wrong value. Every entry's segmentation
    fingerprint is restamped to the *merged* ``<WELL>_out.zip``'s mtime —
    repacking changes the file's mtime even though the segmentation itself
    (nucleus IDs) is untouched by a merge, and the fingerprint exists only to
    catch a real re-segmentation, so restamping is correct rather than a
    workaround.
    """
    entries: list[dict] = []
    dropped = 0
    for paths, offset_side in ((plan.ds1, False), (plan.ds2, True)):
        src = paths.out_dir / _OVERRIDES_FILENAME
        if not src.exists():
            continue
        data = None
        with swallow(f"read {src}"):
            data = json.loads(src.read_text())
        if not isinstance(data, dict):
            emit(f"Warning: {src} could not be read; its cell overrides (cells excluded by hand) are not carried, "
                 "so those cells count again in the new dataset.")
            continue
        for entry in data.get("overrides") or []:
            if not isinstance(entry, dict):
                continue
            entry = dict(entry)
            if offset_side:
                shifted = _shifted_or_none(plan, str(entry.get("tp", "")).strip())
                if shifted is None:
                    dropped += 1
                    continue
                entry["tp"] = shifted
            entries.append(entry)

    if dropped:
        emit(f"Warning: {dropped} of dataset 2's cell override(s) have a timepoint that cannot be read as a time, "
             "and were not carried; those cells count again in the new dataset.")
    if not entries:
        return

    unstamped = restamp_overrides(entries, plan.dest.out_dir)

    payload = {"version": _OVERRIDES_SCHEMA_VERSION, "overrides": entries}
    write_json_atomic(plan.dest.out_dir / _OVERRIDES_FILENAME, payload, indent=None)
    emit(
        f"Carried over {len(entries)} cell override(s) from the source "
        f"dataset(s).{unstamped_note(unstamped)}"
    )


# ── verification (runs before the sidecar is written) ────────────────────────
def _nanowell_cells(plan: MergePlan) -> dict[str, int]:
    """``canonical well -> cells`` its nanowell sites tables count at the timepoints the merge keeps (wells with no
    sites table are absent): dataset 1's, and dataset 2's that are joined rather than set aside."""
    def relabel(token: str) -> str:
        return remap_timepoint_label(token, plan.offset_hours, plan.tp_format)

    return counted_cells(plan.ds1.out_dir, None if plan.ds2_raw else plan.ds2.out_dir, plan.nanowell_link, relabel)


def _verify(
    plan: MergePlan, well_stats: dict[str, WellCsvStats],
    dropped_members: dict[str, frozenset[str]] | None = None,
) -> None:
    """Raise :class:`ConcatError` if the merged output doesn't actually plot
    correctly — this is the check that would have caught the original bug.
    Runs before ``pipeline_info.json`` is written (see :func:`execute_plan`),
    so a failure never leaves a destination that looks finished.

    *dropped_members* — per-well sets of zip-member names that collided
    during the merge and were silently discarded by :func:`copy_container_members`. A
    merge that discarded real data must never report success, so this is
    checked first: a colliding member usually means a same-named file exists
    on both sides under a name that still "looks fine" (it exists in the
    archive), which is exactly what the ``filename_mismatches`` check below
    cannot detect on its own.
    """
    if dropped_members:
        well, names = next(iter(dropped_members.items()))
        total_dropped = sum(len(v) for v in dropped_members.values())
        raise ConcatError(
            f"Verification failed: {total_dropped} file(s) across "
            f"{len(dropped_members)} well(s) collided by name during the "
            f"merge and were dropped (e.g. well {well}: {sorted(names)[0]!r}) "
            "— dataset 2's data did not survive the merge for these files."
        )

    total_rows = sum(s.rows_ds1 + s.rows_ds2 for s in well_stats.values())
    # A nanowell well none of whose nanowells holds a cell writes its per-cell CSV with a header and no rows — a
    # measurement, whose rows are in its sites table — so no cell rows is not, for that well, a merge that matched
    # nothing. Decided well by well, from the sites tables at the timepoints the merge keeps: any other well, and a
    # nanowell well whose sites count cells, has lost its cell table.
    counted = _nanowell_cells(plan) if well_stats and total_rows == 0 else {}
    found = {w: counted.get(canonical_well_label(w) or w) for w in sorted(well_stats)}
    unexplained = [w for w, cells in found.items() if cells != 0]
    if well_stats and total_rows == 0 and unexplained:
        lost = [(w, found[w]) for w in unexplained if found[w] is not None]
        raise ConcatError(
            "Verification failed: the merge wrote zero measurement rows "
            f"across {len(well_stats)} well(s) — no measurements_<WELL>.csv "
            "was matched for any well in either dataset (images were still "
            "copied). Check that each dataset's out/ folder actually "
            "contains its measurements CSVs, not just the QC image zips."
            + (f" {lost[0][0]}'s nanowell sites tables count {lost[0][1]} cell(s) that no per-cell table holds."
               if lost else "")
        )

    tp_mismatches = [m for s in well_stats.values() for m in s.tp_mismatches]
    if tp_mismatches:
        well, tp, hours = tp_mismatches[0]
        raise ConcatError(
            f"Verification failed: {len(tp_mismatches)} row(s) have a "
            f"'timepoint' label that doesn't match their 'timepoint_hours' "
            f"value (e.g. well {well}: {tp!r} vs {hours!r}). The merge did "
            "not complete correctly."
        )

    for well, stats in well_stats.items():
        if not stats.hours_ds1 or not stats.hours_ds2:
            continue
        collision = stats.hours_ds1 & stats.hours_ds2
        if collision:
            raise ConcatError(
                f"Verification failed: well {well} has dataset-2 rows landing "
                f"on the same timepoint(s) as dataset 1 ({sorted(collision)}) "
                "after the offset — dataset 2 did not shift correctly."
            )
        if min(stats.hours_ds2) <= max(stats.hours_ds1):
            raise ConcatError(
                f"Verification failed: well {well}'s dataset-2 timepoints "
                "don't all come after dataset 1's — the merge did not "
                "complete correctly."
            )

    all_mismatches = [f for s in well_stats.values() for f in s.filename_mismatches]
    if all_mismatches:
        raise ConcatError(
            f"Verification failed: {len(all_mismatches)} dataset-2 row(s) "
            f"reference an image file not present in the merged archive "
            f"(e.g. {all_mismatches[0]!r}). The merge did not complete "
            "correctly."
        )

    declared_hours: set[float] = set()
    for token in plan.merged_info.get("available_timepoints", []) or []:
        hours = parse_hours(str(token))
        if hours is not None and math.isfinite(hours):
            declared_hours.add(hours)
    all_row_hours = {h for s in well_stats.values() for h in (s.hours_ds1 | s.hours_ds2)}
    missing = [h for h in all_row_hours if not any(tp_close(h, d) for d in declared_hours)]
    if missing:
        raise ConcatError(
            f"Verification failed: {len(missing)} distinct timepoint(s) in "
            f"the merged CSVs (e.g. {hours_label(missing[0])}) aren't listed in the "
            "merged pipeline_info.json. The merge did not complete correctly."
        )


def _ds2_members(container: Path) -> dict[str, int | None]:
    """Dataset 2's image members: name -> CRC (``None`` for a folder's files)."""
    members: dict[str, int | None] = {}
    if container.is_dir():
        for path in sorted(container.rglob("*")):
            if path.is_file():
                members[path.name] = None
        return members
    with zipfile.ZipFile(container) as archive:
        for info in archive.infolist():
            if not info.is_dir():
                members[info.filename] = info.CRC
    return members


def _merge_acquisition_records(plan: MergePlan, emit: Callable[[str], None]) -> None:
    """Write the merged acquisition record (:func:`_merge_record`) and the nanowell anchors set by hand, with
    dataset 2's timepoints renamed as its images were (``datasets.core.nanowell_anchors_carry``)."""
    _merge_record(plan, emit)
    second = AnchorSource(plan.ds2.in_dir, timepoint=lambda tp: remap_timepoint_label(tp, plan.offset_hours,
                                                                                      plan.tp_format))
    try:
        carry_anchors([AnchorSource(plan.ds1.in_dir), second], plan.dest.in_dir, emit)
    except ValueError as exc:
        raise ConcatError(str(exc)) from exc


def _merge_record(plan: MergePlan, emit: Callable[[str], None]) -> None:
    """Write the merged ``in/acquisition.json``, or say why none is written.

    Both datasets' records, with dataset 2's timepoints renamed as its images
    were and the gap recorded beside them. The result is checked against the
    archives just written: a record that does not describe them would stop the
    next Analyze run, so it stops the merge here instead.
    """
    try:
        first, second = read_record(plan.ds1.root), read_record(plan.ds2.root)
    except AcquisitionRecordError as exc:
        raise ConcatError(f"An acquisition record can't be read, so the merge can't carry it: {exc}") from exc
    if first is None and second is None:
        if plan.raw:
            # An analysed merge records its gap in derived_from; a raw one has no sidecar to hold
            # that and, with no records either, nothing records it but this log.
            emit(f"Note: neither dataset has an acquisition record and a raw merge has no sidecar, "
                 f"so the gap used ({format_gap(plan.gap_hours)}, {plan.gap_source}) is recorded "
                 f"nowhere except this log.")
        return
    if first is None or second is None:
        which = "dataset 1" if first is None else "dataset 2"
        emit(f"Note: {which} has no acquisition record, so none is written for the "
             "merged dataset (tile positions and start times are not carried).")
        return
    fmt = plan.tp_format

    def relabel(token: str) -> str:
        return remap_timepoint_label(token, plan.offset_hours, fmt)

    try:
        merged = concatenate_records(
            first, second, relabel=relabel, offset_hours=plan.offset_hours,
            gap_hours=plan.gap_hours, gap_source=plan.gap_source)
        write_record(plan.dest.root, merged)
        problems = validate_against_archives(
            plan.dest.root, merged, schema=plan.merged_info.get("schema") or DEFAULT_SCHEMA,
            sep=plan.merged_info.get("separator") or DEFAULT_SEP)
    except AcquisitionRecordError as exc:
        raise ConcatError(f"Verification failed: the merged acquisition record is not valid: {exc}") from exc
    if not problems.ok:
        raise ConcatError("Verification failed: the merged acquisition record does not match "
                          "the merged images: " + "; ".join(problems.issues[:3]))
    emit("Wrote the merged acquisition record.")


def _verify_raw(plan: MergePlan, dropped_members: dict[str, frozenset[str]]) -> list[str]:
    """The raw merge's check, made on the archives it wrote.

    A raw dataset has no measurement rows to cross-check, so the evidence is
    the images. Independently of the copy: list every dataset-2 member, work
    out the name the merge should have given it, and require that name in the
    destination archive carrying the same stored checksum — so a member that
    went missing, kept its old name, or arrived as someone else's bytes is
    caught rather than reported as a merge.

    Returns the dataset-2 *images* the filename schema could not shift (the name
    carries no timepoint field): they land unchanged, which this check cannot
    call wrong because the expected name is, by the same rule, the original. The
    caller reports them, since an image with no timepoint in a time-lapse is the
    kind of thing the user needs to be told about.
    """
    unshifted: list[str] = []
    if dropped_members:
        well, names = next(iter(dropped_members.items()))
        raise ConcatError(
            f"Verification failed: {sum(len(v) for v in dropped_members.values())} "
            f"file(s) collided by name during the merge and were dropped (e.g. well "
            f"{well}: {sorted(names)[0]!r}) — dataset 2's images did not all survive.")
    checked = 0
    for well, source in in_containers(plan.ds2).items():
        dest_zip = plan.dest.in_dir / f"{well}.zip"
        if not dest_zip.exists():
            raise ConcatError(f"Verification failed: well {well} has no merged archive.")
        with zipfile.ZipFile(dest_zip) as merged:
            landed = {i.filename: i.CRC for i in merged.infolist() if not i.is_dir()}
        for name, crc in _ds2_members(source).items():
            if is_os_junk_member(name):
                continue
            expected, rewrote = rewrite_member_name(
                name, schema=plan.schema, channels=plan.channels,
                offset_hours=plan.offset_hours, tp_format=plan.tp_format)
            if not rewrote and is_run_input_member(name):
                unshifted.append(f"{well}/{name}")
            if expected not in landed or (crc is not None and landed[expected] != crc):
                raise ConcatError(
                    f"Verification failed: well {well}'s image {name!r} should be "
                    f"{expected!r} in the merged archive and is "
                    f"{'missing' if expected not in landed else 'different bytes'}.")
            checked += 1
    if not checked and (plan.wells_ds2_only or plan.wells_both):
        raise ConcatError("Verification failed: no dataset 2 image reached the merged archives.")
    return unshifted


# ── top-level execution ──────────────────────────────────────────────────────
def _keep_nanowell_tables(plan: MergePlan, emit) -> None:
    """Analysed + raw: dataset 1's nanowell results stay with its kept outputs; dataset 2's timepoints get theirs
    from the incremental Analyze run that follows, onto the same roster and earliest template (tracker P10d)."""
    carried = carry_nanowell_tables(plan.ds1.out_dir, plan.dest.out_dir,
                                    {well: well for well in dataset_wells(plan.ds1)})
    if carried:
        emit(f"Kept dataset 1's nanowell tables for {len(carried)} well(s); Analyze adds dataset 2's "
             "timepoints to them incrementally.")


def _join_nanowell_tables(plan: MergePlan, emit) -> None:
    """Analysed + analysed: dataset 2's nanowell timepoints joined onto dataset 1's nanowells where the two analyses
    agree, the rest left for an incremental Analyze (:mod:`datasets.concatenate.nanowell_link`)."""
    def relabel(token: str) -> str:
        return remap_timepoint_label(token, plan.offset_hours, plan.tp_format)

    try:
        carry_linked_tables(plan.nanowell_link, plan.ds1.out_dir, plan.ds2.out_dir, plan.dest.out_dir, relabel)
    except (OSError, ValueError) as exc:
        raise ConcatError(f"The nanowell tables could not be joined: {exc}") from exc
    for line in plan.nanowell_link.summary():
        emit(line)


def _carry_nanowell_results(plan: MergePlan, emit) -> None:
    """Dataset 1's nanowell tables kept (analysed + raw), or dataset 2's joined onto them (analysed + analysed)."""
    if plan.ds2_raw:
        _keep_nanowell_tables(plan, emit)
    if plan.nanowell_link is not None:
        _join_nanowell_tables(plan, emit)


def _note_tracks_not_carried(plan: MergePlan, emit) -> None:
    """Say, once for each well either source tracked, that its cell tracks are not in the result.

    Concatenation never carries tracks, in any mode, including the one that keeps dataset 1's outputs and adds
    dataset 2's raw timepoints: the well's timepoint indices change, so a track file would address frames that are
    no longer the same ones, and joining two movies makes a new movie nobody has tracked.
    """
    tracked = set(wells_with_track_files(plan.ds1.out_dir)) | set(wells_with_track_files(plan.ds2.out_dir))
    for well in sorted(tracked):
        emit(f"{well}: {TRACKS_NOT_CARRIED}")


def _analyze_next(plan: MergePlan) -> str:
    """The summary's last sentence: what an Analyze run still has to do on the merged dataset, if anything."""
    if plan.ds2_raw:
        return " Run Analyze on it to process dataset 2's timepoints."
    if plan.nanowell_link is not None and plan.nanowell_link.set_aside:
        return (f" {sum(map(len, plan.nanowell_link.set_aside.values()))} nanowell timepoint(s) of dataset 2 wait "
                "for Analyze (Fill in what's missing); see the log.")
    return ""


def execute_plan(
    plan: MergePlan,
    log: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    progress: Callable[[str, str], None] | None = None,
    workers: int = 0,
    sub_progress: Callable[[str, int, int], None] | None = None,
) -> str:
    """Carry out *plan*, writing the merged dataset. Returns a summary line.

    *log* receives human-readable progress lines (defaults to a no-op).
    *is_cancelled* is polled once per well; when it returns ``True`` the merge
    stops with a plain :class:`ConcatError` and the in-progress marker is left
    in place, so a later re-run is correctly detected as a resumable restart.
    *progress* receives ``(well, stage)`` for each well as it's processed —
    ``stage`` is ``"merging"`` before that well's containers/CSV are merged,
    then ``"merged"`` or ``"warned"`` (image data survived on one side with no
    matching measurements CSV) once it's done — for a live per-well status
    display (defaults to a no-op). *sub_progress* receives ``(well, done,
    total)`` repeatedly *within* one well, so that display can render the well
    as a filling dial rather than a binary merging/merged state; the six
    passes a well takes are fused into one 0-to-*total* sweep by
    :class:`~datasets.core.containers.WellFraction` (see
    :func:`merge_input`). It is called from the worker threads without the
    callback lock: every call names its own well, so interleaving is
    harmless, and locking once per member would serialise the parallel merge
    it is reporting on.

    Wells are merged in parallel — *workers* threads (0 = auto, see
    :func:`datasets.core.concurrency.pick_workers`), each owning one
    well's own destination files (``in/<WELL>.zip``, ``out/<WELL>_out.zip``,
    its measurements CSV) with nothing shared between wells. ``log``/
    ``progress`` calls that happen before a well's work starts are
    serialised behind a lock; aggregating each well's result into
    ``well_stats``/``dropped_members``/etc. and reporting its "merged"/
    "warned" outcome both happen back on this function's own thread as each
    future completes, so that bookkeeping needs no lock at all.

    Writes :data:`~datasets.concatenate.concatenate_compute.IN_PROGRESS_MARKER`
    first and removes it only after the merged sidecar is written — the whole
    restart-detection mechanism (see ``concatenate_compute.destination_has_marker``)
    depends on that ordering, as does never writing ``pipeline_info.json``
    until :func:`_verify` has passed.
    """
    emit = log or _null_log
    cancelled = is_cancelled or _null_cancelled
    report = progress or _null_progress
    report_fraction = sub_progress or _null_sub_progress

    emit(
        f"Dataset 1 last timepoint {hours_label(plan.ds1_last_hours)}; dataset 2 follows "
        f"{hours_label(plan.gap_hours)} later ({plan.gap_source}) → dataset 2 shifted by "
        f"{hours_label(plan.offset_hours)}."
    )
    if plan.gap_warning:
        emit(f"Note: {plan.gap_warning}")
    if plan.scale_warning:
        emit(f"Note: {plan.scale_warning}")
    for warning in plan.z_warnings:
        emit(f"Note: {warning}")
    if plan.format_warning:
        emit(f"Note: {plan.format_warning}")
    for warning in plan.column_warnings:
        emit(f"Note: {warning}")
    if plan.field_quality_warning:
        emit(f"Note: {plan.field_quality_warning}")
    if plan.ds2_raw:
        emit("Dataset 2 is raw: dataset 1's measurements and QC images are kept as "
             "they are, and dataset 2's images are added for an incremental Analyze "
             "run to process.")
    emit(
        f"Wells: {len(plan.wells_ds1_only)} from dataset 1 only, "
        f"{len(plan.wells_ds2_only)} from dataset 2 only, "
        f"{len(plan.wells_both)} stitched."
    )
    if plan.merged_info.get("cell_gating") or plan.merged_info.get("sample_definitions"):
        emit(
            "Note: gating thresholds and sample definitions carry over from "
            "dataset 1 and apply to dataset 2's rows too — review them after "
            "opening the merged dataset."
        )
    # Dataset 2's own user blocks are not merged; dataset 1's replace them
    # wholesale. That is the documented rule, but it was applied silently, and
    # ``wells_ds2_only`` is normally non-empty — so a plate's replicate sets,
    # groups, notes and ratios simply were not in the merged dataset and
    # nothing said they had been left behind.
    if plan.ds2_blocks_dropped:
        emit(
            "Note: dataset 2's " + ", ".join(plan.ds2_blocks_dropped)
            + " were not carried over — dataset 1's are used for the whole "
            "merged plate. Re-enter anything dataset 2 had that dataset 1 "
            "did not."
        )

    if plan.dest_is_restart:
        emit(
            "Destination has leftover files from an earlier attempt that didn't "
            "finish — clearing them before rebuilding."
        )
        clear_destination(plan.dest, sources=(plan.ds1, plan.ds2))

    plan.dest.root.mkdir(parents=True, exist_ok=True)
    marker_path = plan.dest.root / IN_PROGRESS_MARKER
    marker_path.write_text("")
    plan.dest.in_dir.mkdir(parents=True, exist_ok=True)
    if not plan.raw:
        plan.dest.out_dir.mkdir(parents=True, exist_ok=True)

    in1, in2 = in_containers(plan.ds1), in_containers(plan.ds2)
    csv1, csv2 = out_csvs(plan.ds1), out_csvs(plan.ds2)
    zip1, zip2 = out_zips(plan.ds1), out_zips(plan.ds2)

    all_wells = sorted(
        set(in1) | set(in2) | set(csv1) | set(csv2) | set(zip1) | set(zip2)
    )

    well_stats: dict[str, WellCsvStats] = {}
    total_unmatched = 0
    images_without_csv: list[str] = []
    dropped_members: dict[str, frozenset[str]] = {}
    total_junk_skipped = 0

    callback_lock = threading.Lock()

    def _merge_one_well(well: str):
        if cancelled():
            raise ConcatError(CancelledText("Cancelled — the in-progress destination was left in place to resume later."))
        with callback_lock:
            emit(f"  {well}…")
            report(well, "merging")
        fraction = WellFraction(report_fraction, well, _SLICES_PER_WELL)
        unmatched_in, in_names, dropped_in, junk_in = merge_input(
            plan, well, in1.get(well), in2.get(well), fraction=fraction)
        if plan.raw:
            fraction.skip(_QC_SLICES)
            fraction.finish()
            return (well, WellCsvStats(), unmatched_in, dropped_in, [],
                    bool(dropped_in), junk_in)
        unmatched_qc, dropped_qc, junk_qc = merge_qc_zip(
            plan, well, zip1.get(well), zip2.get(well), fraction=fraction)
        stats = merge_measurements(plan, well, csv1.get(well), csv2.get(well), ds2_in_names=in_names)
        fraction.finish()
        unmatched_total = unmatched_in + unmatched_qc + stats.unmatched_filenames
        well_dropped = dropped_in | dropped_qc
        # A well's images (in/ input or out/ QC zip) existing without a
        # measurements CSV on that same side is legitimate on its own — the
        # well may have segmented zero cells at every timepoint — but it's
        # exactly the situation a naming mismatch in out_csvs() would also
        # produce, silently, for every well. Surface it rather than let a
        # merge that copied images but wrote no data pass as an ordinary
        # success; _verify's zero-rows check below is the hard backstop.
        well_warned = bool(well_dropped)
        well_images_without_csv: list[str] = []
        if (in1.get(well) or zip1.get(well)) and not csv1.get(well):
            well_images_without_csv.append(f"{well} (dataset 1)")
            well_warned = True
        if not plan.ds2_raw and (in2.get(well) or zip2.get(well)) and not csv2.get(well):
            well_images_without_csv.append(f"{well} (dataset 2)")
            well_warned = True
        return (well, stats, unmatched_total, well_dropped, well_images_without_csv,
                well_warned, junk_in + junk_qc)

    with ThreadPoolExecutor(max_workers=pick_workers(workers, len(all_wells))) as ex:
        futures = [ex.submit(_merge_one_well, well) for well in all_wells]
        for fut in as_completed(futures):
            (well, stats, unmatched_total, well_dropped, well_images_without_csv,
             well_warned, well_junk) = fut.result()
            well_stats[well] = stats
            total_unmatched += unmatched_total
            if well_dropped:
                dropped_members[well] = well_dropped
            images_without_csv.extend(well_images_without_csv)
            total_junk_skipped += well_junk
            report(well, "warned" if well_warned else "merged")

    if total_unmatched:
        emit(
            f"Note: {total_unmatched} file(s) didn't match the filename "
            "schema and were copied unchanged (their timepoint wasn't shifted)."
        )
    if total_junk_skipped:
        emit(
            f"Note: left out {total_junk_skipped} operating-system file(s) "
            "(.DS_Store and the like) from dataset 2's archives — dataset 1's "
            "copies of them are already in the merged archives."
        )
    if images_without_csv:
        emit(
            f"Note: {len(images_without_csv)} well/dataset pair(s) have image "
            f"data but no measurements CSV — no cells were carried over for "
            f"them: {', '.join(images_without_csv)}."
        )

    emit("Verifying the merged output before finishing…")
    if plan.raw:
        unshifted = _verify_raw(plan, dropped_members)
        _merge_acquisition_records(plan, emit)
        marker_path.unlink(missing_ok=True)
        emit("Raw merge complete: images only, to be analysed once as one plate.")
        warning = ""
        if unshifted:
            shown = ", ".join(unshifted[:5]) + (", …" if len(unshifted) > 5 else "")
            emit(f"Note: {len(unshifted)} dataset 2 image(s) have no timepoint in their file name, so "
                 f"they were carried over unshifted and will be read as part of the same timepoint "
                 f"as dataset 1's images of that name: {shown}.")
            warning = f" {len(unshifted)} image(s) had no timepoint to shift; see the log."
        return (
            f"Concatenated {len(all_wells)} well(s) of raw images into {plan.dest.root} "
            f"(dataset 2 shifted +{hours_label(plan.offset_hours)}).{warning}"
        )
    _verify(plan, well_stats, dropped_members)
    if plan.ds2_raw:
        _verify_raw(plan, {})        # dataset 2 has images only; check them as a raw merge does
    _merge_acquisition_records(plan, emit)

    _merge_cell_overrides(plan, emit)
    inclusion_note = carry_inclusion([InclusionSource(plan.ds1.out_dir, "dataset 1"),
                     InclusionSource(plan.ds2.out_dir, "dataset 2", timepoint=lambda tp: _shifted_or_none(plan, tp))],
                    plan.dest.out_dir, emit)
    _carry_nanowell_results(plan, emit)
    _note_tracks_not_carried(plan, emit)

    # no track file is carried, so the output keeps no ``tracking`` block either
    write_json_atomic(plan.dest.out_dir / "pipeline_info.json", with_tracking_block(plan.merged_info, None))
    marker_path.unlink(missing_ok=True)
    emit("Wrote merged pipeline_info.json.")
    record_derivation(plan.dest, tool="concatenate", sources=(plan.ds1, plan.ds2),
                      offset_hours=plan.offset_hours, gap_hours=plan.gap_hours,
                      gap_source=plan.gap_source)

    quality = f" {plan.field_quality_warning}" if plan.field_quality_warning else ""
    return (
        f"Concatenated {len(all_wells)} well(s) into {plan.dest.root} "
        f"(dataset 2 shifted +{hours_label(plan.offset_hours)}).{_analyze_next(plan)}{quality} {inclusion_note}".rstrip()
    )
