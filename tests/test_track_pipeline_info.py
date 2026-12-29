"""The ``tracking`` block of ``pipeline_info.json`` (tracker row C11).

``process_microscopy.write_pipeline_info`` writes what a tracked run asked of tracking, and a later run that does not
track keeps that block for as long as the plate still holds a tracking record (decision 16). The launcher module holds
the helpers because ``process_microscopy`` imports them and must not import pandas.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import process_microscopy as pm
from pipeline.tracking_launch import (
    TRACKING_BLOCK, carry_tracking_block, carry_tracking_block_into, read_tracking_block, tracking_block,
    tracking_block_from_options)
from review.domain.viewer_state import read_pipeline_info
from tests._pipeline_plate import _plate, run_main, stubbed_segmenter  # noqa: F401 — a fixture, used by name

ILP = tracking_block(mode="ilp", model="ctc", drift_correction=False, frame_interval_min=None, division_filter=False)
GREEDY = tracking_block(mode="greedy", model="general_2d", drift_correction=True, frame_interval_min=30.0,
                        division_filter=True)


def _write(out: Path, tmp_path: Path, **kw) -> dict:
    src = tmp_path / "in"
    src.mkdir(exist_ok=True)
    out.mkdir(exist_ok=True)
    pm.write_pipeline_info(
        out, input_dir=src, filename_schema="experiment:channel:well:fov:timepoint", filename_sep="_",
        nuclear_token="NIR", fluor_tokens=["GFP"], smfish_tokens=[], segmentation_method="stardist_nuclei",
        cytoplasm_token="", min_nucleus_area_px=50, **kw)
    return json.loads((out / "pipeline_info.json").read_text())


def _seed(out: Path, block: dict, *, record: bool) -> None:
    out.mkdir(exist_ok=True)
    (out / "pipeline_info.json").write_text(json.dumps({"schema": "stale", TRACKING_BLOCK: block}))
    if record:
        (out / "tracks").mkdir(exist_ok=True)
        (out / "tracks" / "A01_record.json").write_text("{}")


def test_a_tracking_run_writes_the_block(tmp_path):
    info = _write(tmp_path / "out", tmp_path, tracking=ILP)
    assert info["tracking"] == {"format_version": 1, "mode": "ilp", "model": "ctc", "drift_correction": False,
                                "division_filter": False, "frame_interval_min": None}


def test_a_run_without_tracking_writes_none(tmp_path):
    assert "tracking" not in _write(tmp_path / "out", tmp_path)


def test_the_block_is_kept_while_a_record_exists(tmp_path):
    out = tmp_path / "out"
    _seed(out, GREEDY, record=True)
    assert _write(out, tmp_path, tracking=None)["tracking"] == GREEDY


def test_the_block_is_dropped_when_no_record_exists(tmp_path):
    out = tmp_path / "out"
    _seed(out, GREEDY, record=False)
    assert "tracking" not in _write(out, tmp_path, tracking=None)
    _seed(out, GREEDY, record=False)
    (out / "tracks").mkdir()          # the folder alone, with no record in it, keeps nothing either
    assert "tracking" not in _write(out, tmp_path, tracking=None)


def test_a_tracking_run_replaces_an_older_block(tmp_path):
    out = tmp_path / "out"
    _seed(out, GREEDY, record=True)
    assert _write(out, tmp_path, tracking=ILP)["tracking"] == ILP


def test_review_reads_the_block(tmp_path):
    out = tmp_path / "out"
    _write(out, tmp_path, tracking=ILP)
    assert read_pipeline_info(out, check_parent=False)[3]["tracking"] == ILP
    plain = tmp_path / "plain"
    _write(plain, tmp_path)
    assert read_pipeline_info(plain, check_parent=False)[3]["tracking"] is None


def test_the_block_is_built_from_the_run_s_options():
    options = {"mode": "greedy", "model": "general_2d", "drift": True, "division_filter": True, "interval_min": 30.0,
               "python": "/p",
               "nuclear_token": "DAPI", "schema": "s", "sep": "_"}
    assert tracking_block_from_options(options) == GREEDY
    assert tracking_block_from_options(None) is None


@pytest.mark.parametrize("existing", ["{ not json", "[1, 2]", json.dumps({"tracking": "text"})])
def test_an_unreadable_or_malformed_existing_file_carries_nothing_and_raises_nothing(tmp_path, existing):
    path = tmp_path / "pipeline_info.json"
    path.write_text(existing)
    (tmp_path / "tracks").mkdir()
    (tmp_path / "tracks" / "A01_record.json").write_text("{}")
    info: dict = {}
    carry_tracking_block(info, path, tmp_path / "tracks")
    assert info == {}
    assert read_tracking_block(path) is None
    assert read_tracking_block(tmp_path / "missing.json") is None


def test_a_block_the_run_already_has_is_not_overwritten(tmp_path):
    _seed(tmp_path, GREEDY, record=True)
    info = {"tracking": ILP}
    carry_tracking_block(info, tmp_path / "pipeline_info.json", tmp_path / "tracks")
    assert info == {"tracking": ILP}


def test_the_fetched_file_gets_the_prior_block_only_when_it_has_none_and_a_record_is_here(tmp_path):
    fetched = tmp_path / "pipeline_info.json"
    tracks = tmp_path / "tracks"
    fetched.write_text(json.dumps({"schema": "host"}))
    assert not carry_tracking_block_into(fetched, GREEDY, tracks)            # no record here
    assert not carry_tracking_block_into(fetched, None, tracks)
    tracks.mkdir()
    (tracks / "B02_record.json").write_text("{}")
    assert not carry_tracking_block_into(fetched, None, tracks)
    assert json.loads(fetched.read_text()) == {"schema": "host"}
    assert carry_tracking_block_into(fetched, GREEDY, tracks)
    assert json.loads(fetched.read_text()) == {"schema": "host", "tracking": GREEDY}
    assert not carry_tracking_block_into(fetched, ILP, tracks)               # already has one
    assert json.loads(fetched.read_text())["tracking"] == GREEDY
    fetched.write_text("{ not json")
    assert not carry_tracking_block_into(fetched, GREEDY, tracks)


def test_main_writes_the_block_before_any_well_is_processed(tmp_path, monkeypatch, stubbed_segmenter):
    """The call order the app runs: ``main`` parses ``--track``, writes the sidecar, then processes wells."""
    plate = _plate(tmp_path)
    seen: list[dict | None] = []
    real = pm.process_well_zip_task

    def _spy(*args, **kw):
        seen.append(json.loads((plate / "out" / "pipeline_info.json").read_text()).get("tracking"))
        return real(*args, **kw)

    monkeypatch.setattr(pm, "process_well_zip_task", _spy)
    run_main(monkeypatch, plate, extra=("--track", "ilp", "--track_model", "ctc", "--track_no_drift", "--track_no_division_filter",
                                        "--track_python", ""))
    assert seen == [ILP], "the block was not on disk when the first well started"
    assert json.loads((plate / "out" / "pipeline_info.json").read_text())["tracking"] == ILP


def test_nothing_here_imports_the_table_module_into_the_pipeline_entry_point():
    from tests._repo_scan import REPO_ROOT

    text = (REPO_ROOT / "process_microscopy.py").read_text()
    assert "track_tables" not in text


def test_the_interpreter_s_path_is_not_written_into_the_dataset(tmp_path, monkeypatch, stubbed_segmenter):
    """The interpreter is a setting of the computer: the dataset records that it was tracked, not where Python is."""
    plate = _plate(tmp_path)
    python = tmp_path / "private env" / "python"
    python.parent.mkdir()
    python.write_text("#!/bin/sh\nexit 3\n")
    python.chmod(0o755)
    run_main(monkeypatch, plate, extra=("--track", "greedy", "--track_python", str(python)))
    text = (plate / "out" / "pipeline_info.json").read_text()
    assert json.loads(text)["execution_options"]["track_python"] == ""
    assert str(python) not in text and "private env" not in text
