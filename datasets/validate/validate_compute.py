"""Pure diagnostic scan for the Validate & Repair Dataset feature.

Answers the question a partially-completed Analyze run leaves unanswered from
the GUI: which ``(well, fov, timepoint)`` work is actually done, versus what
``pipeline_info.json`` — written *before* any image work
(``process_microscopy.py``'s ``write_pipeline_info``) — claims. A crashed run
leaves the sidecar advertising the full plate while ``out/`` holds a fraction;
a plain re-run then treats a partially-done well as complete
(``output_exists_for_well``), so the only way to recover the missing work is
to know exactly which ``(fov, timepoint)`` pairs are still outstanding.

**Done-set discipline.** *Intent* — what a well's raw input actually contains
— is read via the same member-name parser the pipeline's own incremental diff
uses (``pipeline.incremental_keys.fov_keys_from_member_names``, which
``read_done_fov_keys_from_zip`` / ``_from_folder`` both delegate to after
listing their container), which parses ``(fov, timepoint)`` positionally off a
container's member names. Nothing distinguishes a raw-input container from a
processed-output one to that parser — it only cares about filename structure —
so pointing it at ``in/<WELL>.zip``'s members instead of
``out/<WELL>_out.zip``'s reads intent instead of done, with zero new code.

**Read discipline.** Each artefact is read exactly once per scan:
:func:`_scan_one_well` lists its input container once and parses each candidate
CSV once, then passes both to every consumer. The per-well work is pure-Python
parsing and therefore GIL-bound, so the thread pool below cannot overlap it on a
warm local disk (it only pays off when a container open costs a round trip, as
on a network mount) — doing less work is the only thing that makes a local scan
faster, and ``test_scan_reads_each_container_once_and_each_csv_once`` holds the
budget at two container opens and one CSV parse per well.
*Done* is read the same way ``pipeline.incremental_keys.incremental_done_fov_keys``
composes it (CSV rows ∪ the well's record of finished groups, ``.aw_done/``; for
a well with no such record, CSV rows ∪ out-zip members ∪ output folder), but **on the real
paths already in hand** rather than by reconstructing
``f"{csv_prefix}_{safe_well}.csv"`` — that reconstruction is unsafe here:
``csv_prefix`` is a CLI arg never recorded in ``pipeline_info.json``, and
``_safe_well`` only strips path separators, so an unpadded on-disk CSV
(``measurements_A1.csv``) would reconstruct as a nonexistent
``measurements_A01.csv`` and silently report "0 FOVs done" — the exact false
alarm this feature exists to prevent.
"""

from __future__ import annotations

import csv
import json
import math
import re
import threading
import time
import zipfile
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from datasets.core.concurrency import pick_workers
from datasets.core.nanowell_tables import nanowell_findings
from datasets.core.track_files import track_findings
from datasets.validate.nanowell_relabel import finding_of, plan_dataset as plan_relabels
from pipeline.done_groups import read_done_record
from pipeline.completeness import (
    csv_keys_from_rows,
    done_keys,
    health as _health,
    missing_keys,
    nanowell_coverage,
    reduce_csv_state,
)
from pipeline.incremental_keys import fov_keys_from_member_names
from pipeline import zstack
from domain.unfinished_dataset import unfinished_note
from util.process_identity import pid_alive
from util.acquisition_record import AcquisitionRecordError, dataset_z, read_record, timepoint_depth, validate_against_archives
from util.z_words import planes_phrase, step_clause
from util.timepoint import label as timepoint_label, parse_hours, sort_key as tp_sort_key
from util.aw_safe import swallow
from util.image_exts import is_run_input_member
from util.csv_gz import GZ_READ_ERRORS, csv_stem, glob_csvs, open_csv_text
from util.well_token import canonical_well_label
from domain.image_identity import PipelineSchema, load_schema, parse_image_filename
from domain.tp_match import tp_close
from datasets.core.dataset_paths import (
    DatasetPathsError,
    collect_input_image_stems,
    in_containers,
    out_folders,
    out_zips,
    resolve_dataset,
    schema_values_from_stems,
    split_stem_well,
    well_spelling_collisions,
    z_measurement,
    z_measurement_description,
)

_TIMEPOINT_HOURS_COLUMN = "timepoint_hours"
_FILENAME_COLUMN = "filename"
_OVERRIDES_FILENAME = "cell_overrides.json"
_ERRORS_DIRNAME = "errors"


class ValidateError(Exception):
    """The dataset can't be read at all. The message is user-facing."""


@dataclass(frozen=True)
class Finding:
    severity: str          # "error" | "warning" | "info"
    code: str
    message: str
    well: str = ""


@dataclass(frozen=True)
class WellReport:
    well: str
    missing: tuple[tuple[str, str], ...]   # (fov, timepoint) pairs in input but not done
    csv_state: str          # "ok" | "missing" | "empty" | "unreadable"
    has_in_container: bool
    has_out_zip: bool
    has_out_folder: bool = False
    #: The run recorded this well as having segmented zero cells everywhere —
    #: its empty output is a measurement, not a gap, so it must not be swept
    #: into a forced reprocess that would produce the same empty result.
    zero_cell_recorded: bool = False
    #: The run journal recorded this well's output as produced remotely and
    #: never transferred. Like ``zero_cell_recorded`` this is an *exemption from
    #: forcing*, not a health state: the well needs a download, and re-running
    #: the segmentation would spend hours reproducing output that already
    #: exists on the far side.
    not_fetched_recorded: bool = False
    #: Coverage sizes, carried so a finished scan can be written back as the
    #: dataset's completeness record without a second pass over the files.
    #: ``missing`` alone cannot reconstruct them: it says how much is absent,
    #: not how much was asked for, and a plate map needs both to draw a
    #: fraction. See :mod:`datasets.validate.record`.
    intent: int = 0
    covered_csv: int = 0
    covered_any: int = 0
    #: Covered groups the well's record of finished groups (``pipeline.done_groups``) says were processed to the
    #: end and held no cells: in ``covered_any``, in no CSV row. Zero for a well with no such record.
    no_cells: int = 0
    #: Image members holding fewer Z-planes than the record (or, with no record, their channel's usual depth) says.
    #: Zero for a well that was not probed. Never part of :attr:`complete`: the well's (fov, timepoint) pairs are all
    #: present, one of them is just not the stack it should be (:func:`_probe_well`).
    short_stacks: int = 0

    @property
    def complete(self) -> bool:
        return not self.missing


def well_health(report: WellReport) -> str:
    """Classify a :class:`WellReport` into one of the four dataset-health
    states the plate map paints.

    The rule itself is ``pipeline.completeness.health``, shared with the
    pipeline's own end-of-run check so a well cannot read complete on one
    surface and partial on another. This wrapper exists because the two callers
    hold different records: everything in this module already has a
    ``WellReport`` in hand, and both the live per-well progress callback and the
    final report go through here.
    """
    return _health(
        missing=report.missing,
        csv_state=report.csv_state,
        has_in_container=report.has_in_container,
        has_out_zip=report.has_out_zip,
        has_out_folder=report.has_out_folder,
    )


def wells_needing_force(report: "DatasetReport") -> tuple[str, ...]:
    """Wells an incremental run would skip forever, so it must be told to force.

    A well with processed images and no measurements CSV has no *missing*
    ``(fov, timepoint)`` pairs — its output archive's members already cover
    everything its input holds — so ``incremental_done_fov_keys`` calls it done
    and the run skips it. That is exactly the well whose CSV needs
    regenerating, and only a per-well force
    (``process_microscopy --force_wells``) will do it.

    Wells that are merely *partial* are deliberately not here: an incremental
    run does fix those, at a fraction of the cost of re-segmenting them whole.

    Two kinds of well are exempt, and both for the same reason — the run's own
    records say a forced reprocess is the wrong remedy. One segmented zero cells
    and would produce the same empty result again. The other was **produced on a
    remote host and never transferred**: its output exists, the gap is the
    download, and re-segmenting the plate to recover a failed transfer is hours
    of compute for nothing. Leaving that well on this list would have the tool
    print "this needs a fetch, not a reprocess" in its findings and then hand
    the very same well to the button that reprocesses it.
    """
    return tuple(
        w.well for w in report.wells
        if well_health(w) == "missing"
        and not w.zero_cell_recorded
        and not w.not_fetched_recorded
    )


def wells_needing_work(report: "DatasetReport") -> tuple[str, ...]:
    """The wells a completion run should be limited to (``--only_wells``).

    Every well the completion run can do something for: the *partial* ones,
    which an incremental run finishes, and the ones :func:`wells_needing_force`
    names. Nothing else is sent, so the run touches no well that is already
    whole — the reason the handoff carries a subset at all.

    The same two exemptions apply, for the same reasons: a well that segmented
    zero cells would produce the same empty result again, and one produced on a
    remote host and never transferred needs a fetch, not a run. A ``csv_only``
    well (numbers whole, archive gone) is not here either: its CSV rows count
    as done, so a completion run would skip it — sending it would promise a
    repair the run does not make.
    """
    return tuple(
        w.well for w in report.wells
        if well_health(w) in ("partial", "missing")
        and not w.zero_cell_recorded
        and not w.not_fetched_recorded
    )


@dataclass(frozen=True)
class ScanProgress:
    """Optional callbacks that follow a :func:`build_report` scan while it runs.

    A scan over a full plate opens every well's input archive and reads every
    measurements CSV, which takes long enough that a UI with no progress
    channel sits visibly still for the whole run. Both callbacks are plain
    Python callables so this module stays Qt-free.

    ``on_wells`` fires once, before any well is scanned, with the complete set
    of wells the scan will cover — that is the scan's real scope, which a
    caller can only otherwise guess at.

    ``on_well_done`` fires once per well as that well's diff finishes, and a
    second time, after every well is scanned, for a well whose report the
    dataset-wide depth inference changed (members the acquisition record says
    nothing about, judged against each channel's most common depth).

    **Threading.** ``on_wells`` is called on the calling thread;
    ``on_well_done`` is called on whichever pool thread scanned that well, in
    completion order (which is *not* the report's own well order). A caller
    that touches UI state from it must marshal the call onto its own thread —
    ``ValidateWorker`` does this by making both callbacks bare Qt signal
    emissions, which are queued to the GUI thread.
    """

    on_wells: Callable[[tuple[str, ...]], None] | None = None
    on_well_done: Callable[[WellReport], None] | None = None


@dataclass(frozen=True)
class DatasetReport:
    root: Path
    wells: tuple[WellReport, ...] = ()
    findings: tuple[Finding, ...] = ()
    csv_prefixes: tuple[str, ...] = ()
    fov_field_present: bool = True
    stale_available_timepoints: tuple[str, ...] = ()
    missing_available_timepoints: tuple[str, ...] = ()
    stale_available_fovs: tuple[str, ...] = ()
    missing_available_fovs: tuple[str, ...] = ()
    stale_override_count: int = 0
    #: Nanowell wells whose timepoints were addressed in different lattice frames and can be relabelled onto one
    #: (``datasets.validate.nanowell_relabel``).
    misaddressed_nanowell_wells: tuple[str, ...] = ()
    #: The unfinished files a killed process left in ``in`` and ``out``, relative to the dataset (:func:`leftover_files`).
    leftover_files: tuple[str, ...] = ()

    @property
    def is_clean(self) -> bool:
        return not any(f.severity == "error" for f in self.findings) and all(
            w.complete for w in self.wells
        )

    @property
    def repairable(self) -> bool:
        return bool(
            self.stale_available_timepoints or self.missing_available_timepoints
            or self.stale_available_fovs or self.missing_available_fovs
            or self.stale_override_count or self.misaddressed_nanowell_wells
            or self.leftover_files
        )


def _prefix_and_well(csv_path: Path) -> tuple[str, str] | None:
    """Split a measurements-CSV stem into ``(prefix, canonical_well)``, or
    ``None`` if the stem doesn't end in a well-like token at all."""
    return split_stem_well(csv_stem(csv_path.name))


def _csv_header(path: Path) -> list[str] | None:
    """The CSV's header row, or ``None`` if the file can't even be opened or
    decoded as text (distinct from a header that's readable but lacks the
    expected column — see the phantom-CSV check in :func:`build_report`,
    which must not mistake "genuinely corrupt measurements CSV" for "an
    unrelated file that happens to end in a well token")."""
    try:
        with open_csv_text(path) as handle:
            return next(csv.reader(handle), [])
    except (OSError, *GZ_READ_ERRORS, UnicodeDecodeError, csv.Error):
        return None


def _read_csv_rows(path: Path) -> tuple[list[dict], list[str], str]:
    """Return ``(rows, fieldnames, state)``. *state* distinguishes "CSV
    absent" (checked by the caller before this is called) from "present but
    zero rows" and "present but unparseable" — ``read_done_fov_keys`` alone
    can't tell those apart, and the distinction is the point of this feature.
    """
    try:
        with open_csv_text(path) as handle:
            reader = csv.DictReader(handle)
            fieldnames = list(reader.fieldnames or [])
            if not fieldnames:
                return [], [], "unreadable"
            rows = list(reader)
    except (OSError, *GZ_READ_ERRORS, UnicodeDecodeError, csv.Error):
        return [], [], "unreadable"
    if not rows:
        return [], fieldnames, "empty"
    return rows, fieldnames, "ok"


def _member_names(
    container: Path, *, depths: dict[str, int | None] | None = None, budget: _ProbeBudget | None = None,
) -> set[str] | None:
    """Every member/file name in *container*, or ``None`` if it can't be read
    (zero-member/corrupt zip).

    When *depths* is given it is filled with each stack-capable member's plane count (:func:`_member_depths`) from the
    same open of the archive, so a probe costs no second open: the scan reads each container once.
    """
    if container.is_dir():
        names = {p.name for p in container.iterdir() if p.is_file()}
        if depths is not None:
            depths.update(_member_depths(container, names, budget))
        return names
    try:
        with zipfile.ZipFile(container) as zf:
            names = {Path(n).name for n in zf.namelist() if not n.endswith("/")}
            if depths is not None and names:
                depths.update(_member_depths(container, names, budget, archive=zf))
    except (OSError, zipfile.BadZipFile):
        return None
    return names if names else None


#: The most compressed (``ZIP_DEFLATED``) stack members Validate opens to count their planes, over the whole dataset.
#: A member stored without compression is read by seeking to its page directory, a few kilobytes whatever its size,
#: so every one is probed; a compressed member can only be positioned by decompressing it from the start, which for a
#: plate is a full read of the images. The bound is shared by every well's thread (:class:`_ProbeBudget`), and what it
#: leaves unchecked is said in a ``z_probe_coverage`` finding rather than dropped.
SHORT_STACK_DEFLATED_PROBES = 64

_STACK_SUFFIXES = (".tif", ".tiff")


class _ProbeBudget:
    """The deflated-member allowance of one scan, and what the probe saw, shared by every well's thread.

    One lock guards every counter, so two wells scanned at once cannot both spend the last probe, and the totals the
    coverage finding states are the sum of what every well did.
    """

    def __init__(self, deflated: int) -> None:
        self._lock = threading.Lock()
        self._left = max(0, int(deflated))
        self.images = 0        # stack-capable members the scan met
        self.probed = 0        # of those, how many gave a plane count
        self.skipped = 0       # compressed, and past the allowance: never opened
        self.members: list[_Probed] = []   # every member whose plane count was read, from every well

    def take_deflated(self) -> bool:
        with self._lock:
            if self._left <= 0:
                return False
            self._left -= 1
            return True

    @property
    def unreadable(self) -> int:
        """Members that were opened (or whose archive was) and gave no plane count: not a TIFF, or truncated."""
        return self.images - self.probed - self.skipped

    def add_members(self, items) -> None:
        with self._lock:
            self.members.extend(items)

    def add(self, *, images=0, probed=0, skipped=0) -> None:
        with self._lock:
            self.images += images
            self.probed += probed
            self.skipped += skipped


@dataclass(frozen=True)
class _Probed:
    """One image member whose plane count was read, and what the Z record says it should hold (``None``: no claim)."""

    well: str
    name: str
    channel: str
    fov: str
    timepoint: str
    depth: int
    expected: int | None


def _is_stack_member(name: str) -> bool:
    return is_run_input_member(name) and name.lower().endswith(_STACK_SUFFIXES)


def _member_depths(
    container: Path, names, budget: _ProbeBudget | None = None, *, archive: zipfile.ZipFile | None = None,
) -> dict[str, int | None]:
    """The plane count of each stack-capable member of *container*, read without decoding a pixel.

    Every member stored uncompressed (and every file of a folder) is read; a compressed one only while *budget*
    allows (``None`` is unbounded). A member that is not probed, or cannot be read as a TIFF, maps to ``None`` and is
    counted on *budget*, never silently dropped. Reads go through ``zstack.page_count`` on the open member. *archive*
    is the container already open, when its caller has it.
    """
    wanted = sorted(n for n in names if _is_stack_member(n))
    depths: dict[str, int | None] = dict.fromkeys(wanted)
    if budget is not None:
        budget.add(images=len(wanted))
    if not wanted:
        return depths
    if archive is None and container.is_dir():
        for name in wanted:
            with swallow(f"count the planes of {container / name}"):
                depths[name] = zstack.page_count(container / name)
    else:
        try:
            opened = archive if archive is not None else zipfile.ZipFile(container)
        except (OSError, zipfile.BadZipFile):
            return depths                    # counted as unreadable: images with no depth and none skipped
        infos = {}
        for info in opened.infolist():
            infos.setdefault(Path(info.filename).name, info)
        try:
            for name in wanted:
                info = infos.get(name)
                if info is None:
                    continue
                if info.compress_type != zipfile.ZIP_STORED and budget is not None and not budget.take_deflated():
                    budget.add(skipped=1)
                    continue
                with swallow(f"count the planes of {container.name}/{name}"):
                    with opened.open(info) as member:
                        depths[name] = zstack.page_count(member)
        finally:
            if archive is None:
                opened.close()
    if budget is not None:
        budget.add(probed=sum(1 for n in wanted if depths[n] is not None))
    return depths

def _expected_depth(record, channel: str, timepoint: str) -> int | None:
    """How many planes the acquisition record says a *channel* image of *timepoint* holds, or ``None`` for no claim.

    Read from the timepoint's own entry: a channel named in ``z_planes_by_channel`` has that depth (channels differ in
    depth, so a brightfield plane beside a GFP stack is not short), any other channel has ``z_planes``, narrowed by
    ``z_plane_indices_kept`` when a stride or a cut left only some of the planes (the depth of a cut dataset is the
    count it kept, from each channel's own depth). A timepoint imported as a projection holds one plane per image, and
    one with no Z in its record, or absent from it, states nothing: the caller then infers a depth from the images.
    """
    meta = ((record or {}).get("timepoints") or {}).get(timepoint)
    if not isinstance(meta, dict):
        return None
    z_import = meta.get("z_import")
    if z_import == "max_projection":
        return 1
    if z_import != "kept":
        return None
    return timepoint_depth(meta, channel)


def _fov_text(token: str) -> str:
    """A field token as a person reads it: ``F002`` and ``2`` are field 2."""
    digits = token.lstrip("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_-")
    return str(int(digits)) if digits.isdigit() else (token or "1")


def _timepoint_text(token: str) -> str:
    return timepoint_label(token)


_NOT_REPAIRED = "Re-convert or re-zip the source; Validate does not invent planes."


def _short_label(item: _Probed) -> str:
    """``A03 FOV 2, 4 h, GFP``: the member's coordinates, leaving out a field the schema does not have."""
    parts = [f"{item.well} FOV {_fov_text(item.fov)}"]
    if item.timepoint:
        parts.append(_timepoint_text(item.timepoint))
    if item.channel:
        parts.append(item.channel)
    return ", ".join(parts)


def _short_finding(item: _Probed, expected: int, *, inferred: bool) -> Finding:
    text = f"{_short_label(item)}: {item.depth} of {planes_phrase(expected)}"
    if inferred:
        text += f" (expected {expected}, the most common depth for {item.channel or 'this dataset'}; no Z record)"
    return Finding(severity="warning", code="short_stack", message=f"{text}. {_NOT_REPAIRED}", well=item.well)


def _probe_well(
    well: str, depths: dict[str, int | None], *, schema_fields, sep: str, record,
) -> tuple[list[Finding], list[_Probed]]:
    """The depth of every stack-capable member of one well, and a ``short_stack`` warning for each shorter than the
    record says.

    The expected depth is the record's when it states one for the member's channel and timepoint
    (:func:`_expected_depth`). A member the record says nothing about is returned with ``expected=None`` and judged
    once the whole dataset has been scanned (:func:`_inferred_short_findings`), because its expected depth is the
    channel's most common depth across the dataset and no one well can know that.
    """
    if not depths:
        return [], []
    schema = PipelineSchema(fields=tuple(schema_fields), sep=sep)
    probed: list[_Probed] = []
    findings: list[Finding] = []
    for name, depth in depths.items():
        if depth is None:
            continue
        parsed = parse_image_filename(name, schema=schema)
        timepoint = parsed.fields.get("timepoint", "")
        item = _Probed(
            well=well, name=name, channel=parsed.fields.get("channel", "") or parsed.channel,
            fov=parsed.fields.get("fov", ""), timepoint=timepoint, depth=depth,
            expected=_expected_depth(record, parsed.channel, timepoint))
        probed.append(item)
        if item.expected is not None and depth < item.expected:
            findings.append(_short_finding(item, item.expected, inferred=False))
    return findings, probed


def _inferred_short_findings(members: list[_Probed]) -> dict[str, list[Finding]]:
    """``short_stack`` findings, by well, for members the Z record says nothing about.

    The expected depth is the most common depth of that channel across every such member of the dataset (the deepest
    when two tie), and the finding says it was inferred, so nobody reads a guess as the record. Inference cannot see a
    plate whose images are all equally short, and on a plate merged from two depths with no record it flags the
    minority depth: the record is what states which one is right.
    """
    unstated = [m for m in members if m.expected is None]
    modal: dict[str, int] = {}
    for channel in {m.channel.lower() for m in unstated}:
        counts = Counter(m.depth for m in unstated if m.channel.lower() == channel)
        modal[channel] = max(counts, key=lambda d: (counts[d], d))
    out: dict[str, list[Finding]] = {}
    for item in sorted(unstated, key=lambda m: (m.well, m.name)):
        expected = modal[item.channel.lower()]
        if item.depth < expected:
            out.setdefault(item.well, []).append(_short_finding(item, expected, inferred=True))
    return out


@dataclass(frozen=True)
class WellEvidence:
    """What the run itself recorded about a well, beyond what its files show.

    CLAUDE.md's first debugging rule for a wrong number here is to read the
    run's own failure records before reading any application code, and this is
    that evidence: ``pipeline_info.json``'s ``run_report`` block (written by
    ``pipeline.run_report.finalize_run_report`` at the end of a run) and the
    per-failure tracebacks under ``out/errors/``.

    It is what separates the two datasets that look identical on disk — a well
    that legitimately segmented zero cells at every timepoint, and a well whose
    measurements CSV was lost. Both have images and no CSV. Only one of them is
    a defect, and only one of them is worth re-segmenting.

    A third source joins those two: ``services.run_journal``, which records
    what a run did to each well *as it happened* rather than at the end. It is
    the only one that survives a run dying mid-way, and the only one that can
    say a well's output was produced on a remote host and never made it here —
    which on disk is indistinguishable from a well that was never run.
    """

    groups_total: int | None = None
    groups_covered: int | None = None
    #: How many of ``groups_covered`` were measured and held no cells (``run_report``'s ``groups_no_cells``); 0 in
    #: a record written before the count existed, where ``groups_covered`` is the CSV's alone.
    groups_no_cells: int = 0
    recorded_failures: tuple[str, ...] = ()
    error_files: tuple[str, ...] = ()
    #: What the run journal last recorded for this well, or ``""``. One of
    #: ``services.run_journal.WELL_STATES`` — never re-spelled here, so this
    #: cannot drift from the vocabulary the runner writes.
    journal_state: str = ""
    journal_reason: str = ""

    @property
    def stranded_on_remote(self) -> bool:
        """The run produced this well's output and it never arrived locally.

        The one thing no artefact can report, because the evidence for it is
        the *absence* of a file. Worth its own answer: the remedy is to fetch,
        not to re-segment, and re-segmenting a plate to recover a transfer that
        failed is hours of compute for nothing.
        """
        return self.journal_state == "not-fetched"

    @property
    def recorded(self) -> bool:
        """True when the run finished and wrote a record for this well."""
        return self.groups_total is not None

    @property
    def segmented_zero_cells(self) -> bool:
        """The run completed this well and it produced no rows anywhere.

        ``groups_covered`` less ``groups_no_cells`` is the count read back from
        the finished CSV, so none of it across a well the run *did* attempt in
        full, with nothing failed and no traceback on disk, is a measurement —
        this well had no cells — not a gap. Re-segmenting it would produce the
        same empty result. (A run that counts its empty fields records such a
        well as fully covered, every group among ``groups_no_cells``; an
        earlier one recorded it as covering nothing. Both land here.)
        """
        return (
            self.recorded
            and (self.groups_total or 0) > 0
            and (self.groups_covered or 0) - self.groups_no_cells == 0
            and not self.recorded_failures
            and not self.error_files
        )


def _read_run_report(info: dict) -> dict[str, WellEvidence]:
    """The sidecar's ``run_report`` block, keyed by canonical well."""
    block = info.get("run_report")
    if not isinstance(block, dict):
        return {}
    wells = block.get("wells")
    if not isinstance(wells, dict):
        return {}
    out: dict[str, WellEvidence] = {}
    for raw_well, rec in wells.items():
        if not isinstance(rec, dict):
            continue
        well = canonical_well_label(str(raw_well)) or str(raw_well)
        failed = rec.get("failed")
        out[well] = WellEvidence(
            groups_total=_as_int(rec.get("groups_total")),
            groups_covered=_as_int(rec.get("groups_covered")),
            groups_no_cells=_as_int(rec.get("groups_no_cells")) or 0,
            recorded_failures=tuple(
                str(f) for f in (failed if isinstance(failed, list) else [])),
        )
    return out


def _read_run_journal(paths) -> dict[str, tuple[str, str]]:
    """The run journal's per-well states, keyed by canonical well.

    Read from the output directory, where the runner writes it — not from the
    sidecar, which a remote fetch overwrites wholesale. A dataset with no
    journal (every dataset produced before it existed, and every one produced
    by the CLI) yields ``{}`` and the rest of the scan is unaffected: this
    evidence adds answers, it never withholds any.
    """
    from services.run_journal import read_journal

    journal = read_journal(paths.out_dir)
    if journal is None:
        return {}
    out: dict[str, tuple[str, str]] = {}
    for raw_well, record in journal.wells.items():
        well = canonical_well_label(str(raw_well)) or str(raw_well)
        out[well] = (record.state, record.reason)
    return out


def _as_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _scan_error_files(paths) -> dict[str, tuple[str, ...]]:
    """Per-well failure records that still stand under ``out/errors/``.

    Read through :func:`pipeline.error_records.current_records`, so a record a
    later whole run of its well archived (or, for one written before records
    were archived, one older than the well's completion seal) is not evidence
    against a well whose output is whole.
    """
    from pipeline.error_records import current_records

    found: dict[str, list[str]] = {}
    with swallow(f"scan {paths.out_dir / _ERRORS_DIRNAME}"):
        for rec in current_records(paths.out_dir):
            found.setdefault(rec.well, []).append(rec.path.name)
    return {well: tuple(names) for well, names in found.items()}


def _read_sidecar(paths) -> dict:
    info_path = paths.out_dir / "pipeline_info.json"
    if not info_path.exists():
        raise ValidateError(
            f"No pipeline_info.json in {paths.out_dir} — this doesn't look like "
            "an Analyze output folder."
        )
    try:
        info = json.loads(info_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidateError(f"Could not read pipeline_info.json ({exc}).") from exc
    if not isinstance(info, dict):
        raise ValidateError("pipeline_info.json is not a JSON object.")
    return info


def read_dataset_settings(root: Path | str) -> tuple[dict, str]:
    """The dataset's own recorded ``pipeline_info``, for pre-filling a run.

    Returns ``(info, problem)``. *problem* is a short user-facing sentence when
    the sidecar can't be read at all, with *info* empty in that case. Never
    raises: the caller's actual job — handing this dataset to Analyze so a
    partial run can be finished — still goes ahead without the settings; it
    just has to say out loud that it did, since a run reconfigured by hand
    against the wrong ``csv_prefix`` or schema reads its already-done set from
    files that don't exist.
    """
    try:
        return _read_sidecar(resolve_dataset(root, label="dataset", whole=False)), ""
    except (ValidateError, DatasetPathsError) as exc:
        return {}, str(exc)


def _classify_csvs(paths) -> tuple[dict[str, list[Path]], set[str], list[Finding]]:
    """Glob ``out/*.csv`` directly (never through ``out_csvs()``, which
    plainly overwrites on a duplicate well key) and split it into
    ``(candidates, prefixes, findings)`` — candidates keyed by well, with a
    phantom-CSV finding for anything that looks like a well CSV by name but
    isn't one by content."""
    findings: list[Finding] = []
    candidates: dict[str, list[Path]] = {}
    prefixes: set[str] = set()
    for csv_path in glob_csvs(paths.out_dir):
        parsed = _prefix_and_well(csv_path)
        if parsed is None:
            continue
        prefix, well = parsed
        header = _csv_header(csv_path)
        # A header that reads fine but lacks the expected column is an
        # unrelated file, not a broken measurements CSV — phantom. A header
        # that can't be read at all (None) is a genuine candidate that
        # _read_csv_rows will classify "unreadable"; conflating the two would
        # misreport a corrupt measurements CSV as an unrelated file.
        if header is not None and _TIMEPOINT_HOURS_COLUMN not in header:
            findings.append(Finding(
                severity="warning", code="phantom_csv", well=well,
                message=(
                    f"{csv_path.name} looks like a well CSV by name but has no "
                    f"'{_TIMEPOINT_HOURS_COLUMN}' column — probably an unrelated "
                    "file, not a measurements CSV. It is not counted as this "
                    "well's data."
                ),
            ))
            continue
        candidates.setdefault(well, []).append(csv_path)
        prefixes.add(prefix)

    if len(prefixes) > 1:
        findings.append(Finding(
            severity="warning", code="mixed_csv_prefix",
            message=(
                f"out/ holds measurements CSVs from {len(prefixes)} different "
                f"--csv_prefix runs: {sorted(prefixes)}. Wells may be double-"
                "counted or mismatched between runs."
            ),
        ))
    return candidates, prefixes, findings


def _well_intent(
    container: Path | None, members: set[str] | None, *, schema_fields, sep: str,
) -> tuple[set[tuple[str, str]], str | None]:
    """``(fov, timepoint)`` pairs the well's raw input actually contains, read
    via the same member-name parser the pipeline's own incremental diff
    uses, pointed at ``in/`` instead of ``out/``. Returns
    ``(intent, unreadable_message)`` — the message is set only when the
    container itself can't be read at all.

    *members* is the container's already-listed member names. Deriving the keys
    from those, through the readers' own
    ``incremental_keys.fov_keys_from_member_names``, is the same computation the
    two ``read_done_fov_keys_from_*`` entry points perform after listing — this
    just doesn't list the container a second time to get there. The folder form
    keeps its dotfile filter (``skip_hidden``); the zip form never had one.
    """
    if container is None:
        return set(), None
    if members is None:
        return set(), f"{container.name} could not be read as a zip/folder."
    # `images_only=True`, exactly as `pipeline.completeness.coverage_for_well`
    # passes it. This is an *intent* count — how many FOV-groups the user's
    # input holds — and without it an AppleDouble twin parses one schema slot
    # early, contributes a key nothing in `done` can ever match, and the well
    # reads `partial` for ever. Converting `coverage_for_well` and not this
    # left the two surfaces disagreeing about the same well: Review Home said
    # complete, Datasets → Validate said partial, and ARCHITECTURE claims in
    # writing that cannot happen.
    intent = fov_keys_from_member_names(
        members, schema=schema_fields, sep=sep, skip_hidden=container.is_dir(),
        images_only=True)
    return intent, None


def _well_done(
    parsed_csvs: dict[Path, tuple[list[dict], list[str], str]],
    out_zip: Path | None, out_folder: Path | None,
    *, schema_fields, sep: str, recorded=None,
) -> tuple[set[tuple[str, str]], str]:
    """``(fov, timepoint)`` pairs already recorded for a well, plus the
    three-way CSV state (``ok`` / ``empty`` / ``unreadable`` / ``missing``)
    that ``read_done_fov_keys`` alone can't distinguish. Unions the CSV rows
    with *both* possible image-evidence sources — a dataset is written
    either zipped or folder-mode, never both, so only one of ``out_zip`` /
    ``out_folder`` is ever non-None in practice, but checking both here
    (rather than the caller picking one) means this function alone decides
    what "done" means, matching ``pipeline.incremental_keys.
    incremental_done_fov_keys``'s own three-way union. That is the rule for a
    well with no record of finished groups; *recorded* is that record's groups
    when the well has one (``pipeline.done_groups``), and then done is the CSV
    and the record, images counting for nothing — the same switch
    ``incremental_done_fov_keys`` makes, inside ``pipeline.completeness.done_keys``.

    *parsed_csvs* maps each of the well's candidate CSVs to its already-parsed
    ``(rows, fieldnames, state)``. The scan parses each CSV exactly once and
    shares the result with :func:`_row_content_findings`, which used to re-parse
    every one of them — on a real plate that duplicate pass was the single
    largest cost in the whole scan.

    The CSV's own keys come back alongside the union because the two differ in a
    way that matters: a well whose output archive is full and whose CSV is empty
    has nothing missing, and only the CSV-only count says that the measurements
    the plots read are not there."""
    csv_keys: set[tuple[str, str]] = set()
    for rows, fieldnames, state in parsed_csvs.values():
        if state == "ok":
            csv_keys |= csv_keys_from_rows(rows, fieldnames)
    csv_state = reduce_csv_state(state for _rows, _fn, state in parsed_csvs.values())
    done = done_keys(
        csv_keys=csv_keys, out_zip=out_zip, out_folder=out_folder,
        schema=schema_fields, sep=sep, recorded=recorded)
    return done, csv_state, csv_keys


def _row_content_findings(
    well: str, container: Path, members: set[str] | None,
    parsed_csvs: dict[Path, tuple[list[dict], list[str], str]],
) -> list[Finding]:
    """timepoint/timepoint_hours agreement + filename-in-archive presence,
    for a well whose CSV has already been confirmed to parse.

    Takes the container's members and the parsed CSV rows rather than reading
    either again — both were read moments earlier by the same well's scan."""
    findings: list[Finding] = []
    members = members or set()
    for rows, _fieldnames, state in parsed_csvs.values():
        if state != "ok":
            continue
        for row in rows:
            tp = row.get("timepoint")
            hours_raw = row.get(_TIMEPOINT_HOURS_COLUMN)
            if tp is not None and hours_raw not in (None, ""):
                try:
                    hours = float(hours_raw)
                except (TypeError, ValueError):
                    hours = None
                parsed_tp = parse_hours(tp)
                if (
                    hours is not None and math.isfinite(hours)
                    and parsed_tp is not None and math.isfinite(parsed_tp)
                    and not tp_close(parsed_tp, hours)
                ):
                    findings.append(Finding(
                        severity="error", code="tp_hours_mismatch", well=well,
                        message=(
                            f"Well {well}: row's timepoint {tp!r} doesn't match "
                            f"its timepoint_hours {hours_raw!r}."
                        ),
                    ))
            fname = row.get(_FILENAME_COLUMN)
            if fname and fname not in members:
                findings.append(Finding(
                    severity="error", code="filename_not_in_input", well=well,
                    message=(
                        f"Well {well}: row references {fname!r}, which isn't "
                        f"in {container.name}."
                    ),
                ))
    return findings


def _no_csv_finding(well: str, evidence: WellEvidence) -> Finding:
    """Why this well has images and no measurements CSV, and what fixes it.

    The four answers are genuinely different and were once one hedged sentence
    ("it may have segmented zero cells at every timepoint"), which told a user
    neither what happened nor what to do:

    * the run recorded the well, covered none of its FOV-groups, failed
      nothing and left no traceback — it segmented zero cells, which is a
      measurement. Reprocessing produces the same empty result, so this is
      ``info`` and the well is left off the force list.
    * the run recorded failures, or left tracebacks under ``out/errors/`` —
      a real gap, with the run's own records naming it. ``error``.
    * the run journal recorded the output as produced on a remote host and
      never transferred — the compute is done and the gap is the download, so
      the remedy is to fetch rather than to re-segment. ``error``.
    * no record at all (the run died before writing one, or predates the
      block) — unknown, so it is reported as a gap rather than assumed
      benign, since assuming benign is how a missing CSV goes unnoticed.

    **``no_csv_failed`` and ``no_csv`` need a forced reprocess**, because an
    incremental run counts this well's own output images as already done and
    reports it up to date, so it would skip the well forever. The other two do
    not, and both are held off ``wells_needing_force`` for that reason — one
    would reproduce the same empty result, the other would spend hours
    recomputing output that already exists on the far side.
    """
    forced_remedy = (
        "An incremental run counts this well's own output images as already "
        "done and reports it up to date, so only a forced reprocess of this "
        "well regenerates the CSV."
    )
    if evidence.segmented_zero_cells:
        return Finding(
            severity="info", code="no_csv_zero_cells", well=well,
            message=(
                f"Well {well}: no measurements CSV, and the run's own record "
                f"says why — it processed all {evidence.groups_total} "
                "FOV-group(s) and segmented zero cells in every one. Nothing "
                "to recover; reprocessing would produce the same empty result."
            ),
        )
    if evidence.recorded_failures or evidence.error_files:
        detail = []
        if evidence.recorded_failures:
            detail.append(
                f"{len(evidence.recorded_failures)} FOV-group(s) recorded as "
                f"failed (e.g. {', '.join(evidence.recorded_failures[:3])})")
        if evidence.error_files:
            detail.append(
                f"{len(evidence.error_files)} traceback(s) under out/errors/ "
                f"(e.g. {', '.join(evidence.error_files[:3])})")
        return Finding(
            severity="error", code="no_csv_failed", well=well,
            message=(
                f"Well {well}: images exist but no measurements CSV, and the "
                f"run recorded why — {'; '.join(detail)}. Read those before "
                f"re-running. {forced_remedy}"
            ),
        )
    if evidence.stranded_on_remote:
        detail = f" ({evidence.journal_reason})" if evidence.journal_reason else ""
        return Finding(
            severity="error", code="no_csv_not_fetched", well=well,
            message=(
                f"Well {well}: images exist but no measurements CSV, and the "
                f"run journal says the output was produced and never reached "
                f"this machine{detail}. Re-run this input against the same "
                f"remote — the compute is already done, and what is missing is "
                f"the transfer, so a forced reprocess would repeat hours of "
                f"work to recover a download."
            ),
        )
    return Finding(
        severity="warning", code="no_csv", well=well,
        message=(
            f"Well {well}: images exist but no measurements CSV was found, and "
            "the run left no completeness record for it — so whether it "
            "segmented zero cells or lost its CSV cannot be told from disk. "
            f"{forced_remedy}"
        ),
    )


def _scan_one_well(
    well: str, *, in_map, zip_map, folder_map, csv_candidates, schema_fields, sep: str,
    fov_field_present: bool, evidence_map: dict[str, WellEvidence] | None = None,
    nanowell_dir: Path | None = None, out_dir: Path | None = None,
    record: dict | None = None, probe_budget: _ProbeBudget | None = None,
) -> tuple[WellReport, list[Finding], set[str] | None]:
    """Read-only per-well diff: intent (from the input container) vs. done
    (from the CSV/out-zip/out-folder). Pulled out of :func:`_scan_wells` so
    it can run on its own thread — nothing here touches another well's files
    or any shared state, only this well's own container/CSV reads.

    Every read this well needs happens **here, once**: the input container is
    listed once and each candidate CSV parsed once, and both results are then
    handed to the three consumers below rather than each re-opening what it
    wants. Returns the container's member names alongside the report so the
    caller's own sidecar-availability check can reuse them too.
    """
    findings: list[Finding] = []
    evidence = (evidence_map or {}).get(well, WellEvidence())
    container = in_map.get(well)
    depths: dict[str, int | None] = {}
    members = _member_names(container, depths=depths, budget=probe_budget) if container is not None else None
    csvs = csv_candidates.get(well, [])
    parsed_csvs = {path: _read_csv_rows(path) for path in csvs}

    intent, unreadable_message = _well_intent(
        container, members, schema_fields=schema_fields, sep=sep)
    if unreadable_message is not None:
        findings.append(Finding(
            severity="error", code="unreadable_in_container", well=well,
            message=f"Well {well}: {unreadable_message}",
        ))

    out_zip = zip_map.get(well)
    out_folder = folder_map.get(well)
    # Describing the folder, not reusing it: a record made under any settings says which groups finished.
    done_record = None if out_dir is None else read_done_record(out_dir, well)
    done, csv_state, csv_keys = _well_done(
        parsed_csvs, out_zip, out_folder, schema_fields=schema_fields, sep=sep,
        recorded=None if done_record is None else done_record.groups)

    # No container means no intent, so the diff below is empty either way; the
    # explicit branch keeps that readable rather than leaving it to follow from
    # _well_intent's return. The rule itself — including the single-FOV
    # timepoint-only fallback — is pipeline.completeness.missing_keys, shared
    # with the pipeline's end-of-run check.
    # A nanowell well is counted in timepoints, as Review Home counts it (pipeline.completeness.nanowell_coverage):
    # its cell CSV has rows only for the tiles that own a nanowell holding a cell, and its out archive holds one
    # montage per timepoint, so per (fov, timepoint) a complete well with an empty tile read as missing that tile at
    # every timepoint — and a well of empty nanowells as missing everything.
    grid_path = None if nanowell_dir is None else Path(nanowell_dir) / f"{well}_grid.json"
    nanowell = grid_path is not None and grid_path.is_file()
    intent_count, covered_any = len(intent), len(done)
    if container is None:
        missing: set[tuple[str, str]] = set()
    elif nanowell:
        coverage = nanowell_coverage(
            well, in_members=members, grid_path=grid_path, sites_path=grid_path.with_name(f"{well}.csv"),
            has_out_zip=out_zip is not None, schema=schema_fields, sep=sep, skip_hidden=container.is_dir())
        missing = set(coverage.missing)
        intent_count, covered_any = coverage.intent, coverage.covered_any
    else:
        missing = missing_keys(intent, done, fov_field_present=fov_field_present)
    report = WellReport(
        well=well, missing=tuple(sorted(missing)), csv_state=csv_state,
        has_in_container=container is not None, has_out_zip=out_zip is not None,
        has_out_folder=out_folder is not None,
        zero_cell_recorded=evidence.segmented_zero_cells,
        not_fetched_recorded=evidence.stranded_on_remote,
        intent=intent_count, covered_csv=len(csv_keys), covered_any=covered_any,
        no_cells=0 if done_record is None or nanowell else len(set(done_record.no_cells) - csv_keys),
    )

    # A well with real recorded output (done) should have every one of its
    # own (fov, timepoint) keys show up in intent too -- done describes
    # finished *portions of the input*, so it's a subset by construction
    # when both sides are parsed against the schema that actually matches
    # this dataset's filenames. If most of done's own keys are absent from
    # intent, that's not "most of this well is unfinished" -- it's a sign
    # pipeline_info.json's schema_fields/separator don't actually match how
    # this well's raw filenames are structured, so intent's positional
    # parse is reading the wrong tokens as fov/timepoint. Left undetected,
    # that silently turns into a wall of individually-wrong missing_fov_tp
    # findings for a well that may well be genuinely complete.
    if container is not None and len(done) >= 4 and not nanowell:   # a nanowell CSV's fov is the owner tile
        unmatched_done = done - intent
        if len(unmatched_done) >= 0.5 * len(done):
            findings.append(Finding(
                severity="error", code="schema_mismatch_suspected", well=well,
                message=(
                    f"Well {well}: {len(unmatched_done)} of {len(done)} "
                    "recorded (fov, timepoint) pair(s) don't match anything "
                    "parsed from the raw input filenames, even though this "
                    "well has real recorded output. This usually means "
                    "pipeline_info.json's 'schema_fields'/'separator' don't "
                    "actually match how this dataset's images are named — "
                    "compare them against a real filename in this well's "
                    "in/ archive. The missing-pair count below is unreliable "
                    "until that's fixed."
                ),
            ))

    if missing and nanowell:
        sample = sorted(tp for _fov, tp in missing)[:5]
        findings.append(Finding(
            severity="error", code="missing_fov_tp", well=well,
            message=(
                f"Well {well}: {len(missing)} timepoint(s) present in the input and not analysed to an addressed "
                f"grid (its nanowell record) — e.g. {sample}."
            ),
        ))
    elif missing:
        if fov_field_present:
            sample = sorted(missing)[:5]
            findings.append(Finding(
                severity="error", code="missing_fov_tp", well=well,
                message=(
                    f"Well {well}: {len(missing)} (fov, timepoint) pair(s) "
                    f"present in the input but not in the output — e.g. {sample}."
                ),
            ))
        else:
            sample = sorted(tp for _fov, tp in missing)[:5]
            findings.append(Finding(
                severity="error", code="missing_fov_tp", well=well,
                message=(
                    f"Well {well}: {len(missing)} timepoint(s) present in the "
                    f"input but not in the output — e.g. {sample}."
                ),
            ))
    if csv_state == "missing" and (container is not None or out_zip is not None or out_folder is not None):
        findings.append(_no_csv_finding(well, evidence))
    elif csv_state == "unreadable":
        findings.append(Finding(
            severity="error", code="unreadable_csv", well=well,
            message=f"Well {well}: its measurements CSV could not be parsed.",
        ))

    if csv_state != "missing" and (evidence.recorded_failures or evidence.error_files):
        # The run wrote down what went wrong; a scan that re-derives everything
        # from the files and never mentions those records makes the user hunt
        # for a cause the software already has on disk. A well can hold a
        # perfectly readable CSV and still have lost FOV-groups to failures.
        bits = []
        if evidence.recorded_failures:
            bits.append(f"{len(evidence.recorded_failures)} FOV-group(s) failed")
        if evidence.error_files:
            bits.append(
                f"{len(evidence.error_files)} traceback(s) in out/errors/ "
                f"(e.g. {evidence.error_files[0]})")
        findings.append(Finding(
            severity="error", code="recorded_failures", well=well,
            message=(
                f"Well {well}: the run recorded failures for this well — "
                f"{'; '.join(bits)}. Read them before re-running; they usually "
                "name the cause outright."
            ),
        ))

    if csv_state == "ok" and container is not None:
        findings.extend(_row_content_findings(well, container, members, parsed_csvs))

    short, probed = _probe_well(well, depths, schema_fields=schema_fields, sep=sep, record=record)
    findings.extend(short)
    if probe_budget is not None:
        probe_budget.add_members(probed)
    if short:
        report = replace(report, short_stacks=len(short))
    return report, findings, members


def _scan_wells(
    paths, *, schema_fields, sep: str, fov_field_present: bool,
    csv_candidates: dict[str, list[Path]], workers: int = 0,
    progress: ScanProgress | None = None,
    evidence_map: dict[str, WellEvidence] | None = None, record: dict | None = None,
    probe_budget: _ProbeBudget | None = None,
) -> tuple[list[WellReport], list[Finding], dict[Path, set[str]]]:
    """Diff every well, returning ``(reports, findings, members_by_container)``.

    *probe_budget* is the one :class:`_ProbeBudget` every well's thread shares, so the bound on compressed members
    holds for the dataset and not for each well; it also collects what the probe read (``probe_budget.members``) for
    :func:`_z_disk_findings`.

    The third value is each input container's member names as this pass read
    them, so :func:`_check_sidecar_availability` can answer its own question
    from names already in memory instead of re-listing the whole input folder.
    """
    in_map = in_containers(paths)
    zip_map = out_zips(paths)
    folder_map = out_folders(paths)
    all_wells = sorted(set(in_map) | set(csv_candidates) | set(zip_map) | set(folder_map))

    if progress is not None and progress.on_wells is not None:
        progress.on_wells(tuple(all_wells))

    budget = probe_budget if probe_budget is not None else _ProbeBudget(SHORT_STACK_DEFLATED_PROBES)

    def _scan(well: str) -> tuple[WellReport, list[Finding], set[str] | None]:
        result = _scan_one_well(
            well, in_map=in_map, zip_map=zip_map, folder_map=folder_map,
            csv_candidates=csv_candidates, schema_fields=schema_fields, sep=sep,
            fov_field_present=fov_field_present, evidence_map=evidence_map,
            nanowell_dir=paths.out_dir / "nanowells", out_dir=paths.out_dir,
            record=record, probe_budget=budget,
        )
        if progress is not None and progress.on_well_done is not None:
            progress.on_well_done(result[0])
        return result

    # Read-only per well (no cancellation, no destination file), so there is
    # still no lock to take: the only shared state is the caller's own
    # progress callback, which is documented as being called from these
    # threads and does nothing but hand the result off. .map() (not
    # as_completed) hands results back in the same order they were submitted
    # regardless of which well's thread finishes first, so the report's
    # well/finding ordering is identical to the old sequential loop's even
    # though on_well_done fires in completion order.
    with ThreadPoolExecutor(max_workers=pick_workers(workers, len(all_wells))) as ex:
        results = list(ex.map(_scan, all_wells))

    # Members the record says nothing about are judged against their channel's most common depth over the whole
    # dataset, which no single well's thread knows; the wells they change are reported again, so a plate painted from
    # the live callbacks still ends up agreeing with the finished report.
    inferred = _inferred_short_findings(budget.members)
    if inferred:
        patched = []
        for well, (report, well_findings, members) in zip(all_wells, results):
            extra = inferred.get(well)
            if extra:
                report = replace(report, short_stacks=report.short_stacks + len(extra))
                well_findings = [*well_findings, *extra]
                if progress is not None and progress.on_well_done is not None:
                    progress.on_well_done(report)
            patched.append((report, well_findings, members))
        results = patched

    well_reports = [report for report, _findings, _members in results]
    findings: list[Finding] = [
        f for _report, well_findings, _members in results for f in well_findings
    ]
    members_by_container: dict[Path, set[str]] = {
        in_map[well]: members
        for well, (_report, _findings, members) in zip(all_wells, results)
        if members and well in in_map
    }

    if not fov_field_present:
        findings.insert(0, Finding(
            severity="info", code="no_fov_field",
            message=(
                "This dataset's filename schema has no 'fov' field — "
                "completeness below is checked by timepoint only, ignoring "
                "FOV."
            ),
        ))
    return well_reports, findings, members_by_container


def _fov_sort_key(value: str):
    hours = parse_hours(value)
    return (hours is None, hours or 0.0, value)


def _check_sidecar_availability(
    paths, info: dict, *, schema_fields, sep: str,
    known_members: dict[Path, set[str]] | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...], list[Finding]]:
    """Compare the sidecar's declared availability against what ``in/`` holds.

    *known_members* is the member-name map the per-well scan just built. The
    input folder is walked **once** here, reusing those names rather than
    re-opening each archive, and both fields are then extracted from that one
    set of stems — this used to be two full serial walks of the whole input
    folder, on top of the per-well pass that had already read every archive.
    """
    findings: list[Finding] = []
    declared_tps = [str(t).strip() for t in info.get("available_timepoints", []) or [] if str(t).strip()]
    declared_fovs = [str(f).strip() for f in info.get("available_fovs", []) or [] if str(f).strip()]
    stems = collect_input_image_stems(paths.in_dir, known_zip_members=known_members)
    actual_tps = schema_values_from_stems(
        stems, schema_fields=schema_fields, sep=sep,
        field_name="timepoint", sort_key=tp_sort_key,
    )
    actual_fovs = schema_values_from_stems(
        stems, schema_fields=schema_fields, sep=sep,
        field_name="fov", sort_key=_fov_sort_key,
    )
    stale_tps = tuple(sorted(set(declared_tps) - set(actual_tps)))
    missing_tps = tuple(sorted(set(actual_tps) - set(declared_tps)))
    stale_fovs = tuple(sorted(set(declared_fovs) - set(actual_fovs)))
    missing_fovs = tuple(sorted(set(actual_fovs) - set(declared_fovs)))
    if stale_tps or missing_tps:
        findings.append(Finding(
            severity="warning", code="sidecar_timepoints_drift",
            message=(
                f"pipeline_info.json's available_timepoints disagrees with what's "
                f"on disk — stale (listed but absent): {list(stale_tps)}; "
                f"missing (on disk but unlisted): {list(missing_tps)}."
            ),
        ))
    if stale_fovs or missing_fovs:
        findings.append(Finding(
            severity="warning", code="sidecar_fovs_drift",
            message=(
                f"pipeline_info.json's available_fovs disagrees with what's on "
                f"disk — stale: {list(stale_fovs)}; missing: {list(missing_fovs)}."
            ),
        ))
    return stale_tps, missing_tps, stale_fovs, missing_fovs, findings


def _check_stale_overrides(paths, zip_map: dict[str, Path]) -> tuple[int, list[Finding]]:
    stale_count = 0
    overrides_path = paths.out_dir / _OVERRIDES_FILENAME
    if overrides_path.exists():
        data = None
        with swallow(f"read {overrides_path}"):
            data = json.loads(overrides_path.read_text())
        if isinstance(data, dict):
            for entry in data.get("overrides") or []:
                if not isinstance(entry, dict):
                    continue
                well = str(entry.get("well", "")).strip()
                stored_fp = str(entry.get("seg_fp", "")).strip()
                zip_path = zip_map.get(well)
                if not stored_fp or zip_path is None:
                    continue
                with swallow(f"stat {zip_path}"):
                    current_fp = f"{zip_path.stat().st_mtime_ns}"
                    if current_fp != stored_fp:
                        stale_count += 1
    findings = []
    if stale_count:
        findings.append(Finding(
            severity="info", code="stale_overrides",
            message=(
                f"{stale_count} cell override(s) reference a segmentation "
                "that no longer matches the current out-zip — they'll be "
                "dropped on next load regardless."
            ),
        ))
    return stale_count, findings


#: How long a file being written may lie untouched before it counts as left behind. A write that is going on touches its
#: file all the time; the hour allows for the clock of another computer that writes to the same share.
_LEFT_BEHIND_AFTER_S = 3600.0
#: ... and when its name states a process that is there: a number is given again to another process in time.
_LEFT_BEHIND_BY_A_LIVE_PROCESS_AFTER_S = 24 * 3600.0


def leftover_files(paths) -> tuple[list[Path], list[Path]]:
    """The ``__aw_tmp_*`` files directly in ``in`` and ``out``: those a killed process left, and those that may be being
    written now (``util.zip_write.staging_path`` and ``util.json_write`` name them; the first puts its process in the name)."""
    left, in_use = [], []
    for folder in (paths.in_dir, paths.out_dir):
        for path in sorted(folder.glob("__aw_tmp_*")) if folder.is_dir() else []:
            try:
                age = time.time() - path.stat().st_mtime
            except FileNotFoundError:
                continue                    # it has just become what it was written for
            pid = re.search(r"\.pid(\d+)", path.name)
            alive = pid is not None and pid_alive(int(pid.group(1)))
            (left if age > (_LEFT_BEHIND_BY_A_LIVE_PROCESS_AFTER_S if alive else _LEFT_BEHIND_AFTER_S) else in_use).append(path)
    return left, in_use


def _check_leftover_files(paths) -> tuple[list[Path], list[Finding]]:
    left, in_use = leftover_files(paths)
    findings = []
    for code, severity, files, says in (
            ("leftover_files", "info", left, "{n} unfinished file(s) that a killed process left behind: {names}. Apply repairs "
                                             "removes them. None of them is an image or a result."),
            ("files_being_written", "warning", in_use, "{n} file(s) may be being written right now: {names}. If nothing is working "
                                                       "on this dataset, check again in an hour.")):
        if files:
            names = ", ".join(p.relative_to(paths.root).as_posix() for p in files[:5]) + (", …" if len(files) > 5 else "")
            findings.append(Finding(severity, code, says.format(n=len(files), names=names)))
    return left, findings


def _check_well_spelling_collisions(paths) -> list[Finding]:
    """One finding per plate position that more than one file claims.

    ``in/A1.zip`` beside ``in/A01.zip`` — the state a plate exported by a scope
    that does not zero-pad and later topped up by a run that does is left in —
    canonicalises to a single key in every ``dataset_paths`` map, so one of the
    two archives is simply absent from the map the Datasets copy tools read.
    Those tools now refuse such a dataset outright rather than write a copy that
    is quietly a whole well short. That refusal is correct and, on its own,
    unactionable: it names the well it tripped over and nothing about the rest
    of the plate. This is the check the user is sent to afterwards, so it lists
    every colliding position and the exact paths that collide.

    ``error`` severity, so ``DatasetReport.is_clean`` is False — a dataset the
    copy tools will not copy is not a clean one.
    """
    findings: list[Finding] = []
    for well, group in sorted(well_spelling_collisions(paths).items()):
        names = ", ".join(str(p.relative_to(paths.root)) for p in group)
        findings.append(Finding(
            severity="error", code="well_spelling_collision", well=well,
            message=(
                f"Well {well} is claimed by {len(group)} files with different "
                f"spellings of the same position: {names}. Only one of them is "
                "visible to anything that looks a well up by name — the "
                "pipeline, Review, and every Datasets copy tool — so the "
                "others' images are silently absent from any copy of this "
                "dataset, and the copy tools refuse to run until it is "
                "resolved. Rename or merge them so each plate position is "
                "spelled one way."
            ),
        ))
    return findings


def build_report(
    root: Path | str, *, workers: int = 0, progress: ScanProgress | None = None,
) -> DatasetReport:
    """Scan a dataset folder and report what Analyze did and did not finish.

    Read-only. Raises :class:`ValidateError` only when the folder isn't a
    dataset at all or its sidecar can't be read — every other problem is
    reported as a :class:`Finding` rather than an exception, since the whole
    point is to describe a broken dataset rather than refuse to look at it.

    The per-well diff runs in parallel — *workers* threads (0 = auto, see
    :func:`datasets.core.concurrency.pick_workers`). Pass a
    :class:`ScanProgress` to follow the scan as it runs rather than only
    seeing its finished report; a full plate takes long enough that a caller
    with no progress channel has nothing to show for the duration.
    """
    try:
        paths = resolve_dataset(root, label="dataset", whole=False)
    except DatasetPathsError as exc:
        raise ValidateError(str(exc)) from exc

    info = _read_sidecar(paths)
    schema = load_schema(info)
    schema_fields = list(schema.fields)
    sep = schema.sep
    fov_field_present = schema.has_fov

    csv_candidates, prefixes, csv_findings = _classify_csvs(paths)
    # The run's own records, read before anything is inferred from the files
    # themselves — they are the only thing that can say whether an empty well
    # is empty because it had no cells or because its CSV went missing.
    evidence_map = _read_run_report(info)
    for well, names in _scan_error_files(paths).items():
        prior = evidence_map.get(well, WellEvidence())
        evidence_map[well] = replace(prior, error_files=names)
    for well, (state, reason) in _read_run_journal(paths).items():
        prior = evidence_map.get(well, WellEvidence())
        evidence_map[well] = replace(
            prior, journal_state=state, journal_reason=reason)
    try:
        record = read_record(paths.root)
    except (AcquisitionRecordError, OSError):
        record = None      # the same failure is reported once, by _acquisition_findings
    probe_budget = _ProbeBudget(SHORT_STACK_DEFLATED_PROBES)
    well_reports, well_findings, members_by_container = _scan_wells(
        paths, schema_fields=schema_fields, sep=sep,
        fov_field_present=fov_field_present, csv_candidates=csv_candidates,
        workers=workers, progress=progress, evidence_map=evidence_map, record=record, probe_budget=probe_budget,
    )
    stale_tps, missing_tps, stale_fovs, missing_fovs, availability_findings = (
        _check_sidecar_availability(
            paths, info, schema_fields=schema_fields, sep=sep,
            known_members=members_by_container)
    )
    stale_override_count, override_findings = _check_stale_overrides(paths, out_zips(paths))
    collision_findings = _check_well_spelling_collisions(paths)

    # Collisions come first: every count below them is a count of the wells the
    # maps could represent, and a colliding position is exactly the well those
    # counts do not mention.
    leftover, leftover_findings = _check_leftover_files(paths)
    unfinished = unfinished_note(paths.root)
    findings = [*([Finding("error", "unfinished_dataset", unfinished)] if unfinished else []),
                *collision_findings, *csv_findings, *well_findings, *leftover_findings,
                *availability_findings, *override_findings]

    findings.extend(_acquisition_findings(paths.root, schema_fields, sep, info))
    findings.extend(_z_disk_findings(record, probe_budget))
    findings.extend(Finding(*f) for f in nanowell_findings(paths, in_containers(paths), schema_fields, sep))
    findings.extend(Finding(*f) for f in track_findings(
        paths.out_dir, [w.well for w in well_reports], schema_fields, sep))
    relabels = plan_relabels(paths.out_dir)
    findings.extend(Finding(*finding_of(plan), well=well) for well, plan in relabels.items())

    return DatasetReport(
        root=paths.root,
        wells=tuple(well_reports),
        findings=tuple(findings),
        csv_prefixes=tuple(sorted(prefixes)),
        fov_field_present=fov_field_present,
        stale_available_timepoints=stale_tps,
        missing_available_timepoints=missing_tps,
        stale_available_fovs=stale_fovs,
        missing_available_fovs=missing_fovs,
        stale_override_count=stale_override_count,
        misaddressed_nanowell_wells=tuple(w for w, plan in relabels.items() if plan.repairable),
        leftover_files=tuple(p.relative_to(paths.root).as_posix() for p in leftover),
    )


def _acquisition_findings(root, schema, sep, info=None):
    try:
        record = read_record(root)
        if record is None:
            return _z_record_findings(None, info)
        validation = validate_against_archives(root, record, schema=":".join(schema), sep=sep)
    except (AcquisitionRecordError, OSError) as error:
        return [Finding("error", "acquisition_invalid", str(error))]
    if validation.ok:
        findings = [Finding("info", "acquisition_present", "Acquisition record matches input archives")]
    else:
        findings = [Finding("error", "acquisition_mismatch", issue) for issue in validation.issues]
    return [*findings, *_z_record_findings(record, info)]


def _z_disk_findings(record, budget: _ProbeBudget) -> list[Finding]:
    """What the probe found about the Z record as a whole, and what it did not look at.

    ``z_record_mismatch`` (an error) when the archives contradict a record that states a depth: an image holding
    more planes than the record says, or a record saying stacks were kept over archives that hold one plane per
    image. ``z_probe_coverage`` (information) whenever some images were not given a depth, so a clean answer is never
    read as covering more than was opened. Neither is repaired: Validate does not invent planes.
    """
    findings: list[Finding] = []
    stated = [p for p in budget.members if p.expected is not None]
    over = [p for p in stated if p.depth > p.expected]
    if over:
        first = over[0]
        findings.append(Finding(
            "error", "z_record_mismatch",
            f"The record says {planes_phrase(first.expected)}; {len(over)} image(s) hold more, "
            f"e.g. {first.name} holds {first.depth}. {_NOT_REPAIRED}"))
    kept = [p for p in stated if p.expected > 1]
    if kept and all(p.depth == 1 for p in kept):
        depth = max(p.expected for p in kept)
        findings.append(Finding(
            "error", "z_record_mismatch",
            f"The record says {planes_phrase(depth)} were kept; the archives hold one plane per image. "
            f"{_NOT_REPAIRED}"))
    if budget.images and (budget.skipped or budget.unreadable):
        head = f"Checked the depth of {budget.probed:,} of {budget.images:,} images; "
        compressed = f"{'the rest are' if not budget.unreadable else f'{budget.skipped:,} are'} compressed and were not opened"
        unreadable = f"{'the rest' if not budget.skipped else f'{budget.unreadable:,}'} could not be read as images"
        if budget.skipped and budget.unreadable:
            body = f"{compressed}, and {unreadable}"
        else:
            body = compressed if budget.skipped else unreadable
        findings.append(Finding("info", "z_probe_coverage", head + body + "."))
    return findings


def _z_record_findings(record, info) -> list[Finding]:
    """One ``info`` finding stating the Z record: what the import kept and what the analysis measured on.

    It states what the dataset's own records say and reads no image: whether the archives agree with the record is
    the disk probe's question, not this one's. Nothing is said for a dataset whose records say nothing about Z (a
    two-dimensional plate, or one made before Z was recorded), because a plate with no Z record is not a plate with
    a Z problem.
    """
    z = dataset_z(record) if record else {}
    parts = []
    if z.get("z_import") and z.get("z_planes"):
        depth = int(z["z_planes"])
        kept = "kept" if z["z_import"] == "kept" else "projected"
        text = f"{planes_phrase(depth)} {kept} at import"
        by_channel = z.get("z_planes_by_channel")
        if by_channel:
            text += " (" + ", ".join(f"{name} {planes_phrase(int(n))}" for name, n in by_channel.items()) + ")"
        text += step_clause(z.get("z_step_um"))
        parts.append(text)
    block = (info or {}).get("z")
    key = z_measurement(info or {})
    if isinstance(block, dict) and key != ("none",):
        indices = block.get("plane_indices")
        handling_key = key[1:] if key[0] == "page0" else key       # a mixed plate keeps its handling's range
        planes = ""
        if handling_key and handling_key[0] in ("max", "mean", "best_focus") and isinstance(indices, list) and indices:
            planes = zstack.plane_words(indices)
        text = f"measured on {z_measurement_description(info, planes=planes)}"
        parts.append(text)
    if not parts:
        return []
    return [Finding("info", "z_record", "Z: " + "; ".join(parts) + ".")]
