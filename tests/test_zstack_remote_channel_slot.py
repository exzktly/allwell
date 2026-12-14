"""Remote staging keeps a zip member by the schema's channel slot (Z-stack H6).

``services.remote_staging._member_matches`` used to keep a member when a keep
token was a *substring* of its name, so an experiment called ``GFPscreen`` or a
channel called ``eGFP`` was uploaded as if it were the ``GFP`` channel, while
the pipeline on the remote side groups by the schema's channel slot. These
tests pin that the two sides now classify a member identically.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from process_microscopy import find_image_groups_in_zip
from services.remote_staging import _member_matches, _plan_staging
from util.schema import channel_slot, parse_schema

SCHEMA = "experiment:well:fov:channel"
KEEP = {"GFP", "DAPI"}


def _slot() -> int | None:
    return channel_slot(parse_schema(SCHEMA))


def _kept(member: str, keep=KEEP, schema=SCHEMA) -> bool:
    return _member_matches(
        member, keep, channel_idx=channel_slot(parse_schema(schema)), sep="_",
    )


def _write_zip(path: Path, names: list[str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for n in names:
            zf.writestr(n, b"x")
    return path


def test_an_experiment_named_like_a_channel_is_not_kept():
    assert _kept("GFPscreen_C01_F001_mCherry.tif") is False
    assert _kept("GFPscreen_C01_F001_GFP.tif") is True


def test_a_channel_containing_the_token_is_not_kept():
    assert _kept("exp_C01_F001_eGFP.tif") is False


def test_an_experiment_token_equal_to_a_channel_is_not_the_channel():
    # Token equal to the whole experiment field: the substring rule and a
    # "token anywhere in the name" rule both keep this, the slot rule does not.
    assert _kept("GFP_C01_F001_mCherry.tif") is False
    assert _kept("GFP_C01_F001_DAPI.tif") is True


def test_staging_keeps_what_the_pipeline_groups(tmp_path):
    names = [
        "exp_C01_F001_DAPI.tif", "exp_C01_F001_GFP.tif",
        "exp_C01_F002_DAPI.tif", "exp_C01_F002_GFP.tif",
        "GFPscreen_C01_F003_mCherry.tif",
        "exp_C01_F004_eGFP.tif",
        "exp_C01_F005_mCherry.tif",
    ]
    zp = _write_zip(tmp_path / "C01.zip", names)
    _groups, needed = find_image_groups_in_zip(
        zp, "DAPI", ["GFP"], tmp_path / "dest",
        schema=parse_schema(SCHEMA), sep="_",
    )
    kept = {n for n in names if _kept(n)}
    assert kept == needed == {
        "exp_C01_F001_DAPI.tif", "exp_C01_F001_GFP.tif",
        "exp_C01_F002_DAPI.tif", "exp_C01_F002_GFP.tif",
    }


def test_the_plan_uploads_only_the_slot_matches(tmp_path):
    zp = _write_zip(tmp_path / "C01.zip", [
        "exp_C01_F001_GFP.tif", "GFPscreen_C01_F002_mCherry.tif",
        "exp_C01_F003_eGFP.tif",
    ])
    plans, _uptodate, zero = _plan_staging(
        (zp,), keep_tokens=KEEP, filename_schema=SCHEMA, filename_sep="_",
    )
    assert zero == []
    assert [p.keep for p in plans] == [("exp_C01_F001_GFP.tif",)]


def test_a_well_matching_only_by_substring_is_zero_match(tmp_path):
    zp = _write_zip(tmp_path / "C01.zip", [
        "exp_C01_F001_eGFP.tif", "exp_C01_F002_eGFP.tif",
    ])
    plans, _uptodate, zero = _plan_staging(
        (zp,), keep_tokens=KEEP, filename_schema=SCHEMA, filename_sep="_",
    )
    assert zero == ["C01"]
    assert plans == []


def test_no_schema_keeps_the_substring_rule(tmp_path):
    assert _member_matches("exp_C01_F001_eGFP.tif", KEEP, channel_idx=None,
                           sep="_") is True
    zp = _write_zip(tmp_path / "C01.zip", ["exp_C01_F001_eGFP.tif"])
    plans, _u, zero = _plan_staging(
        (zp,), keep_tokens=KEEP, filename_schema="", filename_sep="_",
    )
    assert zero == []
    assert [p.keep for p in plans] == [None]  # nothing dropped: staged whole


def test_the_plan_reads_a_middle_channel_slot_with_a_dash_separator(tmp_path):
    zp = _write_zip(tmp_path / "C01.zip", [
        "exp-GFP-C01-F001.tif", "exp-eGFP-C01-F002.tif",
    ])
    plans, _uptodate, zero = _plan_staging(
        (zp,), keep_tokens={"GFP"}, filename_schema="experiment:channel:well:fov",
        filename_sep="-",
    )
    assert zero == []
    assert [p.keep for p in plans] == [("exp-GFP-C01-F001.tif",)]
