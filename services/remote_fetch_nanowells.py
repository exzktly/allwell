"""Bring a nanowell well's tables back from the remote host (tracker P9).

``Fetcher._fetch_one`` pulls ``<well>_out.zip`` and the per-cell CSV. A nanowell run also writes
``nanowells/<well>.csv`` (one row per site and timepoint) and ``nanowells/<well>_grid.json`` (the
registration, lattice and status of every timepoint); without them the run's real output stays on the
worker host and the fetched dataset has cells with no sites. They are separate from the cell CSV
because Review loads every top-level ``*.csv`` as a well's cell table.

**A nanowell run's wells are not finished when they say so.** The re-anchoring at the end of each pipeline
invocation (``pipeline.nanowell_task.reanchor_plate``) re-runs the (well, timepoint)s the rest of the plate can
address, incrementally, from the well's input archive and its earlier output. So nothing of a well is deleted from
the remote as it is fetched (:func:`well_files_to_delete`).

It is deleted when its **batch** ends instead (:func:`release_batch`). The re-anchoring re-runs only the wells of
the invocation it ends — a well from an earlier batch is "not part of this run, so it was not re-run" — and what it
reads of the other wells is their grid records under ``nanowells/``, which are small and stay on the remote for the
whole run. Once a batch's pipeline has exited, its wells' input archives, ``<well>_out.zip`` and cell CSVs are
therefore never read again: the wells the re-anchoring re-ran are pulled again, and then all of them are deleted.
That is what lets the batch size bound a nanowell run's remote disk at all; held until the run ends, a 60-well
plate of 8 GB inputs needs the whole plate's input and output on the remote at once.

At verification the whole ``nanowells/`` directory and every re-anchored well not already released are pulled again
(:func:`pull_nanowell_results`). A well whose tables did not arrive fails verification
(:func:`missing_nanowell_tables`), which keeps the remote copy.

The empty reference (``nanowells/_confluence_reference/``, ``pipeline.nanowell_reference``) comes back with that
directory but is not a well's file: it is an index and the templates it names, which only make sense together, and
every other well's confluence is read against it. So the one here is set aside before the pull and put back unless
the pulled one is this run's own measurement — the well it names is one this run fetched — and arrived whole, every
template its index names present (:func:`_settle_reference`). Pulled over it directly, a transfer cut off after the
index paired the new index with the old templates of the same names, and a copy the run did not measure (one an
earlier attempt left on the host) replaced the plate's (review tracker L7).

This lives in its own module because ``remote_fetch.py`` is line-budgeted: the hooks there are single calls,
and everything else is here.
"""

from __future__ import annotations

import json
from pathlib import Path

from services.remote_csv import run_csv_name
from services.remote_fetch_tracks import track_paths_to_delete
from services.remote_transport import _remote_quote

NANOWELL_DIR = "nanowells"
#: ``pipeline.nanowell_masks.MASKS_SUFFIX``, restated so this module stays free of the pipeline's numeric imports
#: (``tests/test_a_remote_rerun_reuses_registration.py`` holds the two equal).
MASKS_SUFFIX = "_masks.npz"
#: ``pipeline.nanowell_outlines.OUTLINES_SUFFIX``, restated for the same reason (held equal by
#: ``tests/test_nanowell_outlines.py``).
OUTLINES_SUFFIX = "_outlines.npz"
#: ``pipeline.nanowell_located.LOCATED_SUFFIX``, restated for the same reason (held equal by
#: ``tests/test_a_remote_rerun_reuses_registration.py``).
LOCATED_SUFFIX = "_located.npz"


def fetch_nanowell_tables(fetcher, well: str) -> int | None:
    """Pull ``nanowells/<well>.csv``, ``<well>_grid.json``, ``<well>_template.npz`` and ``<well>_segmenter_input.png``
    (``pipeline.nanowell_inspect``) beside the well's other
    output; return how many landed, or ``None`` when a listing failed or a listed file did not land.

    Exact names, never a glob on the well label (``A01*`` would also match ``A010``). A file the
    remote does not have is simply not listed; the run's completeness check is what notices a timepoint
    missing from the grid, so a table that failed to arrive is a finding there, not a silent absence.
    ``None`` is the other case: the local grid record may then predate the re-anchoring, and
    :func:`release_batch` must not read it as "not re-anchored" (tracker row A4).
    A no-op for a run that is not in nanowell mode.
    """
    run = fetcher.run
    if not run.nanowell:
        return 0
    dest = Path(run.local_output_dir) / NANOWELL_DIR
    pulled, whole = 0, True
    # The template is what a later incremental run falls back to for a crowded timepoint (tracker C16).
    for name in (f"{well}.csv", f"{well}_grid.json", f"{well}_template.npz", f"{well}_segmenter_input.png",
                 f"{well}_identity.json"):
        host, files, _bytes = fetcher._list_remote_glob(
            f"{fetcher.host.ssh_alias}:{_remote_quote(f'{run.remote_output_dir}/{NANOWELL_DIR}/{name}')}")
        if files is None:
            whole = False
        elif files:
            dest.mkdir(parents=True, exist_ok=True)
            landed = fetcher._pull_listed(host, files, dest)
            pulled += landed
            whole = whole and landed == len(files)
    _fetch_masks(fetcher, well, dest)
    return pulled if whole else None


def _fetch_masks(fetcher, well: str, dest: Path) -> None:
    """Pull ``<well>_masks.npz`` too (``pipeline.nanowell_masks``): the cells the segmenter found, keyed on its input,
    which a later run of the well — here, or sent back to a host (``services.remote_registration``) — answers from
    instead of segmenting again. Best-effort: without it a later run segments again, which is slower and no less
    right, so a listing or pull that fails does not count against the well's tables. The cell outlines
    (``<well>_outlines.npz``, ``pipeline.nanowell_outlines``) come the same way: without them Review draws the cells
    as dots and says so. The located timepoints (``<well>_located.npz``, ``pipeline.nanowell_located``) come the same
    way, so a later run takes each timepoint's lattice, square and addresses rather than locating it again. The masks
    and the located timepoints are sent back up to a host (``services.remote_registration``); the host has no use
    for the outlines."""
    for suffix in (MASKS_SUFFIX, OUTLINES_SUFFIX, LOCATED_SUFFIX):
        host, files, _bytes = fetcher._list_remote_glob(
            f"{fetcher.host.ssh_alias}:{_remote_quote(f'{fetcher.run.remote_output_dir}/{NANOWELL_DIR}/{well}{suffix}')}")
        if files:
            dest.mkdir(parents=True, exist_ok=True)
            fetcher._pull_listed(host, files, dest)


def well_files_to_delete(run, well: str, *, keep_tracks: bool = False) -> list[str]:
    """The remote files of *well* the Fetcher may delete once it is fetched: none for a nanowell run, whose
    re-anchoring may re-run the well from them; ``verify_and_cleanup`` removes the run directory at the end.

    A tracked run's well also has its four tracking files (``remote_fetch_tracks``), unless *keep_tracks*: their
    listing failed, so they were never seen here and stay on the remote."""
    if run.nanowell:
        return []
    paths = _per_well_remote_paths(run, well)
    if run.tracked and not keep_tracks:
        paths += track_paths_to_delete(run, well)
    return paths


def _per_well_remote_paths(run, well: str) -> list[str]:
    """A well's input archive, output archive and cell CSVs on the remote; never anything under ``nanowells/``."""
    rin, rout = run.remote_input_dir, run.remote_output_dir
    csv = f"{rout}/{run_csv_name(run.csv_prefix, well)}"     # the run's own CSV, never another prefix's (`well_of_csv`)
    return [f"{rin}/{well}.zip", f"{rout}/{well}_out.zip", csv, f"{csv}.gz"]


def reanchored_wells(nanowell_dir) -> list[str]:
    """The wells the end-of-run re-anchoring re-ran: those with a timepoint whose origin came from the plate's
    rigid motion (``origin_method == "plate_rigid"``), read from the grid records just pulled.

    Not from the sidecar's ``nanowell.reanchor`` summary: a batched run writes that once per batch, each over the
    last, so it names only the last batch's wells (roll-up review X32). The grid records carry it per well.
    """
    wells = set()
    for path in Path(nanowell_dir).glob("*_grid.json"):
        try:
            grid = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        blocks = (grid.get("timepoints") or {}).values() if isinstance(grid, dict) else ()
        if any(isinstance(b, dict) and b.get("origin_method") == "plate_rigid" for b in blocks):
            wells.add(str(grid.get("well") or path.name[: -len("_grid.json")]))
    return sorted(wells)


def pull_nanowell_results(verifier, *, log) -> list[str]:
    """At verification, for a nanowell run: the whole ``nanowells/`` directory as the run left it, then the cell
    CSV and ``<well>_out.zip`` of every well the re-anchoring re-ran (fetched once already, before it did).

    Returns, as verification's "missing" entries, the wells whose second pull did not all arrive: their copy here
    predates the re-anchoring, so they say so rather than "pulled again", and the remote copy is kept for them.
    """
    from services.remote_csv import retire_superseded_csvs

    run = verifier._run
    if run is None or not run.nanowell:
        return []
    short: list[str] = []
    remote, local = f"{verifier.host.ssh_alias}:{run.remote_output_dir}", Path(run.local_output_dir)
    kept = _set_reference_aside(local / NANOWELL_DIR)
    pulled = verifier._rsync_optional(f"{remote}/{NANOWELL_DIR}/", local / NANOWELL_DIR, log_fn=log)
    _settle_reference(local / NANOWELL_DIR, kept, pulled, run, log)
    if not pulled:
        # The grid records here may then predate the end-of-run re-anchoring, so which wells it re-ran — and
        # whether this plate's tables are its own — is unknown: verification fails and the remote is kept (A4).
        log(f"[remote] the {NANOWELL_DIR}/ tables could not be pulled; keeping the run on the remote.\n")
        return [f"this run's {NANOWELL_DIR}/ tables (the pull failed, so the copy here may predate the "
                f"re-anchoring)"]
    for well in reanchored_wells(local / NANOWELL_DIR):
        if well in run.nanowell_released:          # pulled again and deleted when its batch ended
            continue
        if not _this_runs(run, well):
            # Not a well of this run: the local folder holds the whole plate's grid records (and the run was sent
            # the others', ``services.remote_plate_grids``), and the re-anchoring re-runs only this run's wells.
            continue
        zip_ok = verifier._rsync_optional(f"{remote}/{well}_out.zip", local / f"{well}_out.zip", log_fn=log)
        csv_ok = verifier._rsync_optional(f"{remote}/{run.csv_prefix}_{well}.csv.gz", local, log_fn=log)    # no pattern
        if not (zip_ok and csv_ok):
            log(f"[remote] {well}: the re-anchored output did not all arrive; keeping it on the remote.\n")
            short.append(f"the re-anchored output of {well} (the copy here predates the re-anchoring)")
            continue
        retire_superseded_csvs([f"{run.csv_prefix}_{well}.csv.gz"], local)
        log(f"[remote] {well}: pulled again after the end-of-run re-anchoring re-ran it.\n")
    return short


_KEPT_SUFFIX = ".kept"


def _set_reference_aside(folder: Path) -> Path | None:
    """Move the local empty reference out of the way of the pull; the place it went, or ``None`` when there is none.
    One a previous pull set aside and never settled (the app stopped between the two) is the plate's and comes back
    first."""
    from pipeline.nanowell_reference import DIR_NAME
    from util.safe_delete import safe_rmtree

    current, kept = folder / DIR_NAME, folder / f".{DIR_NAME}{_KEPT_SUFFIX}"
    if kept.is_dir():
        if current.exists():
            safe_rmtree(current, inside=folder)
        kept.rename(current)
    if not current.is_dir():
        return None
    current.rename(kept)
    return kept


def _settle_reference(folder: Path, kept: Path | None, pulled: bool, run, log) -> None:
    """Keep the empty reference the pull brought, or put back the one set aside (:func:`_set_reference_aside`)."""
    from pipeline import nanowell_reference as nref
    from util.safe_delete import safe_rmtree
    from util.well_token import canonical_well_label

    current = folder / nref.DIR_NAME
    index = nref.read_index(folder.parent) if pulled and current.is_dir() else None
    well = canonical_well_label(str((index or {}).get("well") or "")) or ""
    named = [entry.get("template") for entry in ((index or {}).get("timepoints") or {}).values()
             if isinstance(entry, dict) and entry.get("template")]
    ours = well in {canonical_well_label(w) or w for w in run.fetched_wells}
    whole = index is not None and all((current / name).is_file() for name in named)
    if index is not None and ours and whole:
        if kept is not None:
            safe_rmtree(kept, inside=folder)
        return
    # A run that does not measure the reference well is sent this computer's reference, and the pull brings that
    # same copy back: nothing was refused, so nothing is said. Saying it was "not taken" on every such run was a
    # false alarm on the ordinary path.
    same = index is not None and not ours and kept is not None and _same_reference(current, kept)
    if (index is not None or (current.exists() and kept is not None)) and not same:
        why = ("it arrived incomplete" if pulled and ours else
               f"this run did not measure {well or 'its well'}" if index is not None else "the pull failed")
        log(f"[remote] the empty reference fetched back was not taken ({why}); the one here is kept.\n")
    if current.exists():
        safe_rmtree(current, inside=folder)
    if kept is not None:
        kept.rename(current)


def _same_reference(a: Path, b: Path) -> bool:
    """Whether the reference folders *a* and *b* hold the same files with the same bytes."""
    def files(folder: Path) -> dict:
        return {p.relative_to(folder).as_posix(): p for p in folder.rglob("*") if p.is_file()}

    try:
        fa, fb = files(a), files(b)
        return fa.keys() == fb.keys() and all(fa[k].read_bytes() == fb[k].read_bytes() for k in fa)
    except OSError:
        return False


def _this_runs(run, well: str) -> bool:
    """Whether *well*'s remote output is this run's to pull again and release: fetched by it, or held by an earlier
    attempt for the re-anchoring this run's final pass ran (``_RemoteRun.nanowell_adopted_holds``) — a well that
    run never fetched, whose rewritten cell CSV and archive were otherwise never pulled, leaving a re-anchored grid
    beside pre-re-anchoring cells here (tracker F3)."""
    return well in run.fetched_wells or well in getattr(run, "nanowell_adopted_holds", ())


def missing_nanowell_tables(run, well: str) -> list[str]:
    """What verification counts missing for *well* of a nanowell run: its sites table or its grid record."""
    if not run.nanowell:
        return []
    folder = Path(run.local_output_dir) / NANOWELL_DIR
    return [f"missing {NANOWELL_DIR}/{name} for {well}" for name in (f"{well}.csv", f"{well}_grid.json")
            if not (folder / name).is_file()]


def held_wells(ssh_run, hold_dir: str) -> set[str] | None:
    """The wells whose archive a batch held in *hold_dir* for the run's final re-anchoring pass, as the remote lists
    them: the pipeline decided (``pipeline.nanowell_task.hold_for_final_pass``), so the app reads its answer rather
    than deciding again from records it may not have pulled yet. ``None`` when the listing failed — the caller keeps
    every well then, since a held well released here loses the archive and the output its pass re-runs from."""
    from util.well_token import canonical_well_label

    listed = ssh_run(["find", hold_dir, "-maxdepth", "1", "-name", "*.zip", "-print"], check=False)
    if listed is None or getattr(listed, "returncode", 1) != 0:       # `_start_driver` made the directory
        return None
    stems = [Path(line.strip()).stem for line in (getattr(listed, "stdout", "") or "").splitlines() if line.strip()]
    return {canonical_well_label(stem) or stem.upper() for stem in stems}


def release_batch(fetcher, wells, *, log, held=()) -> list[str]:
    """After a nanowell batch's pipeline has exited: pull again what its re-anchoring rewrote, then delete the
    batch's per-well files from the remote. Returns the wells released.

    Runs on the Fetcher's worker behind every well the batch announced (``Fetcher.after_queued``), so each well's
    first download has been attempted. A well that never landed is kept for verification to retry, and so is a
    re-anchored well whose second pull did not land: the remote copy is then the only current one. ``nanowells/``
    is never deleted here — every later batch's plate fit reads the grid records in it.

    A well in *held* (a data batch of a run whose re-anchoring is one pass at the end, listed when the batch ended)
    is kept too: the final pass re-runs it from its archive and its earlier output, so all three stay until that
    pass's own release, which passes none.
    """
    from services.remote_csv import retire_superseded_csvs
    from services.remote_transport import delete_remote_paths

    run = fetcher.run
    if not run.nanowell:
        return []
    landed = [w for w in wells if _this_runs(run, w) and w not in run.nanowell_released]
    held = {w.upper() for w in held}
    for well in [w for w in landed if w.upper() in held]:
        log(f"[remote] {well}: kept on the remote for the end-of-run re-anchoring.\n")
    landed = [w for w in landed if w.upper() not in held]
    local = Path(run.local_output_dir)
    unknown = set()
    for well in landed:
        # The re-anchoring rewrote the grid and sites of the re-run. A pull that failed leaves the grid from before
        # it, which reads as "not re-anchored": such a well is kept, never released on that stale answer (A4).
        if fetch_nanowell_tables(fetcher, well) is None:
            unknown.add(well)
            log(f"[remote] {well}: its {NANOWELL_DIR}/ tables could not be pulled again, so whether the "
                f"re-anchoring re-ran it is unknown; keeping it on the remote for verification.\n")
    landed = [w for w in landed if w not in unknown]
    remote = f"{fetcher.host.ssh_alias}:{_remote_quote(run.remote_output_dir)}"
    rerun = set(reanchored_wells(local / NANOWELL_DIR)) & set(landed)
    released = []
    for well in landed:
        if well in rerun:
            well_q = _remote_quote(well)
            zip_listed, zip_pulled = fetcher._rsync_glob(f"{remote}/{well_q}_out.zip", local)
            csv_listed, csv_pulled = fetcher._rsync_glob(f"{remote}/{run_csv_name(run.csv_prefix, well_q)}.gz", local)
            # A listing that failed is ``None`` and one that found nothing is 0: either way the re-anchored output
            # is not here, and "0 of 0 arrived" must not read as "all of it arrived".
            if not (zip_listed and csv_listed and zip_pulled == zip_listed and csv_pulled == csv_listed):
                log(f"[remote] {well}: the re-anchored output did not all arrive; keeping it on the remote for "
                    f"verification to pull.\n")
                continue
            retire_superseded_csvs([f"{run.csv_prefix}_{well}.csv.gz"], local)
            # Per well, as verification says it: the plate turns the well back to downloaded on this line.
            log(f"[remote] {well}: pulled again after the end-of-run re-anchoring re-ran it.\n")
        delete_remote_paths(fetcher.host, _per_well_remote_paths(run, well), what=f"per-well files of {well}",
                            log_fn=log)
        run.nanowell_released.add(well)
        released.append(well)
    if released:
        log(f"[remote] batch done: freed the remote copies of {len(released)} nanowell well(s)"
            + (f", {len(rerun & set(released))} pulled again after re-anchoring" if rerun else "") + ".\n")
    return released
