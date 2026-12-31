"""One well's field-quality record on disk, and the block it is collected into.

Split out of :mod:`pipeline.field_quality` — which re-exports every name here,
so no call site moved — because **this half must not drag numpy and scipy into
the remote client**. ``services/remote_runner.py`` merges this block across a
fetch, and a guard
(``tests/test_incremental_keys_shared.py::test_remote_runner_stays_imaging_stack_free``)
walks that module's import graph and fails if the imaging stack appears in it:
the remote client runs on the user's own machine and is sent to hosts where
the pipeline's dependencies are not installed.

The split falls where the subject changes anyway. Beside this,
``field_quality`` measures pixels; here nothing is measured at all. This is
bookkeeping — one small JSON per well, written atomically as the well
finishes, collected by the orchestrator into a named block inside
``pipeline_info.json``, then removed. Process-safe by construction (one file
per well, never appended to), so it works identically for the local worker
pool, folder mode and remote runs.

Deliberately **not** folded into ``run_report``. Coverage accounting and
quality measurement answer different questions; ``run_report``'s payload is
already merged across a remote fetch by a function with its own semantics; and
a reader asking "was this well complete?" should not have to step over six
float metrics per field to find out.

Stdlib only.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from pipeline import correction_shortfall
from pipeline.plate_sources import plate_sources, source_finder, timepoint_key, well_key
from pipeline.run_report import merge_into_pipeline_info
from util.aw_safe import swallowed
from util.json_write import write_json_atomic

#: The per-cell focus column's name, as it appears in every well CSV.
#:
#: Here rather than beside the estimator that fills it, because this is the
#: half of the subsystem that does not measure anything: Review's data layer
#: and the Analyze form's argument parser both need the *name* and neither
#: should pull numpy and scipy in to get it. ``pipeline.field_quality``
#: re-exports it, so the pipeline's own call sites are unchanged.
#:
#: Prefixed like the other always-on per-cell quality columns
#: (``qc_region_area``) rather than like a shape feature, because it is a
#: property of the *imaging* rather than of the cell.
FOCUS_COLUMN = "qc_edge_focus"

#: The field record's key for the plane a ``--z_handling best_focus`` run measured on (0-based, an acquisition index,
#: never renumbered after a stride or a range). Spelled here once: the run writes it (``pipeline.zstack_load``'s
#: ``GroupLoader.planes_record``), and the focus-edge flag and Review's plane chip read it through
#: :func:`recorded_focus_plane`.
FOCUS_PLANE_KEY = "best_focus_plane_index"

#: The largest value the estimator can return, for anything.
#:
#: ``edge_focus`` is the reciprocal of a transition width measured on a profile
#: binned at one pixel, so the width has a floor and the score has a ceiling.
#: **Measured** rather than derived: a noiseless hard-edged disc reads
#: ``0.8333`` — one over 1.2 px — and it reads that at radius 6, 10, 16 and 24
#: alike, because the floor comes from the binning rather than from the object.
#: Reproduce with ``edge_focus`` on a filled circle over a zero background.
#:
#: Here, beside the column name, for the same reason that is here: the Analyze
#: form validates a user's threshold against it and must not import numpy and
#: scipy to do so.
#:
#: It is a real bound on a user's cut, not decoration. The field that takes
#: that cut was bounded at ``2.0`` — a rationale written for the Laplacian
#: estimator that has since been deleted — which let a user type a number no
#: image can reach and get a plate with every cell excluded and nothing said.
#: For scale, a sharp plate measured here sits at 0.417–0.448.
FOCUS_SCORE_CEILING = 1.0 / 1.2


#: Hidden so it never looks like dataset output; removed once collected.
FIELD_QUALITY_DIRNAME = ".aw_field_quality"

#: The key the collected block takes inside ``pipeline_info.json``.
FIELD_QUALITY_BLOCK = "field_quality"


def _quality_dir(output_dir) -> Path:
    return Path(output_dir) / FIELD_QUALITY_DIRNAME


def merge_well_records(prior: dict, new: dict) -> dict:
    """One well's record after an incremental run added fields to it.

    An incremental run measures only the FOV-groups it was given — the ones a
    suspended or failed run left missing — so its record covers those alone.
    Written over the well's earlier record, the fields measured before were
    lost and ``measured_of`` became the split's size, so a well scored on part
    of its fields stopped being flagged partial. Fields are keyed by
    ``(fov, timepoint)``; a newly measured field replaces an earlier one with
    the same key, and ``measured_of`` is the largest either side knew of.
    """
    def _key(field: dict) -> tuple[str, str]:
        return (str(field.get("fov", "")), str(field.get("timepoint", "")))

    merged = {_key(f): f for f in (prior.get("fields") or []) if isinstance(f, dict)}
    merged.update({_key(f): f for f in (new.get("fields") or []) if isinstance(f, dict)})
    fields = list(merged.values())
    totals = [int(t) for t in (prior.get("measured_of"), new.get("measured_of"))
              if t is not None]
    return {
        "well": new.get("well", prior.get("well")),
        "fields": fields,
        "measured": len(fields),
        "measured_of": max(totals + [len(fields)]) if totals else None,
    }


def write_well_field_quality(output_dir, well_label: str, *, fields: list[dict],
                             measured_of: int | None = None) -> Path | None:
    """Record one well's per-field metrics. Best-effort: never fails the run.

    *fields* is one mapping per FOV-group measured, each carrying whatever
    addresses it (``fov``, ``timepoint``) plus the metric values.

    ``measured_of`` is how many FOV-groups the well *has*, against
    ``len(fields)`` measured. **The gap is the whole of what a resumed or
    incremental run must not hide.** ``_process_or_resume`` returns cached
    records without calling ``process_image_group`` at all, and
    ``well_skip.incremental_for_well`` skips whole wells, so a block covering
    only what was re-processed is a biased subset — and scored as though it
    covered the plate, every field's robust z is wrong with nothing in the
    artifact saying so.
    """
    payload = {
        "well": str(well_label),
        "fields": list(fields),
        "measured": len(fields),
        "measured_of": (None if measured_of is None else int(measured_of)),
    }
    try:
        d = _quality_dir(output_dir)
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


def recorded_focus_plane(record: dict | None) -> int | None:
    """The plane a best-focus run measured the field of *record* on (0-based, an acquisition index), or ``None`` when the
    record holds none (a field of a run with another handling, or no record). The one reading of :data:`FOCUS_PLANE_KEY`: a
    boolean is not a plane, so a caller that gets ``None`` says so instead of reading page 0. Review finds the record with
    ``review.data.frame_load.find_field_record``."""
    plane = (record or {}).get(FOCUS_PLANE_KEY)
    return plane if isinstance(plane, int) and not isinstance(plane, bool) else None


def well_is_partial(record: dict) -> bool:
    """Whether a well's record covers fewer fields than the well holds."""
    total = record.get("measured_of")
    if total is None:
        return False
    return int(record.get("measured", 0)) < int(total)


def collect_field_quality(output_dir) -> dict:
    """Merge the per-well files into one block.

    ``partial_wells`` is the list a consumer needs in order to say "this plate
    was only partly measured" without re-deriving it — and it is the difference
    between a scorer that knows its sample is biased and one that does not.
    """
    d = _quality_dir(output_dir)
    wells: dict[str, dict] = {}
    if d.is_dir():
        for path in sorted(d.glob("*.json")):
            try:
                rec = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            wells[str(rec.get("well") or path.stem)] = rec
    return block_of(wells)


def block_of(wells: dict) -> dict:
    """The block for a map of per-well records, its totals derived from it.

    Derived rather than merged, so they cannot disagree with the wells they
    summarise. ``uncorrected`` (present only when there is something to say) is
    ``{kind: {channel: field frames}}`` for the corrections the run asked for and
    did not apply, a kind being one of :mod:`pipeline.correction_shortfall`'s.
    """
    uncorrected: dict[str, dict[str, int]] = {}
    for record in wells.values():
        for field in (record or {}).get("fields") or []:
            for kind, channels in (field.get(correction_shortfall.RECORD_KEY) or {}).items():
                per_channel = uncorrected.setdefault(kind, {})
                for channel in channels:
                    per_channel[channel] = per_channel.get(channel, 0) + 1
    block = {
        "wells": wells,
        "partial_wells": sorted(w for w, r in wells.items() if well_is_partial(r)),
        "measured": sum(int((r or {}).get("measured", 0)) for r in wells.values()),
        "measured_of": sum(int((r or {}).get("measured_of") or 0)
                           for r in wells.values()) or None,
    }
    if uncorrected:
        block["uncorrected"] = uncorrected
    return block


def merge_wells(prior_wells: dict, new_wells: dict | None, *,
                incremental: bool) -> dict:
    """*prior_wells* with *new_wells* laid over them.

    A new record replaces the prior one for its well, except on an
    *incremental* run, whose record covers only the fields it re-measured and
    is therefore added to the prior one (:func:`merge_well_records`).
    """
    merged = dict(prior_wells)
    for well, record in (new_wells or {}).items():
        earlier = prior_wells.get(well)
        merged[well] = (merge_well_records(earlier, record)
                        if incremental and isinstance(earlier, dict)
                        and isinstance(record, dict) else record)
    return merged


# ── Blocks of more than one dataset, and of part of one ────────────────────

#: What a block's figures do not cover, one mapping for each sentence: ``text``, the sentence; ``of``, the folder name it
#: calls the dataset by; ``covers``, ``{well: [timepoint, …]}``, an empty list where the timepoints are not known; and
#: ``fovs``, the fields of view covered at each of them, left out where they are not known. A note is retired as what
#: it covers is measured (:func:`_with_notes`) or cut away (:func:`narrow_block`). :func:`summarize` appends the
#: sentences, and every function that rebuilds a block carries them, since :func:`block_of` derives a block from its
#: wells alone.
NOTES_KEY = "record_notes"


def _notes(block: dict | None) -> list[dict]:
    notes = block.get(NOTES_KEY) if isinstance(block, dict) else None
    if not isinstance(notes, list):
        return []
    return [n for n in notes if isinstance(n, dict) and isinstance(n.get("text"), str)
            and isinstance(n.get("covers"), dict)]


def block_notes(block: dict | None) -> list[str]:
    """The sentences of the notes *block* carries (:data:`NOTES_KEY`)."""
    return [n["text"] for n in _notes(block)]


def dataset_name(root, other=None, *infos) -> str:
    """What a note calls the dataset at *root*: its folder's name, after its parent folder's where the *other* dataset
    or one an earlier note of *infos* (sidecars) names is called the same."""
    root = Path(root)
    taken = {str(n.get("of", "")).rpartition("/")[2] for info in infos for n in _notes((info or {}).get(FIELD_QUALITY_BLOCK))}
    if other is not None:
        taken.add(Path(other).name)
    return f"{root.parent.name}/{root.name}" if root.name in taken and root.parent.name else root.name


def _fov_key(fov) -> str:
    text = str(fov).strip()
    return str(int(text)) if text.isdigit() else text


def _measured(wells: dict) -> dict:
    """``{well: {timepoint: fields of view}}`` of the wells that are measured whole and have a field."""
    out: dict = {}
    for label, record in wells.items():
        if isinstance(record, dict) and record.get("fields") and not well_is_partial(record):
            for f in record["fields"]:
                out.setdefault(well_key(label), {}).setdefault(
                    timepoint_key(f.get("timepoint", "")), set()).add(_fov_key(f.get("fov", "")))
    return out


def _with_notes(block: dict, notes, *, remeasured=()) -> dict:
    """*block* with what is still true of *notes* on it, one per sentence.

    A well's timepoint is no longer unrecorded once the block has a field for it, and for every field of view the note
    names. *remeasured* wells were measured whole. A note that covers nothing any more is dropped.
    """
    measured = _measured(block["wells"])
    whole = {well_key(label) for label in remeasured}
    left: dict[str, dict] = {}
    for note in notes:
        kept = left.get(note["text"]) or {**note, "covers": {}}
        fovs = {_fov_key(f) for f in note.get("fovs") or ()}
        for label, tps in note["covers"].items():
            if well_key(label) in whole:
                continue
            done = measured.get(well_key(label), {})
            still = [tp for tp in tps if timepoint_key(tp) not in done or not fovs <= done[timepoint_key(tp)]]
            if tps and not still:
                continue
            kept["covers"][label] = list(dict.fromkeys([*kept["covers"].get(label, []), *still]))
        if kept.get("fovs") and note.get("fovs"):
            kept["fovs"] = list(dict.fromkeys([*kept["fovs"], *note["fovs"]]))
        else:
            kept.pop("fovs", None)
        if kept["covers"]:
            left[note["text"]] = kept
    if left:
        block[NOTES_KEY] = list(left.values())
    return block


def has_per_field_entries(block: dict) -> bool:
    """Whether *block*'s totals can be rebuilt from its wells' per-field entries, so that it can be cut and added.

    False for a block that states totals its records do not account for: rebuilding it would drop what they count.
    """
    wells = block.get("wells") if isinstance(block, dict) else None
    if not isinstance(wells, dict):
        return False
    for record in wells.values():
        if not isinstance(record, dict) or not isinstance(record.get("fields"), list):
            return False
        if not all(isinstance(f, dict) for f in record["fields"]) or len(record["fields"]) != record.get("measured"):
            return False
    rebuilt = block_of(wells)
    return (rebuilt["measured"] == block.get("measured", 0)
            and rebuilt.get("uncorrected") == block.get("uncorrected"))


def _unfit_reason(block: dict) -> str:
    wells = block.get("wells")
    entries = isinstance(wells, dict) and any(isinstance(r, dict) and r.get("fields") for r in wells.values())
    return "has per-field entries that disagree with its totals" if entries else "has no per-field entries"


def _listed_uncorrected(block: dict) -> str:
    """The channels *block*'s totals name as not corrected, as a sentence, else ``""``."""
    channels = sorted({c for per_channel in (block.get("uncorrected") or {}).values() for c in per_channel})
    return f" That record listed a requested correction not applied to {', '.join(channels)}." if channels else ""


def _add_records(first: dict, second: dict) -> dict:
    """One well's record holding the fields of both. ``measured_of`` is the two totals added, a field both hold
    counted once; it is ``None`` only when neither side knew its total."""
    merged = merge_well_records(first, second)
    totals = [r.get("measured_of") for r in (first, second)]
    if any(t is not None for t in totals):
        held = [len(r["fields"]) for r in (first, second)]
        both = sum(held) - merged["measured"]
        merged["measured_of"] = max(merged["measured"], sum(
            int(t) if t is not None else n for t, n in zip(totals, held, strict=True)) - both)
    return merged


def combine_blocks(parts) -> dict | None:
    """The block of a dataset made of several, from ``(name, block, holds, fovs)`` for each of them.

    *holds* is ``{well: timepoints}`` of what the source dataset holds, *fovs* its fields of view (empty where they are
    not known). Block and *holds* must already use the labels of the combined dataset (:func:`held_part`, then
    :func:`relabel_block`). A source with no block, or with one that
    cannot be added, is named in the result's notes: its frames are unknown, not clean. ``None`` when no source has a
    block at all.
    """
    parts = list(parts)
    if not any(isinstance(block, dict) for _name, block, _holds, _fovs in parts):
        return None
    wells: dict = {}
    notes: list[dict] = []
    for name, block, holds, fovs in parts:
        about = {"of": name, "covers": holds, **({"fovs": list(fovs)} if fovs else {})}
        if not isinstance(block, dict):
            notes.append({**about, "text": (
                f"NOT RECORDED: {name} has no field-quality record, so these figures do not include its fields and "
                "nothing is known about corrections not applied to them.")})
            continue
        notes += _notes(block)
        if not has_per_field_entries(block):
            notes.append({**about, "text": (
                f"NOT RECORDED: the field-quality record of {name} {_unfit_reason(block)}, so these figures do not "
                f"include its fields.{_listed_uncorrected(block)}")})
            continue
        for well, record in block["wells"].items():
            wells[well] = record if well not in wells else _add_records(wells[well], record)
    return _with_notes(block_of(wells), notes)


def held_part(block: dict | None, holds: dict, name: str) -> dict | None:
    """*block* without the wells and timepoints its dataset, called *name*, does not hold (*holds*:
    ``{well: timepoints}``, an empty list for all). A block that cannot be cut comes back as it is, for
    :func:`combine_blocks` to name."""
    if not isinstance(block, dict) or not has_per_field_entries(block):
        return block
    tps = {well_key(w): {timepoint_key(t) for t in held} for w, held in holds.items()}
    every = set().union(*tps.values()) if tps else set()

    def keep_time(token: str) -> bool:
        return not every or token == "" or timepoint_key(token) in every

    return narrow_block(block, keep_well=lambda w: well_key(w) in tps, holds=holds, name=name,
                        keep_field=lambda f: keep_time(str(f.get("timepoint", ""))), keep_timepoint=keep_time)


def relabel_block(block: dict | None, *, well=None, timepoint=None) -> dict | None:
    """A copy of *block* under other well labels (*well*: old → new) or timepoint tokens (*timepoint*: old → new),
    its notes included."""
    if not isinstance(block, dict) or not isinstance(block.get("wells"), dict):
        return block

    def renamed(field: dict) -> dict:
        return field if timepoint is None else {**field, "timepoint": timepoint(str(field.get("timepoint", "")))}

    def relabel(label):
        return label if well is None else well(label)

    wells = {}
    for label, record in block["wells"].items():
        new = relabel(label)
        if isinstance(record, dict):
            record = {**record, "well": new}
            if isinstance(record.get("fields"), list):
                record["fields"] = [renamed(f) if isinstance(f, dict) else f for f in record["fields"]]
        wells[new] = record
    out = {**block, "wells": wells}
    if _notes(block):
        out[NOTES_KEY] = [{**n, "covers": {
            relabel(w): [t if timepoint is None else timepoint(str(t)) for t in tps]
            for w, tps in n["covers"].items()}} for n in _notes(block)]
    return out


def _cut_notes(notes: list[dict], keep_well, keep_timepoint, keep_fov) -> list[dict]:
    """*notes* without what the cut removes from what they cover."""
    cut = []
    for note in notes:
        covers = {}
        for label, tps in note["covers"].items():
            kept = tps if keep_timepoint is None else [t for t in tps if keep_timepoint(str(t))]
            if keep_well(label) and (kept or not tps):
                covers[label] = kept
        note = {**note, "covers": covers}
        if keep_fov is not None and note.get("fovs"):
            note["fovs"] = [f for f in note["fovs"] if keep_fov(f)]
            if not note["fovs"]:
                continue
        cut.append(note)
    return cut


def narrow_block(block: dict | None, *, keep_well, holds: dict, name: str, keep_field=None, keep_timepoint=None,
                 keep_fov=None, lacking=None) -> dict | None:
    """The block of the wells ``keep_well(label)`` accepts and, with *keep_field*, of the fields it accepts
    (*keep_timepoint* and *keep_fov* cut what the notes cover the same way).

    For a well measured in part, ``lacking(label, record)`` is how many of the kept fields have no entry. Where it
    cannot say and fields are removed, the well keeps the number it was missing and a note calls that an upper bound.
    A block that cannot be cut gives no figures and a note that says so of *name*, covering *holds*. ``None`` when
    nothing is left to say.
    """
    if not isinstance(block, dict):
        return None
    notes = _cut_notes(_notes(block), keep_well, keep_timepoint, keep_fov)
    held = {well_key(w): list(tps) for w, tps in holds.items()}
    wells: dict = {}
    if not has_per_field_entries(block):
        notes.append({"of": name, "covers": holds, "text": (
            f"NOT NARROWED: the field-quality record that {name} was cut from {_unfit_reason(block)}, so it could not "
            f"be cut, and no figures are held for {name}.{_listed_uncorrected(block)}")})
    else:
        for label, record in block["wells"].items():
            if not keep_well(label):
                continue
            if keep_field is not None:
                fields = [f for f in record["fields"] if keep_field(f)]
                total = record.get("measured_of")
                missing = 0 if total is None else max(int(total) - len(record["fields"]), 0)
                known = lacking(label, record) if missing and lacking is not None else None
                if known is not None:
                    missing = min(known, missing)
                if len(fields) < len(record["fields"]) or known is not None:
                    if not fields and not missing:
                        continue
                    if missing and known is None:
                        notes.append({"of": name, "covers": {label: held.get(well_key(label), [])}, "text": (
                            f"UPPER BOUND: well {label} of {name} may lack fewer fields than stated, because which "
                            "of its unmeasured fields were cut away is not known.")})
                    record = {**record, "fields": fields, "measured": len(fields),
                              "measured_of": None if total is None else len(fields) + missing}
            wells[label] = record
    out = _with_notes(block_of(wells), notes)
    return out if wells or block_notes(out) else None


def gaps_text(block: dict | None) -> str:
    """The sentences about frames not corrected and about what *block* does not cover, else ``""``."""
    if not isinstance(block, dict):
        return ""
    return _uncorrected_sentence(block) + "".join(f" {text}" for text in block_notes(block))


def shortfall_warning(block: dict | None) -> str | None:
    """:func:`summarize` of *block* when it has something a clean plate's does not, else ``None``."""
    if not isinstance(block, dict):
        return None
    if block.get("uncorrected") or block.get("partial_wells") or block_notes(block):
        return summarize(block)
    return None


def clear_field_quality(output_dir) -> None:
    """Drop the staging directory once its contents are in ``pipeline_info``."""
    d = _quality_dir(output_dir)
    try:
        for path in d.glob("*"):
            path.unlink(missing_ok=True)
        d.rmdir()
    except OSError:
        swallowed("the field-quality staging directory could not be removed")


def _end_plane_sentence(wells: dict) -> str:
    """`` 7 of 96 fields focused on an end plane.`` over the records that carry ``best_focus_edge``, else ``""``.

    The denominator is the fields that carry the key (a best-focus run's fields of a stack), not every measured field,
    so a mixed plate's single-plane fields are not counted as stacks that kept their focus.
    """
    flags = [f.get("best_focus_edge") for record in wells.values() for f in ((record or {}).get("fields") or [])
             if isinstance(f, dict) and isinstance(f.get("best_focus_edge"), bool)]
    if not flags:
        return ""
    return f" {sum(flags):,} of {len(flags):,} fields focused on an end plane."


_CORRECTION_NAMES = {correction_shortfall.FLATFIELD: "flat-field correction",
                     correction_shortfall.BACKGROUND: "background subtraction"}


_SEGMENTATION_DIFFERS = ("Cell outlines, and so cell counts, areas and every channel's per-cell values, can differ from a "
                         "corrected run")


def _shortfall_sentence(kind: str, channel: str, frames: int) -> str:
    on = f"on {frames:,} field frame(s)"
    if kind == correction_shortfall.SEGMENTATION_UNFLATFIELDED:
        return (f" SEGMENTATION INPUT: segmentation used an image of {channel} that was not flat-field corrected, {on}. "
                f"{_SEGMENTATION_DIFFERS}.")
    if kind == correction_shortfall.SEGMENTATION_INPUT:
        return (f" SEGMENTATION INPUT: segmentation used an image of {channel} that was neither background-subtracted nor "
                f"flat-field corrected, {on}. {_SEGMENTATION_DIFFERS}; region area and focus are read from that image. The "
                f"saved image of {channel} is corrected unless {channel} is also named in a NOT CORRECTED sentence.")
    return f" NOT CORRECTED: {_CORRECTION_NAMES.get(kind, kind)} was requested and not applied to {channel} {on}."


def _uncorrected_sentence(block: dict) -> str:
    """One sentence per correction and channel the run asked for and did not apply, else ``""``."""
    return "".join(_shortfall_sentence(kind, channel, frames)
                   for kind, channels in sorted((block.get("uncorrected") or {}).items())
                   for channel, frames in sorted(channels.items()))


def summarize(block: dict | None) -> str:
    """One human line about a collected block, or ``""`` when there is none.

    The single composition of "what did field quality find", so the end-of-run
    log and the Analyze tab's pre-flight strip cannot say different things
    about the same folder — the pre-flight **quotes** this rather than
    deriving its own sentence from the same numbers (CLAUDE.md §0.3: report,
    do not decide; and a second derivation is a second chance to describe
    something that did not happen).

    Empty for an absent block, because a plate nobody measured and a plate
    measured and found clean must not read alike and a blank line is how the
    caller says nothing rather than the wrong thing.

    Qt-free and ``review``-free: it counts what the block records and does not
    score anything. Scoring is :mod:`review.domain.field_quality_scores`'
    job, needs the whole plate, and is the Review side's to run.
    """
    if not isinstance(block, dict):
        return ""
    notes = "".join(f" {note}" for note in block_notes(block))
    if not block.get("wells"):
        return notes.strip()
    wells = block["wells"]
    partial = list(block.get("partial_wells") or ())
    measured = int(block.get("measured", 0))
    total = block.get("measured_of")
    if partial:
        shown = ", ".join(partial[:8]) + ("…" if len(partial) > 8 else "")
        return (
            f"FIELD QUALITY PARTIAL: {measured:,} of "
            f"{int(total or 0):,} field(s) measured across {len(wells):,} "
            f"well(s); {len(partial)} well(s) only partly measured ({shown}). "
            f"A plate-wide comparison over this block would be drawn from a "
            f"biased sample, so Review will decline to score it — re-run "
            f"those wells with --force to complete it.{_end_plane_sentence(wells)}{_uncorrected_sentence(block)}{notes}"
        )
    return (f"Field quality: {measured:,} field(s) measured across "
            f"{len(wells):,} well(s).{_end_plane_sentence(wells)}{_uncorrected_sentence(block)}{notes}")


def finalize_field_quality(output_dir, info_path, *, atomic_writer, log,
                           prior_block: dict | None = None,
                           incremental: bool = True, replaced_wells=()) -> None:
    """Fold the per-well quality files into ``pipeline_info.json``.

    Called once at the end of a run, mirroring
    :func:`pipeline.run_report.finalize_run_report` — same staging directory
    shape, same atomic merge, same best-effort posture. A run must not fail
    because it could not describe itself, and a plate with no block at all is
    correctly read by the Review side as "analysed before field quality was
    recorded" rather than as a plate measured and found clean.

    The partial count is logged rather than left for a reader to derive,
    because it is the one fact that decides whether the block can be scored at
    all: a resumed or incremental run measures only the fields it
    re-processed, so a plate-wide comparison drawn from it is biased, and the
    scorer refuses rather than reporting a number.

    *prior_block* is the block an incremental run found in the sidecar before
    rewriting it; this run's records are added to it (:func:`merge_wells`)
    before anything is written or summarised, so the log line describes the
    plate rather than the resumed handful. A ``--only_wells`` run passes its
    prior block too, for the same reason; unless it is also *incremental* its
    records re-measured their wells whole, so the prior records of the wells it
    ran (*replaced_wells*) are dropped first — replaced by this run's, or by
    nothing if a well died before writing one, never left standing as stale.
    """
    try:
        block = collect_field_quality(output_dir)
        if isinstance(prior_block, dict) and isinstance(prior_block.get("wells"), dict):
            prior = {w: r for w, r in prior_block["wells"].items()
                     if w not in set(replaced_wells)}
            whole = () if incremental else set(replaced_wells) & set(block["wells"])
            block = _with_notes(block_of(merge_wells(prior, block["wells"], incremental=incremental)),
                                _notes(prior_block), remeasured=whole)
        if block.get("wells") or block_notes(block):
            merge_into_pipeline_info(
                info_path, {FIELD_QUALITY_BLOCK: block},
                atomic_writer=atomic_writer)
            message = summarize(block)
            if shortfall_warning(block):
                log.warning("%s", message)
            else:
                log.info("%s", message)
        clear_field_quality(output_dir)
    except Exception as exc:
        log.warning("Could not record field quality: %s", exc)


# ── Remote fetch: the sidecar is overwritten, the block must not be ─────────

def read_field_quality_block(info_path) -> dict | None:
    """The ``field_quality`` block currently in *info_path*, or ``None``."""
    path = Path(info_path)
    if not path.exists():
        return None
    try:
        info = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    block = info.get(FIELD_QUALITY_BLOCK) if isinstance(info, dict) else None
    return block if isinstance(block, dict) else None


def merge_fetched_field_quality(info_path, prior_block: dict | None, *,
                                incremental: bool = False, replaced_wells=()) -> bool:
    """Fold *prior_block* back into the sidecar a remote fetch just overwrote.

    The same defect :func:`pipeline.run_report.merge_fetched_run_report`
    exists for, one block over, and worse here. A remote output directory
    starts empty, so the sidecar a remote run writes covers only the wells
    that run processed — on an incremental run, only the ones the upload split
    sent. Pulling that file over the local one replaces a whole plate's
    measurements with a handful.

    For coverage records that loses history. For field quality it produces a
    **wrong number**: the acquisition metrics are scored as robust z against
    the plate, so a block silently reduced to the eight wells a remote
    incremental run touched gives every one of those wells a z computed
    against its own eight-well median. Nothing in the artifact would say so,
    and the shortfall accounting cannot catch it either — each of those wells
    is individually complete, so ``partial_wells`` stays empty and the scorer
    proceeds.

    A local incremental run has the same shape: ``write_pipeline_info``
    rewrites the sidecar at the start of every run keeping only the user-side
    blocks, so ``process_microscopy.main`` reads the block before that rewrite
    and hands it to :func:`finalize_field_quality` as *prior_block*, which
    merges it the way this does.

    Fetched records win per well (they are this run's, and newer); prior
    records survive for every well the fetched block does not mention. With
    *incremental*, a well both sides hold is merged by
    :func:`merge_well_records` instead, because an incremental run's record
    covers only the fields it re-measured — except the wells in *replaced_wells* (the ones the run forced, which it
    measured again whole): their prior records are dropped when the fetched block holds the well, so its record stands alone as it does on
    a non-incremental run. The
    derived fields are recomputed from the merged map rather than merged
    themselves, so they cannot disagree with the wells they summarise.
    Returns True iff the file was rewritten.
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
    fetched = info.get(FIELD_QUALITY_BLOCK)
    fetched_wells = fetched.get("wells") if isinstance(fetched, dict) else None
    prior_wells = prior_block.get("wells")
    if not isinstance(prior_wells, dict):
        return False
    replaced = set(replaced_wells) & set(fetched_wells or ())
    merged = merge_wells({w: r for w, r in prior_wells.items() if w not in replaced}, fetched_wells,
                         incremental=incremental)
    # A run that was not incremental measured each well it fetched whole.
    whole = replaced if incremental else set(fetched_wells or ())
    result = _with_notes(block_of(merged), _notes(prior_block) + _notes(fetched), remeasured=whole)
    if result["wells"] == fetched_wells and result.get(NOTES_KEY) == fetched.get(NOTES_KEY):
        return False
    info[FIELD_QUALITY_BLOCK] = result
    try:
        # ``write_json_atomic``, not ``write_text``: this is a live sidecar a
        # crash mid-write would leave truncated, and the file also carries the
        # user's own cell-gating thresholds and sample definitions. A guard
        # (``tests/test_dataset_tool_integrity.py``) holds every writer of a
        # live JSON to it, and caught this one.
        write_json_atomic(path, info)
    except OSError:
        return False
    return True


def records_for_scoring(block: dict | None, info: dict | None = None) -> list[dict]:
    """Flatten a collected block into the rows the Review-side scorer takes.

    Each row carries its well and timepoint, because those are the axes the
    scorer groups on, and a ``partial_plate`` flag drawn from
    ``partial_wells`` — so a scorer handed a biased subset can say so rather
    than reporting a plate median it has no right to.

    With *info*, the sidecar, each row of a merged dataset carries the plate it came from as ``source``
    (:mod:`pipeline.plate_sources`), which the scorer compares within; ``None`` in any other dataset.
    """
    if not isinstance(block, dict):
        return []
    source = source_finder(plate_sources(info))
    partial = set(block.get("partial_wells") or ())
    rows: list[dict] = []
    for well, rec in (block.get("wells") or {}).items():
        for fld in rec.get("fields") or ():
            row = dict(fld)
            row.setdefault("well", well)
            row["key"] = (well, fld.get("fov"), fld.get("timepoint"))
            row["partial_plate"] = well in partial
            row["source"] = source(well, fld.get("timepoint", ""))
            rows.append(row)
    return rows
