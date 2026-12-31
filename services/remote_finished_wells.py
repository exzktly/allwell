"""Which wells a remote run need not send, because they are already finished here under the same settings.

A run on this computer skips a well whose output exists and was made under the run's settings
(``process_microscopy._run_well_worker_pool``), unless ``--force`` or ``--force_wells`` names it. A remote run had no
such step: staging sent every well, the host's output directory had been cleaned after the previous run's download
(*Clean up remote*), and so a plain re-run of a finished plate uploaded and recomputed all of it. Only an incremental
run left finished wells out — and a remote nanowell run cannot be incremental.

This is that step for a remote run, asked once, before staging, with the pipeline's own answers:

* **the settings** are the key ``pipeline.cli_args.settings_key_from_argv`` derives from the run's argv plus the
  flags the host adds (``RemoteRunner._host_argv_extras``) — the key the host's pipeline records in
  ``.aw_settings/<well>.json``, which the Fetcher brings back — compared by ``well_settings_allow_reuse``, with and
  without ``--no_auto_threshold`` (``settings_key_either_way``: it changes no well's own output, and a batched host, or one
  sent part of a plate, is always given it);
* **the output** is what the pipeline's own skip asks (``pipeline.well_skip.output_exists_for_well``): the well's
  per-cell CSV **and** its ``<well>_out.zip``, each present and not empty. Every run writes the archive (a volume well's
  holds its masks as stacks, a nanowell's its montages), so a well kept here with a CSV and no archive — a plate
  measured before whole-volume runs wrote one — is sent again and gains it;
* **the well is whole** by its completeness record in the sidecar's ``run_report``, when there is one: a well wound
  down part way, or with failed groups, writes a CSV and a settings record too;
* **a forced well is never finished**, nor is any well under ``--force``, and an incremental run decides per field
  in staging instead, so it gets nothing from here;
* **a nanowell well whose output was made under other anchors than the ones set now is never finished**
  (``util.nanowell_anchors.wells_with_unused_anchors``) — an anchor set by hand since, moved, or cleared — as the
  local run forces the same wells (``pipeline.nanowell_task.force_wells_with_new_anchors``);
* **a field-mode well is finished only when its CSV holds every field and timepoint its input holds now**
  (``_field_coverage``), so a well whose archive gained fields or timepoints since is sent;
* **a nanowell well is finished only when its tables cover every timepoint its archive holds** — each with a
  verdict in its grid record (``pipeline.completeness.nanowell_coverage``). Reached is enough: an ``unaddressed``
  or ``no_lattice`` timepoint is the run's verdict on those images, which sending the well alone cannot change
  (an anchor set since can, and is the line above),
  and alone it loses the plate the end-of-run re-anchoring fits from; only Force, re-running the plate, can. A remote nanowell run cannot add a well's
  missing timepoints to its earlier tables (the host never has them), so a well short of any — left part way by a
  run that stopped, or given new timepoints since — is not finished: it is sent whole and analysed again in full,
  and the runner forces it (``nanowell_forced``) so an earlier attempt's output on the host cannot stand in for it;
* **a nanowell well read against another empty reference than the one saved here now is never finished**
  (``pipeline.nanowell_task.confluence_reference_current``), and **when the reference well itself is to be sent, no
  well is**: the host measures it first and every well's confluence is then read against what it measures, which a
  well left out here was not;
* **an empty-well blank is never left out**: it is the input the correction of every other well is built from,
  which staging never drops either. A plate whose only unfinished archive is its finished blank ends before upload
  (``PipelineRunner._nothing_left_to_upload``).

Anything that cannot be decided — an argv that does not parse — answers "nothing is finished": the cost of a wrong
"no" is a recomputed well, the cost of a wrong "yes" is a stale one reported as current.
"""

from __future__ import annotations

import dataclasses
import zipfile
from collections.abc import Iterable, Sequence
from pathlib import Path

from util.well_token import canonical_well_label


def tracking_skip_note(n: int, tracked: bool) -> str:
    """What a tracked run says of the *n* wells it will not send: they are finished here, so the pipeline never runs
    them and the tracking step, which follows a well's analysis, never sees them. ``""`` when there is nothing to say:
    no such well, or a run that does not track."""
    if n < 1 or not tracked:
        return ""
    return (f"[remote] Tracking: these {n} well(s) are already analysed and will not be tracked. To track them, "
            f"choose Redo it under If a well already has output, or name them under Force these wells.")


def untracked_finished_wells(output_dir: Path, finished: Iterable[str], pipeline_argv: Sequence[str]) -> list[str]:
    """The *finished* wells a tracked run will leave untracked: in the run's scope (the wells ``--only_wells`` names,
    or every well without it) and with no usable tracks in ``<output_dir>/tracks/``
    (``pipeline.tracking_launch.wells_without_tracks``, which says what counts).

    A finished well that already has its tracks was tracked by an earlier run and is not "not tracked"; one outside
    ``--only_wells`` is not part of this run at all.
    """
    from pipeline.tracking_launch import wells_without_tracks

    scope: set[str] | None = None
    argv = [str(a) for a in pipeline_argv]
    if "--only_wells" in argv:
        scope = set()
        for value in argv[argv.index("--only_wells") + 1:]:
            if value.startswith("--"):
                break
            scope.add(canonical_well_label(value) or value)
    return wells_without_tracks(output_dir, [w for w in finished if scope is None or w in scope])


def finished_here(output_dir: Path, pipeline_argv: Sequence[str], wells: Iterable[str], *,
                  extras: Sequence[str] = (), keep: Iterable[str] = (),
                  require_archive: bool = True) -> list[str]:
    """The *wells* (canonical labels, in the order given) finished in *output_dir* under the run *pipeline_argv*
    (the local argv, launcher and all) describes, with the host's *extras* appended; *keep* are never finished.

    *require_archive* says whether a finished well must also hold its non-empty ``<well>_out.zip``. It is required
    only where the run's fetch brings that archive back (the Fetcher's own rule: ``OutputFilter.FULL``, so callers
    pass ``output_filter is OutputFilter.FULL``): a CSV-only run never fetches an archive, so demanding one called
    every well it had finished unfinished and sent it to the host again. With ``False`` the output is the well's
    non-empty CSV alone; the settings record, the completion seal, the coverage and Force are judged either way."""
    from pipeline.cli_args import build_parser
    from pipeline.settings_record import well_settings_allow_reuse
    from pipeline.well_skip import _canonical_force_wells
    from pipeline.well_skip import existing_csv_for_well, output_exists_for_well

    def output_here(label: str) -> bool:
        if require_archive:
            return output_exists_for_well(output_dir, label, prefix)
        csv_path = existing_csv_for_well(output_dir, label, prefix)
        return csv_path.exists() and csv_path.stat().st_size > 0

    flags = _flags(pipeline_argv)
    try:
        args = build_parser().parse_known_args(flags)[0]
    except SystemExit:
        return []
    if args.force or args.incremental:
        return []
    key = settings_key_either_way([*flags, *(str(e) for e in extras)])
    if not key:
        return []
    page0_key = _page0_key_either_way(flags, extras) if args.z_handling else ""
    never = _canonical_force_wells(args.force_wells) | {canonical_well_label(w) or w for w in keep}
    if args.nanowell_format:
        # A well whose output was made under other anchors than the ones set now is not finished, whatever its
        # timepoints' verdicts: an anchor set since is exactly what can change them.
        from util.nanowell_anchors import wells_with_unused_anchors

        never |= set(wells_with_unused_anchors(_wells_directory(Path(args.input_dir)), output_dir))
    prefix = args.csv_prefix or "measurements"
    records = _completeness_records(output_dir)
    covered = _nanowell_coverage(output_dir, args) if args.nanowell_format else _field_coverage(output_dir, args, key)
    out = []
    for well in wells:
        label = canonical_well_label(well) or well
        if label in never or label in out:
            continue
        if (output_here(label)
                and (well_settings_allow_reuse(output_dir, label, key)
                     or (page0_key and well_settings_allow_reuse(output_dir, label, page0_key)))
                and _whole(records.get(label)) and covered(label)):
            out.append(label)
    return _read_against_the_reference(output_dir, args, wells, out) if args.nanowell_format else out


def _read_against_the_reference(output_dir: Path, args, wells: Iterable[str], finished: list[str]) -> list[str]:
    """*finished* less the nanowell wells whose confluence was read against another empty reference than the one
    saved in *output_dir* now, and empty when the reference well is among *wells* and not finished itself: the host
    measures it before any other well, so a well left out here would keep a confluence read against the reference
    as it was (review tracker M7). Unchanged when no reference is named; nothing finished when the options cannot be
    read."""
    import copy

    from pipeline import nanowell_reference as nref
    from pipeline.cli_args import nanowell_options_from_args
    from pipeline.nanowell_task import confluence_reference_current, settings_from_kwargs

    def refuse(message: str) -> None:
        raise ValueError(message)

    try:
        spec = nanowell_options_from_args(copy.copy(args), refuse)
    except (ValueError, SystemExit):
        return []
    template = {"_nanowell": spec}
    reference = nref.reference_well(settings_from_kwargs(template))
    if reference is None:
        return finished
    if reference in {canonical_well_label(w) or w for w in wells} and reference not in finished:
        return []
    return [w for w in finished if confluence_reference_current(output_dir, w, template)]


#: The one keyed option that cannot change a well's own output: it only switches the plate-level cell-gating pass
#: (``pipeline/auto_threshold_pass.py``, its only reader — ``tests/test_a_remote_rerun_skips_finished_wells.py``
#: holds that). A batched run's host is always given it (``remote_commands.batch_pipeline_argv``), and so is a
#: single-shot run that sends part of a plate, so the host's records carry it whatever the user chose; a well is
#: finished under the run's settings with it either way.
_OUTPUT_NEUTRAL_FLAG = "--no_auto_threshold"


def settings_key_either_way(flags: list[str]) -> str:
    """The settings key of *flags*, with the digests of the same run with and without ``--no_auto_threshold``
    joined as aliases (``util.settings_digest.KEY_ALIAS_SEP``), or ``""`` when either cannot be derived."""
    from pipeline.cli_args import settings_key_from_argv
    from util.settings_digest import KEY_ALIAS_SEP

    plain = [f for f in flags if f != _OUTPUT_NEUTRAL_FLAG]
    keys = [settings_key_from_argv(plain), settings_key_from_argv([*plain, _OUTPUT_NEUTRAL_FLAG])]
    return KEY_ALIAS_SEP.join(keys) if all(keys) else ""


def _page0_key_either_way(flags: list[str], extras: Sequence[str]) -> str:
    """The key of the same run with its Z flags dropped: what a build without Z handling recorded.

    A well measured then read page 0 of each stack and is kept until *Redo it* (``pipeline.well_skip.finished_output``
    keeps it on the host); a client that uploaded it would send what the host will not run. Only the whole-well
    decision takes it, as there — never the per-field coverage. ``""`` when the flags cannot be keyed.
    """
    from pipeline.zstack_record import Z_KEYS

    names = {f"--{k}" for k in Z_KEYS}
    kept: list[str] = []
    skip = False
    for flag in flags:
        if skip:
            skip = False
        elif flag in names:
            skip = True
        elif flag.split("=", 1)[0] not in names:
            kept.append(flag)
    return settings_key_either_way([*kept, *(str(e) for e in extras)])


def _completeness_records(output_dir: Path) -> dict:
    """``{well: record}`` from the sidecar's ``run_report`` block — the completeness the pipeline recorded, merged
    back after every remote fetch."""
    from pipeline.run_report import read_run_report_block

    wells = (read_run_report_block(Path(output_dir) / "pipeline_info.json") or {}).get("wells")
    return wells if isinstance(wells, dict) else {}


def _whole(record) -> bool:
    """A well with a completeness record is finished only when it says the well is whole: one wound down part way,
    or with failed groups, writes a CSV and a settings record too. No record (an older run) decides nothing."""
    from pipeline.run_report import well_is_whole

    return record is None or well_is_whole(record)


def nanowell_forced(output_dir: Path, pipeline_argv: Sequence[str], sent: Iterable[str]) -> list[str]:
    """The *sent* wells of a nanowell run that already have a per-cell CSV in *output_dir*, which it must force.

    Such a well is being sent because its output here is not finished (``finished_here``): short of a timepoint, made
    under other settings, or named in Force wells. A remote nanowell run resumes well by well
    (``analyze.run_spec._nanowell_remote_resume_by_well``) rather than incrementally, and the host's own skip asks only
    whether output exists under these settings, so an earlier attempt's partial tables in the directory this run is
    given could otherwise be kept and fetched back as current.

    Only a nanowell run. A plain run that resumes is made incremental, which never comes here. A tracked run is
    not made incremental either (``analyze.run_spec._tracked_resume_by_well``, and the runner refuses it
    beside ``--incremental``): it also resumes by whole wells, but the host's own skip needs a well's seal, which a
    part-way well lacks, so the well is analysed again without being forced. A forced well changes the argv the
    run's address is derived from, so forcing every re-sent well would cost a plain re-run the full cache hit (the
    host holding every well already) it is entitled to. ``[]`` under ``--force``."""
    from pipeline.cli_args import build_parser
    from util.csv_gz import existing_csv

    try:
        args = build_parser().parse_known_args(_flags(pipeline_argv))[0]
    except SystemExit:
        return []
    if not args.nanowell_format or args.force or args.incremental:
        return []
    prefix = args.csv_prefix or "measurements"
    return sorted({label for w in sent if (label := canonical_well_label(w) or w)
                   and existing_csv(Path(output_dir) / f"{prefix}_{label}.csv") is not None})


def argv_forcing(pipeline_argv: Sequence[str], wells: Iterable[str]) -> list[str]:
    """*pipeline_argv* with *wells* added to its ``--force_wells`` (one list, the earlier names kept first)."""
    wells = list(wells)
    if not wells:
        return list(pipeline_argv)
    out: list[str] = []
    named: list[str] = []
    it = iter(pipeline_argv)
    for arg in it:
        if arg == "--force_wells":
            for value in it:
                if str(value).startswith("--"):
                    out.append(value)
                    break
                named.append(str(value))
            continue
        out.append(arg)
    named += [w for w in wells if w not in named]
    return [*out, "--force_wells", *named]


def _nanowell_coverage(output_dir: Path, args):
    """``covered(well)`` for a nanowell run: whether the run reached every timepoint of the well's archive in
    ``--input_dir`` — its grid record holds a verdict for each (``pipeline.completeness.nanowell_coverage``, whose
    ``ok``-only count is Validate's question, not this one). Anything unreadable is not covered."""
    from pipeline.completeness import nanowell_coverage
    from util.well_token import well_archives

    out = Path(output_dir)
    archives = {canonical_well_label(p.stem): p for p in well_archives(_wells_directory(Path(args.input_dir)))}

    def covered(well: str) -> bool:
        archive = archives.get(well)
        if archive is None:
            return False
        try:
            with zipfile.ZipFile(archive) as zf:
                members = [Path(n).name for n in zf.namelist()]
        except (OSError, zipfile.BadZipFile):
            return False
        cov = nanowell_coverage(well, in_members=members, grid_path=out / "nanowells" / f"{well}_grid.json",
                                sites_path=out / "nanowells" / f"{well}.csv", has_out_zip=True,
                                schema=args.filename_schema, sep=args.filename_sep, skip_hidden=True)
        # Reached, not only ok: a timepoint the run recorded a verdict for (unaddressed, no lattice, a bad grid…) is
        # a verdict on its images under these settings, which sending the well alone cannot change — and a well
        # sent alone loses the rest of the plate the end-of-run re-anchoring fits from, so a timepoint that pass
        # had anchored came back unaddressed and replaced the better result, on every re-run. Only a timepoint
        # with no verdict at all (the run never reached it) makes the well unfinished.
        reached = {tp for tp, _status in cov.not_addressed}
        return cov.intent > 0 and all(tp in reached for _fov, tp in cov.missing)

    return covered


def _field_coverage(output_dir: Path, args, key: str):
    """``covered(well)`` for a field-mode run: whether the well's output holds every ``(fov, timepoint)`` its input
    holds now (``pipeline.completeness.coverage_for_well``, the rule Validate's ``done_keys`` and the incremental
    planner take). A field that segmented no nuclei writes no CSV rows; read from the CSV alone, every well with
    one such field looked unfinished and was uploaded and computed again on every re-run. So a well with a record
    of finished groups made under this run's settings *key* (``pipeline.done_groups``, fetched with the well) is
    covered where its CSV or that record says so, and a well without one — fetched before the record existed —
    where its CSV or its output archive or folder holds the field's images, as before. A well whose archive gained a field or a timepoint since — a re-export, a Concatenate in place — is not
    finished, and is sent. A well whose input cannot be listed per well (loose images at the input's top level) is
    decided by the other checks alone, as before; images replaced under the same names are not seen here, as a
    local run does not see them either."""
    from pipeline.completeness import coverage_for_well
    from pipeline.done_groups import read_done_record
    from pipeline.incremental_keys import read_done_fov_keys
    from pipeline.well_skip import out_folder_path, out_zip_path
    from util.csv_gz import existing_csv
    from util.well_token import well_archives

    out = Path(output_dir)
    where = _wells_directory(Path(args.input_dir))
    archives = {canonical_well_label(p.stem): p for p in well_archives(where)}
    prefix = args.csv_prefix or "measurements"
    schema, sep = args.filename_schema, args.filename_sep
    fields = schema.split(":") if isinstance(schema, str) else list(schema)

    def members_of(well: str):
        archive = archives.get(well)
        if archive is not None:
            try:
                with zipfile.ZipFile(archive) as zf:
                    return [Path(n).name for n in zf.namelist()], True
            except (OSError, zipfile.BadZipFile):
                return None, True
        folder = where / well
        if folder.is_dir():
            return [p.name for p in folder.iterdir() if p.is_file()], True
        return None, False

    def covered(well: str) -> bool:
        members, listable = members_of(well)
        if not listable:
            return True
        if members is None:
            return False
        csv = existing_csv(out / f"{prefix}_{well}.csv")
        keys = read_done_fov_keys(csv) if csv is not None else set()
        out_zip, out_folder = out_zip_path(out, well), out_folder_path(out, well)
        cov = coverage_for_well(well, in_members=members, csv_keys=keys, csv_state="ok",
                                out_zip=out_zip if out_zip.exists() else None,
                                out_folder=out_folder if out_folder.is_dir() else None, schema=schema, sep=sep, fov_field_present="fov" in fields,
                                skip_hidden=True, done_record=read_done_record(out, well, key))
        return cov.intent > 0 and not cov.missing

    return covered


def _wells_directory(input_dir: Path) -> Path:
    """Where a plate's well archives (or per-well folders) are: ``<input>/in`` when that exists, else the input."""
    return input_dir / "in" if (input_dir / "in").is_dir() else input_dir


def well_of_csv(name: str, csv_prefix: str = "measurements") -> str | None:
    """The canonical well a per-cell CSV file name (``<csv_prefix>_<well>.csv`` or ``.csv.gz``) belongs to, or ``None``
    for any other file: another prefix's CSV, a dot-file sidecar, a ``.part`` half, a name that parses to no well.

    Built on ``util.csv_gz.is_csv_name`` / ``csv_stem``, the same two calls ``pipeline.completeness.wells_with_output``
    uses for its CSV branch, with the same case rule: the prefix is matched exactly (``Measurements_A1.csv`` is not
    ``measurements``'s), the ``.csv`` / ``.csv.gz`` suffix without regard to case (``measurements_A1.CSV`` is).

    **The** definition of "this is the run's CSV for that well", for the listings and for the local checks that read
    them: a ``*_<well>.csv*`` glob answered it for any prefix at all, so a run with a custom prefix counted (and pulled)
    another run's files that happened to end in the same well."""
    from util.csv_gz import csv_stem, is_csv_name

    head = f"{csv_prefix}_"
    if not name.startswith(head) or not is_csv_name(name):
        return None
    return canonical_well_label(csv_stem(name)[len(head):])


def csv_prefix_from_argv(pipeline_argv: Sequence[str]) -> str:
    """The ``--csv_prefix`` a run's argv names; the pipeline's default when it names none."""
    from services.remote_run_id import _parse_argv_flags

    return _parse_argv_flags(pipeline_argv, multi=set(), single={"--csv_prefix"}).get("--csv_prefix") or "measurements"


def wells_with_csvs(output_dir: Path, csv_prefix: str = "measurements") -> list[str]:
    """Every well with a per-cell CSV (plain or gzipped) in *output_dir*, as canonical labels, sorted."""
    return sorted({w for path in Path(output_dir).glob(f"{csv_prefix}_*.csv*") if (w := well_of_csv(path.name, csv_prefix))})


def drop_finished(zipped, finished: Iterable[str]):
    """*zipped* (``ZippedInput``) without the archives of *finished* wells, which join its ``up_to_date_wells`` —
    the runner marks those complete on the plate and says so in the log."""
    finished = set(finished)
    if not finished:
        return zipped
    kept = tuple(p for p in zipped.well_zips if (canonical_well_label(Path(p).stem) or Path(p).stem) not in finished)
    dropped = [w for w in sorted(finished) if w not in zipped.up_to_date_wells]
    return dataclasses.replace(zipped, well_zips=kept, up_to_date_wells=(*zipped.up_to_date_wells, *dropped))


def _flags(pipeline_argv: Sequence[str]) -> list[str]:
    """*pipeline_argv* from its first flag (the interpreter and script, or a bundle's sentinel, dropped), with the
    two path flags the parser requires supplied when absent, so an argv that names them elsewhere still parses rather than
    quietly sending every well again. Neither path is in the settings key (``util.settings_digest.NOT_KEYED_ON``), but the key is
    derived from what ``--input_dir`` holds (its acquisition record, and for a volume run its first archive), so a placeholder
    would read the working directory: every argv this module is given names ``--input_dir``, and the placeholder is a fallback
    for parsing only."""
    flags: list[str] = []
    for n, arg in enumerate(pipeline_argv):
        if str(arg).startswith("--") and str(arg) != "--run-pipeline":
            flags = [str(a) for a in pipeline_argv[n:]]
            break
    for required in ("--input_dir", "--output_dir"):
        if not any(f == required or f.startswith(required + "=") for f in flags):
            flags = [required, ".", *flags]
    return flags


# ── finished on the remote ──────────────────────────────────────────────────

@dataclasses.dataclass(frozen=True)
class RemoteOutputs:
    """What one remote output directory holds, per well, as the one listing every remote reader asks.

    *with_output* are the wells with a ``<well>_out.zip``, *sealed* those with a completion seal
    (``pipeline.run_report.COMPLETE_DIRNAME``). Whether a well is **finished** is
    ``pipeline.run_report.finished_wells`` of the two — the definition the host's own skip uses too.
    """

    with_output: frozenset[str] = frozenset()
    sealed: frozenset[str] = frozenset()
    #: ``{well: build}`` from each seal (``pipeline.run_report.this_build``; ``""`` for a seal from before builds were
    #: recorded), so a reuse across builds can be named (``run_report.cross_build_note``).
    builds: dict = dataclasses.field(default_factory=dict, compare=False)

    @property
    def finished(self) -> frozenset[str]:
        from pipeline.run_report import finished_wells

        return finished_wells(self.with_output, self.sealed)

    @property
    def part_way(self) -> frozenset[str]:
        """Wells with output and no seal: left part way, failed some groups, or written by a build before seals."""
        return self.with_output - self.finished


#: The last line of a listing that ran to its end; without it the listing is unknown, not empty.
_LISTED = "AW_LISTED"


def list_remote_outputs(cache, remote_dir: str) -> RemoteOutputs | None:
    """List *remote_dir*'s ``<well>_out.zip`` files and completion seals in one ssh; ``None`` when that failed.

    ``None`` is "unknown" and every caller reads it as "nothing finished" (:func:`finished_on_remote`). A listing
    that failed used to come back as an empty set, the same answer as "the remote holds nothing" — fine for a
    question whose wrong "no" costs a recompute, wrong for every caller that acts on the answer. A directory that
    does not exist is a real, known answer: nothing.
    """
    from pipeline.run_report import COMPLETE_DIRNAME, well_of_out_zip, well_of_seal
    from services.remote_transport import _remote_quote

    where = _remote_quote(remote_dir)
    script = (f"if [ ! -d {where} ]; then echo {_LISTED}; exit 0; fi\n"
              f"cd {where} || exit 3\n"
              "for f in ./*_out.zip; do [ -f \"$f\" ] && echo \"O ${f#./}\"; done\n"
              f"for f in ./{COMPLETE_DIRNAME}/*.json; do [ -f \"$f\" ] && echo \"S ${{f##*/}} "
              "$(sed -n 's/.*\"build\": *\"\\([^\"]*\\)\".*/\\1/p' \"$f\" | head -n 1)\"; done\n"
              f"echo {_LISTED}\n")
    try:
        result = cache._ssh_script(script, check=False)
    except OSError:
        return None
    lines = (getattr(result, "stdout", "") or "").splitlines() if result is not None else []
    if result is None or getattr(result, "returncode", 1) != 0 or not lines or lines[-1].strip() != _LISTED:
        return None
    with_output = {w for ln in lines if ln.startswith("O ") and (w := well_of_out_zip(ln[2:].strip()))}
    builds = {w: build.strip() for ln in lines if ln.startswith("S ")
              for name, _, build in [ln[2:].strip().partition(" ")] if (w := well_of_seal(name))}
    return RemoteOutputs(frozenset(with_output), frozenset(builds), builds)


def finished_on_remote(listing: RemoteOutputs | None) -> frozenset[str]:
    """The wells a remote listing says are finished; none when the listing is unknown."""
    return listing.finished if listing is not None else frozenset()


#: What a well's settings marker says when the one its fetched output came with could not be brought back: a digest
#: no settings key contains, so the well is never reused on the strength of a marker from an earlier computation.
UNKNOWN_SETTINGS = "unknown-fetch-failed"


#: How long a bookkeeping pull made after a Stop may take: these files are a few hundred bytes, so a host that answers
#: at all answers well inside it.
_AFTER_STOP_PULL_TIMEOUT_S = 15.0


def pull_again_after_a_stop(pull):
    """*pull* (``remote_transport.pull_small_file``) for the settings marker and finished-groups record of a well whose
    output is already here, repeating a pull the Stop cut once without the Stop.

    ``pull_small_file`` gives up when its *stop_event* is set. A Stop that lands between a well's output arriving and its
    marker being pulled would then leave the well here with the sentinel :data:`UNKNOWN_SETTINGS` (``pull_settings_marker``)
    and its remote copy deleted, and the incremental resume refuses the well: "cannot add to A01: it was measured with
    other settings". A Stop is meant to cut the large transfers, not to strand a finished well, so the cut pull is made
    again with no stop event, bounded by :data:`_AFTER_STOP_PULL_TIMEOUT_S`. A pull that fails on its own is not
    repeated: it is the unknown-settings case the sentinel is for."""
    def pull_bookkeeping_file(host, remote_path, dest, *, stop_event=None, **kwargs) -> bool:
        ok = pull(host, remote_path, dest, stop_event=stop_event, **kwargs)
        if not ok and stop_event is not None and stop_event.is_set():
            kwargs["timeout"] = min(float(kwargs.get("timeout", _AFTER_STOP_PULL_TIMEOUT_S)), _AFTER_STOP_PULL_TIMEOUT_S)
            ok = pull(host, remote_path, dest, stop_event=None, **kwargs)
        return ok
    return pull_bookkeeping_file


def pull_settings_marker(pull, host, remote_path: str, dest: Path, *, merging: bool = False, **kwargs) -> bool:
    """Bring a well's ``.aw_settings`` marker back beside its freshly fetched output with *pull*
    (``remote_transport.pull_small_file``, passed in by the caller so a test's stand-in for it is the one used).

    A pull that fails leaves the destination as it was — the marker of whatever computation produced the well's
    *previous* output here — and a missing one reads as "made before the record existed", which is reused. Either
    way the new output would be judged by settings it was not made under, and ``finished_here`` would then skip it
    as current for those. So a failed pull writes :data:`UNKNOWN_SETTINGS` instead: the well is recomputed by the
    next run that asks, never mistaken for one made under its settings.

    *merging* says the fetched rows were added to rows already here. The host saw only its own and names
    ``settings_record.FRAMES_RULE`` for them, so that is kept only when the local record named it too. Otherwise the
    host's record is pulled beside *dest* and put in place without the rule: installed first and corrected after, a
    full disk or a killed process between the two would leave the rule named for good."""
    import json
    import os

    from pipeline.settings_record import FRAMES_RULE_KEY, names_frames_rule
    from util.aw_safe import swallow
    from util.json_write import write_json_atomic

    if merging and not names_frames_rule(dest):
        staged = dest.with_name(f".{dest.name}.fetched")
        installed = False
        with swallow(f"installing the settings record fetched for {dest.stem}"):
            if pull(host, remote_path, staged, **kwargs):
                if names_frames_rule(staged):
                    record = json.loads(staged.read_text(encoding="utf-8"))
                    del record[FRAMES_RULE_KEY]
                    write_json_atomic(dest, record)
                else:
                    os.replace(staged, dest)
                installed = True
        with swallow(f"removing {staged}"):
            staged.unlink(missing_ok=True)
        if installed:
            return True
    elif pull(host, remote_path, dest, **kwargs):
        return True
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(dest, {"well": dest.stem, "digest": UNKNOWN_SETTINGS})
    except OSError:
        dest.unlink(missing_ok=True)
    return False


def pull_done_record(pull, host, remote_output_dir: str, local_output_dir: Path, well: str, *,
                     incremental: bool, **kwargs) -> bool:
    """Bring a well's record of finished FOV-groups (``pipeline.done_groups``, ``.aw_done/<well>.json``) back
    beside its freshly fetched output with *pull*; whether the well has one here afterwards.

    It is what says a field that held no cells was measured, and that a field whose images came back without
    rows was not: without it the fetched well is read by the rule for wells written before the record existed,
    where image members count as done.

    * A whole fetched well's record replaces the local one. When the pull fails (a nanowell well writes none), the
      local record is removed: it described the output this fetch just replaced.
    * An *incremental* fetch merges, as the CSV and the archive are merged: the host was sent only the new fields,
      so its record names only those (``done_groups.merge_fetched_done_record``). A failed pull leaves the local
      record as it was — still true of the earlier fields.

    Best-effort and quiet, like the settings marker: a record that cannot be installed leaves the earlier rule.
    """
    from pipeline.done_groups import DONE_DIRNAME, merge_fetched_done_record
    from util.aw_safe import swallow

    dest = Path(local_output_dir) / DONE_DIRNAME / f"{well}.json"
    staged = dest.with_name(f".{dest.name}.fetched")
    have = False
    with swallow(f"bringing back the record of finished FOV-groups for {well}"):
        if pull(host, f"{remote_output_dir}/{DONE_DIRNAME}/{well}.json", staged, **kwargs):
            have = merge_fetched_done_record(staged, dest, incremental=incremental)
        elif incremental:
            have = dest.exists()
        else:
            dest.unlink(missing_ok=True)
    with swallow(f"removing the staged record of finished FOV-groups for {well}"):
        staged.unlink(missing_ok=True)
    return have

