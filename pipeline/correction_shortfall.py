"""Which requested illumination corrections a field did not get (stdlib only).

A run that asks for a flat-field or an empty-well background and has no usable field for a channel leaves that frame as
it was, under the usual corrected filename. The steps that do so call :func:`note`; :func:`recording` gathers what one
field group missed into its quality record, so it reaches ``pipeline_info.json`` with the rest of that record
(``pipeline.field_quality_record.block_of`` totals it) and survives a resume, an incremental run and a remote fetch.

Segmentation reads some frames that are never saved; :func:`segmentation_reads` names them. The sidecar says they were
flat-fielded only while that is true of every well with output in the folder: :func:`claim_at_start`,
:func:`mark_flatfielded_well` and :func:`finish_flatfielded_claim`.
"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

from util.aw_safe import swallow
from util.settings_digest import CELLPOSE_METHODS

FLATFIELD = "flatfield"
BACKGROUND = "background"
#: A frame segmentation reads went without the flat-field asked for: the segmentation channel's in any mode, and in a
#: combined empty-well run the frame read beside it (the seeded watershed's cytoplasm, Cellpose's nuclei channel).
SEGMENTATION_UNFLATFIELDED = "segmentation_unflatfielded"
#: The copy of the segmentation channel that cells are segmented from went without its whole combined correction, the
#: background and the flat-field. Region area and focus are read from that copy too. Kept apart from ``FLATFIELD``, which is
#: about the channel's saved image and the intensities measured on it: the segmentation channel is corrected once for
#: each, and one can be skipped without the other.
SEGMENTATION_INPUT = "segmentation_input"
#: The ``qc_options`` key saying every well with output in a combined empty-well folder was segmented from flat-fielded
#: frames. Absent from a sidecar whose results may include some segmented from raw frames.
FLATFIELDED_INPUT_KEY = "segmentation_frames_flatfielded"
#: One empty file per well this run rewrote whole, under the output folder while the run is going.
_MARKS_DIR = ".aw_flatfielded"
#: The field record's key: ``{kind: [channel, ...]}``, present only when something was left uncorrected.
RECORD_KEY = "uncorrected"


class _Current(threading.local):
    """The group being recorded on this thread: field groups run on a thread pool when ``fov_threads > 1``."""

    missed: dict[str, set[str]] | None = None


_current = _Current()
_warned: set[tuple[str, str]] = set()
_warned_lock = threading.Lock()


def note(kind: str, channel: str) -> bool:
    """Record that *channel* did not get the *kind* correction; return whether to warn.

    The warning is due the first time this process sees the pair. A caller with no channel to name (the interactive
    Playground) records nothing and is warned every time.
    """
    if not channel:
        return True
    if _current.missed is not None:
        _current.missed.setdefault(kind, set()).add(channel)
    with _warned_lock:
        first = (kind, channel) not in _warned
        _warned.add((kind, channel))
    return first


def recording(run):
    """*run*'s ``(records, quality)``, with what it left uncorrected added to the quality record."""
    _current.missed = {}
    try:
        records, quality = run()
        if _current.missed:
            quality = {**quality, RECORD_KEY: {kind: sorted(chans) for kind, chans in _current.missed.items()}}
        return records, quality
    finally:
        _current.missed = None


def segmentation_reads(segmentation_method: str, cytoplasm_token: str, cellpose_nuclei_channel: str) -> frozenset[str]:
    """The fluorescence channels (lower case) whose returned frames segmentation reads beside its segmentation channel."""
    token = ""
    if segmentation_method == "stardist_seeded_watershed_cell":
        token = cytoplasm_token
    elif segmentation_method in CELLPOSE_METHODS:
        token = cellpose_nuclei_channel
    return frozenset({str(token or "").strip().lower()} - {""})


def combined_empty_well(flatfield: str | None, background: str | None) -> bool:
    """Whether a run folds the flat-field into the ``empty_well`` background step."""
    return flatfield == "empty_well" and background == "empty_well"


def claims_flatfielded_input(info_path) -> bool:
    """Whether the sidecar at *info_path* says its results were segmented from flat-fielded frames."""
    try:
        return FLATFIELDED_INPUT_KEY in json.loads(Path(info_path).read_text(encoding="utf-8"))["qc_options"]
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _outputs_within(output_dir, wells: set) -> bool:
    """Whether every well with output in *output_dir* is one of *wells*; an unreadable folder says no."""
    from pipeline.run_report import wells_with_output
    from util.well_token import canonical_well_label

    try:
        return {canonical_well_label(w) or w for w in wells_with_output(output_dir)} <= {
            canonical_well_label(w) or w for w in wells}
    except OSError:
        return False


def claim_at_start(qc: dict, info_path, output_dir) -> dict:
    """*qc* for the sidecar written before any image work, without :data:`FLATFIELDED_INPUT_KEY` unless it is true now.

    A combined run (*qc* holds the key) keeps it when the sidecar it replaces had it, or the folder holds no well output:
    every frame it goes on to read is flat-fielded, so a run that stops anywhere leaves it true. Otherwise older output is
    there, and :func:`finish_flatfielded_claim` adds the key if the run rewrites all of it. Also drops the marks an
    interrupted run left.
    """
    shutil.rmtree(Path(output_dir) / _MARKS_DIR, ignore_errors=True)
    if FLATFIELDED_INPUT_KEY in qc and not (claims_flatfielded_input(info_path) or _outputs_within(output_dir, set())):
        del qc[FLATFIELDED_INPUT_KEY]
    return qc


def mark_flatfielded_well(output_dir, well_label: str, csv_path, records, failed=()) -> None:
    """Note that this run rewrote all of *well_label*'s output. Call once its CSV and image archive are written.

    A well that produced no *records* leaves any earlier CSV where it was, and is not marked over one; nor is one whose
    groups *failed*, which rewrote nothing.
    """
    from util.csv_gz import existing_csv

    if not records and (failed or existing_csv(csv_path) is not None):
        return
    with swallow(f"Well {well_label}: noting that its output was rewritten from flat-fielded frames"):
        folder = Path(output_dir) / _MARKS_DIR
        folder.mkdir(parents=True, exist_ok=True)
        (folder / str(well_label)).touch()


def finish_flatfielded_claim(info_path, output_dir, qc: dict) -> None:
    """Write :data:`FLATFIELDED_INPUT_KEY` at the end of a combined run (*qc* holds it) that rewrote every well with output."""
    from util.json_write import try_write_json_atomic

    folder = Path(output_dir) / _MARKS_DIR
    marked = {p.name for p in folder.iterdir()} if folder.is_dir() else set()
    shutil.rmtree(folder, ignore_errors=True)
    if FLATFIELDED_INPUT_KEY not in qc or not _outputs_within(output_dir, marked):
        return
    with swallow("Recording that every well was segmented from flat-fielded frames"):
        info = json.loads(Path(info_path).read_text(encoding="utf-8"))
        info["qc_options"][FLATFIELDED_INPUT_KEY] = True
        try_write_json_atomic(Path(info_path), info)


def join_flatfielded_claim(merged_info: dict, other_info: dict) -> None:
    """Keep :data:`FLATFIELDED_INPUT_KEY` in *merged_info* (a copy of one dataset's sidecar) only if *other_info* has it too."""
    qc = merged_info.get("qc_options")
    if isinstance(qc, dict) and FLATFIELDED_INPUT_KEY not in (other_info.get("qc_options") or {}):
        merged_info["qc_options"] = {k: v for k, v in qc.items() if k != FLATFIELDED_INPUT_KEY}
