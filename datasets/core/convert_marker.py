"""The resume marker the packed-file converters share.

Three Datasets tools turn one packed acquisition file into a folder of
per-well archives: *Convert OME-TIFF*, *Convert CZI* and *Convert ND2*. Each
publishes each well's
``<dest>/in/<WELL>.zip`` atomically, so a run that is cancelled or killed leaves
whole, correct wells behind and only the rest to do — and finishing those is
worth hours on a plate.

Finishing them is only *safe* when the second run is making the same dataset as
the first, and that is the whole reason this module exists. Two different
mappings of one source, or the same mapping of two different sources, produce
**identical filenames**: nothing on disk distinguishes ``A01.zip`` written from
scene 0 from ``A01.zip`` written from scene 7. So the settings that decide the
mapping are written into the destination while the run is in flight, and a
later run resumes only against a marker that matches its own. Against a marker
that does not match, it refuses rather than stitching one folder out of two
acquisitions — the reuse decision CLAUDE.md §7.7 #3 is about, where the failure
mode is a complete-looking plate of half-wrong numbers.

Zip Loose Folder uses the same file functions with a signature of its own, over a
folder of images rather than one file (``datasets/import_loose/resume.py``).

The marker is per-tool (each converter passes its own filename) because a folder
carrying the *other* converter's leftovers is not a resume either.

Distinct from ``datasets.core.dataset_paths.make_dataset_api``, which the
copy-into-a-destination tools use: theirs answers "did I leave leftovers here?"
and is cleared by rebuilding from scratch. This one answers "may I carry on from
what is here?", which is a question about settings and cannot be answered by the
presence of a file alone.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from datasets.core.dataset_paths import named_in_problem
from util.aw_safe import swallow
from util.dir_scan import zip_files_in
from util.json_write import write_json_atomic


#: Mapping fields added after markers were already being written, and the values
#: at which each is left out of a signature. A marker left by an earlier version
#: has no such key, and writing the key at the value that earlier marker meant
#: would make every folder converted before the field existed — an interrupted
#: run, a finished subset waiting to be topped up — refuse a run whose settings
#: are in fact identical. Omitting the key at exactly those values keeps the
#: comparison exact: any other value is still a key the earlier marker lacks, so
#: a run that narrows the timepoints, or that keeps Z stacks, declines the
#: resume as it must.
#:
#: The values are what a marker without the key *meant*, which is not always
#: "empty". ``timepoint_subset`` was always every timepoint, so ``()``.
#: ``z_import`` is never empty: every marker written before stacks could be kept
#: describes a run that max-projected any stack it met (or met none), so it is
#: omitted at ``"max_projection"`` and ``None`` and **not** at the new default
#: ``"kept"``. Omitting it at the default would let an old projected run resume
#: as a kept one, leaving half a plate projected and half kept under one set of
#: filenames. The plane stride and pick are left out at ``1`` and ``()``: every
#: earlier marker meant every plane. Any other value is a key the earlier
#: marker lacks, so a run that thins the planes declines to resume a full one.
OMITTED_AT: dict[str, tuple] = {
    "timepoint_subset": ((),),
    "z_import": (None, "max_projection"),
    # Keeping every plane is what every marker written before the plane plan existed meant, so a run at
    # the defaults still matches one. A stride of 1 is truthy and the empty pick is falsy: both are listed
    # here, by value, and not left to a generic "drop what is falsy" rule that would drop one and refuse
    # every old marker over the other.
    "z_plane_stride": (1,),
    "z_plane_indices": ((),),
}


def mapping_signature(src: Path | str, params: object, fields) -> dict:
    """What a resume has to match: the source, and the settings that map it.

    *fields* names the attributes of *params* that change which image lands
    under which filename. Every one of them belongs here and nothing else does:
    a field left out lets two mappings share a marker, and a field wrongly
    included (a worker count, say) refuses a resume that was perfectly safe.
    Tuples are written as lists so the JSON round-trip compares equal.
    """
    values: dict = {}
    for name in fields:
        value = getattr(params, name)
        value = list(value) if isinstance(value, tuple) else value
        if name in OMITTED_AT and any(
                value == (list(o) if isinstance(o, tuple) else o) for o in OMITTED_AT[name]):
            continue
        values[name] = value
    source = Path(src)
    values["source"] = str(source.resolve())
    # Size and mtime as well as the path: a file replaced at the same name — a
    # re-export, a restore, the next plate saved over the last — is a different
    # source, and resuming across that leaves half of one plate and half of
    # another under one set of filenames. Cheap: one stat, no hashing.
    try:
        stat = source.stat()
        values["source_size"] = stat.st_size
        values["source_mtime_ns"] = stat.st_mtime_ns
    except OSError:
        values["source_size"] = None
        values["source_mtime_ns"] = None
    return values


def write_run_marker(dest: Path | str, marker: str, signature: dict) -> None:
    """Record that a conversion is under way in *dest*, and with what settings."""
    root = Path(dest)
    root.mkdir(parents=True, exist_ok=True)
    # Atomically, because this marker is what decides whether a later run may
    # finish this one's work. A half-written marker reads as a *different*
    # mapping, and the wells already on disk were written by this one — so an
    # interrupted write turns a resumable folder into one the tool refuses,
    # or, if it happened to truncate to something parseable, into one it
    # resumes with the wrong settings.
    write_json_atomic(root / marker, signature)


#: What a *finished* run leaves behind, so a later one can add the wells it did
#: not convert. Named apart from the in-progress marker because the two answer
#: different questions: that one says "a run died here, finish it", this one
#: says "a completed run made this dataset, and these were its settings".
#:
#: It exists for subset conversions. Converting six wells today and the rest
#: next week is one dataset built in two sittings, and without a record of the
#: first sitting's mapping the second is indistinguishable from someone
#: pointing a different plate at the same folder — which is what the
#: "Already holds converted wells" refusal is there to stop.
DONE_MARKER = ".aw_converted"


def clear_run_marker(dest: Path | str, marker: str, label: str) -> None:
    """Drop the in-progress marker — the run finished.

    Does **not** leave the folder unmarked: :func:`write_done_marker` records
    the settings that built it, so a later run adding the remaining wells can
    tell this is its own dataset to extend rather than a stranger's plate.
    """
    with swallow(f"{label} marker"):
        (Path(dest) / marker).unlink(missing_ok=True)


def write_done_marker(dest: Path | str, signature: dict) -> None:
    """Record the mapping a completed conversion used, for a later top-up."""
    write_json_atomic(Path(dest) / DONE_MARKER, dict(signature))


#: Where a conversion records the images its source had no data for.
#:
#: A plain name rather than a dotted one, and beside the data rather than
#: inside a marker: this is the thing somebody opening the folder in six
#: months needs to see without being told to look. Deliberately **not** put
#: into the done marker either, whose contents are compared against a later
#: run's settings to decide whether the dataset may be topped up — a field
#: added there changes that answer.
GAP_RECORD = "INCOMPLETE_WELLS.txt"


def write_gap_record(dest: Path | str, missing: dict,
                     converted: "list[str] | None" = None,
                     notes: "dict[str, list[str]] | None" = None,
                     unreadable: "dict[str, int] | None" = None) -> None:
    """Record which wells came out short, keeping what earlier runs recorded.

    *converted* names the wells **this** run wrote. Their entries are replaced
    from *missing* and every other well's are kept, because a conversion can
    add wells to a dataset it did not create: a top-up run that converted the
    second half of a plate knows nothing about the first half's gaps, and
    writing only its own findings would quietly erase them. The dataset would
    then hold a short well and a record saying every well is whole, which is
    worse than having no record at all.

    *notes* is ``{well: [line, ...]}``: what a converter can say about each
    short or skipped member (which one, which planes, why), written in a
    section of their own after the counts and kept or replaced by well exactly
    as the counts are. :func:`read_gap_record` ignores that section.

    *unreadable* is ``{well: how many of that well's missing images were skipped because their read
    failed rather than because the source held no plane}``. It is written after the well's count and
    kept or replaced by well exactly as the counts are, and it decides the file's first line: a header
    that says "missing from the source" over images that were present and could not be read is false.

    Passing no *converted* list replaces the record outright, which is what a
    caller that converted the whole plate means.

    The file is removed when nothing is left to say. A record left behind
    claiming a shortfall the dataset no longer has trains its reader to ignore
    the real one.
    """
    path = Path(dest) / GAP_RECORD
    kept = read_gap_record(dest) if converted is not None else {}
    kept_notes = read_gap_notes(dest) if converted is not None else {}
    kept_unreadable = read_gap_unreadable(dest) if converted is not None else {}
    for well in (converted or ()):
        kept.pop(well, None)
        kept_notes.pop(well, None)
        kept_unreadable.pop(well, None)
    kept.update(missing)
    kept_unreadable.update({well: n for well, n in (unreadable or {}).items() if n})
    kept_notes.update({well: list(lines) for well, lines in (notes or {}).items() if lines})
    if not kept and not kept_notes:
        with swallow(f"remove stale {GAP_RECORD}"):
            path.unlink(missing_ok=True)
        return
    missing = kept
    lines = []
    if missing:
        lost = sum(missing.values())
        unread = sum(min(kept_unreadable.get(well, 0), count) for well, count in missing.items())
        if unread == 0:
            first = "Some images were missing from the source and were skipped."
        elif unread >= lost:
            first = "Some images could not be read from the source and were skipped."
        else:
            first = "Some images were missing from the source and some could not be read; all were skipped."
        lines += [
            first,
            "",
            "These wells are present in this dataset and are NOT complete.",
            "Each line is a well and the number of images it should have had"
            + (", then how many of those could not be read." if unread else "."),
            "",
        ]
        lines += [f"{well}\t{count}" + (f"\t{min(kept_unreadable[well], count)} unreadable"
                                         if kept_unreadable.get(well) else "")
                  for well, count in sorted(missing.items())]
        lines.append("")
    if kept_notes:
        lines += [_NOTES_HEADER, ""]
        lines += [f"{well}\t{text}" for well, texts in sorted(kept_notes.items()) for text in texts]
        lines.append("")
    with swallow(f"write {GAP_RECORD}"):
        path.write_text("\n".join(lines), encoding="utf-8")


#: Opens the per-member section of the gap record (``write_gap_record``'s *notes*).
_NOTES_HEADER = ("Members that were kept short or skipped, one per line: well, then channel, field, "
                 "timepoint and what happened (planes are numbered from 1).")


def read_gap_record(dest: Path | str) -> dict:
    """``{well: images missing}`` recorded for *dest*, or ``{}``."""
    path = Path(dest) / GAP_RECORD
    if not path.is_file():
        return {}
    out: dict = {}
    with swallow(f"read {GAP_RECORD}"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line == _NOTES_HEADER:
                break
            well, _, count = line.partition("\t")
            count = count.partition("\t")[0]
            if count.strip().isdigit():
                out[well.strip()] = int(count)
    return out


def read_gap_unreadable(dest: Path | str) -> dict:
    """``{well: images skipped because their read failed}`` recorded for *dest*, or ``{}``."""
    path = Path(dest) / GAP_RECORD
    if not path.is_file():
        return {}
    out: dict = {}
    with swallow(f"read {GAP_RECORD}"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line == _NOTES_HEADER:
                break
            well, _, rest = line.partition("\t")
            _count, _, extra = rest.partition("\t")
            number = extra.partition(" ")[0]
            if number.isdigit() and extra.strip().endswith("unreadable"):
                out[well.strip()] = int(number)
    return out


def read_gap_notes(dest: Path | str) -> dict:
    """``{well: [line, ...]}`` of the per-member section recorded for *dest*, or ``{}``."""
    path = Path(dest) / GAP_RECORD
    if not path.is_file():
        return {}
    out: dict = {}
    with swallow(f"read {GAP_RECORD}"):
        in_notes = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if line == _NOTES_HEADER:
                in_notes = True
                continue
            well, _, text = line.partition("\t")
            if in_notes and text:
                out.setdefault(well.strip(), []).append(text)
    return out


def read_done_marker(dest: Path | str) -> dict | None:
    """The settings of the completed conversion in *dest*, or ``None``."""
    path = Path(dest) / DONE_MARKER
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def z_import_of(dest: Path | str) -> str | None:
    """``"kept"`` when the completed conversion in *dest* kept Z stacks, else ``None``.

    ``None`` does **not** mean "2-D": ``OMITTED_AT`` leaves ``z_import`` out of the done marker at
    ``"max_projection"`` (so a folder an older app projected still resumes), so a projected folder reads
    ``None`` here exactly as a flat one and a folder with no done marker do. The marker therefore cannot tell
    a projection from a plate taken in one plane; the acquisition record (``dataset_z``) can, and is the
    reader to use wherever the record exists. ``"max_projection"`` is returned only for a marker that was
    written with the key by hand.
    """
    marker = read_done_marker(dest)
    value = (marker or {}).get("z_import")
    return value if value in ("kept", "max_projection") else None


def read_run_marker(dest: Path | str, marker: str) -> dict | None:
    """The settings of the interrupted run in *dest*, or ``None`` if there is none."""
    path = Path(dest) / marker
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def converted_wells(dest: Path | str) -> list[str]:
    """The well archives already sitting in ``<dest>/in``."""
    in_dir = Path(dest) / "in"
    if not in_dir.is_dir():
        return []
    return sorted(p.stem for p in zip_files_in(in_dir))


@dataclass(frozen=True)
class ResumeState:
    """Whether *dest* holds an interrupted run of this conversion to finish."""

    resumable: bool = False
    wells_done: int = 0
    # A previous run is there but was making a different dataset — different
    # source, grid, origin or ordering. Resuming onto it would leave a folder
    # stitched from two mappings, with the filenames of one and the images of
    # both, and nothing in it saying so.
    mismatched: bool = False

    def hint(self) -> str:
        if self.mismatched:
            return ("This folder holds an interrupted conversion made with "
                    "different settings. Empty it, or choose another folder.")
        if self.resumable:
            return (f"↳ Resuming an interrupted run: {self.wells_done} well(s) "
                    f"are already converted and will be kept.")
        return ""


def resume_state(dest: Path | str, marker: str, signature: dict) -> ResumeState:
    """Read *dest* as a place to continue the conversion *signature* describes."""
    found = read_run_marker(dest, marker)
    if found is None:
        return ResumeState()
    done = len(converted_wells(dest))
    if found != signature:
        # A marker with no wells behind it describes a run that wrote nothing —
        # one that failed before its first archive, or was cancelled and then
        # had its settings changed, which is the commonest reason to cancel.
        # There is nothing on disk for a second mapping to contaminate, and the
        # marker is a hidden file the "empty the folder" advice does not clear.
        return ResumeState() if done == 0 else ResumeState(mismatched=True,
                                                           wells_done=done)
    return ResumeState(resumable=True, wells_done=done)


def refusal_before_reading(dest: Path | str, marker: str) -> str:
    """The destination refusal that needs no settings: ``""`` if *dest* may be usable, else a reason.

    A converter reads its source before it can know the settings its markers are compared
    on, so a destination that holds a plate and carries no marker of this tool's (neither an
    in-progress run nor a completed conversion) is refused here first: whatever the settings
    turn out to be, nothing in it could make it a resume or a top-up, and a broken or slow
    source must not be read only to be refused afterwards.
    """
    root = Path(dest)
    if read_run_marker(root, marker) is not None or read_done_marker(root) is not None:
        return ""
    return destination_problem(root, marker)


def destination_problem(dest: Path | str, marker: str,
                        signature: dict | None = None) -> str:
    """``""`` if *dest* is usable, else a short reason, for the field's hint.

    A conversion writes ``<dest>/in/<WELL>.zip`` and overwrites each archive it
    produces, so a destination that already holds wells keeps whichever of them
    this run does not write — a folder holding two different plates, with
    nothing in it saying so. Every other Datasets tool validates its destination
    field this way (``datasets.core.dataset_fields.is_free_destination``); the
    wording differs here only because a converter writes ``in/`` and nothing else.

    Given a *signature*, a folder carrying this tool's own in-progress marker
    for the *same* settings is not a problem but a resume, and one carrying it
    for different settings is refused with its own wording — the filenames of
    two mappings are identical, so only the marker can tell them apart.
    """
    root = Path(dest)
    if not str(dest).strip():
        return ""
    if root.exists() and not root.is_dir():
        return "Not a folder — choose a folder."
    named_in = named_in_problem(root)
    if named_in:
        return named_in
    if signature is not None:
        state = resume_state(root, marker, signature)
        if state.mismatched:
            return state.hint()
        if state.resumable:
            return ""      # this tool's own interrupted run: finish it
    if (root / "out" / "pipeline_info.json").exists():
        return "Already holds a finished dataset — choose an empty folder."
    in_dir = root / "in"
    if zip_files_in(in_dir):
        # A dataset this converter built with *these* settings is not a
        # stranger's plate: it is a subset conversion being topped up, which
        # is the workflow converting part of a plate implies. Compared on the
        # mapping alone — the well selection is deliberately not part of the
        # signature (see `mapping_signature`), because which *other* wells a
        # run wrote changes nothing about the one in front of you.
        if signature is not None and read_done_marker(root) == signature:
            return ""
        return "Already holds converted wells — choose an empty folder."
    return ""
