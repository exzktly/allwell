"""An archive of one file per Z-plane is refused by the pipeline and by Analyze's planner (tracker row S3).

Measured before the refusal existed: with every channel holding every plane (``exp_C01_F001_GFP_z00.tif`` ..
``z10`` and the same for DAPI), ``find_image_groups_in_zip`` returns eleven groups, because the pipeline groups per
nuclear file: each plane is measured as its own image under the same field id, and the rows of eleven planes pool
into one field. Planes are dropped only where they have no nuclear partner. Either way the well reads as complete.
``pipeline.input_layout.planes_as_members`` decides, from the namelist alone, which collisions are a stack written as
files; the pipeline, the Analyze planner and the Run adapter all refuse on it, with one sentence.

The remote staging half is ``tests/test_zstack_stacked_planes_refused_remote.py`` (remote lane).
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

import process_microscopy as pm
from pipeline.input_layout import PLANES_AS_FILES_TAIL, planes_as_members
from services.input_resolution_service import GROUPED, PLANES_AS_FILES, plan_input_layout, resolve_input_output
from tests.test_only_wells_run import stubbed_segmenter  # noqa: F401
from util.schema import parse_schema

SCHEMA = "experiment:well:fov:channel:ignore"
Z = [f"exp_C01_F001_{c}_z{i:02d}.tif" for c in ("GFP", "DAPI") for i in range(11)]
SENTENCE = ("Well C01 holds one file per Z-plane (11 files for DAPI, field F001). "
            "The pipeline reads one multi-page image per channel and field. "
            "Stack them with Datasets → Zip loose folder, then run on its output.")


def _zip(path: Path, names) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for n in names:
            zf.writestr(n, b"\x00")
    return path


def test_planes_as_members_finds_a_z_slot_the_schema_names():
    names = [f"exp_C01_F001_GFP_{i}.tif" for i in range(3)] + ["exp_C01_F001_DAPI_0.tif"]
    found = planes_as_members(names, parse_schema("experiment:well:fov:channel:z"), "_")
    assert found == {("GFP", "F001", ""): [f"exp_C01_F001_GFP_{i}.tif" for i in range(3)]}


def test_planes_as_members_finds_a_z_slot_the_schema_ignores():
    found = planes_as_members(Z, parse_schema(SCHEMA), "_")
    assert found == {(c, "F001", ""): sorted(n for n in Z if f"_{c}_" in n) for c in ("DAPI", "GFP")}


def test_a_date_slot_collision_is_not_refused():
    names = ["exp_C01_F001_GFP_20240101.tif", "exp_C01_F001_GFP_20240102.tif"]
    assert planes_as_members(names, parse_schema(SCHEMA), "_") == {}


def test_a_2d_plate_is_not_refused():
    names = [f"exp_C01_F00{f}_{c}_x.tif" for f in (1, 2, 3) for c in ("GFP", "DAPI")]
    assert planes_as_members(names, parse_schema(SCHEMA), "_") == {}


def test_sidecars_and_directory_entries_are_not_planes():
    names = ["exp_C01_F001_GFP_z00.tif", "._exp_C01_F001_GFP_z01.tif", "__MACOSX/exp_C01_F001_GFP_z02.tif",
             "exp_C01_F001_GFP_z03.txt", "sub/"]
    assert planes_as_members(names, parse_schema(SCHEMA), "_") == {}


def _plate(tmp_path: Path, per_plane=("C01",), flat=("B02",)) -> Path:
    plate = tmp_path / "plate"
    for well in per_plane:
        _zip(plate / "in" / f"{well}.zip", [n.replace("C01", well) for n in Z])
    for well in flat:
        _zip(plate / "in" / f"{well}.zip", [f"exp_{well}_F001_GFP_x.tif", f"exp_{well}_F001_DAPI_x.tif"])
    return plate


def test_every_plane_of_every_channel_is_grouped_today_which_is_why_it_is_refused(tmp_path):
    """The behaviour the refusal replaces: eleven groups, each plane its own image under one field id."""
    groups, _needed = pm.find_image_groups_in_zip(
        _zip(tmp_path / "C01.zip", Z), "DAPI", ["GFP"], tmp_path / "d", schema=parse_schema(SCHEMA), sep="_")
    assert len(groups) == 11


def test_the_pipeline_refuses_with_the_sentence(tmp_path, monkeypatch, stubbed_segmenter):  # noqa: F811
    plate = _plate(tmp_path)

    def _loaded(*a, **k):
        raise AssertionError("a group was loaded before the refusal")

    monkeypatch.setattr(pm, "find_image_groups_in_zip", _loaded)
    monkeypatch.setattr(pm, "process_well_zips", _loaded)
    monkeypatch.setattr(sys, "argv", [
        "process_microscopy.py", "--input_dir", str(plate / "in"), "--output_dir", str(plate / "out"),
        "--nuclear_token", "DAPI", "--fluor_tokens", "GFP", "--filename_schema", SCHEMA,
        "--workers", "1", "--background", "none", "--flatfield", "none", "--no_auto_threshold"])
    with pytest.raises(SystemExit) as exc:
        pm.main()
    assert str(exc.value.code) == SENTENCE


def test_the_pipeline_names_three_wells_and_counts_the_rest(tmp_path):
    from pipeline.input_layout import find_well_zips, refuse_non_zip_input

    wells = ("A01", "A02", "A03", "A04", "A05")
    plate = _plate(tmp_path, per_plane=wells, flat=())
    with pytest.raises(SystemExit) as exc:
        refuse_non_zip_input(plate / "in", find_well_zips(plate / "in"), schema=parse_schema(SCHEMA), sep="_")
    text = str(exc.value.code)
    assert [f"Well {w} holds" in text for w in wells] == [True, True, True, False, False]
    assert "2 more well(s)" in text and text.endswith(PLANES_AS_FILES_TAIL)


def test_the_planner_shows_the_same_verdict(tmp_path):
    plate = _plate(tmp_path)
    plan = plan_input_layout(plate, schema=SCHEMA, sep="_")
    assert (plan.action, plan.message, plan.input_dir, plan.runnable) == (PLANES_AS_FILES, SENTENCE, None, False)
    assert plan_input_layout(plate).action == GROUPED
    # Selecting plate/in itself reaches the same verdict.
    assert plan_input_layout(plate / "in", schema=SCHEMA, sep="_").message == SENTENCE


def test_run_refuses_with_the_plan_the_readout_showed(tmp_path):
    plate = _plate(tmp_path)
    with pytest.raises(ValueError) as exc:
        resolve_input_output(plate, schema=SCHEMA, sep="_")
    assert SENTENCE in str(exc.value)
    assert resolve_input_output(plate)[0] == plate / "in"


def test_a_flat_plate_is_grouped_under_the_same_schema(tmp_path):
    plate = _plate(tmp_path, per_plane=())
    assert plan_input_layout(plate, schema=SCHEMA, sep="_").action == GROUPED
