"""Which configuration produced each well's output, recorded beside it.

Built on `pipeline/run_report.py`'s shape and for its reason — one small file
per well, written atomically and never appended to, so the worker pool records
without a lock. Unlike that module's directory, this one is **not** cleared at
the end of a run: it is read by the *next* run, which is the whole point.

`util.settings_digest` decides what goes into the string; this decides where it
lives and answers "may this well be reused". The two are separate because the
pipeline and the Analyze pane both need the first, and only the pipeline writes
the second.
"""
from __future__ import annotations

import json
from pathlib import Path

from util.aw_safe import swallow
from util.json_write import write_json_atomic
from util.settings_digest import (
    difference_phrases, primary_settings_key, settings_difference, settings_key_aliases, settings_key_for, settings_match,
)

#: Beside `.aw_run_report/` and `.aw_journal/`, dot-prefixed for the same
#: reason: every dataset scan in the app skips a name starting with a dot, so
#: this cannot be mistaken for a well.
SETTINGS_DIRNAME = ".aw_settings"

#: The record's field naming the rule by which the frames segmentation reads were made, and this version's rule: they are
#: flat-fielded in combined empty-well mode too, wherever there is a field to use (the exceptions are the quality record's
#: ``uncorrected``). A record without it may describe rows an earlier version segmented from raw frames in that mode. It
#: is no part of the digest and nothing decides reuse by it.
FRAMES_RULE_KEY = "segmentation_frames_rule"
FRAMES_RULE = "flatfielded_in_combined_mode"


def _dir(output_dir: Path | str) -> Path:
    return Path(output_dir) / SETTINGS_DIRNAME


def names_frames_rule(path: Path) -> bool:
    """Whether the settings record at *path* says all its well's rows were made by :data:`FRAMES_RULE`."""
    try:
        return json.loads(path.read_text(encoding="utf-8")).get(FRAMES_RULE_KEY) == FRAMES_RULE
    except (OSError, ValueError, AttributeError):
        return False


def wrote_whole_well(csv_path: Path, records, *, incremental: bool) -> bool:
    """Whether a finished well task replaced all of the well's output. One that measured no cell (no *records*) leaves an
    earlier CSV where it was."""
    from util.csv_gz import existing_csv

    return not incremental and (bool(records) or existing_csv(csv_path) is None)


def record_well_settings(output_dir: Path | str, well_label: str,
                         digest: str, *, whole: bool = False) -> Path | None:
    """Record that *well_label*'s current output was produced under *digest*.

    **Call this past every short circuit, and after both artefacts are on
    disk.** The marker's whole meaning is "these settings produced what is
    beside it", so a well that computed nothing must not get one. Two paths
    return from a worker task without doing any work — the incremental branch
    that logs "up to date (no new FOVs)", and a well whose input holds no image
    groups — and neither is distinguishable from a well that ran and found no
    cells by looking at what it returned. Stamped from the parent's result
    loop, both were credited: a grandfathered well, skipped under new settings
    precisely because nothing recorded what produced it, then carried a record
    asserting those settings did. That spends the grandfathering escape hatch
    on a false claim rather than an honest unknown, and a later run under the
    original settings recomputes a well that was already correct.

    *whole* says this run wrote all of the well's output (:func:`wrote_whole_well`); the record then names
    :data:`FRAMES_RULE`. A run that added to the well leaves that as the record had it.

    Best-effort: a well whose marker cannot be written is still a well whose
    output is on disk, and the next run simply treats it as unknown — which
    grandfathers it, exactly as a well written before this existed.
    """
    # Only the current digest is recorded; the earlier builds' ones a settings key also carries are accepted
    # when read back, never written (`util.settings_digest.settings_key_for`).
    digest = primary_settings_key(digest)
    if not digest:
        return None
    path = None
    with swallow(f"recording the settings digest for {well_label}"):
        d = _dir(output_dir)
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{well_label}.json"
        rule = {FRAMES_RULE_KEY: FRAMES_RULE} if whole or names_frames_rule(path) else {}
        write_json_atomic(
            path, {"well": str(well_label), "digest": str(digest), **rule})
    return path


def recorded_well_settings(output_dir: Path | str, well_label: str) -> str:
    """The digest *well_label*'s output was produced under, or ``""``.

    ``""`` means unknown — no marker, an unreadable one, or one from before
    this record existed — and every caller must read it as "cannot tell",
    never as "matches".
    """
    out = ""
    with swallow(f"reading the settings digest for {well_label}"):
        path = _dir(output_dir) / f"{well_label}.json"
        if path.is_file():
            out = str(json.loads(path.read_text()).get("digest") or "")
    return out


def well_settings_allow_reuse(output_dir: Path | str, well_label: str,
                              current: str) -> bool:
    """Whether *well_label*'s existing output may stand for a *current* run.

    The grandfathering rule lives in :func:`util.settings_digest.settings_match`
    so that this module and any other caller cannot come to disagree about what
    an unknown digest means.
    """
    return settings_match(recorded_well_settings(output_dir, well_label),
                          current)


#: The refusal of an incremental run that would add rows measured now beside rows measured with other settings.
#: ``{wells}`` is a list of wells (:func:`_wells_phrase`), ``{it_they}`` is "it was" or "they were", ``{it_them}`` is
#: "it" or "them", and ``{what}`` is one of the two sentences :func:`mixed_incremental_refusal` chooses between.
MIXED_INCREMENTAL_REFUSAL = (
    "Fill in what's missing cannot add to {wells}: {it_they} measured with other settings, and the rows this run "
    "adds would sit beside rows measured the earlier way. {what} Name {it_them} under Force these wells "
    "(--force_wells) to measure {it_them} again in full, or choose Redo it under If a well already has output "
    "(--force).")

#: The same refusal for a remote run the app made incremental itself, by downloading wells an earlier attempt
#: finished on the host: the user did not choose Fill in what's missing, so the sentence says what the run is.
MIXED_RECOVERED_REFUSAL = (
    "This run is finishing one that stopped, and adds to the plate rather than replacing it; {wells} here "
    "{was_were} measured with other settings, and the rows this run adds would sit beside rows measured the earlier "
    "way. {what} Name {it_them} under Force these wells (--force_wells) to measure {it_them} again in full, or "
    "choose Redo it under If a well already has output (--force).")

_NOT_RECORDED = "This folder does not record what they were measured with."


def _wells_phrase(wells: list[str]) -> str:
    """Up to twelve wells, then ``and N more``."""
    shown = ", ".join(wells[:12])
    return shown + (f" and {len(wells) - 12} more" if len(wells) > 12 else "")


def mixed_incremental_wells(prior_dir: Path | str, output_dir: Path | str, wells, current_key: str, *,
                            csv_prefix: str, also_accepted: str = "") -> list[str]:
    """The *wells* (in the order given) that hold output an incremental run under *current_key* must not add to.

    A well is listed when it has prior output (its per-cell CSV, plain or gzip, in *prior_dir* or *output_dir*, or its
    ``<well>_out.zip`` in *output_dir*) and a recorded digest, in *prior_dir* or in *output_dir*, that
    :func:`util.settings_digest.settings_match` rejects against *current_key* and, when given, against
    *also_accepted*. A well with no record is accepted — the grandfathering of ``settings_match``, unchanged: output
    from before the record existed is not refused. A well with a record and no output is not listed: there is
    nothing for new rows to sit beside.
    """
    from util.csv_gz import existing_csv

    dirs = [Path(prior_dir)] + ([Path(output_dir)] if Path(output_dir) != Path(prior_dir) else [])
    out = []
    for well in wells:
        has_output = (any(existing_csv(d / f"{csv_prefix}_{well}.csv") is not None for d in dirs)
                      or (Path(output_dir) / f"{well}_out.zip").is_file())
        if not has_output:
            continue
        for d in dirs:
            recorded = recorded_well_settings(d, well)
            if recorded and not settings_match(recorded, current_key) and not (
                    also_accepted and settings_match(recorded, also_accepted)):
                out.append(well)
                break
    return out


def mixed_incremental_refusal(wells: list[str], *, prior_opts: dict | None, current_opts: dict,
                              recorded: set[str], recovered: bool = False) -> str:
    """The sentence refusing an incremental run that would mix *wells*' rows.

    It names what differs (:func:`util.settings_digest.settings_difference`) only when *prior_opts* — the sidecar's
    options — describe the run that measured the wells: ``settings_key_for(prior_opts)`` accepts every digest in
    *recorded*. Otherwise it says the folder does not record what they were measured with, never a guess.
    """
    what = _NOT_RECORDED
    if isinstance(prior_opts, dict):
        accepted = set(settings_key_aliases(settings_key_for(prior_opts)))
        if recorded and recorded <= accepted:
            differs = settings_difference(prior_opts, current_opts)
            if differs:
                what = "What differs: " + ", ".join(difference_phrases(differs, prior_opts, current_opts)) + "."
    plural = len(wells) > 1
    return (MIXED_RECOVERED_REFUSAL if recovered else MIXED_INCREMENTAL_REFUSAL).format(
        wells=_wells_phrase(wells), it_they="they were" if plural else "it was", was_were="were" if plural else "was",
        it_them="them" if plural else "it", what=what)


def input_holds_no_stack(input_dir: Path) -> bool:
    """Whether every channel probed in the first well archive in *input_dir* holds one plane
    (:func:`pipeline.zstack_record.probe_first_member`: one image per channel).

    The question the page-0 rule asks, shared by the local refusal and the remote client's so both answer it the same
    way: an input with no well archive is not one that holds no stack, and neither is one whose deepest channel holds more
    than one plane, nor one with a channel that could not be read (it may be the stack).
    """
    from pipeline.input_layout import find_well_zips
    from pipeline.zstack_record import probe_first_member

    first = next(iter(find_well_zips(Path(input_dir))), None)
    if first is None:
        return False
    probed = probe_first_member(first[1])
    return probed.depth == 1 and not probed.unread


def _page0_key_when_nothing_differs(options: dict, input_dir: Path) -> str:
    """The key of the same run with the Z options unset, when the plate holds no stack — else ``""``.

    A well measured before Z handling existed was measured at page 0 of each member. On an input whose probed channels
    each hold one plane every handling reads the same pixels, so an incremental run may add to that well; with stacks it
    may not, and the refusal stands (the rows it added would be projections beside plane-0 rows).
    """
    if not options.get("z_handling"):
        return ""
    from pipeline.zstack_record import page0_settings_key

    return page0_settings_key(options) if input_holds_no_stack(input_dir) else ""


def refuse_mixed_incremental(args, input_dir: Path, output_dir: Path, error) -> None:
    """Call *error* (the parser's, so the run exits 2) when an incremental run would add to a mixed well.

    Does nothing unless ``args.incremental`` and not ``args.force``. Wells named under ``--force_wells`` are measured
    whole, which is the remedy, so they are never refused. Called by ``process_microscopy.main`` after the options are
    normalised (the key is taken from the same namespace the wells are given) and **before the sidecar is written**:
    a refused run must leave the folder as it found it, and the sidecar rewrite drops what describes the earlier run.
    """
    if not args.incremental or args.force:
        return
    from pipeline.input_layout import find_well_zips
    from pipeline.well_skip import _canonical_force_wells, select_only_wells

    options = vars(args)
    key = settings_key_for(options)
    wells = [w for w, _p in find_well_zips(Path(input_dir))]
    wells = [w for w, _p in select_only_wells([(w, None) for w in wells], args.only_wells)[0]]
    forced = _canonical_force_wells(args.force_wells)
    wells = [w for w in wells if w not in forced]
    prior_dir = Path(args.incremental_prior_dir) if args.incremental_prior_dir else Path(output_dir)
    mixed = mixed_incremental_wells(prior_dir, output_dir, wells, key, csv_prefix=args.csv_prefix,
                                    also_accepted=_page0_key_when_nothing_differs(options, input_dir))
    if not mixed:
        return
    prior_opts = None
    with swallow("reading the earlier run's options from pipeline_info.json"):
        prior_opts = json.loads((Path(output_dir) / "pipeline_info.json").read_text()).get("execution_options")
    recorded = {recorded_well_settings(d, w) for w in mixed for d in {prior_dir, Path(output_dir)}}
    error(mixed_incremental_refusal(mixed, prior_opts=prior_opts, current_opts=options,
                                    recorded={r for r in recorded if r}))
