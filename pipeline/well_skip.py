"""Which wells a run skips, and which it forces.

Stdlib-only (``pathlib`` plus the shared well-token normaliser), so it carries
no imaging-stack import — ``process_microscopy`` imports it, and the remote
runner ships it with the rest of the Qt-free pipeline.

Three decisions live here, and they are the same three every run makes per well:

* is this well already finished here (``finished_output``: its output exists —
  ``output_exists_for_well`` and its folder-mode twin — under these settings,
  and is sealed whole, ``pipeline.run_report.finished_on_this_host``), so a
  plain re-run can skip it;
* is this well on the caller's per-well force list
  (``_canonical_force_wells`` normalises that list, since ``C8`` and ``C08``
  name the same well and the two sides come from different places), or
  outside the caller's ``--only_wells`` subset (``select_only_wells``);
* and therefore, does *this* well run incrementally (``incremental_for_well``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path

from pipeline.run_report import finished_on_this_host, seal_build, this_build
from util.csv_gz import existing_csv
from util.settings_digest import settings_match
from util.well_token import (
    canonical_well_label as _canonical_well_label,
    safe_well as _safe_well,
)

_log = logging.getLogger(__name__)


def out_zip_path(output_dir: Path, well_label: str) -> Path:
    """Where a well's compressed QC images live: ``<out>/<well>_out.zip``."""
    return Path(output_dir) / f"{well_label}_out.zip"


def out_folder_path(output_dir: Path, well_label: str) -> Path:
    """Where a well's uncompressed QC images live: ``<out>/<well>/``.

    Written instead of the archive when a run is told not to compress its
    output. A dataset is one or the other, never both — but a reader asking
    "is there image evidence for this well" has to check both, since it may be
    looking at a dataset some other run produced.
    """
    return Path(output_dir) / well_label


def csv_path_for_well(output_dir: Path, well_label: str, csv_prefix: str) -> Path:
    """Where a well's measurements live: ``<out>/<prefix>_<well>.csv``.

    The well token is passed through ``safe_well`` because this one becomes part
    of a filename the pipeline itself composes, and the three predicates below
    plus the end-of-run completeness check all have to compose it identically —
    a reader looking for ``measurements_C8.csv`` beside a writer that wrote
    ``measurements_C08.csv`` finds nothing and calls the well empty.
    """
    return Path(output_dir) / f"{csv_prefix}_{_safe_well(well_label)}.csv"


def existing_csv_for_well(output_dir: Path, well_label: str, csv_prefix: str) -> Path:
    """The file that holds a well's measurements: the ``.csv`` or the ``.csv.gz``.

    A finished well's CSV is gzipped, so "does it exist" has to look for both
    spellings. When neither exists the plain path is returned, so callers can
    keep asking ``.exists()`` of the result.
    """
    plain = csv_path_for_well(output_dir, well_label, csv_prefix)
    return existing_csv(plain) or plain


def _canonical_force_wells(force_wells) -> frozenset[str]:
    """Normalise a per-well force list to canonical well labels.

    ``C8`` and ``C08`` name the same well, and the two sides of this comparison
    come from different places — the GUI field a user types (or Validate fills)
    on one side, a zip stem or folder name on the other. Comparing them raw
    would silently force nothing.
    """
    out = set()
    for raw in force_wells or ():
        label = _canonical_well_label(str(raw).strip())
        if label:
            out.add(label)
    return frozenset(out)


def select_only_wells(items, only_wells):
    """The ``(well_label, path)`` pairs a ``--only_wells`` run processes.

    *only_wells* ``None`` means the whole plate and returns *items* unchanged.
    Otherwise the pairs whose well is named — matched canonically, for the
    same reason as :func:`_canonical_force_wells` — are returned together with
    the named wells the input does not hold. The caller refuses the run on the
    second list: a well that was asked for and silently not run would read,
    afterwards, exactly like one that ran and was fine.
    """
    if only_wells is None:
        return list(items), []
    wanted = _canonical_force_wells(only_wells)
    kept = [(w, p) for w, p in items if _canonical_well_label(w) in wanted]
    present = {_canonical_well_label(w) for w, _p in items}
    return kept, sorted(wanted - present)


def scope_to_only_wells(well_zips, only_wells, *, refuse, log, absent_ok: bool = False):
    """Narrow a run's ``well_zips`` to its ``--only_wells``.

    Called once the plate's own well list has served everything that needs the
    whole plate (the blank pairing, the uncovered-well refusal); the flat-field
    and background models are then still built from the whole input, because a
    blank outside the subset is a reference, not a well whose output is wanted.
    *refuse* is the parser's ``error`` — a named well missing from the input
    stops the run before any image is read — unless *absent_ok*
    (``--only_wells_absent_ok``), for one batch of a batched remote run: every
    batch is told the whole subset and holds only its share, and the app has
    already refused a named well the plate lacks before uploading. Those wells
    are then logged as belonging to another batch.
    """
    if only_wells is None:
        return well_zips
    zips, missing = select_only_wells(well_zips, only_wells)
    if missing and absent_ok:
        log.info("Only wells: %s not in this input (another batch's); this batch runs the named wells it holds.",
                 ", ".join(missing))
    elif missing:
        refuse(f"--only_wells names well(s) not in the input: {', '.join(missing)}")
    log.info("Only wells: %d of %d well(s) — %s. Every other well's output and "
             "records are left as they are.", len(zips), len(well_zips),
             ", ".join(w for w, _p in zips))
    return zips


def incremental_for_well(incremental: bool, well_label: str, forced) -> bool:
    """``incremental``, except for a well the caller asked to force.

    An incremental run's done-set is the CSV's rows **unioned with the well's
    record of finished groups** (``pipeline.done_groups``) or, for a well
    written before that record, **with the output archive's members** —
    deliberate, so a well whose CSV was lost but whose images survived is not
    needlessly re-segmented (the remote path relies on it). The cost is that a
    well with a record or images and no CSV looks complete to an incremental
    run and is skipped, so the run can never regenerate the very CSV that is
    missing. Forcing that well means running it as if the flag were
    off: no done-set filter, a fresh CSV, a rewritten archive.
    """
    return incremental and _canonical_well_label(well_label) not in (forced or frozenset())


def replaced_wells_of(ran_wells, incremental: bool, force_wells) -> list[str]:
    """The wells of *ran_wells* whose earlier per-field records (field quality) this run replaces rather than adds to.

    Every well a non-incremental run ran; under ``--incremental`` only the forced ones, which
    :func:`incremental_for_well` measures again whole — an earlier record merged into theirs would keep a field the
    new rows no longer hold.
    """
    forced = _canonical_force_wells(force_wells)
    return [w for w in ran_wells if not incremental_for_well(incremental, w, forced)]


def output_exists_for_well(output_dir: Path, well_label: str, csv_prefix: str) -> bool:
    """
    Return True if processable output already exists for *well_label*.

    Both outputs must be present and non-empty to count as complete:
      • <output_dir>/<well>_out.zip       – compressed QC images
      • <output_dir>/<csv_prefix>_<well>.csv – per-well measurements

    Existence only: a well whose CSV + out.zip exist passes here even if some of
    its FOV-groups failed or it was wound down part way (the outputs cover only
    the groups it finished). The run's skip asks :func:`finished_output`, which
    adds the settings and the completion seal, so such a well is run again.
    """
    out_zip  = out_zip_path(output_dir, well_label)
    csv_path = existing_csv_for_well(output_dir, well_label, csv_prefix)
    zip_ok = out_zip.exists() and out_zip.stat().st_size > 0
    csv_ok = csv_path.exists() and csv_path.stat().st_size > 0
    return zip_ok and csv_ok


def finished_output(output_dir: Path, well_label: str, csv_prefix: str, settings_key: str, *,
                    folder: bool = False, records: dict | None = None, page0=None) -> bool:
    """The pipeline's own "skip this well": its output is here, made under these settings, and finished.

    Output and settings are :func:`output_exists_for_well` (or its folder-mode twin) and
    ``settings_record.well_settings_allow_reuse``; *finished* is ``run_report.finished_on_this_host`` — sealed, or
    output a build from before the seal finished. File existence alone answered "done" for a well that was wound
    down part way (a Stop's or a suspend's SIGTERM, the mid-batch watchdog), or that failed some of its groups: both
    write a CSV, an out.zip and a settings marker from the groups they finished. A remote resume re-sent such a well
    into the directory holding that output, the host skipped it, the partial copy was fetched as the well's result,
    and the run reported success (tracker B1). *records* is ``run_report.recorded_completeness`` of the output
    directory, read before the run rewrote its sidecar.

    *page0* (``pipeline.zstack_record.Page0Reuse``) is given when the run sets a Z handling. A well measured before Z
    handling existed was measured at page 0 of each stack, under a key taken without the Z options; it is kept as it
    is (it stays until *Redo it*), and its label is added to ``page0.kept`` so the run can say so. This is the one
    place the page-0 key is accepted: the incremental path and the field checkpoints never see it, so a well is kept
    whole or measured whole.

    """
    # cycle: well_skip -> settings_record -> well_skip
    from pipeline.settings_record import recorded_well_settings, well_settings_allow_reuse

    exists = (output_exists_for_well_folder(output_dir, well_label, csv_prefix, compressed_output=True) if folder
              else output_exists_for_well(output_dir, well_label, csv_prefix))
    if not exists:
        return False
    made_now = well_settings_allow_reuse(output_dir, well_label, settings_key)
    recorded = recorded_well_settings(output_dir, well_label)
    page0_kept = bool(page0 is not None and page0.key and (
        not recorded or (not made_now and settings_match(recorded, page0.key))))
    if not (made_now or page0_kept):
        return False
    if finished_on_this_host(output_dir, well_label, records=records):
        if page0 is not None:
            page0.stood.add(well_label)
        if page0_kept:
            page0.kept.add(well_label)
        sealed_by, now = seal_build(output_dir, well_label), this_build()
        if sealed_by is not None and now and sealed_by != now:
            # Neither reuse key names the build (tracker F7), so a reuse across builds is said, per well.
            _log.info("Well %s was finished by %s, not this build (%s); its output is reused as it is — use "
                      "--force to recompute it with this build.", well_label,
                      f"build {sealed_by}" if sealed_by else "an earlier build", now)
        return True
    _log.info("Well %s has output here, but it was left part way (no completion seal) — running it again.",
              well_label)
    return False


def output_exists_for_well_folder(
    output_dir: Path,
    well_label: str,
    csv_prefix: str,
    compressed_output: bool = False,
) -> bool:
    """
    Return True if folder-mode output already exists for *well_label*.

    Both outputs must be present and non-empty to count as complete:
      • <output_dir>/<well>/                   – output image folder (must contain ≥1 file), OR
        <output_dir>/<well>_out.zip            – output image archive when *compressed_output* is True
      • <output_dir>/<csv_prefix>_<well>.csv   – per-well measurements
    """
    out_folder = out_folder_path(output_dir, well_label)
    out_zip    = out_zip_path(output_dir, well_label)
    csv_path   = existing_csv_for_well(output_dir, well_label, csv_prefix)
    folder_ok  = out_folder.is_dir() and any(out_folder.iterdir())
    zip_ok     = out_zip.exists() and out_zip.stat().st_size > 0
    csv_ok     = csv_path.exists() and csv_path.stat().st_size > 0
    out_ok     = zip_ok if compressed_output else folder_ok
    return out_ok and csv_ok


@dataclass(frozen=True)
class SkipScope:
    """What a run's *Skip these wells* becomes: the ``--only_wells`` subset it runs as, and what to say about it.

    ``only_wells`` is ``None`` when nothing is skipped (the run is unchanged). ``skipped`` are the named wells the
    plate holds, ``absent`` the named wells it does not, ``unforced`` the *Force these wells* entries a skip
    overrules, and ``refusal`` is set when skipping leaves the run nothing to do.
    """

    only_wells: list[str] | None
    skipped: list[str] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)
    unforced: list[str] = field(default_factory=list)
    refusal: str = ""


def skip_wells_scope(only_wells, skip_wells, plate_wells, force_wells=()) -> SkipScope:
    """Turn *Skip these wells* into the ``--only_wells`` subset that runs everything else.

    A skipped well is one this run leaves exactly as it is — its output, its records in ``pipeline_info.json`` —
    which is what ``--only_wells`` already promises every well it does not name, so a skip is carried as that
    subset rather than as a second, separately-plumbed flag: the remote upload, the run journal, the gating carry
    and the completeness check then treat a skipped well the way they have always treated a well outside a subset.

    The subset is *only_wells* when given (else every well of *plate_wells*) minus the skipped wells, matched
    canonically (``C8`` == ``C08``). A skipped well wins over *force_wells*. A named well the plate does not hold
    is reported, not refused: skipping it is already true. A skip that leaves no well refuses the run.
    """
    skip = _canonical_force_wells(skip_wells)
    # An entry that is not a well label at all (a typo) is reported with the absent ones, as typed.
    unreadable = sorted({str(w).strip() for w in skip_wells or ()
                         if str(w).strip() and not _canonical_well_label(str(w).strip())})
    if not skip:
        return SkipScope(only_wells=None, absent=unreadable)
    plate = _canonical_force_wells(plate_wells)
    base = _canonical_force_wells(only_wells) if only_wells else plate
    kept = sorted(base - skip)
    scope = SkipScope(only_wells=kept, skipped=sorted(skip & plate), absent=sorted(skip - plate) + unreadable,
                      unforced=sorted(skip & _canonical_force_wells(force_wells)))
    if not kept:
        named = "the wells in Only these wells" if only_wells else "every well in the input"
        return replace(scope, only_wells=None, refusal=(
            f"Skip these wells covers {named} ({', '.join(scope.skipped or sorted(skip))}), so the run would "
            "process nothing. Remove a well from Skip these wells, or clear it."))
    return scope
