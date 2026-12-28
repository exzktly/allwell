"""Whole-volume segmentation of the public Fluo-N3DH-CHO stacks, scored against the challenge's segmentations (public-data lane).

The first timepoints of both CHO sequences become the two fields of well ``A01`` (``tests/test_zstack_public_cho._Plate``),
are run through the real ``process_microscopy.py`` with ``--z_handling volume`` once per method, and each run's 3-D ``_labels``
members are scored with ``tests/_ctc_score.seg_score`` (which imports nothing from the app) against

* ``0x_ST/SEG/man_seg###.tif``, the challenge's machine-made silver truth, a 5 x 443 x 512 label stack for every timepoint, and
* ``0x_GT/SEG/man_seg_TTT_ZZZ.tif``, the human-annotated segmentation of **one plane (ZZZ) of one timepoint (TTT)**, where a
  file exists. A file is one 443 x 512 plane, so it is scored against that plane of the run's volume only (the run's 3-D
  objects cut at that plane), which is the one place a plane is scored; everything else is a whole stack.

Methods: classical ``--z_volume_method linked`` (V1b, plane masks linked by overlap) and ``3d`` (V1c, one 3-D watershed);
StarDist (linked) and Cellpose (3-D, V1) where the packages are installed (they skip with the reason where not, so CI runs the
classical two). **The scores are a measurement, not a pass mark**: the test prints the table and asserts that every method
produced a score for every timepoint, that the scorer was given whole stacks, that a run is closer to its own field's silver
truth than to the other field's, and that the run's record states the method used and any fallback.

CHO's TIFF metadata carries no Z step, so the classical ``3d`` method is run twice: with no step, where the run falls back
to linked and the record says so, and with the dataset's published voxel size. That figure is cited, not
assumed: the Cell Tracking Challenge's 3-D datasets page lists Fluo-N3DH-CHO at "Voxel size (microns): 0.202 x 0.202 x 1.0",
and the stack's own ``01/t000.tif`` carries an XResolution of 1622178304/32768 = 49,505 pixels per cm (ResolutionUnit cm),
which is 0.2020 um. Both agree on 0.202 um pixels; the 1.0 um plane spacing is the page's alone.

The classical cases are not scored twice. ``tests/test_zstack_public_classical_seeding.py`` owns the matched-
nuclei scorer (``_matched``) and the pinned counts (``MATCHED_3D``) for the segmenter called directly; this file imports them
and requires that the *run* of ``--z_handling volume --z_volume_method 3d`` through ``process_microscopy.py`` (the path a
user's run takes: reduction, scale, record, label writer) gives those same counts at t000, so a volume path that scrambles,
shifts, drops or mis-scales the labels is caught by a number rather than by a table nobody reads. The linked run is held the
same way: ``MATCHED_LINKED`` pins its matched nuclei at t000, ``MATCHED_PER_PLANE`` pins the matches plane by plane for the
linked, fallback and 3-D runs (a whole-volume count does not notice a dropped or swapped plane), and the fallback run's labels
must equal the linked run's voxel for voxel.

Timepoints are t000, t001, t002 and t004: the first three of the spec, plus t004 because ``01_GT/SEG`` holds a file for
t004 (plane 0) and ``02_GT/SEG`` one for t001 (plane 1), and none of t000 to t002 of sequence 01 has one.
"""
from __future__ import annotations

import io
import json
import math
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

from tests import _ctc_score as ctc
from tests._public_data import require
from tests.test_zstack_public_cho import FIELDS, SEQUENCE, _Plate
from tests.test_zstack_public_classical_seeding import MATCHED_3D, _matched

TIMES = (0, 1, 2, 4)
DEPTH, HEIGHT, WIDTH = 5, 443, 512
#: The dataset page's voxel size, 0.202 x 0.202 x 1.0 um (and the TIFF's own XResolution, 0.2020 um): see the module docstring.
CITED_STEP = ("--z_step_um", "1.0", "--pixel_size_um", "0.202")
#: The pixel size alone (no Z step): without it the classical segmenter seeds every plane at its 5 px fallback and splits each nucleus.
PIXEL = ("--pixel_size_um", "0.202")
#: Truth nuclei matched (IoU above 0.5) in the first timepoint's labels, by sequence, measured with the classical segmenter on its
#: default Li foreground and h-maxima seeds at 0.202 um (the Otsu-era figures were 5 and 4 for the linked run). The linker joins the
#: planes' objects into whole nuclei: a run whose planes were labelled apart (ids offset per plane) matches almost none of them.
#: Sequence 01 matched 9 while a plane's equal distance peaks were seeded apart whatever the dip (``_join_equal_tops``).
MATCHED_LINKED = {"01": 10, "02": 4}
#: The same count plane by plane (the run's plane z against the truth's plane z) for t000, measured. The per-plane runs read 7 and 1 on
#: sequence 01's planes 3 and 4 and 3 on sequence 02's plane 2 while a plane's equal distance peaks were seeded apart (``_join_equal_tops``). The cited 3-D run keeps the
#: deepest plane (5 of the truth's 7 nuclei there on sequence 01, 2 of 4 on 02), so a volume that lost any plane, the last included, fails.
MATCHED_PER_PLANE = {"classical linked": {"01": [10, 10, 9, 8, 3], "02": [4, 4, 4, 3, 0]},
                     "classical 3d, no Z step (falls back)": {"01": [10, 10, 9, 8, 3], "02": [4, 4, 4, 3, 0]},
                     "classical 3d, Z step 1.0 um (cited)": {"01": [10, 10, 9, 7, 5], "02": [4, 4, 4, 4, 2]}}
NO_STEP_FALLBACK = [{"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"}]

#: label -> (extra argv, importable module the engine needs, expected record: (volume_method, fallbacks, z_step_um))
METHODS = {
    "classical linked": (("--z_volume_method", "linked", *PIXEL), None, ("linked", [], None)),
    "classical 3d, no Z step (falls back)": (("--z_volume_method", "3d", *PIXEL), None, ("linked", NO_STEP_FALLBACK, None)),
    "classical 3d, Z step 1.0 um (cited)": (("--z_volume_method", "3d", *CITED_STEP), None, ("3d", [], 1.0)),
    "StarDist linked": (("--segmentation_method", "stardist_nuclei", "--z_volume_method", "linked"), "stardist",
                        ("linked", [], None)),
    "Cellpose 3d": (("--segmentation_method", "cellpose", "--z_volume_method", "3d", *CITED_STEP), "cellpose",
                    ("3d", [], 1.0)),
}

_PLATE: list[_Plate] = []
_RUNS: dict[str, Path] = {}
_TRUTH: dict = {}


def _plate() -> _Plate:
    if not _PLATE:
        _PLATE.append(_Plate(TIMES))
    return _PLATE[0]


def _truth() -> tuple[dict, dict]:
    """``(silver, gold)``: the ST stack per (field, t), and the GT plane per (field, t) as ``(plane, 2-D labels)``."""
    if not _TRUTH:
        silver, gold = {}, {}
        with zipfile.ZipFile(require("cho")) as archive:
            names = set(archive.namelist())
            for field in FIELDS:
                seq = SEQUENCE[field]
                for t in TIMES:
                    silver[(field, t)] = tifffile.imread(io.BytesIO(archive.read(f"Fluo-N3DH-CHO/{seq}_ST/SEG/man_seg{t:03d}.tif")))
                    for plane in range(DEPTH):
                        name = f"Fluo-N3DH-CHO/{seq}_GT/SEG/man_seg_{t:03d}_{plane:03d}.tif"
                        if name in names:
                            gold[(field, t)] = (plane, tifffile.imread(io.BytesIO(archive.read(name))))
        _TRUTH.update(silver=silver, gold=gold)
    return _TRUTH["silver"], _TRUTH["gold"]


def _run(label: str) -> Path:
    if label not in _RUNS:
        plate = _plate()
        _RUNS[label] = plate.run(plate.form("multipage"), "--z_handling", "volume", *METHODS[label][0])
    return _RUNS[label]


def _run_labels(out: Path) -> dict:
    with zipfile.ZipFile(out / "A01_out.zip") as archive:
        return {(f, t): tifffile.imread(io.BytesIO(archive.read(f"ctc_nuc_A01_{f}_t{t:03d}_labels.tif")))
                for f in FIELDS for t in TIMES}


def _scores(label: str) -> dict:
    """Every score of one method: ``{"st": {(f, t): float}, "gt": {(f, t): float}, "per_plane_st": {(f, t): float}}``.

    ``per_plane_st`` is the *wrong* way to score a 3-D run (each plane against the truth's plane, averaged) and is printed
    beside the right one only to show what it would have hidden: a cell split across planes by the linker scores 1 there."""
    silver, gold = _truth()
    labels = _run_labels(_run(label))
    st, gt, per_plane = {}, {}, {}
    for key, volume in labels.items():
        assert volume.shape == silver[key].shape == (DEPTH, HEIGHT, WIDTH), (key, volume.shape, silver[key].shape)
        st[key] = ctc.seg_score(silver[key], volume)
        planes = [ctc.seg_score(silver[key][z], volume[z]) for z in range(DEPTH) if silver[key][z].any()]
        per_plane[key] = float(np.mean(planes))
        if key in gold:
            plane, truth = gold[key]
            gt[key] = ctc.seg_score(truth, volume[plane])
    return {"st": st, "gt": gt, "per_plane_st": per_plane, "labels": labels}


def _seg_by_contingency(truth, run) -> float:
    """The challenge's SEG again, written differently from ``ctc.seg_score`` (one joint histogram of the two label stacks, no
    per-object masks), so the run's score is checked against a second route to the same number."""
    truth, run = np.asarray(truth).ravel().astype(np.int64), np.asarray(run).ravel().astype(np.int64)
    pairs, inter = np.unique(np.stack([truth, run]), axis=1, return_counts=True)
    t_size = {int(t): int(n) for t, n in zip(*np.unique(truth, return_counts=True))}
    r_size = {int(r): int(n) for r, n in zip(*np.unique(run, return_counts=True))}
    best: dict[int, float] = {}
    for (t, r), n in zip(pairs.T, inter):
        t, r, n = int(t), int(r), int(n)
        if t > 0 and r > 0 and 2 * n > t_size[t]:
            best[t] = n / (t_size[t] + r_size[r] - n)
    return sum(best.values()) / len([t for t in t_size if t > 0])


def _print_table(label: str, scores: dict, record: dict) -> None:
    print(f"\nE7 CHO volume, {label} (volume_method used: {record['volume_method']}, fallbacks: {record['fallbacks']}, "
          f"z_step_um {record['z_step_um']}, pixel_size_um {record['pixel_size_um']}):")
    print("  field  t    SEG vs ST   SEG vs GT (plane)   [per-plane average vs ST, the wrong way]")
    for key in sorted(scores["st"]):
        gold = _truth()[1].get(key)
        gt = f"{scores['gt'][key]:.4f} (z={gold[0]})" if key in scores["gt"] else "no GT file"
        truth_objects = len(np.unique(_truth()[0][key])) - 1
        run_objects = len(np.unique(scores["labels"][key])) - 1
        print(f"  {key[0]}     {key[1]:<4} {scores['st'][key]:.4f}      {gt:<20}[{scores['per_plane_st'][key]:.4f}]"
              f"  objects: truth {truth_objects}, run {run_objects}")


def _cases():
    # The Cellpose case is for a GPU host, by hand with ``-m ""``.
    return [pytest.param(label, marks=pytest.mark.slow) if label == "Cellpose 3d" else label for label in METHODS]


def _foreground_iou(truth, run) -> float:
    a, b = np.asarray(truth) > 0, np.asarray(run) > 0
    return float((a & b).sum() / (a | b).sum())


@pytest.mark.timeout(900)
def test_the_fallback_run_writes_the_linked_runs_labels():
    """A 3-D request with no Z step runs the linked path, so every label it writes is the linked run's, voxel for voxel."""
    linked = _run_labels(_run("classical linked"))
    fallback = _run_labels(_run("classical 3d, no Z step (falls back)"))
    assert linked.keys() == fallback.keys()
    for key in linked:
        assert np.array_equal(linked[key], fallback[key]), key


@pytest.mark.parametrize("label", _cases())
@pytest.mark.timeout(900)
def test_each_method_is_scored_on_every_timepoint(label):
    module = METHODS[label][1]
    if module:
        pytest.importorskip(module)
    scores = _scores(label)
    record = json.loads((_run(label) / "pipeline_info.json").read_text())["z"]
    _print_table(label, scores, record)
    every = {(f, t) for f in FIELDS for t in TIMES}
    assert set(scores["st"]) == every
    assert all(math.isfinite(v) and 0.0 <= v <= 1.0 for v in scores["st"].values()), scores["st"]
    # The truth files that exist among these timepoints, read off the archive: sequence 01 holds one at t004 (plane 0) and
    # sequence 02 one at t001 (plane 1); a score for any other (field, t) would be a file read by the wrong name.
    assert sorted(scores["gt"]) == [("f0", 4), ("f1", 1)]
    assert [_truth()[1][k][0] for k in sorted(scores["gt"])] == [0, 1]
    # The score is the whole-stack SEG: a second implementation, over the same two stacks, gives the same number, and the
    # plane-by-plane average (a different number wherever the linker's planes disagree) is not what was recorded.
    silver = _truth()[0]
    for key, volume in scores["labels"].items():
        assert scores["st"][key] == pytest.approx(_seg_by_contingency(silver[key], volume), abs=1e-12), key
    assert scores["st"] != scores["per_plane_st"] or label.startswith("classical 3d, Z step")
    if label == "classical 3d, Z step 1.0 um (cited)":
        # The run's own labels, scored as the segmenter's were in the classical-seeding test (the same scorer, the same pinned counts).
        for f in FIELDS:
            assert _matched(scores["labels"][(f, 0)], silver[(f, 0)]) == MATCHED_3D[SEQUENCE[f]], f
    elif module is None:
        # The linked path (asked for, or reached by the fallback): its objects span planes, so whole nuclei match the truth's.
        for f in FIELDS:
            assert _matched(scores["labels"][(f, 0)], silver[(f, 0)]) == MATCHED_LINKED[SEQUENCE[f]], f
    if module is None:
        # Plane by plane as well, so a volume that dropped one plane (the last as much as the first) is caught, not only one that
        # lost whole nuclei.
        for f in FIELDS:
            got = [_matched(scores["labels"][(f, 0)][z], silver[(f, 0)][z]) for z in range(DEPTH)]
            assert got == MATCHED_PER_PLANE[label][SEQUENCE[f]], (f, got)
    # A volume of five planes, scored whole.
    assert all(v.ndim == 3 and v.shape[0] == DEPTH for v in scores["labels"].values())
    # The scorer was given this run's own field and timepoint. SEG itself is no proof of that (it is a number between 0.53 and 0.88
    # for every classical run here, and a swapped field would still score above 0), so the check is on the foreground: each
    # run's labelled pixels overlap their own silver truth's more than the other field's, which a swapped or mis-numbered
    # member read would reverse.
    other = {"f0": "f1", "f1": "f0"}
    for (f, t), volume in scores["labels"].items():
        assert _foreground_iou(silver[(f, t)], volume) > _foreground_iou(silver[(other[f], t)], volume), (f, t)
    # The record says which method ran, and the fallback when the one asked for could not.
    method, fallbacks, step = METHODS[label][2]
    assert (record["volume_method"], record["fallbacks"], record["z_step_um"]) == (method, fallbacks, step)


def test_a_linker_that_splits_a_cell_scores_perfectly_plane_by_plane_and_not_whole():
    """The scorer is whole-stack: a run that gives every plane's slice of a cell its own label scores 1 plane by plane and
    well below 1 as a volume. This is the wrong implementation the row names, run on the real silver truth of t000."""
    silver = _truth()[0][("f0", 0)].astype(np.int64)
    split = np.where(silver > 0, silver * DEPTH + np.arange(DEPTH)[:, None, None], 0)
    whole = ctc.seg_score(silver, split)
    per_plane = float(np.mean([ctc.seg_score(silver[z], split[z]) for z in range(DEPTH) if silver[z].any()]))
    assert per_plane == 1.0
    assert ctc.seg_score(silver, silver) == 1.0
    assert whole < 0.5, whole
    assert whole == pytest.approx(_seg_by_contingency(silver, split), abs=1e-12)
    # A run with one truth cell missing and the others relabelled scores (n - 1) / n exactly.
    n = len(np.unique(silver)) - 1
    dropped = np.where(silver == 1, 0, silver + 100)
    assert ctc.seg_score(silver, dropped) == pytest.approx((n - 1) / n, abs=1e-12)
    assert _seg_by_contingency(silver, dropped) == pytest.approx((n - 1) / n, abs=1e-12)
