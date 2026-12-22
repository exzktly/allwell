"""The offline sample plate (``datasets/demo_data/synthetic_compute.py``): a real run of it finds exactly the
answers written beside it, and it draws the same pixels as the test suite's own generator.
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest
import tifffile

from datasets.demo_data import check_compute, synthetic_compute as syn
from tests.fixtures import zstack_plate
from util import acquisition_record

ROOT = Path(__file__).resolve().parent.parent
#: What a sample's preset asks for, so the measured intensity is the raw one.
FLAGS = ("--nuclear_token", "DAPI", "--fluor_tokens", "GFP", "--filename_schema",
         "experiment:channel:well:fov:timepoint", "--filename_sep", "_", "--segmentation_method",
         "classical_threshold", "--z_handling", "max", "--background", "none", "--flatfield", "none",
         "--no_tophat_fluor", "--no_tophat_nir", "--workers", "2")


def _run(dataset: Path) -> None:
    done = subprocess.run([sys.executable, str(ROOT / "process_microscopy.py"), "--input_dir", str(dataset / "in"),
                           "--output_dir", str(dataset / "out"), *FLAGS], capture_output=True, text=True, timeout=240)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    dataset = tmp_path_factory.mktemp("demo") / "synthetic"
    syn.render_synthetic_plate(dataset)
    _run(dataset)
    return dataset


def test_a_real_run_finds_every_nucleus_with_its_mean(ran):
    """Counted and measured here from the CSVs and hand arithmetic (``g = 4001 + 7 i``, mean ``7 g``), not through
    the checker or the renderer's own answers."""
    means = []
    for well in ("A01", "A02", "B01", "B02"):
        rows = pd.read_csv(ran / "out" / f"measurements_{well}.csv.gz")
        assert len(rows) == 16, well
        assert sorted(rows.groupby(["fov", "timepoint"]).size()) == [4, 4, 4, 4], well
        means += list(rows["gfp_mean_intensity"])
    assert sorted(means) == pytest.approx([7 * (4001 + 7 * i) for i in range(64)], rel=1e-6)


def test_the_check_passes_the_real_run(ran):
    report = check_compute.check_result(ran)
    assert (report.state, report.message) == ("passed", "Diagnostic passed: 64 of 64 nuclei found.")


def test_a_changed_gfp_profile_is_caught(tmp_path, monkeypatch):
    """The answers come from the profile's peak; pixels drawn from another profile must not pass."""
    answers = syn.expected_answers()
    monkeypatch.setattr(syn, "GFP_PROFILE", (1, 3, 6, 4, 2))
    monkeypatch.setattr(syn, "expected_answers", lambda: answers)
    dataset = tmp_path / "bent"
    syn.render_synthetic_plate(dataset)
    _run(dataset)
    report = check_compute.check_result(dataset)
    assert report.state == "failed"
    assert report.message.startswith("Diagnostic failed: 64 of 64 nuclei found. 64 GFP mean(s) differ")


def test_it_draws_what_the_test_suites_generator_draws(tmp_path):
    """Pixel for pixel, and the same nuclei: the two renderers cannot drift apart unnoticed."""
    dataset = tmp_path / "ours"
    syn.render_synthetic_plate(dataset)
    theirs = zstack_plate.render_plate(tmp_path / "theirs", wells=("A01", "A02", "B01", "B02"), size=syn.SIZE)
    ours = json.loads((dataset / "demo.json").read_text())["expected"]["fields"]
    keyed = {(f["well"], f["field"], f["timepoint"]): f["nuclei"] for f in ours}
    assert len(keyed) == len(theirs.fields) == 16
    for (well, fov, tp), field in theirs.fields.items():
        nuclei = keyed[(well, f"f{fov}", f"t{tp}")]
        assert [(n["y"], n["x"]) for n in nuclei] == [n.centre for n in field.nuclei]
        assert [n["mean"] for n in nuclei] == list(field.gfp_means("max"))
        with zipfile.ZipFile(dataset / "in" / f"{well}.zip") as a, zipfile.ZipFile(theirs.archive(well)) as b:
            for channel in ("DAPI", "GFP"):
                mine = tifffile.imread(io.BytesIO(a.read(syn.member_name(channel, well, fov, tp))))
                test = tifffile.imread(io.BytesIO(b.read(theirs.member_name(channel, well, fov, tp))))
                assert mine.dtype == test.dtype and mine.shape == test.shape
                assert (mine == test).all(), (well, fov, tp, channel)


def test_the_folder_is_a_dataset_analyze_reads(tmp_path):
    dataset = tmp_path / "new"
    key = syn.render_synthetic_plate(dataset)
    assert key == dataset / "demo.json"
    assert json.loads(key.read_text())["renderer_version"] == syn.RENDERER_VERSION
    record = acquisition_record.read_record(dataset)
    assert acquisition_record.validate_against_archives(dataset, record).ok
    assert record["timepoints"]["t1"]["pixel_size_um"] == {"x": 0.65, "y": 0.65}
    assert record["timepoints"]["t1"]["z_planes"] == 5
    with zipfile.ZipFile(dataset / "in" / "B02.zip") as zf:
        assert len(zf.namelist()) == 2 * syn.FIELDS * syn.TIMEPOINTS
        assert {i.compress_type for i in zf.infolist()} == {zipfile.ZIP_STORED}
    size = sum(p.stat().st_size for p in dataset.rglob("*") if p.is_file())
    assert 2_500_000 < size < 3_800_000  # the card says about 3 MB


@pytest.mark.parametrize("existing", ["demo.json", "in/A01.zip"])
def test_it_refuses_a_folder_that_holds_a_dataset(tmp_path, existing):
    path = tmp_path / "used" / existing
    path.parent.mkdir(parents=True)
    path.write_bytes(b"mine")
    with pytest.raises(FileExistsError):
        syn.render_synthetic_plate(tmp_path / "used")
    assert path.read_bytes() == b"mine"
    assert sorted(p.name for p in (tmp_path / "used").rglob("*.zip")) == ([path.name] if "zip" in existing else [])


@pytest.mark.parametrize("already_there", [False, True])
@pytest.mark.parametrize("fails_at", ["_write_record", "write_answer_key"])
def test_a_failed_render_leaves_nothing_of_its_own(tmp_path, monkeypatch, already_there, fails_at):
    dest = tmp_path / "part"
    if already_there:
        (dest / "in").mkdir(parents=True)
        (dest / "notes.txt").write_text("keep")

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(syn, fails_at, boom)
    with pytest.raises(OSError, match="disk full"):
        syn.render_synthetic_plate(dest)
    if already_there:
        assert sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*")) == ["in", "notes.txt"]
    else:
        assert not dest.exists()
