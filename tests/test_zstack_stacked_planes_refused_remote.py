"""Remote staging refuses an archive of one file per Z-plane before anything is uploaded (tracker row S3).

The sentence is the pipeline's and the Analyze planner's (``pipeline.input_layout.planes_as_files_sentence``): a remote
run would otherwise upload every plane and then be refused by the pipeline on the cluster.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from services.remote_staging import stage_local_zips

SCHEMA = "experiment:well:fov:channel:ignore"


def _zip(path: Path, names) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        for n in names:
            zf.writestr(n, b"\x00")


def _stage(plate: Path, **kw):
    return stage_local_zips(plate, filename_schema=SCHEMA, filename_sep="_", nuclear_token="DAPI", **kw)


def test_staging_refuses_before_upload(tmp_path, offline_transport):
    plate = tmp_path / "in"
    plate.mkdir()
    _zip(plate / "C01.zip", [f"exp_C01_F001_GFP_z{i:02d}.tif" for i in range(11)] + ["exp_C01_F001_DAPI_z00.tif"])
    _zip(plate / "B02.zip", ["exp_B02_F001_GFP_x.tif", "exp_B02_F001_DAPI_x.tif"])
    for kw in ({}, {"fluor_tokens": ["GFP"]}):
        with pytest.raises(RuntimeError) as exc:
            _stage(plate, **kw)
        assert str(exc.value) == (
            "Well C01 holds one file per Z-plane (11 files for GFP, field F001). "
            "The pipeline reads one multi-page image per channel and field. "
            "Stack them with Datasets → Zip loose folder, then run on its output.")
    assert not list(plate.glob("*.tmp")) and sorted(p.name for p in plate.iterdir()) == ["B02.zip", "C01.zip"]


def test_a_flat_plate_is_staged(tmp_path, offline_transport):
    plate = tmp_path / "in"
    plate.mkdir()
    _zip(plate / "B02.zip", ["exp_B02_F001_GFP_x.tif", "exp_B02_F001_DAPI_x.tif"])
    assert [p.name for p in _stage(plate).well_zips] == ["B02.zip"]
