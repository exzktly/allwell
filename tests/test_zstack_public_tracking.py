"""Tracking on the public Fluo-N3DH-CHO sequence at the default Z handling, scored against the challenge's tracks (public-data lane, tracker row E6).

``Fluo-N3DH-CHO/01`` becomes the one field ``f0`` of well ``A01`` (its first timepoints), is run through the real
``process_microscopy.py`` with ``--z_handling max --track greedy`` (the Trackastra ``general_2d`` model, the default),
and the links the run wrote (``tracks/A01_links.csv.gz``) are scored against ``01_GT/TRA`` by ``tests/_ctc_score.py``,
which knows nothing of the app. Detection follows the challenge's TRA rule (a marker is matched to the run object covering more
than half of its pixels); the centroid rule's recall is printed beside it, labelled as the looser rule. **The score is a measurement, not a pass mark**: the test prints detection recall, link
recall and link precision, and asserts only that the scorer ran over every timepoint it was given and found something
to count. Where a number goes is the tracker's (E6 row and section 4a).

**The volume case** (tracker row K11) is the same run at ``--z_handling volume``, scored against the same truth in three
dimensions: a marker is matched by the run object covering more than half of its *voxels*
(``ctc.volume_detection_matches``) and the links are scored by the same ``ctc.link_scores``. It needs the linker on
4-D input, which is row K4 and waits on measurement M6 (does Trackastra accept ``(T, Z, Y, X)``, with which model); until K4
is built the command line refuses ``--z_handling volume`` with a tracking mode, and the case **skips with that refusal's
sentence and names K4**. No pass mark exists for it either: M6 has not measured one, so the case prints its numbers and asserts only that the
scorer ran. The centroid rule is a 2-D rule and is not reported for a volume.

Tracking needs Trackastra, Torch and the model's weights, which the segmenting interpreter need not have (the step runs
in its own interpreter, ``--track_python``, exactly as a remote host's bootstrapped tracking environment is passed to
a run). This test finds that interpreter in ``$ALLWELL_TRACK_PYTHON``, or else uses its own when that one can import both
packages, and skips with the reason when neither can; the weights are the ``pipeline.tracking`` weights folder
(``$ALLWELL_TRACK_WEIGHTS`` or ``~/.allwell-models/trackastra``), populated by ``python -m pipeline.tracking
--fetch_weights`` under the tracking interpreter.
"""
from __future__ import annotations

import gzip
import importlib.util
import io
import json
import os
import re
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import tifffile

from pipeline import tracking as trk
from pipeline.cli_args import Z_VOLUME_WITH_TRACKING, build_parser, z_options_from_args
from tests import _ctc_score as ctc
from tests._public_data import require
from tests.test_zstack_public_cho import _Plate

SHORT_TIMEPOINTS = 5
FULL_TIMEPOINTS = 20
HANDLING = "max"
MODE = "greedy"
MODEL = "general_2d"
SEGMENTATION = "classical_threshold"   # what tests/test_zstack_public_cho._Plate.run segments with
TRUTH_PREFIX = "Fluo-N3DH-CHO/01_GT/TRA/"


def _tracking_python() -> str:
    """The interpreter the tracking step runs in, or a skip saying what is missing."""
    named = os.environ.get("ALLWELL_TRACK_PYTHON", "").strip()
    if named:
        if not Path(named).is_file():
            pytest.skip(f"ALLWELL_TRACK_PYTHON={named} is not a file")
        return named
    if importlib.util.find_spec("torch") and importlib.util.find_spec("trackastra"):
        return sys.executable
    pytest.skip("no tracking interpreter: set ALLWELL_TRACK_PYTHON to one with Torch and Trackastra, "
                "or run this test under one")
    raise AssertionError("unreachable")


def _require_weights() -> None:
    try:
        trk.weights_path(MODEL)
    except trk.TrackingUnavailable as err:
        pytest.skip(str(err))


def _truth(n: int) -> tuple[dict[int, tuple[int, int, int]], dict[int, np.ndarray]]:
    """The challenge's tracks table clipped to ``n`` timepoints, and each timepoint's 3-D marker stack."""
    with zipfile.ZipFile(require("cho")) as archive:
        table = ctc.parse_man_track(archive.read(TRUTH_PREFIX + "man_track.txt").decode())
        markers = {t: tifffile.imread(io.BytesIO(archive.read(f"{TRUTH_PREFIX}man_track{t:03d}.tif"))) for t in range(n)}
    return ctc.clip_tracks(table, n - 1), markers


def _run_labels(out: Path, n: int) -> dict[int, np.ndarray]:
    with zipfile.ZipFile(out / "A01_out.zip") as archive:
        return {t: tifffile.imread(io.BytesIO(archive.read(f"ctc_nuc_A01_f0_t{t:03d}_labels.tif"))) for t in range(n)}


def _run_links(out: Path) -> tuple[set[tuple[tuple[int, int], tuple[int, int]]], int]:
    """The run's links as ``((t_prev, label_prev), (t, label))`` read from its CSV with pandas, and the cells' count."""
    with gzip.open(out / "tracks" / "A01_links.csv.gz", "rt") as handle:
        frame = pd.read_csv(handle)
    index = lambda text: int(re.fullmatch(r"t(\d+)", str(text)).group(1))   # noqa: E731
    linked = frame.dropna(subset=["prev_timepoint", "prev_nucleus_id"])
    links = {((index(p), int(pl)), (index(t), int(label)))
             for p, pl, t, label in zip(linked["prev_timepoint"], linked["prev_nucleus_id"], linked["timepoint"], linked["nucleus_id"])}
    return links, len(frame)


class _Refused(Exception):
    """What ``parser.error`` is replaced with here: the refusal's sentence."""


def _refuse(message: str) -> None:
    raise _Refused(message)


def _require_volume_tracking() -> None:
    """Skip, naming row K4, while the command line refuses a whole-volume run with tracking by exactly
    ``pipeline.cli_args.Z_VOLUME_WITH_TRACKING``; any other refusal (a flag this test mistyped, a new rule) is re-raised."""
    args = build_parser().parse_args(["--input_dir", "a", "--output_dir", "b", "--background", "sliding_disk",
                                      "--z_handling", "volume", "--track", MODE])
    try:
        z_options_from_args(args, _refuse)
    except _Refused as refusal:
        if str(refusal) != Z_VOLUME_WITH_TRACKING:
            raise
        pytest.skip(f"row K4 (the linker on 4-D input, gated on measurement M6) is not built: {refusal}")


def _measure(n: int, handling: str = HANDLING) -> dict:
    volume = handling == "volume"
    if volume:
        _require_volume_tracking()
    python = _tracking_python()
    _require_weights()
    plate = _Plate(tuple(range(n)), fields=("f0",))
    out = plate.run(plate.form("multipage"), "--z_handling", handling, "--track", MODE, "--track_model", MODEL,
                    "--track_python", python)
    record = json.loads((out / "tracks" / "A01_record.json").read_text())
    entry = record["fields"]["f0"]
    assert entry["status"] == "tracked", f"the run did not track: {entry['status']}: {entry['reason']}"
    tracks, markers = _truth(n)
    labels = _run_labels(out, n)
    match = ctc.volume_detection_matches if volume else ctc.detection_matches
    matches = {t: match(markers[t], labels[t]) for t in range(n)}
    centroid = {} if volume else {t: ctc.centroid_matches(markers[t], labels[t]) for t in range(n)}
    truth_cells = sum(len(ctc.marker_pixels(markers[t])) for t in range(n))
    run_links, n_run_cells = _run_links(out)
    scores = ctc.link_scores(tracks, run_links, matches)
    matched = sum(len(m) for m in matches.values())
    centroid_matched = None if volume else sum(len(m) for m in centroid.values())
    result = {
        "timepoints": n, "segmentation": SEGMENTATION, "handling": handling, "mode": MODE, "model": MODEL,
        "trackastra_version": record["provenance"]["trackastra_version"], "weights_hash": record["provenance"]["weights_hash"],
        "run_cells": n_run_cells, "run_cells_per_frame_median": float(np.median([len(np.unique(labels[t])) - 1 for t in range(n)])),
        "truth_markers": truth_cells, "markers_matched": matched, "detection_recall": matched / truth_cells,
        "markers_matched_centroid_rule": centroid_matched,
        "detection_recall_centroid_rule": None if volume else centroid_matched / truth_cells,
        **scores, "scored_timepoints": sorted(matches),
    }
    print(f"\nE6 CHO 01 tracking, first {n} timepoints ({SEGMENTATION}, --z_handling {handling}, --track {MODE}, {MODEL}, "
          f"Trackastra {result['trackastra_version']}; link precision is measured only between uniquely matched cells):")
    unit = "voxels" if volume else "pixels"
    print(f"  detection recall, challenge TRA rule (> half of the marker's {unit}): {matched}/{truth_cells} = {result['detection_recall']:.3f}")
    if not volume:  # the centroid rule has no volume form: not computed, which is None and never 0
        print(f"  detection recall, centroid rule (looser): {centroid_matched}/{truth_cells} = {result['detection_recall_centroid_rule']:.3f}")
    print(f"  merged run objects (one object matched by several markers): {scores['n_merged']}; run cells per frame, median: {result['run_cells_per_frame_median']}")
    print(f"  link recall: {scores['n_reproduced']}/{scores['n_truth_links']} = {'n/a' if scores['recall'] is None else format(scores['recall'], '.3f')}")
    print(f"  link precision: {scores['n_run_links_correct']}/{scores['n_run_links_between_matched']}; run links {scores['n_run_links']}, "
          f"touching a merge {scores['n_run_links_touching_merge']}")
    return result


def _check_ran(result: dict, n: int) -> None:
    assert result["scored_timepoints"] == list(range(n)), "the scorer did not run over every timepoint it was given"
    assert result["truth_markers"] > 0 and result["markers_matched"] > 0
    assert result["n_truth_links"] > 0 and result["n_run_links"] > 0 and result["n_run_links_between_matched"] > 0


@pytest.mark.timeout(600)
def test_short_tracking_run_is_scored():
    _check_ran(_measure(SHORT_TIMEPOINTS), SHORT_TIMEPOINTS)


@pytest.mark.slow
@pytest.mark.timeout(3600)
def test_twenty_timepoints_are_scored():
    _check_ran(_measure(FULL_TIMEPOINTS), FULL_TIMEPOINTS)


@pytest.mark.timeout(600)
def test_short_volume_tracking_run_is_scored_in_three_dimensions():
    _check_ran(_measure(SHORT_TIMEPOINTS, "volume"), SHORT_TIMEPOINTS)
