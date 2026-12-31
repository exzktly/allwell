"""Which requested illumination corrections a field did not get (stdlib only).

A run that asks for a flat-field or an empty-well background and has no usable field for a channel leaves that frame as
it was, under the usual corrected filename. The steps that do so call :func:`note`; :func:`recording` gathers what one
field group missed into its quality record, so it reaches ``pipeline_info.json`` with the rest of that record
(``pipeline.field_quality_record.block_of`` totals it) and survives a resume, an incremental run and a remote fetch.

Segmentation reads some frames that are never saved; :func:`segmentation_reads` names them, and
:func:`claim_flatfielded_input` keeps the sidecar from saying they were flat-fielded for results that may predate that.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from util.settings_digest import CELLPOSE_METHODS

FLATFIELD = "flatfield"
BACKGROUND = "background"
#: A frame segmentation reads beside its segmentation channel (the seeded watershed's cytoplasm, Cellpose's nuclei channel)
#: went without its flat-field in a combined empty-well run.
SEGMENTATION_INPUT = "segmentation_input"
#: The copy of the segmentation channel that cells are segmented from went without its whole combined correction, the
#: background and the flat-field. Region area and focus are read from that copy too. Kept apart from ``FLATFIELD``, which is
#: about the channel's saved image and the intensities measured on it: the segmentation channel is corrected once for
#: each, and one can be skipped without the other.
SEGMENTATION_UNCORRECTED = "segmentation_uncorrected"
#: The ``qc_options`` key of a combined empty-well run whose frames for segmentation were flat-fielded. Absent from a
#: sidecar whose results may include some segmented from raw frames.
FLATFIELDED_INPUT_KEY = "segmentation_frames_flatfielded"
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


def read_prior_qc(info_path) -> dict | None:
    """The ``qc_options`` of the sidecar at *info_path* before a run replaces it, ``None`` when there is none.

    One that cannot be read, or records no options, reads as an older combined run's: nothing shows its frames were
    flat-fielded.
    """
    if not Path(info_path).exists():
        return None
    try:
        qc = json.loads(Path(info_path).read_text()).get("qc_options")
    except (OSError, ValueError, AttributeError):
        qc = None
    return qc if isinstance(qc, dict) else {"flatfield": "empty_well", "background": "empty_well"}


def claim_flatfielded_input(qc: dict, prior_qc: dict | None, *, partial: bool, force: bool) -> dict:
    """*qc* without :data:`FLATFIELDED_INPUT_KEY` when results segmented before it may remain beside this run's.

    *prior_qc* is the replaced sidecar's (:func:`read_prior_qc`). A *partial* run (``--only_wells``, ``--incremental``)
    leaves wells or rows as they were. A plain re-run without *force* skips the wells finished under the same settings,
    which matters when the prior run was combined too.
    """
    if prior_qc is not None and FLATFIELDED_INPUT_KEY not in prior_qc:
        kept = partial or (not force and combined_empty_well(prior_qc.get("flatfield"), prior_qc.get("background")))
        if kept:
            qc.pop(FLATFIELDED_INPUT_KEY, None)
    return qc
