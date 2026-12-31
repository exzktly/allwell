"""Each downloaded sample's suggested settings, run on the real data (public-data lane).

The archive is prepared as the app prepares it, the catalogue's preset is handed to a real Analyze form, the argv is
the one Run would start (``tests/_demo_argv.py``), and the real pipeline runs it.  Only the tracking flags are taken
off: tracking needs a Trackastra interpreter this lane does not have, and it links the objects without changing them.
The two 2-D challenge samples (HeLa, GOWT1) are run in ``tests/test_demo_public_2d.py``, so that their runs go to
another worker than CHO's.

Measured: CHO, all 92 timepoints run; at the first, 11 and 9 objects (the challenge's truth: 10 and 4; four of sequence 02's nine do not
touch the image edge), and all 10 and 4 of the truth's nuclei matched at IoU > 0.5.

Measured: BBBC050's four test embryos against their instance labels (IoU above 0.5), summed: t001 8 of 8 nuclei
(8 objects), t301 26 of 26 (32), t501 86 of 134 (169).
"""
from __future__ import annotations

import io
import subprocess
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import tifffile

from datasets.demo_data import demo_data_compute
from datasets.demo_data.catalogue import entry
from datasets.import_loose import apply as il_apply
from tests._demo_argv import app_argv, handed_off_form
from tests._public_data import require, scratch_dir
from tests.test_zstack_public_classical_seeding import _matched

#: The challenge's silver-truth nuclei at t000 of sequences 01 and 02 (the sample's fields f0 and f1).
CHO_TRUTH = {"f0": 10, "f1": 4}
#: The sample's fields and the challenge's sequences they hold.
CHO_SEQUENCE = {"f0": "01", "f1": "02"}
#: Truth nuclei matched at t000 (intersection over union above 0.5, ``test_zstack_public_classical_seeding._matched``)
#: by the run's own 3-D labels, measured with the preset.  A count alone passes a run that finds as many objects in
#: the wrong places; this does not.
CHO_MATCHED = {"f0": 10, "f1": 4}      # every one of the truth's nuclei


def _silver_t000(field: str):
    with zipfile.ZipFile(require("cho")) as archive:
        return tifffile.imread(io.BytesIO(archive.read(f"Fluo-N3DH-CHO/{CHO_SEQUENCE[field]}_ST/SEG/man_seg000.tif")))


def _labels_t000(out: Path, field: str):
    with zipfile.ZipFile(out / "A01_out.zip") as archive:
        return tifffile.imread(io.BytesIO(archive.read(f"ctc_nuc_A01_{field}_t000_labels.tif")))


#: Each tracked sample's tracking flags, as Run sends them; the run here takes them off (the module docstring says why).
TRACKING_FLAGS = {"cho": ("greedy", "ctc", "9.5"), "hela": ("greedy", "general_2d", "30.0"),
                  "gowt1": ("greedy", "general_2d", "5.0")}


def _run(qtbot, monkeypatch, sample_id, dataset) -> tuple[pd.DataFrame, Path]:
    form = handed_off_form(qtbot, monkeypatch, dataset, entry(sample_id).preset)
    argv = app_argv(form, monkeypatch)
    if sample_id in TRACKING_FLAGS:
        sent = tuple(argv[argv.index(flag) + 1] for flag in ("--track", "--track_model", "--track_interval_min"))
        assert sent[:2] == TRACKING_FLAGS[sample_id][:2] and float(sent[2]) == float(TRACKING_FLAGS[sample_id][2]), sent
        assert "--track_python" in argv
        for flag in ("--track", "--track_model", "--track_interval_min", "--track_python"):
            del argv[argv.index(flag):argv.index(flag) + 2]
    else:
        assert "--track" not in argv
    done = subprocess.run(argv, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    out = Path(argv[argv.index("--output_dir") + 1])
    tables = sorted(out.glob("measurements_*.csv.gz"))
    return pd.concat([pd.read_csv(table).assign(well=table.name.split("_")[1].split(".")[0]) for table in tables]), out


@pytest.mark.parametrize("sample_id", ["cho", "hela", "gowt1", "bbbc050"])
def test_the_catalogue_says_what_the_real_sample_holds(sample_id):
    """An agent plans a run on this before the dataset is there, and shows the person the size."""
    from analyze.agent_run import _read_dataset

    root, holds = scratch_dir(f"holds-{sample_id}"), entry(sample_id).holds
    dataset = root / sample_id
    if sample_id == "bbbc050":
        demo_data_compute.prepare_bbbc050(require(sample_id), dataset, il_apply.convert_to_new_destination)
    else:
        demo_data_compute.prepare_ctc(sample_id, require(sample_id), dataset, il_apply.convert_to_new_destination)
    _in, _out, found = _read_dataset(dataset, None)
    assert (dict(holds.wells), list(holds.channels), list(holds.timepoints), holds.z_planes, holds.pixel_size_um) == (
        found.wells, found.channels, found.timepoints, found.z_planes, found.pixel_size_um)
    assert {meta["z_step_um"] for meta in found.record["timepoints"].values()} == {holds.z_step_um}
    size = sum(p.stat().st_size for p in dataset.rglob("*") if p.is_file())
    assert size <= holds.dataset_bytes < 1.1 * size and holds.working_bytes > 2 * size


@pytest.mark.timeout(900)
def test_cho_finds_the_truths_nuclei(qtbot, monkeypatch):
    pytest.importorskip("analyze.tracking_section", reason="the Tracking feature is not in this build")     # CHO's preset tracks, which a build without Tracking cannot
    dataset = scratch_dir("demo-cho") / "cho"
    demo_data_compute.prepare_ctc("cho", require("cho"), dataset, il_apply.convert_to_new_destination)
    rows, out = _run(qtbot, monkeypatch, "cho", dataset)
    assert sorted(rows.timepoint.unique()) == [f"t{t:03d}" for t in range(92)]
    first = rows[rows.timepoint == "t000"]
    found = first.groupby("fov").size().to_dict()
    expected = dict(entry("cho").expected_objects)
    assert found.keys() == expected.keys()
    assert all(abs(found[f] - expected[f]) <= 1 for f in expected), (found, expected)
    # Sequence 02's other objects are cut by the image edge, which the run records and the truth does not count.
    inner = int(((first.fov == "f1") & (first.qc_touches_border == 0)).sum())
    assert abs(inner - CHO_TRUTH["f1"]) <= 1, (inner, found)
    matched = {f: _matched(_labels_t000(out, f), _silver_t000(f)) for f in CHO_SEQUENCE}
    assert matched == CHO_MATCHED, matched


@pytest.mark.timeout(900)
def test_the_mouse_embryos_nuclei_match_the_ground_truth(qtbot, monkeypatch):
    dataset = scratch_dir("demo-bbbc050") / "bbbc050"
    demo_data_compute.prepare_bbbc050(require("bbbc050"), dataset, il_apply.convert_to_new_destination)
    rows, out = _run(qtbot, monkeypatch, "bbbc050", dataset)
    frames = [f"t{t:03d}" for t in range(1, 502, 50)]
    assert {w: sorted(g.timepoint.unique()) for w, g in rows.groupby("well")} == {
        w: frames for w in ("A01", "A02", "A03", "A04")}
    total = {t: [0, 0, 0] for t in (1, 301, 501)}       # truth nuclei, objects found, matched
    with zipfile.ZipFile(require("bbbc050-gt")) as truth_zip:
        for n in (1, 2, 3, 4):
            with zipfile.ZipFile(f"{out}/A0{n}_out.zip") as labels:
                for t in total:
                    truth = tifffile.imread(io.BytesIO(truth_zip.read(
                        f"GroundTruth/test/GroundTruth_QCANet/Emb{n}_t{t:03d}.tif")))
                    run = tifffile.imread(io.BytesIO(labels.read(f"bbbc_nuc_A0{n}_f0_t{t:03d}_labels.tif")))
                    assert truth.shape == run.shape and truth.shape[0] == 51, (truth.shape, run.shape)
                    counts = (len(np.unique(truth[truth > 0])), len(np.unique(run[run > 0])), _matched(run, truth))
                    print(f"BBBC050 Emb{n} t{t:03d}: truth {counts[0]}, found {counts[1]}, matched {counts[2]}")
                    total[t] = [a + b for a, b in zip(total[t], counts)]
                    if t == 1:
                        ((_field, expected),) = entry("bbbc050").expected_objects
                        assert counts == (2, expected, 2), (n, counts)
    print(total)
    assert total[1] == [8, 8, 8]
    assert total[301][0] == 26 and total[301][2] == 26 and abs(total[301][1] - 32) <= 2, total
    assert total[501][0] == 134 and total[501][2] >= 80 and abs(total[501][1] - 169) <= 10, total
