"""The two 2-D Cell Tracking Challenge samples (HeLa, GOWT1), prepared as the app prepares them and run with the argv Run
builds from the catalogue's suggested settings (public-data lane).

The run is ``tests/test_demo_public.py``'s ``_run``: the real Analyze form, the real ``process_microscopy.py``, the
tracking flags checked and then taken off (tracking needs a Trackastra interpreter this lane does not have; it links the
objects without changing them).  Each sample is scored against the challenge's own truth, which ships in the same
archive:

* **detection**, by the challenge's TRA rule (``tests/_ctc_score.detection_matches``: a marker is found when one run
  object covers more than half of its pixels), summed over all 92 frames of each sequence;
* **segmentation**, the challenge's hand-drawn masks (``<seq>_GT/SEG``, a few dozen frames) matched by the run's labels at
  intersection over union above 0.5 (``test_zstack_public_classical_seeding._matched``).

Measured with the suggested settings (2026-12-29):

* **HeLa** (``li`` threshold, 9 um nucleus): first frame 35 and 123 objects against the truth's 43 and 125 nuclei;
  detection 7,462 of 8,639 markers (0.864) and 22,836 of 25,420 (0.898); segmentation 1,151 of 1,386 masks.  The misses
  are dim nuclei barely above the background: the default ``li_otsu_switch`` threshold found 0.852 by a looser rule, and
  Otsu's 0.805.
* **GOWT1** (``spacing`` seeds): first frame 18 and 22 objects against 23 and 25; detection 1,567 of 2,058 (0.761) and
  2,035 of 2,517 (0.809); segmentation 177 of 265.  The misses are the faintest nuclei, a few grey levels above zero.
  The default ``h_maxima`` seeds found as many and four times the extra objects (21% of objects against 4.6%).

The floors are a little under those figures, so a regression in the segmenter, the hand-off or the preparation fails here
rather than only moving a printed number.
"""
from __future__ import annotations

import io
import zipfile

import numpy as np
import pytest
import tifffile

from datasets.demo_data import demo_data_compute
from datasets.demo_data.catalogue import entry
from datasets.import_loose import apply as il_apply
from tests import _ctc_score as ctc
from tests._public_data import require, scratch_dir
from tests.test_demo_public import _run
from tests.test_zstack_public_classical_seeding import _matched

#: sample -> (the challenge's nuclei at t000 of sequences 01 and 02, detection floor per field, masks matched floor,
#: the masks there are)
TRUTH = {
    "hela": ({"f0": 43, "f1": 125}, {"f0": 0.85, "f1": 0.88}, 1120, 1386),
    "gowt1": ({"f0": 23, "f1": 25}, {"f0": 0.74, "f1": 0.79}, 170, 265),
}
SEQUENCE = {"f0": "01", "f1": "02"}


@pytest.mark.timeout(900)
@pytest.mark.parametrize("sample_id", ["hela", "gowt1"])
def test_a_2d_challenge_sample_finds_the_truths_nuclei_in_every_frame(qtbot, monkeypatch, sample_id):
    pytest.importorskip("analyze.tracking_section", reason="the Tracking feature is not in this build")   # the preset tracks
    seq, archive = demo_data_compute.CTC_SEQUENCES[sample_id], require(sample_id)
    dataset = scratch_dir(f"demo-{sample_id}") / sample_id
    demo_data_compute.prepare_ctc(sample_id, archive, dataset, il_apply.convert_to_new_destination)
    rows, out = _run(qtbot, monkeypatch, sample_id, dataset)
    frames = [f"t{t:03d}" for t in range(demo_data_compute.CTC_TIMEPOINTS)]
    assert {f: sorted(g.timepoint.unique()) for f, g in rows.groupby("fov")} == {"f0": frames, "f1": frames}
    first = rows[rows.timepoint == "t000"].groupby("fov").size().to_dict()
    expected = dict(entry(sample_id).expected_objects)
    assert first.keys() == expected.keys() and all(abs(first[f] - expected[f]) <= 2 for f in expected), (first, expected)

    nuclei_t000, floors, masks_floor, masks = TRUTH[sample_id]
    recall, matched, truth_masks = {}, 0, 0
    with zipfile.ZipFile(archive) as truth, zipfile.ZipFile(out / "A01_out.zip") as labels:
        names = set(truth.namelist())
        for field, number in SEQUENCE.items():
            markers_seen = markers_found = 0
            for t in range(demo_data_compute.CTC_TIMEPOINTS):
                run = tifffile.imread(io.BytesIO(labels.read(f"{seq.experiment}_nuc_A01_{field}_t{t:03d}_labels.tif")))
                markers = tifffile.imread(io.BytesIO(truth.read(f"{seq.folder}/{number}_GT/TRA/man_track{t:03d}.tif")))
                assert markers.shape == run.shape, (markers.shape, run.shape)
                count = len(np.unique(markers)) - 1
                if t == 0:
                    assert count == nuclei_t000[field], (field, count)
                markers_seen += count
                markers_found += len(ctc.detection_matches(markers, run))
                mask_name = f"{seq.folder}/{number}_GT/SEG/man_seg{t:03d}.tif"
                if mask_name in names:
                    drawn = tifffile.imread(io.BytesIO(truth.read(mask_name)))
                    truth_masks += len(np.unique(drawn)) - 1
                    matched += _matched(run, drawn)
            recall[field] = markers_found / markers_seen
    print(f"{sample_id}: detection {recall}, masks matched {matched} of {truth_masks}")
    assert all(recall[f] >= floors[f] for f in floors), (recall, floors)
    assert truth_masks == masks and matched >= masks_floor, (matched, truth_masks)
