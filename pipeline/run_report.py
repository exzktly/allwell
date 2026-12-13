"""Per-well completeness accounting for a pipeline run.

A run that loses FOV-groups still writes a per-well CSV and ``<well>_out.zip``
from the groups that succeeded, and on disk that output is indistinguishable
from a well that processed cleanly. Nothing recorded how many FOV-groups a well
was *expected* to yield versus how many it did, so no consumer downstream could
tell a six-field well from the same well with three fields lost to write errors.
The first visible symptom was an absent error bar — several layers, and often
weeks, away from the cause.

This module is that missing record. Each well worker drops a small JSON file as
it finishes; the orchestrator collects them into a ``run_report`` block inside
``pipeline_info.json``, which the viewer reads at dataset load and reports.

Stdlib-only and process-safe by construction (one file per well, written
atomically, never appended to), so it works the same for the local worker pool,
folder mode, and remote runs.
"""

from __future__ import annotations

import json
import re
import logging
import os
import tempfile
import threading
from pathlib import Path

from util.aw_safe import swallow, swallowed
from util.json_write import write_json_atomic

_log = logging.getLogger(__name__)

# Hidden so it never looks like dataset output; removed once collected.
RUN_REPORT_DIRNAME = ".aw_run_report"

#: The key this block takes inside ``pipeline_info.json``. Declared rather than
#: spelled at the call site so ``tests/test_sidecar_blocks_are_merge_rostered.py``
#: can see it: a block nobody remembered to add to
#: ``datasets.merge_plates.merge_plates_compute._UNMERGEABLE_BLOCKS`` is silently
#: dropped by a plate merge, with no warning, because that roster is written by
#: hand.
RUN_REPORT_BLOCK = "run_report"


#: Where a well's **completion seal** lives: ``<output_dir>/.aw_complete/<well>.json``,
#: present only while the well's ``<well>_out.zip`` and CSV beside it cover every
#: FOV-group its input holds. Unlike :data:`RUN_REPORT_DIRNAME` it is never
#: cleared at the start or end of a run — it is read by a *later* run, which is
#: the point: a remote resume adopts a well left on the remote only on this
#: proof (``services/remote_batch_resume.py``). An ``out.zip`` alone proves
#: nothing, because a well that failed some groups, aborted, or was suspended
#: part way writes one too, from the groups it finished.
COMPLETE_DIRNAME = ".aw_complete"


def _report_dir(output_dir: Path | str) -> Path:
    return Path(output_dir) / RUN_REPORT_DIRNAME


def complete_seal_path(output_dir: Path | str, well_label: str) -> Path:
    """The completion seal :func:`seal_well_complete` writes for *well_label*."""
    return Path(output_dir) / COMPLETE_DIRNAME / f"{well_label}.json"


#: Beside a seal, never a ``.json``: what :func:`withdraw_seal` leaves until the well is sealed again.
WITHDRAWN_SUFFIX = ".withdrawn"


def withdrawn_note_path(output_dir: Path | str, well_label: str) -> Path:
    """The note :func:`withdraw_seal` leaves while *well_label*'s output is being rewritten, or was left part way."""
    return Path(output_dir) / COMPLETE_DIRNAME / f"{well_label}{WITHDRAWN_SUFFIX}"


# ── "Is this well finished?" — the one definition ──────────────────────────
#
# Every consumer that decides a well need not be run, sent or adopted again asks it here: the host's own skip
# (`pipeline.well_skip.finished_output`), the remote pre-flight and the batched resume's adoption
# (`services.remote_finished_wells.RemoteOutputs`), the pre-staging download (`services.remote_recover`).
# `tests/test_one_definition_of_a_finished_well.py` holds that no other module lists `*_out.zip` to decide it.

def this_build() -> str:
    """The All-Well version computing now (``version.__version__``), or ``""`` where it cannot be imported.

    Recorded in every completion seal, because neither reuse key says which build made an output: the settings
    digest and the argv digest are deliberately identical across builds that compute the same thing, and a build
    that changed a computation without changing either would otherwise have its predecessor's wells reused in
    silence (tracker F7). Reuse across builds stays allowed — keying on the build would recompute every plate on
    every upgrade — but it is named in the log (:func:`seal_build`)."""
    try:
        from version import __version__
    except ImportError:
        return ""
    return str(__version__)


def seal_build(output_dir: Path | str, well_label: str) -> str | None:
    """The build that sealed *well_label*: its version, ``""`` for a seal written before builds were recorded,
    ``None`` when there is no readable seal."""
    try:
        payload = json.loads(complete_seal_path(output_dir, well_label).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return str(payload.get("build") or "") if isinstance(payload, dict) else None


def cross_build_note(builds: dict, *, current: str | None = None) -> str:
    """One clause naming the wells of *builds* (``{well: build}``) sealed by another build than *current*, or ``""``.
    ``""`` for a build means one from before builds were recorded."""
    now = this_build() if current is None else current
    other = sorted(w for w, b in builds.items() if b != now)
    if not other or not now:
        return ""
    named = sorted({b or "an earlier build" for w, b in builds.items() if w in other})
    return (f"{len(other)} of them finished by another build than this one ({now}): {', '.join(named)} — "
            f"reused as they are; tick Force to recompute them with this build ({', '.join(other[:8])}"
            + (" …" if len(other) > 8 else "") + ")")


def well_of_out_zip(name: str) -> str | None:
    """The canonical well a ``<well>_out.zip`` file name belongs to, or ``None`` for any other name."""
    from util.well_token import canonical_well_label

    name = str(name).rsplit("/", 1)[-1]
    if not name.endswith("_out.zip"):
        return None
    return canonical_well_label(name[: -len("_out.zip")])


def well_of_csv(name: str, csv_prefix: str | None = None) -> str | None:
    """The canonical well a per-well measurements file name (``<prefix>_<well>.csv`` or ``.csv.gz``) belongs to, or ``None``
    for any other name. For a run that writes no archive, whose wells' output is the CSV alone.

    With *csv_prefix* (the run's ``--csv_prefix``) only ``<csv_prefix>_<well>`` counts, which is the one name the host's own
    skip looks for (``pipeline.well_skip.output_exists_for_well``): a file another run left under a different prefix is not
    this run's output. Without it any prefix counts."""
    from util.csv_gz import csv_stem, is_csv_name
    from util.well_token import canonical_well_label

    name = str(name).rsplit("/", 1)[-1]
    if not is_csv_name(name):
        return None
    head, _, tail = csv_stem(name).rpartition("_")
    if csv_prefix is not None and head != csv_prefix:
        return None
    return canonical_well_label(tail)


def well_of_seal(name: str) -> str | None:
    """The canonical well a completion seal's file name (``<well>.json``) belongs to, or ``None``."""
    from util.well_token import canonical_well_label

    name = str(name).rsplit("/", 1)[-1]
    return canonical_well_label(name[: -len(".json")]) if name.endswith(".json") else None


def finished_wells(with_output, sealed) -> frozenset[str]:
    """**The** answer to "is this well finished": its output is there *and* its completion seal is beside it.

    *with_output* are the wells an output directory holds a ``<well>_out.zip`` for, *sealed* the wells it holds a
    seal for, both as canonical labels. An archive alone proves nothing — a well that failed some groups, was wound
    down part way, or died mid-rewrite writes one too — and a seal alone has nothing to vouch for. Either listing
    ``None`` means it could not be read, and then **nothing** is finished: the cost of a wrong "no" is a recomputed
    well, the cost of a wrong "yes" is a stale one reported as current.
    """
    if with_output is None or sealed is None:
        return frozenset()
    return frozenset(w for w in with_output if w and w in set(sealed))


def sealed_wells(output_dir: Path | str) -> frozenset[str] | None:
    """The wells *output_dir* holds a completion seal for, canonical; ``None`` when the folder cannot be read."""
    folder = Path(output_dir) / COMPLETE_DIRNAME
    try:
        if not folder.is_dir():
            return frozenset()
        return frozenset(w for p in folder.iterdir() if (w := well_of_seal(p.name)))
    except OSError:
        return None


def recorded_completeness(output_dir: Path | str) -> dict:
    """``{well: record}`` — every completeness record *output_dir* holds from earlier runs: the sidecar's
    ``run_report`` block, overlaid with any per-well file a run that died before folding them in left behind.

    Read by ``process_microscopy.main`` **before** it rewrites the sidecar and clears the per-well files, for
    :func:`finished_on_this_host`. Unreadable parts read as no record.
    """
    block = read_run_report_block(Path(output_dir) / "pipeline_info.json") or {}
    records = dict(block.get("wells") or {}) if isinstance(block.get("wells"), dict) else {}
    records.update(collect_run_report(output_dir)["wells"])
    return records


def finished_on_this_host(output_dir: Path | str, well_label: str, *, records: dict | None = None) -> bool:
    """Whether a well whose output exists in *output_dir* is finished, for the pipeline's own skip.

    :func:`finished_wells` first: sealed is finished. An unsealed well is finished only when nothing says a build
    that seals ever touched it and nothing says it ended short — the output of a build from before the seal,
    which every plate made before it holds, and which the run re-used before there was a seal to ask:

    * a withdrawal note (:func:`withdraw_seal`) means a sealing build began rewriting the well and never sealed it:
      it was wound down part way, failed groups, or died mid-rewrite — **not finished**;
    * a completeness record in *records* (:func:`recorded_completeness`) that is not whole means the same, for the
      builds that wrote records but left no note — **not finished**;
    * neither: a well an earlier build finished. Finished, as it always was.

    Only the host has those two pieces of evidence beside the output, which is why only this caller grandfathers;
    the app's readers of a remote directory (:func:`finished_wells` alone) treat every unsealed well as unfinished.
    """
    from util.well_token import canonical_well_label

    label = canonical_well_label(str(well_label)) or str(well_label)
    sealed = sealed_wells(output_dir)
    if label in finished_wells({label}, sealed):
        return True
    if sealed is None or any(withdrawn_note_path(output_dir, w).exists() for w in {str(well_label), label}):
        return False
    record = (records or {}).get(str(well_label)) or (records or {}).get(label)
    return record is None or well_is_whole(record)


class SealNotWithdrawnError(RuntimeError):
    """A well's completion seal could not be removed, so its output must not be rewritten.

    Deliberately not an :class:`OSError`: the well paths catch ``OSError`` around
    their best-effort bookkeeping, and this failure must reach the well's own
    failure handling (trace in ``errors/``, the well reported failed) instead.
    """


def withdraw_seal(output_dir: Path | str, well_label: str) -> None:
    """Withdraw *well_label*'s completion seal before its output is rewritten.

    Every well path calls this immediately before it writes its CSV and
    ``<well>_out.zip`` (and :func:`write_well_report` calls it again), so a run
    that dies part way through the rewrite leaves output with **no** seal —
    which a resume reads as "run it again" — rather than an older seal vouching
    for output this run never finished.

    A seal that cannot be withdrawn is the one case that matters: the well's
    earlier output and its seal still agree, and the rewrite is what would break
    that. So the failure is logged and raised as :class:`SealNotWithdrawnError`;
    the well fails before touching anything, and its earlier output stays as it
    was, still sealed and still whole.

    It also leaves a **withdrawal note** (:func:`withdrawn_note_path`) until the
    well is sealed again, so the output it leaves behind is marked as written by
    a build that seals: the host's own skip (:func:`finished_on_this_host`) can
    then tell a part-way well from one a build before the seal finished, which
    otherwise look the same — output, no seal. A note that cannot be written is
    logged and the rewrite goes on; the well's completeness record still says
    whether it ended whole.
    """
    path = complete_seal_path(output_dir, well_label)
    note = withdrawn_note_path(output_dir, well_label)
    try:
        note.parent.mkdir(parents=True, exist_ok=True)
        note.touch()
    except OSError:
        swallowed(f"Well {well_label}: could not leave the note that its completion seal is withdrawn ({note})")
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        if not os.path.lexists(path):
            # Nothing there to vouch for anything — e.g. an output "directory"
            # that is a file, where no seal can ever have been written.
            return
        _log.error("Well %s: could not withdraw its completion seal %s (%s: %s); not rewriting the well, "
                   "so its earlier output and seal are left as they were.",
                   well_label, path, type(exc).__name__, exc)
        raise SealNotWithdrawnError(
            f"Well {well_label}: could not withdraw its completion seal {path} ({type(exc).__name__}: {exc}); "
            "the well was not rewritten") from exc


#: Output files that name the well they belong to: ``<well>_out.zip``, ``<prefix>_<well>.csv[.gz]`` and a nanowell
#: well's ``nanowells/<well>_grid.json``, each read as the well token it carries.
_WELL_OUTPUT_PATTERNS = (
    (".", re.compile(r"^(?P<well>[^_/]+)_out\.zip$")),
    (".", re.compile(r"^.+_(?P<well>[A-Za-z]{1,2}\d{1,3})\.csv(?:\.gz)?$")),
    ("nanowells", re.compile(r"^(?P<well>[^_/]+)_grid\.json$")),
)


def wells_left_part_way(output_dir: Path | str, wells) -> list[str]:
    """The wells among *wells* whose output in *output_dir* exists without a completion seal, sorted.

    The one thing an unfinished run can leave that only ``--incremental`` recovers: a well that wrote some output
    and was not sealed whole (:func:`seal_well_complete`), which a plain run would otherwise skip as complete. A
    well with no output has nothing to resume, and a sealed one is whole, so for those an incremental run and a
    plain one do the same thing. Wells are compared canonically (``A1`` is ``A01``). An unreadable folder answers
    with every well, so the caller stays on the safe side.
    """
    from util.well_token import canonical_well_label

    wanted = {canonical_well_label(str(w)) or str(w) for w in wells}
    root = Path(output_dir)
    sealed = sealed_wells(root)
    if sealed is None:
        return sorted(wanted)
    try:
        written = set()
        for sub, pattern in _WELL_OUTPUT_PATTERNS:
            folder = root / sub
            if not folder.is_dir():
                continue
            for entry in folder.iterdir():
                found = pattern.match(entry.name)
                if found and entry.is_file() and entry.stat().st_size > 0:
                    written.add(canonical_well_label(found.group("well")))
    except OSError:
        return sorted(wanted)
    finished = finished_wells(written, sealed)
    return sorted(w for w in wanted if w in written and w not in finished)


def recorded_well_report(output_dir: Path | str, well_label: str) -> dict | None:
    """The completeness record this run wrote for *well_label*, or ``None``."""
    try:
        rec = json.loads((_report_dir(output_dir) / f"{well_label}.json").read_text())
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def well_is_whole(rec) -> bool:
    """Whether a completeness record describes a well whose output covers its whole input.

    Not merely "not incomplete": a well with groups that failed or were never
    attempted is not whole even when the coverage arithmetic happens to agree,
    and a well whose input held nothing (:func:`found_nothing`) has nothing to
    vouch for.

    **A nanowell record is counted in timepoints and carries** ``groups_reached``
    (:func:`pipeline.nanowell_task.record_nanowell_completeness`). There the
    question is whether the run *reached* every timepoint of the well's input —
    gave each a verdict in its grid record — not whether every verdict was
    ``ok``: an ``unaddressed`` or ``no_lattice`` timepoint is the run's finding
    about those images under these settings, which running the well again,
    alone, cannot change (only an anchor set since can, and
    ``util.nanowell_anchors.wells_with_unused_anchors`` asks that). Its
    ``failed`` list names the timepoints whose verdict wrote no rows — findings
    the end-of-run summary reports, not failures of the run — so it does not
    bar the well. ``groups_covered`` stays the ``ok``-only count Validate and the
    INCOMPLETE summary read. Gating the seal on that count left every well with
    one unaddressed timepoint unsealed and unfinished for ever: each re-run or
    resume sent it again alone and forced, and alone it lost the plate the
    end-of-run re-anchoring fits its addresses from.
    """
    if not isinstance(rec, dict) or found_nothing(rec):
        return False
    if rec.get("not_attempted") or rec.get("aborted_reason"):
        return False
    if "groups_reached" in rec:
        return _int(rec, "groups_reached") >= _int(rec, "groups_total")
    return not is_incomplete(rec) and not rec.get("failed")


def seal_well_complete(output_dir: Path | str, well_label: str, *, rewritten: bool = False) -> Path | None:
    """Seal *well_label*'s output as covering its whole input, if this run's record says so.

    **Call it after both artefacts are on disk** — the same place
    ``record_well_settings`` is called, past every short circuit — because the
    seal's whole meaning is "the out.zip and CSV beside this are the well's
    complete output". It reads the record :func:`write_well_report` just wrote
    rather than taking counts from the caller, so the three well paths (zip,
    folder, nanowell) cannot each decide "complete" differently. A well whose
    record is missing, partial or failed gets no seal, which a resume reads as
    "run it again": costing compute, never a stale well reported as finished.

    A sealed well's earlier failure records no longer stand, so they are moved
    out of ``errors/`` into its ``superseded/`` archive here, at the one moment
    every well path agrees the well is whole
    (:func:`pipeline.error_records.retire_superseded`). *rewritten* says this run
    rebuilt the well from scratch rather than adding to it, which is what a note
    asking for a forced re-run needs before it is retired too.
    """
    if not well_is_whole(recorded_well_report(output_dir, well_label)):
        return None
    path = complete_seal_path(output_dir, well_label)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(path, {"well": str(well_label), "build": this_build()})
    except OSError:
        return None
    from util.well_token import canonical_well_label

    with swallow(f"Well {well_label}: clearing the note that its completion seal was withdrawn"):
        for spelling in {str(well_label), canonical_well_label(str(well_label)) or str(well_label)}:
            withdrawn_note_path(output_dir, spelling).unlink(missing_ok=True)
    from pipeline.error_records import retire_superseded

    retire_superseded(output_dir, well_label, rewritten=rewritten)
    return path


# ── Inputs read at page 0 ───────────────────────────────────────────────────
#
# A multi-page TIFF member is a Z-stack, and a run given no ``--z_handling``
# measures its first plane and ignores the rest. That used to be silent. The
# reader (``pipeline.io.load_2d_gray_with_ceiling``) notes each such member
# here, and ``write_well_report`` drains the note into the well's record, one
# warning per well, and ``finalize_run_report`` lists the wells in
# ``pipeline_info.json``'s ``z.page0_wells``.
#
# Scope. The recorder is per process and per well: ``begin_page0_reads`` is
# called by the well task before any of its groups loads, groups load on a
# thread pool in that same process (hence the lock), and the well's record is
# written by the same task. It covers what ``load_2d_gray_with_ceiling``
# reads. A well whose groups were all skipped by an incremental run re-reads
# nothing and notes nothing (it keeps its previous record only on an
# ``--only_wells`` run, through ``prior_block``). A nanowell run reads through
# ``pipeline.nanowell_task._read_tif`` and is not recorded until that reader
# goes through the shared one.

_PAGE0_LOCK = threading.Lock()
#: member name -> page count, for this well. A member is read more than once in a group (the nuclear image is
#: measured for focus and again for segmentation), so it is keyed by name and counted once.
_PAGE0: dict[str, int] = {}


def begin_page0_reads() -> None:
    """Forget the page-0 reads of the previous well. Called once per well, before its first group loads."""
    with _PAGE0_LOCK:
        _PAGE0.clear()


def note_page0_read(member_name: str, pages: int) -> None:
    """Record that *member_name* held *pages* planes and was read at plane 0 only. One-page members are not noted."""
    if pages <= 1:
        return
    with _PAGE0_LOCK:
        _PAGE0[str(member_name)] = int(pages)


def _drain_page0_reads() -> dict[str, int]:
    with _PAGE0_LOCK:
        got = dict(_PAGE0)
        _PAGE0.clear()
    return got


def page0_sentence(well_label: str, members: int, min_pages: int, max_pages: int) -> str:
    """The run-log warning for a well that read page 0 of *members* stacks (plane numbers are 1-based)."""
    pages = f"{max_pages}" if min_pages == max_pages else f"{min_pages} to {max_pages}"
    if members == 1:
        return (f"Well {well_label}: 1 image holds {pages} Z-planes; "
                "this run measured plane 1 of it and ignored the rest.")
    return (f"Well {well_label}: {members} images hold {pages} Z-planes each; "
            "this run measured plane 1 of each and ignored the rest.")


def page0_wells_of(wells: dict) -> list[str]:
    """The wells whose record says they were measured at page 0 of a stack."""
    return sorted(w for w, r in wells.items() if isinstance(r, dict) and r.get("page0_members"))


def write_well_report(
    output_dir: Path | str,
    well_label: str,
    *,
    groups_total: int,
    groups_covered: int,
    failed: list[str] | None = None,
    aborted_reason: str = "",
    not_attempted: tuple[str, ...] | list[str] = (),
    groups_reached: int | None = None,
    no_cells: list[str] | None = None,
) -> Path | None:
    """Record one well's completeness. Best-effort, with one exception.

    A record that cannot be written is dropped (a run that cannot write its
    own bookkeeping must still produce data). A completion seal that cannot be
    withdrawn is not: :func:`withdraw_seal` raises, because the well's output
    is being rewritten under it.

    ``groups_total`` is how many FOV-groups the well's *input* holds;
    ``groups_covered`` is how many of them the output accounts for once this
    run finished: the distinct ``(fov, timepoint)`` pairs its CSV carries —
    read back from the artifact rather than inferred from what the run believed
    it did, so it stays correct across incremental runs and resumed checkpoints
    alike — and the groups the well's record of finished groups
    (``pipeline.done_groups``) says were processed to the end and held no
    cells.

    *no_cells*, given by a well task that keeps that record, names those
    groups (``fov/timepoint``). The payload then carries them and their count
    as ``groups_no_cells``: covered, measured, nothing there — a count a reader
    can see, never folded into ``groups_covered`` unseen. A record without the
    two keys was written before they existed (or by a nanowell well, which
    counts timepoints) and its ``groups_covered`` is the CSV's alone.

    ``groups_reached``, given only for a nanowell well (counted in timepoints),
    is how many of them the run reached with a verdict; :func:`well_is_whole`
    then asks it rather than ``groups_covered``.
    """
    payload = {
        "well": str(well_label),
        "groups_total": int(groups_total),
        "groups_covered": int(groups_covered),
        "failed": sorted(failed or []),
        "aborted_reason": str(aborted_reason or ""),
        # Kept apart from `failed`: these were never attempted, so there is no
        # traceback in `errors/` for any of them and never will be. Folding
        # them in made the PARTIAL warning name casualties whose evidence does
        # not exist, and sent a user following the §7 diagnosis flow looking
        # for twenty tracebacks when three had been written.
        "not_attempted": sorted(not_attempted or ()),
    }
    if groups_reached is not None:
        payload["groups_reached"] = int(groups_reached)
    if no_cells is not None:
        payload["groups_no_cells"] = len(no_cells)
        payload["no_cells"] = sorted(no_cells)
    page0 = _drain_page0_reads()
    if page0:
        payload["page0_members"] = len(page0)
        payload["page0_pages"] = max(page0.values())
        _log.warning("%s", page0_sentence(well_label, len(page0), min(page0.values()), max(page0.values())))
    withdraw_seal(output_dir, well_label)
    try:
        d = _report_dir(output_dir)
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{well_label}.json"
        fd, tmp = tempfile.mkstemp(dir=str(d), prefix=".tmp_", suffix=".json")
        with os.fdopen(fd, "w") as fh:
            json.dump(payload, fh, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        return path
    except OSError:
        # A run that cannot write its own bookkeeping must still produce data.
        return None


def collect_run_report(output_dir: Path | str) -> dict:
    """Merge the per-well files into one report block.

    ``wells`` maps well → its record; ``incomplete`` lists the wells whose
    output covers fewer FOV-groups than their input holds — the list a consumer
    needs in order to say "this well is partial" without re-deriving anything.
    """
    d = _report_dir(output_dir)
    wells: dict[str, dict] = {}
    if d.is_dir():
        for path in sorted(d.glob("*.json")):
            try:
                rec = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            well = str(rec.get("well") or path.stem)
            wells[well] = rec
    return block_of(wells)


def block_of(wells: dict) -> dict:
    """The report block for a ``wells`` map, derived fields computed from it.

    The one place the derived fields are built, so a block assembled from this
    run's files, one merged with a prior run's records, and one restored after
    a remote fetch cannot summarise their ``wells`` map differently.
    """
    return {
        "wells": wells,
        "incomplete_wells": sorted(w for w, r in wells.items() if is_incomplete(r)),
        "empty_wells": sorted(w for w, r in wells.items() if found_nothing(r)),
        "groups_total": sum(int((r or {}).get("groups_total", 0)) for r in wells.values()),
        "groups_covered": sum(int((r or {}).get("groups_covered", 0)) for r in wells.values()),
        # Covered groups that were measured and held no cells; 0 for wells recorded before the count existed.
        "groups_no_cells": sum(_int(r, "groups_no_cells") for r in wells.values()),
    }


def clear_run_report(output_dir: Path | str) -> None:
    """Drop the staging directory once its contents are in ``pipeline_info``."""
    d = _report_dir(output_dir)
    try:
        for path in d.glob("*"):
            path.unlink(missing_ok=True)
        d.rmdir()
    except OSError:
        swallowed("the run-report staging directory could not be removed")


def _int(rec, key: str) -> int:
    return int((rec or {}).get(key, 0) or 0)


def is_incomplete(rec) -> bool:
    """A well that covers fewer FOV-groups than its input holds."""
    return _int(rec, "groups_total") > _int(rec, "groups_covered")


def found_nothing(rec) -> bool:
    """A well whose input yielded **no** FOV-groups at all.

    Recorded as ``groups_total=0, groups_covered=0``, which passes
    :func:`is_incomplete` — ``0 > 0`` is false — so such a well was counted
    among the finished ones and the plate summarised as whole. It is the
    opposite: nothing about it was computed. The cause is upstream and always
    worth naming, because it is never the pipeline having done its job: a
    filename schema that does not decompose the plate, a separator that groups
    nothing, an archive whose members are all sidecars, or an empty well
    folder.

    Kept apart from ``incomplete`` rather than folded into it: "covered 8 of
    12" and "covered nothing, and here is why that is not a number" need
    different sentences and different remedies. Re-running with
    ``--incremental`` recovers the first and cannot touch the second.
    """
    return _int(rec, "groups_total") == 0


def summarize(report: dict) -> str:
    """One human line for the end-of-run log, or ``""`` when nothing is missing."""
    incomplete = report.get("incomplete_wells") or []
    empty = report.get("empty_wells") or []
    if not incomplete and not empty:
        return ""
    wells = report.get("wells") or {}
    lines: list[str] = []

    if empty:
        shown = ", ".join(empty[:8]) + ("…" if len(empty) > 8 else "")
        lines.append(
            f"NO INPUT GROUPS: {len(empty)} well(s) yielded no FOV-groups at "
            f"all ({shown}). Nothing was computed for them, and they were "
            f"previously counted among the finished wells because "
            f"groups_total and groups_covered were both zero. This is almost "
            f"always the filename schema or separator not decomposing the "
            f"plate, or an archive holding no images — --incremental cannot "
            f"recover it."
        )

    if incomplete:
        missing = sum(
            int(wells[w].get("groups_total", 0)) - int(wells[w].get("groups_covered", 0))
            for w in incomplete if w in wells
        )
        shown = ", ".join(incomplete[:8]) + ("…" if len(incomplete) > 8 else "")
        lines.append(
            f"INCOMPLETE: {len(incomplete)} well(s) cover fewer FOV-groups than "
            f"their input holds — {missing} group(s) missing ({shown}). Their "
            f"CSV / out.zip exist and look complete; per-field statistics for "
            f"them will be wrong or undefined. Re-run with --incremental to "
            f"recover the missing groups."
        )

    return "\n".join(lines)


def no_cells_note(report: dict) -> str:
    """One line naming the wells with groups that were measured and held no cells, or ``""`` when there are none.

    Said whether or not anything is missing: such a group is covered, so no INCOMPLETE line mentions it, and a
    field that segmented nothing is worth a reader's glance — it is what an out-of-focus or mis-thresholded field
    looks like too."""
    wells = report.get("wells") or {}
    counts = {w: _int(r, "groups_no_cells") for w, r in wells.items() if _int(r, "groups_no_cells")}
    if not counts:
        return ""
    shown = ", ".join(f"{w} ({n})" for w, n in sorted(counts.items())[:8]) + ("…" if len(counts) > 8 else "")
    return (f"NO CELLS: {sum(counts.values())} FOV-group(s) in {len(counts)} well(s) were processed to the end "
            f"and held no cells ({shown}). They are counted as covered; pipeline_info.json names them per well.")


# ── The three call sites the pipeline uses ──────────────────────────────────


def record_well_completeness(
    output_dir,
    well_label: str,
    groups_in_input: int,
    csv_path,
    failed,
    *,
    aborted_reason: str = "",
    not_attempted: tuple[str, ...] | list[str] = (),
    processed=None, schema=None, sep: str = "_", settings_key: str = "", incremental: bool = False,
) -> None:
    """Record how much of this well's input its output actually covers.

    Coverage is read back from the finished CSV — the distinct ``(fov,
    timepoint)`` pairs it carries — rather than counted from what the run
    believed it processed. That keeps the number honest across incremental runs,
    resumed per-FOV checkpoints, and groups this run never attempted because the
    storage gave out: all of them show up as the gap between the input's group
    count and the output's.

    A group that was processed to the end and held no cells has no row to be
    read back, so the CSV alone left every well with one empty field short of
    its input for ever. *processed* — ``(nuclear file name, cell count)`` for
    each group this run took to the end, which only the well task knows — is
    written to the well's record of finished groups
    (``pipeline.done_groups.record_processed_groups``, with *schema*, *sep*,
    *settings_key* and *incremental*), and the groups that record says held no
    cells are counted as covered and named apart. A group that failed is in
    neither the CSV nor that record, so it stays uncovered. Without
    *processed* (a caller with no well task behind it) coverage is the CSV's
    alone, as it is for a record written before this existed.

    *aborted_reason* and *not_attempted* carry why a well stopped early and
    which groups it never tried. Both were computed by the worker and dropped
    on the floor here: `run_report` declared `aborted_reason`, serialised it
    and read it back, and no production caller could set a non-empty value —
    a documented, serialised, read field that no branch could populate
    (CLAUDE.md §7.7).
    """
    from pipeline.incremental_keys import read_done_fov_keys

    keys: set = set()
    if csv_path is not None:
        try:
            keys = read_done_fov_keys(csv_path)
        except Exception:
            keys = set()
    no_cells = None
    if processed is not None:
        from pipeline.done_groups import record_processed_groups

        done = record_processed_groups(output_dir, well_label, processed, schema=schema, sep=sep,
                                       settings_key=settings_key, incremental=incremental, csv_keys=keys)
        if done is not None:
            no_cells = sorted(f"{fov}/{tp}" for fov, tp in done.no_cells)
            keys = keys | done.no_cells
    write_well_report(
        output_dir, well_label,
        groups_total=int(groups_in_input),
        groups_covered=len(keys),
        failed=list(failed or []),
        aborted_reason=aborted_reason,
        not_attempted=tuple(not_attempted or ()),
        no_cells=no_cells,
    )


def merge_into_pipeline_info(info_path, block: dict, *, atomic_writer) -> None:
    """Merge *block* into an existing ``pipeline_info.json`` (atomic).

    The sidecar is written before any image work so the viewer has schema
    metadata even if the run dies partway; anything only knowable at the END of
    a run — the per-well completeness record — is merged in here rather than
    rewriting the file from scratch, so a failed merge can never cost the
    metadata that was already safely on disk. *atomic_writer* is
    ``pipeline.io._safe_atomic_text_write``, passed in so this module does not
    import the imaging stack.
    """
    path = Path(info_path)
    try:
        existing = json.loads(path.read_text()) if path.exists() else {}
    except (OSError, ValueError):
        existing = {}
    if not isinstance(existing, dict):
        existing = {}
    existing.update(block)
    with atomic_writer(path) as fh:
        json.dump(existing, fh, indent=2)


def _merge_page0_wells(info_path, wells: dict, *, atomic_writer) -> None:
    """Write ``z.page0_wells`` (derived from *wells*) into the sidecar, keeping the rest of its ``z`` block.

    :func:`merge_into_pipeline_info` replaces whole top-level keys, so ``{"z": {...}}`` alone would erase a block
    another writer put there; the block is read, the one key set, and the whole block written back. Nothing is
    written for a run that has no page-0 wells and no earlier list to clear, so a 2-D run's sidecar is unchanged.
    """
    path = Path(info_path)
    try:
        existing = json.loads(path.read_text()) if path.exists() else {}
    except (OSError, ValueError):
        existing = {}
    z = existing.get("z") if isinstance(existing, dict) else None
    z = dict(z) if isinstance(z, dict) else {}
    listed = page0_wells_of(wells)
    if not listed and "page0_wells" not in z:
        return
    z.setdefault("handling", None)
    z["page0_wells"] = listed
    merge_into_pipeline_info(path, {"z": z}, atomic_writer=atomic_writer)


def finalize_run_report(output_dir, info_path, *, atomic_writer, log,
                        prior_block: dict | None = None,
                        ran_wells=()) -> None:
    """Fold the per-well records into ``pipeline_info.json`` and log the gap.

    Called once at the end of a run. Best-effort throughout: a run must not fail
    because it could not describe itself.

    *prior_block* is the block a ``--only_wells`` run found in the sidecar
    before rewriting it. That run processes a subset of the plate into a
    directory holding the rest, so its own records describe only the subset;
    written alone they would replace the whole plate's record with a handful,
    and every well outside the subset would lose the record that says whether
    its output is whole. The prior records survive only for wells outside
    *ran_wells* (the wells this run processed): a well it ran and that died
    before writing its own record must end up with **no** record rather than
    inherit the previous run's — see ``pipeline.sidecar.USER_SIDE_BLOCKS`` on
    why a stale description is worse than a missing one.
    """
    try:
        report = collect_run_report(output_dir)
        prior_wells = (prior_block or {}).get("wells")
        if isinstance(prior_wells, dict):
            ran = set(ran_wells)
            prior_wells = {w: r for w, r in prior_wells.items() if w not in ran}
            # Even when this run recorded nothing: the sidecar rewrite at its
            # start has already dropped the block, so skipping the write here
            # would lose the prior records rather than keep them.
            report = block_of({**prior_wells, **report["wells"]})
        if report.get("wells"):
            merge_into_pipeline_info(
                info_path, {"run_report": report}, atomic_writer=atomic_writer)
            _merge_page0_wells(info_path, report["wells"], atomic_writer=atomic_writer)
            message = summarize(report)
            if message:
                log.warning("%s", message)
            else:
                log.info("All %d well(s) cover every FOV-group in their input.",
                         len(report["wells"]))
            note = no_cells_note(report)
            if note:
                log.info("%s", note)
        clear_run_report(output_dir)
    except Exception as exc:
        log.warning("Could not record run completeness: %s", exc)


# ── Remote fetch: the sidecar is overwritten, the record must not be ────────

def read_run_report_block(info_path) -> dict | None:
    """The ``run_report`` block currently in *info_path*, or ``None``."""
    path = Path(info_path)
    if not path.exists():
        return None
    try:
        info = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    block = info.get("run_report") if isinstance(info, dict) else None
    return block if isinstance(block, dict) else None


def merge_fetched_run_report(info_path, prior_block: dict | None) -> bool:
    """Fold *prior_block* back into the sidecar a remote fetch just overwrote.

    A remote run's output dir starts empty, so the sidecar it writes describes
    only the wells that run processed — on an incremental run, only the ones the
    upload split sent. Pulling that file over the local one therefore replaces a
    whole plate's completeness records with a handful, and every well the run
    skipped silently loses the record that said whether its empty output was a
    measurement or a gap. This restores them.

    Fetched records win per well (they are this run's, and newer); prior records
    survive for every well the fetched block does not mention. The derived
    fields are recomputed rather than merged, so they cannot disagree with the
    ``wells`` map they summarise. Returns True iff the file was rewritten.
    """
    if not prior_block:
        return False
    path = Path(info_path)
    try:
        info = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    if not isinstance(info, dict):
        return False
    fetched = info.get("run_report")
    fetched_wells = fetched.get("wells") if isinstance(fetched, dict) else None
    prior_wells = prior_block.get("wells")
    if not isinstance(prior_wells, dict):
        return False
    merged = dict(prior_wells)
    if isinstance(fetched_wells, dict):
        merged.update(fetched_wells)
    if merged == fetched_wells:
        return False
    info["run_report"] = block_of(merged)
    # Derived from the merged records, so a well a remote run skipped keeps its page-0 mark.
    z = info.get("z") if isinstance(info.get("z"), dict) else {}
    listed = page0_wells_of(merged)
    if listed or "page0_wells" in z:
        info["z"] = {"handling": None, **z, "page0_wells": listed}
    try:
        write_json_atomic(path, info)
    except OSError:
        return False
    return True
