"""Each downloaded sample's suggested settings, run on the real data (public-data lane).

The archive is prepared as the app prepares it, the catalogue's preset is handed to a real Analyze form, the argv is
the one Run would start (``tests/_demo_argv.py``), and the real pipeline runs it.  Only the tracking flags are taken
off: tracking needs a Trackastra interpreter this lane does not have, and it links the objects without changing them.

Measured: CHO, first timepoint, 10 and 9 objects (the challenge's truth: 10 and 4; four of sequence 02's nine do not
touch the image edge), and 8 of 10 and 4 of 4 of the truth's nuclei matched at IoU > 0.5.  Over the ten timepoints,
f0 10 to 12 and f1 9 to 11.  tubhiswt, one object per timepoint.
"""
from __future__ import annotations

import io
import subprocess
import zipfile
from pathlib import Path

import pandas as pd
import pytest
import tifffile

from datasets.demo_data import demo_data_compute
from datasets.demo_data.catalogue import entry
from datasets.import_loose import apply as il_apply
from datasets.ome_import import apply as ome_apply
from datasets.ome_import.ome_import_compute import ConversionParams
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
CHO_MATCHED = {"f0": 8, "f1": 4}


def _silver_t000(field: str):
    with zipfile.ZipFile(require("cho")) as archive:
        return tifffile.imread(io.BytesIO(archive.read(f"Fluo-N3DH-CHO/{CHO_SEQUENCE[field]}_ST/SEG/man_seg000.tif")))


def _labels_t000(out: Path, field: str):
    with zipfile.ZipFile(out / "A01_out.zip") as archive:
        return tifffile.imread(io.BytesIO(archive.read(f"ctc_nuc_A01_{field}_t000_labels.tif")))


def _run(qtbot, monkeypatch, sample_id, dataset) -> tuple[pd.DataFrame, Path]:
    form = handed_off_form(qtbot, monkeypatch, dataset, entry(sample_id).preset)
    argv = app_argv(form, monkeypatch)
    if sample_id == "cho":
        assert argv[argv.index("--track") + 1] == "greedy"
        assert argv[argv.index("--track_model") + 1] == "ctc"
        assert argv[argv.index("--track_interval_min") + 1] == "9.5"
        assert "--track_python" in argv
        for flag in ("--track", "--track_model", "--track_interval_min", "--track_python"):
            del argv[argv.index(flag):argv.index(flag) + 2]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    out = Path(argv[argv.index("--output_dir") + 1])
    return pd.read_csv(out / "measurements_A01.csv.gz"), out


def test_cho_finds_the_truths_nuclei(qtbot, monkeypatch):
    pytest.importorskip("analyze.tracking_section")     # CHO's preset tracks, which a build without Tracking cannot
    dataset = scratch_dir("demo-cho") / "cho"
    demo_data_compute.prepare_cho(require("cho"), dataset, il_apply.convert_to_new_destination)
    rows, out = _run(qtbot, monkeypatch, "cho", dataset)
    assert sorted(rows.timepoint.unique()) == [f"t{t:03d}" for t in range(10)]
    first = rows[rows.timepoint == "t000"]
    found = first.groupby("fov").size().to_dict()
    expected = dict(entry("cho").expected_objects)
    assert found.keys() == expected.keys()
    assert all(abs(found[f] - expected[f]) <= 1 for f in expected), (found, expected)
    assert abs(found["f0"] - CHO_TRUTH["f0"]) <= 1, found
    # Sequence 02's other objects are cut by the image edge, which the run records and the truth does not count.
    inner = int(((first.fov == "f1") & (first.qc_touches_border == 0)).sum())
    assert abs(inner - CHO_TRUTH["f1"]) <= 1, (inner, found)
    matched = {f: _matched(_labels_t000(out, f), _silver_t000(f)) for f in CHO_SEQUENCE}
    assert matched == CHO_MATCHED, matched


def test_tubhiswt_finds_the_polar_body_in_both_channels(qtbot, monkeypatch):
    dataset = scratch_dir("demo-tubhiswt") / "tubhiswt"
    demo_data_compute.prepare_tubhiswt(require("tubhiswt"), dataset, ome_apply.convert, ConversionParams)
    rows, _out = _run(qtbot, monkeypatch, "tubhiswt", dataset)
    (_field, expected), = entry("tubhiswt").expected_objects
    assert rows.groupby("timepoint").size().to_dict() == {f"t{t}": expected for t in range(10)}
    assert {"c0_mean_intensity", "c1_mean_intensity"} <= set(rows.columns)
    assert (rows.shape_solidity > 0.9).all()     # one compact body, not a ragged patch of the embryo
    assert rows.area_px.between(100, 400).all(), rows.area_px.tolist()
