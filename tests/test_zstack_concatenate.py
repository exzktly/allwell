"""Concatenate and Z stacks (I12a): the Z step joins the scale warning, a depth difference warns, a raw dataset's
depth is read from its images, and the merged record and sidecar claim only what holds for both datasets.

The page test builds the real ``ConcatenateController`` page, so it builds a ``QApplication`` but no ``ReviewApp``.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

from datasets.concatenate import apply, in_place
from datasets.concatenate import concatenate_compute as cc
from datasets.core.dataset_paths import DatasetPaths, merge_z_blocks, read_info, z_summary
from pipeline.zstack import write_stack
from tests._datasets_worker import run_worker_to_completion
from tests.fixtures.dataset_builder import build_dataset
from util.acquisition_record import new_record, new_timepoint, read_record, write_record

TWO_TPS = ("0h", "24h")


def _write_record(root: Path, per_timepoint: dict, fields=("F001",)) -> None:
    """A record whose timepoint *token* carries the Z keys given for it (``{"0h": {"z_planes": 11, ...}}``)."""
    record = new_record()
    for token, z in per_timepoint.items():
        meta = new_timepoint(started_at="2026-03-01T09:00:00+00:00")
        meta.update(z)
        record["timepoints"][token] = meta
        record["tiles"].extend({"well": "A01", "field": field, "timepoint": token,
                                "mosaic_xy_px": None, "stage_xy_um": None} for field in fields)
    write_record(root, record)


def _analysed(root: Path, per_timepoint: dict, *, z_block=None) -> Path:
    build_dataset(root, wells=["A01"], timepoints=list(per_timepoint),
                  info_extra={"z": z_block} if z_block else None)
    _write_record(root, per_timepoint)
    return root


def _stack_bytes(depth: int) -> bytes:
    buffer = io.BytesIO()
    stack = np.arange(depth * 4 * 4, dtype=np.uint16).reshape(depth, 4, 4)
    if depth == 1:
        tifffile.imwrite(buffer, stack[0])           # a flat plate's image: one page, no Z axis
    else:
        write_stack(buffer, stack, z_step_um=None)
    return buffer.getvalue()


def _raw(root: Path, *, depth: int | None, per_timepoint: dict | None = None,
         timepoints=("0h",)) -> Path:
    """A raw plate whose images are real stacks of *depth* planes (``None``: placeholder bytes; ``1``: real one-page TIFFs)."""
    (root / "in").mkdir(parents=True)
    with zipfile.ZipFile(root / "in" / "A01.zip", "w") as archive:
        archive.writestr(".DS_Store", b"junk")                       # debris sorts before every image
        for tp in timepoints:
            for field in ("f0", "f1"):
                for channel in ("DAPI", "GFP"):
                    data = _stack_bytes(depth) if depth else f"{root.name}:{channel}:{field}:{tp}".encode() * 10
                    archive.writestr(f"E_{channel}_A01_{field}_{tp}.tif", data)
    if per_timepoint:
        _write_record(root, per_timepoint, fields=("f0", "f1"))
    return root


def _z(planes, step=0.5, **more):
    return {"z_planes": planes, "z_step_um": step, "z_step_acquired_um": step, "z_import": "kept", **more}


# ── the Z step, compared at the join ─────────────────────────────────────────────────────────────────────────────
STEP_CASES = {
    "differs": ({"0h": _z(11, 0.5)}, {"0h": _z(11, 1.0)},
                ("Z step differs: 0.5 µm in dataset 1, 1 µm in dataset 2.",)),
    "within-tolerance": ({"0h": _z(11, 0.5)}, {"0h": _z(11, 0.502)}, ()),
    "changed-mid-timelapse": ({"0h": _z(11, 1.0), "24h": _z(11, 0.5)}, {"0h": _z(11, 0.5)}, ()),
    "changed-at-the-join": ({"0h": _z(11, 0.5), "24h": _z(11, 1.0)}, {"0h": _z(11, 0.5)},
                            ("Z step differs: 1 µm in dataset 1, 0.5 µm in dataset 2.",)),
    "unknown-is-not-a-difference": ({"0h": _z(11, 0.5)}, {"0h": _z(11, 0.5)}, ()),
    # A step stated for one dataset only is said so (Merge Plates' rule, one shared function), in the words of a joined
    # record: each timepoint keeps its own step, so it is not "the merged record states none".
    "step-known-on-the-second-only": ({"0h": _z(11, None)}, {"0h": _z(11, 0.5)},
                                      ("The Z step (0.5 µm) is recorded for dataset 2 only, so only that dataset's "
                                       "timepoints state it.",)),
    "step-known-on-the-first-only": ({"0h": _z(11, 0.25)}, {"0h": _z(11, None)},
                                     ("The Z step (0.25 µm) is recorded for dataset 1 only, so only that dataset's "
                                      "timepoints state it.",)),
    "step-known-on-one-side-of-a-flat-plate-is-nothing-to-state": ({"0h": _z(1, None)}, {"0h": _z(1, 0.5)}, ()),
    # The join compares dataset 1's *last* timepoint: its first states a step, its last does not.
    "step-read-at-the-join-not-the-first-timepoint": ({"0h": _z(11, 0.5), "24h": _z(11, None)}, {"0h": _z(11, 0.5)},
                                                      ("The Z step (0.5 µm) is recorded for dataset 2 only, so only "
                                                       "that dataset's timepoints state it.",)),
}


@pytest.mark.parametrize("case", STEP_CASES)
def test_the_z_step_difference_is_warned(tmp_path, case):
    first, second, expected = STEP_CASES[case]
    _analysed(tmp_path / "d1", first)
    _analysed(tmp_path / "d2", second)
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest", gap_hours=24.0)
    assert plan.z_warnings == expected, (
        f"warned {plan.z_warnings!r} at a join where the steps are {first!r} then {second!r}")


# ── kept against projected ──────────────────────────────────────────────────────────────────────────────────────────
KEPT_FIRST = "Dataset 1's stacks were kept and dataset 2's were max-projected at import, so dataset 2's wells will be measured on projections whatever Analyze is asked."
KEPT_SECOND = "Dataset 1's stacks were max-projected at import and dataset 2's were kept, so dataset 1's wells will be measured on projections whatever Analyze is asked."


@pytest.mark.parametrize("first, second, expected", [
    ("kept", "max_projection", (KEPT_FIRST,)),
    ("max_projection", "kept", (KEPT_SECOND,)),
    ("kept", "kept", ()),
    ("max_projection", "max_projection", ()),
])
def test_stacks_kept_on_one_side_and_projected_on_the_other_are_warned(tmp_path, first, second, expected):
    _analysed(tmp_path / "d1", {"0h": _z(11, 0.5, z_import=first)})
    _analysed(tmp_path / "d2", {"0h": _z(11, 0.5, z_import=second)})
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest", gap_hours=24.0)
    assert plan.z_warnings == expected


def test_concatenate_and_merge_plates_word_the_kept_against_projected_sentence_alike():
    from util.acquisition_record import z_record_differences

    def record(z_import):
        r = new_record()
        r["timepoints"]["0h"] = {**new_timepoint(started_at="2026-03-01T09:00:00+00:00"), **_z(11, 0.5, z_import=z_import)}
        return r

    assert z_record_differences(record("kept"), record("max_projection")) == [KEPT_FIRST]
    assert z_record_differences(record("kept"), record("max_projection"), depths=(11, 11), step_at=(0.5, 0.5)) == [KEPT_FIRST]


# ── depth ────────────────────────────────────────────────────────────────────────────────────────────────────────
DEPTH_SENTENCE = ("Dataset 1 has 11 Z-planes and dataset 2 has 9.",)


def test_a_depth_difference_is_warned_and_raw_pairs_join(tmp_path):
    _raw(tmp_path / "d1", depth=None, per_timepoint={"0h": _z(11)})
    _raw(tmp_path / "d2", depth=None, per_timepoint={"0h": _z(9)})
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest", gap_hours=24.0)
    assert plan.raw is True
    assert plan.z_warnings == DEPTH_SENTENCE
    apply.execute_plan(plan)
    assert (tmp_path / "dest" / "in" / "A01.zip").exists()


def test_a_raw_pair_without_records_reads_its_depth_from_the_images(tmp_path):
    _raw(tmp_path / "d1", depth=5)
    _raw(tmp_path / "d2", depth=3)
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest", gap_hours=24.0)
    assert plan.z_warnings == ("Dataset 1 has 5 Z-planes and dataset 2 has 3.",)
    same = _raw(tmp_path / "e2", depth=5)
    again = cc.build_merge_plan(tmp_path / "d1", same, tmp_path / "dest2", gap_hours=24.0)
    assert again.z_warnings == ()


def test_a_cut_dataset_compares_by_the_planes_it_holds(tmp_path):
    _analysed(tmp_path / "d1", {"0h": _z(11, 1.0, z_plane_indices_kept=[0, 2, 4, 6, 8])})
    _analysed(tmp_path / "d2", {"0h": _z(5, 1.0)})
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest", gap_hours=24.0)
    assert plan.z_warnings == ()                    # 5 kept against 5 held; comparing z_planes would warn 11 against 5


# ── what the page says about each source ─────────────────────────────────────────────────────────────────────────
def _summary(root: Path) -> str:
    paths = DatasetPaths(root=root, in_dir=root / "in", out_dir=root / "out")
    info = read_info(paths, label="d") if (root / "out" / "pipeline_info.json").exists() else {}
    return z_summary(paths, info)


def test_the_per_source_lines(tmp_path):
    _analysed(tmp_path / "max", {"0h": _z(11)}, z_block={"handling": "max", "page0_wells": []})
    assert _summary(tmp_path / "max") == "11 Z-planes, 0.5 µm apart, measured on max projection"
    _analysed(tmp_path / "cut", {"0h": _z(11, 1.0, z_plane_indices_kept=[0, 2, 4, 6, 8])})
    assert _summary(tmp_path / "cut") == "5 Z-planes, 1 µm apart"
    _analysed(tmp_path / "nostep", {"0h": _z(7, None)})
    assert _summary(tmp_path / "nostep") == "7 Z-planes, Z step not recorded"
    _raw(tmp_path / "raw", depth=7)
    assert _summary(tmp_path / "raw") == "7 Z-planes, Z step not recorded (read from the images)"
    _raw(tmp_path / "flat", depth=None)
    assert _summary(tmp_path / "flat") == ""
    _raw(tmp_path / "flat1", depth=1)                     # real one-page TIFFs: read from the images, one plane
    assert _summary(tmp_path / "flat1") == ""
    _raw(tmp_path / "flatrec", depth=None, per_timepoint={"0h": {"z_planes": 1, "z_step_um": None}})
    assert _summary(tmp_path / "flatrec") == ""           # what the converters record for a 2-D plate
    _analysed(tmp_path / "flatan", {"0h": {"z_planes": 1, "z_step_um": None}})
    assert _summary(tmp_path / "flatan") == ""


def test_a_flat_raw_plate_has_no_z_line_and_no_depth_warning_against_another_flat_one(tmp_path):
    _raw(tmp_path / "d1", depth=1)
    _raw(tmp_path / "d2", depth=1)
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest", gap_hours=24.0)
    assert plan.z_warnings == ()
    assert cc.gap_preview(tmp_path / "d1", tmp_path / "d2", "24h").z_lines == ("", "")
    _raw(tmp_path / "d3", depth=4)
    stack_plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d3", tmp_path / "dest3", gap_hours=24.0)
    assert stack_plan.z_warnings == ("Dataset 1 has 1 Z-plane and dataset 2 has 4.",)


# ── the merged record and sidecar ────────────────────────────────────────────────────────────────────────────────
def _merged(tmp_path, z1, z2, *, block1=None, block2=None):
    _analysed(tmp_path / "d1", {"0h": z1}, z_block=block1)
    _analysed(tmp_path / "d2", {"0h": z2}, z_block=block2)
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest", gap_hours=24.0)
    log: list[str] = []
    apply.execute_plan(plan, log=log.append)
    return plan, log


def test_the_merged_record_carries_both_z_records(tmp_path):
    _merged(tmp_path, _z(11), _z(9))
    timepoints = read_record(tmp_path / "dest")["timepoints"]
    assert (timepoints["0h"]["z_planes"], timepoints["24h"]["z_planes"]) == (11, 9)


def test_the_merged_sidecar_does_not_claim_one_range(tmp_path):
    block1 = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11)), "plane_index": None,
              "range_index": [0, 10], "step_every": 1, "z_step_um": 0.5, "page0_wells": []}
    block2 = {**block1, "planes_total": 9, "plane_indices": list(range(9)), "range_index": [0, 8]}
    plan, _log = _merged(tmp_path, _z(11), _z(9), block1=block1, block2=block2)
    z = json.loads((tmp_path / "dest" / "out" / "pipeline_info.json").read_text())["z"]
    assert z["range_index"] is None and z["planes_total"] is None and z["plane_indices"] is None
    assert z["handling"] == "max"
    assert z["z_step_um"] == 0.5 and z["step_every"] == 1       # what agrees stays
    assert plan.merged_info["z"] == z


def test_an_identical_z_block_is_kept_whole(tmp_path):
    block = {"handling": "max", "planes_total": 11, "range_index": [0, 10], "step_every": 1, "z_step_um": 0.5,
             "page0_wells": []}
    _merged(tmp_path, _z(11), _z(11), block1=block, block2=dict(block))
    assert json.loads((tmp_path / "dest" / "out" / "pipeline_info.json").read_text())["z"] == block


# ── the run says it ──────────────────────────────────────────────────────────────────────────────────────────────
def test_the_notes_are_logged(tmp_path):
    _plan, log = _merged(tmp_path, _z(11, 0.5), _z(9, 1.0))
    assert "Note: Z step differs: 0.5 µm in dataset 1, 1 µm in dataset 2." in log
    assert "Note: Dataset 1 has 11 Z-planes and dataset 2 has 9." in log


def test_the_notes_are_logged_in_place_too(tmp_path):
    _raw(tmp_path / "d1", depth=None, per_timepoint={"0h": _z(11)})
    _raw(tmp_path / "d2", depth=None, per_timepoint={"0h": _z(9)})
    plan = in_place.build_append_plan(tmp_path / "d1", tmp_path / "d2", gap_hours=24.0)
    log: list[str] = []
    in_place.append_in_place(plan, log.append, workers=1)
    assert "Note: Dataset 1 has 11 Z-planes and dataset 2 has 9." in log


def test_the_page_shows_both_lines(qapp, tmp_path):
    from datasets.concatenate.controller import ConcatenateController

    _analysed(tmp_path / "d1", {"0h": _z(11, 0.5)}, z_block={"handling": "max", "page0_wells": []})
    _analysed(tmp_path / "d2", {"0h": _z(9, 0.5)}, z_block={"handling": "max", "page0_wells": []})
    ctrl = ConcatenateController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    page._ds1_field.set_path(str(tmp_path / "d1"))
    page._ds2_field.set_path(str(tmp_path / "d2"))
    page._dest_field.set_path(str(tmp_path / "dest"))
    for field in (page._ds1_field, page._ds2_field, page._dest_field):
        field.changed.emit()
    page._gap_edit.setText("24h")
    assert page._z_lines.text() == ("Dataset 1: 11 Z-planes, 0.5 µm apart, measured on max projection\n"
                                    "Dataset 2: 9 Z-planes, 0.5 µm apart, measured on max projection")
    assert not page._z_lines.isHidden()
    assert "Dataset 1 has 11 Z-planes and dataset 2 has 9." in page._gap_hint.text()
    page.runRequested.emit()
    run_worker_to_completion(ctrl)
    ctrl.shutdown()


def test_the_page_hides_the_lines_for_flat_datasets(qapp, tmp_path):
    from datasets.concatenate.controller import ConcatenateController

    for name in ("d1", "d2"):
        build_dataset(tmp_path / name, wells=["A01"], timepoints=["0h"])
    ctrl = ConcatenateController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    page._ds1_field.set_path(str(tmp_path / "d1"))
    page._ds2_field.set_path(str(tmp_path / "d2"))
    for field in (page._ds1_field, page._ds2_field):
        field.changed.emit()
    assert page._z_lines.isHidden()
    ctrl.shutdown()


def test_the_z_lines_stay_while_the_gap_text_is_unreadable(qapp, tmp_path):
    from datasets.concatenate.controller import ConcatenateController

    _analysed(tmp_path / "d1", {"0h": _z(11, 0.5)})
    _analysed(tmp_path / "d2", {"0h": _z(9, 0.5)})
    lines = ("11 Z-planes, 0.5 µm apart", "9 Z-planes, 0.5 µm apart")
    assert cc.gap_preview(tmp_path / "d1", tmp_path / "d2", "6h30").z_lines == lines
    ctrl = ConcatenateController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    page._ds1_field.set_path(str(tmp_path / "d1"))
    page._ds2_field.set_path(str(tmp_path / "d2"))
    for field in (page._ds1_field, page._ds2_field):
        field.changed.emit()
    page._gap_edit.setText("6h30")                        # refused as ambiguous: the preview is an error
    assert page._gap_preview.error
    assert page._z_lines.text() == f"Dataset 1: {lines[0]}\nDataset 2: {lines[1]}"
    assert not page._z_lines.isHidden()
    ctrl.shutdown()


# ── the shared join of two z blocks ──────────────────────────────────────────────────────────────────────────────
BLOCK = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11)), "plane_index": None,
         "range_index": [0, 10], "step_every": 1, "z_step_um": 0.5, "page0_wells": []}


def test_the_page0_wells_of_both_datasets_stay_marked():
    merged = merge_z_blocks({**BLOCK, "page0_wells": ["A01"]}, {**BLOCK, "page0_wells": ["B02"]})
    assert merged["page0_wells"] == ["A01", "B02"]
    assert merged["range_index"] == [0, 10]               # agreeing fields are kept
    mapped = merge_z_blocks({**BLOCK, "page0_wells": ["A01"]}, {**BLOCK, "page0_wells": ["B02"]},
                            well_map={"B02": "D07"})
    assert mapped["page0_wells"] == ["A01", "D07"]


def test_the_page0_wells_survive_a_concatenate_run(tmp_path):
    _analysed(tmp_path / "d1", {"0h": _z(11)}, z_block={**BLOCK, "page0_wells": ["A01"]})
    _analysed(tmp_path / "d2", {"0h": _z(11)}, z_block={**BLOCK, "page0_wells": ["B02"]})
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest", gap_hours=24.0)
    assert plan.merged_info["z"]["page0_wells"] == ["A01", "B02"]


def test_a_z_block_on_one_side_only_claims_no_range():
    only1 = merge_z_blocks({**BLOCK, "page0_wells": ["A01"]}, None)
    assert only1["handling"] == "max" and only1["page0_wells"] == ["A01"]
    assert all(only1[f] is None for f in ("planes_total", "plane_indices", "range_index", "step_every", "z_step_um"))
    assert merge_z_blocks(None, BLOCK) is None            # nothing of dataset 1's to extend


def test_a_z_block_on_one_side_only_in_a_concatenate_run(tmp_path):
    _analysed(tmp_path / "d1", {"0h": _z(11)}, z_block={**BLOCK, "handling": None})
    _analysed(tmp_path / "d2", {"0h": _z(11)})            # no z block: measured the same way (neither has a handling)
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest", gap_hours=24.0)
    z = plan.merged_info["z"]
    assert z["handling"] is None and z["range_index"] is None and z["planes_total"] is None


def test_merge_plates_states_no_z_for_a_flat_plate_either(tmp_path):
    from datasets.merge_plates import merge_plates_compute as mpc

    _analysed(tmp_path / "flat", {"0h": {"z_planes": 1, "z_step_um": None}})
    assert mpc.source_z_line(tmp_path / "flat") == ""


def test_a_raw_plate_s_depth_is_the_one_the_run_reads(tmp_path):
    """The first image *by name* decides, as in ``first_member_depth``: GFP (11 planes) is written first, BF (1 plane)
    sorts first, so the plate is flat to the run and Concatenate must agree."""
    from pipeline.zstack_record import first_member_depth

    for name in ("d1", "d2"):
        (tmp_path / name / "in").mkdir(parents=True)
        with zipfile.ZipFile(tmp_path / name / "in" / "A01.zip", "w") as archive:
            archive.writestr("E_GFP_A01_f0_0h.tif", _stack_bytes(11) + bytes(name, "ascii"))
            archive.writestr("E_BF_A01_f0_0h.tif", _stack_bytes(1) + bytes(name, "ascii"))
    from datasets.core.dataset_paths import dataset_depth

    paths = DatasetPaths(root=tmp_path / "d1", in_dir=tmp_path / "d1" / "in", out_dir=tmp_path / "d1" / "out")
    assert first_member_depth(tmp_path / "d1" / "in" / "A01.zip") == 1
    assert dataset_depth(paths) == (1, True)
    assert _summary(tmp_path / "d1") == ""


def test_a_loose_folder_plate_depth_is_read_too(tmp_path):
    from datasets.core.dataset_paths import dataset_depth

    well = tmp_path / "d1" / "in" / "A01"
    well.mkdir(parents=True)
    (well / "E_GFP_A01_f0_0h.tif").write_bytes(_stack_bytes(6))
    paths = DatasetPaths(root=tmp_path / "d1", in_dir=tmp_path / "d1" / "in", out_dir=tmp_path / "d1" / "out")
    assert dataset_depth(paths) == (6, True)


def test_merge_plates_nulls_the_extent_that_differs(tmp_path):
    """A merged plate's sidecar never states dataset 1's range for dataset 2's wells (Merge Plates and Concatenate
    join their ``z`` blocks with one function)."""
    from datasets.merge_plates import merge_plates_compute as mpc

    block1 = {**BLOCK}
    block2 = {**BLOCK, "planes_total": 9, "plane_indices": list(range(9)), "range_index": [0, 8]}
    for name, block, well in (("d1", block1, "A01"), ("d2", block2, "C05")):
        build_dataset(tmp_path / name, wells=[well], timepoints=["0h"], info_extra={"z": block})
    plan = mpc.build_plate_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest")
    z = plan.merged_info["z"]
    assert z["range_index"] is None and z["planes_total"] is None and z["plane_indices"] is None
    assert z["handling"] == "max" and z["step_every"] == 1 and z["z_step_um"] == 0.5
