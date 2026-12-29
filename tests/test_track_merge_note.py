"""Merge Plates says what became of the ``tracking`` block, from what the merge does (row C11).

The block is carried with the tracks (``datasets.merge_plates.apply._carry_plate_tracks`` keeps the first plate's that
has one), so the merge must not warn that it drops "tracking settings", and must say when the two plates were tracked
with different settings, which only the first plate's block then records.
"""

from __future__ import annotations

import json

import pytest

from datasets.merge_plates.apply import execute_plan as merge_execute, tracking_merge_note
from datasets.merge_plates.merge_plates_compute import build_plate_merge_plan
from pipeline.tracking_launch import tracking_block
from tests.fixtures.tracked_dataset import build_tracked_dataset

GREEDY = tracking_block(mode="greedy", model="general_2d", drift_correction=True, frame_interval_min=None,
                        division_filter=True)
ILP = tracking_block(mode="ilp", model="ctc", drift_correction=False, frame_interval_min=5.0,
                     division_filter=False)


def _plate(tmp_path, name, wells, block):
    ds = build_tracked_dataset(tmp_path / name, wells=wells, copies={})
    info_path = ds.out_dir / "pipeline_info.json"
    info = json.loads(info_path.read_text()) if info_path.is_file() else {}
    if block is None:
        info.pop("tracking", None)
    else:
        info["tracking"] = block
    info_path.write_text(json.dumps(info))
    return ds


def _merge(tmp_path, block1, block2):
    ds1 = _plate(tmp_path, "ds1", ("B01",), block1)
    ds2 = _plate(tmp_path, "ds2", ("A01",), block2)
    dest = tmp_path / "dest"
    logs: list[str] = []
    plan = build_plate_merge_plan(ds1.root, ds2.root, dest, well_map={"A01": "C05"})
    merge_execute(plan, log=logs.append)
    return json.loads((dest / "out" / "pipeline_info.json").read_text()), logs, plan


def _note_lines(logs):
    return [line for line in logs if "tracking settings" in line or "tracked with" in line]


@pytest.mark.parametrize("carried, sentence", [
    ([], ""),
    ([("dataset 1", None), ("dataset 2", None)], ""),
    ([("dataset 1", None), ("dataset 2", GREEDY)], "The merged plate's tracking settings are dataset 2's."),
    ([("dataset 1", GREEDY), ("dataset 2", None)], "The merged plate's tracking settings are dataset 1's."),
    ([("dataset 1", GREEDY), ("dataset 2", dict(GREEDY))],
     "Both plates were tracked with the same settings; the merged plate records them."),
    ([("dataset 1", GREEDY), ("dataset 2", ILP)],
     "The plates were tracked with different settings. The merged plate records dataset 1's; the tracks of "
     "dataset 2 keep their own settings in their records."),
])
def test_the_note_names_what_the_merge_keeps(carried, sentence):
    assert tracking_merge_note(carried) == sentence


def test_a_plate_without_a_block_and_one_with_keeps_the_one_there_is(tmp_path):
    info, logs, _plan = _merge(tmp_path, None, GREEDY)
    assert info["tracking"] == GREEDY
    assert _note_lines(logs) == ["The merged plate's tracking settings are dataset 2's."]


def test_no_warning_says_the_tracking_settings_are_dropped():
    """The reviewer's repro: the roster once warned of dropped tracking settings the merge keeps."""
    from datasets.merge_plates.merge_plates_compute import _dropped_blocks_warning

    for info1 in ({}, {"tracking": ILP}):
        warning = _dropped_blocks_warning(info1, {"tracking": GREEDY}, ds1_label="dataset 1", ds2_label="dataset 2")
        assert "tracking" not in (warning or "")


def test_two_equal_blocks_are_recorded_once_and_said_so(tmp_path):
    info, logs, _plan = _merge(tmp_path, GREEDY, dict(GREEDY))
    assert info["tracking"] == GREEDY
    assert _note_lines(logs) == ["Both plates were tracked with the same settings; the merged plate records them."]


def test_two_different_blocks_keep_the_first_and_say_the_other_is_in_its_records(tmp_path):
    info, logs, _plan = _merge(tmp_path, GREEDY, ILP)
    assert info["tracking"] == GREEDY
    assert _note_lines(logs) == [
        "The plates were tracked with different settings. The merged plate records dataset 1's; the tracks of "
        "dataset 2 keep their own settings in their records."]
