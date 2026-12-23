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
import numpy as np
import tifffile

from datasets.demo_data import catalogue, check_compute, synthetic_compute as syn
from pipeline.zstack import write_stack
from tests._demo_argv import app_argv, handed_off_form
from tests.fixtures import zstack_plate
from util import acquisition_record

ROOT = Path(__file__).resolve().parent.parent
#: The flags of the argv the app builds from the catalogue's synthetic preset (``tests/_demo_argv.py``), without the
#: input and output folders; filled by :func:`flags` once per process.
_FLAGS: list[str] = []


def _run(dataset: Path, *changes: str, out: str = "results") -> Path:
    """Run the pipeline on *dataset* with :data:`_FLAGS`, each ``--name value`` pair in *changes* replacing its own."""
    assert _FLAGS, "ask for the flags fixture"
    flags = list(_FLAGS)
    for name, value in zip(changes[::2], changes[1::2]):
        if name in flags:
            flags[flags.index(name) + 1] = value
        else:
            flags += [name, value]
    done = subprocess.run([sys.executable, str(ROOT / "process_microscopy.py"), "--input_dir", str(dataset / "in"),
                           "--output_dir", str(dataset / out), *flags], capture_output=True, text=True, timeout=240)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    return dataset / out


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    dataset = tmp_path_factory.mktemp("demo") / "synthetic"
    syn.render_synthetic_plate(dataset)
    return dataset


@pytest.fixture
def flags(qtbot, monkeypatch, rendered):
    if not _FLAGS:
        form = handed_off_form(qtbot, monkeypatch, rendered, catalogue.entry(syn.SAMPLE_ID).preset)
        argv = app_argv(form, monkeypatch)[2:]
        for folder in ("--input_dir", "--output_dir"):
            del argv[argv.index(folder):argv.index(folder) + 2]
        _FLAGS.extend(argv)
    return _FLAGS


@pytest.fixture
def ran(rendered, flags):
    if not (rendered / "results").exists():
        _run(rendered)
    return rendered


def test_a_real_run_finds_every_nucleus_with_its_mean(ran):
    """Counted and measured here from the CSVs and hand arithmetic (``g = 4001 + 7 i``, mean ``7 g``), not through
    the checker or the renderer's own answers."""
    means = []
    for well in ("A01", "A02", "B01", "B02"):
        rows = pd.read_csv(ran / "results" / f"measurements_{well}.csv.gz")
        assert len(rows) == 16, well
        assert sorted(rows.groupby(["fov", "timepoint"]).size()) == [4, 4, 4, 4], well
        means += list(rows["gfp_mean_intensity"])
    assert sorted(means) == pytest.approx([7 * (4001 + 7 * i) for i in range(64)], rel=1e-6)


def test_the_check_passes_the_real_run(ran):
    report = check_compute.check_result(ran)
    assert (report.state, report.message) == ("passed", "Diagnostic passed: 64 of 64 nuclei found.")


def test_a_changed_gfp_profile_is_caught(tmp_path, monkeypatch, flags):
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


def test_a_well_where_nothing_is_found_is_a_miss_not_an_unfinished_run(tmp_path, flags):
    """B02's DAPI is blank, so the run finishes and finds no cell there; the pipeline records the well as
    ``missing`` with every group in ``no_cells``, and the check must call that a miss, not an unfinished run."""
    dataset = tmp_path / "blank"
    syn.render_synthetic_plate(dataset)
    archive = dataset / "in" / "B02.zip"
    with zipfile.ZipFile(archive) as zf:
        members = {name: zf.read(name) for name in zf.namelist()}
    blank = io.BytesIO()
    write_stack(blank, np.full((syn.DEPTH, syn.SIZE, syn.SIZE), 80, np.uint16), z_step_um=syn.Z_STEP_UM)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as zf:
        for name, data in members.items():
            zf.writestr(name, blank.getvalue() if "_DAPI_" in name else data)
    out = _run(dataset)
    record = json.loads((out / "pipeline_info.json").read_text())["run_check"]["wells"]["B02"]
    assert (record["health"], record["no_cells"], record["missing_count"]) == ("missing", 4, 0)
    report = check_compute.check_result(dataset)
    assert (report.state, report.message) == ("failed", "Diagnostic failed: 48 of 64 nuclei found. "
                                                         "Missed in B02 (fields 0, 1).")


@pytest.fixture
def unkeyed_requirements(ran):
    """The sample's key with its ``requires`` taken away, beside the same input."""
    root = ran.parent / "bare"
    root.mkdir(exist_ok=True)
    if not (root / "in").exists():
        (root / "in").symlink_to(ran / "in")
    key = json.loads((ran / "demo.json").read_text())
    key["expected"].pop("requires")
    (root / "demo.json").write_text(json.dumps(key))
    return root


@pytest.mark.parametrize("change, label", [
    (("--z_handling", "mean"), "Measure on"),
    (("--z_handling", "best_focus"), "Measure on"),
    (("--z_range_index", "0:1"), "Planes"),
    (("--z_step_every", "3"), "Use every nth plane"),
    (("--flatfield", "gaussian"), "Flat-field correction"),
])
def test_each_required_setting_changes_the_answer_and_is_named(ran, unkeyed_requirements, change, label):
    """Measured, not assumed: without ``requires`` the run fails the check, so the setting really moves the means;
    with it, the run is not checked and the setting is named."""
    out = _run(ran, *change, out=f"results-{change[0][2:]}-{change[1].replace(':', '_')}")
    assert check_compute.check_result(unkeyed_requirements, out).state == "failed"
    report = check_compute.check_result(ran, out)
    assert (report.state, report.message) == (
        "not_checked", f"Ran, but not checked: the run's settings differ from the sample's ({label}).")


@pytest.mark.parametrize("change", [("--background", "fft_bandpass"), ("--background", "robust_mesh")])
def test_a_setting_the_answers_do_not_depend_on_still_passes(ran, change):
    out = _run(ran, *change, out=f"results-{change[1]}")
    assert check_compute.check_result(ran, out).passed


def test_the_key_requires_exactly_the_measured_settings():
    assert [(n["option"], n["value"]) for n in syn.expected_answers()["requires"]] == [
        ("z_handling", "max"), ("z_range_index", None), ("z_step_every", None), ("flatfield", "none")]
