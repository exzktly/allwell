"""Which requested illumination corrections a field did not get (stdlib only).

A run that asks for a flat-field or an empty-well background and has no usable field for a channel leaves that frame as
it was, under the usual corrected filename. The steps that do so call :func:`note`; :func:`recording` gathers what one
field group missed into its quality record, so it reaches ``pipeline_info.json`` with the rest of that record
(``pipeline.field_quality_record.block_of`` totals it) and survives a resume, an incremental run and a remote fetch.

Segmentation reads some frames that are never saved; :func:`segmentation_reads` names them.
"""

from __future__ import annotations

import threading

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
