"""Merge Plates and Z: the step is calibration, a depth difference warns, the page says each source's Z (I12b)."""

from __future__ import annotations

import json

import pytest

from datasets.merge_plates import apply as mp_apply
from datasets.merge_plates import merge_plates_compute as mpc
from tests.fixtures.dataset_builder import build_dataset
from util.acquisition_record import new_record, new_timepoint, write_record


def _record(well, **z):
    record = new_record(source_files=[f"{well}.czi"])
    meta = new_timepoint()
    meta.update(z)
    record["timepoints"]["0h"] = meta
    record["tiles"].append({"well": well, "field": "F001", "timepoint": "0h", "mosaic_xy_px": None,
                            "stage_xy_um": None, "source_file": f"{well}.czi"})
    return record


def _pair(tmp_path, z1, z2, *, extra1=None, extra2=None, wells=("A01", "C05")):
    ds1, ds2 = tmp_path / "ds1", tmp_path / "ds2"
    build_dataset(ds1, wells=[wells[0]], timepoints=["0h"], info_extra=extra1)
    build_dataset(ds2, wells=[wells[1]], timepoints=["0h"], info_extra=extra2)
    if z1 is not None:
        write_record(ds1, _record(wells[0], **z1))
    if z2 is not None:
        write_record(ds2, _record(wells[1], **z2))
    return ds1, ds2, tmp_path / "dest"


def test_a_z_step_difference_is_a_calibration_conflict(tmp_path):
    ds1, ds2, dest = _pair(tmp_path, {"z_planes": 11, "z_step_um": 0.5}, {"z_planes": 11, "z_step_um": 1.0})
    with pytest.raises(mpc.MergePlatesError, match=r"disagree about the calibration of timepoint '0h' \(z_step_um: 0.5 against 1.0\)"):
        mpc.build_plate_merge_plan(ds1, ds2, dest)


def test_a_depth_difference_merges_and_warns(tmp_path):
    ds1, ds2, dest = _pair(tmp_path, {"z_planes": 11, "z_step_um": 0.5}, {"z_planes": 9, "z_step_um": 0.5})
    plan = mpc.build_plate_merge_plan(ds1, ds2, dest)
    assert plan.z_warning == "Dataset 1 has 11 Z-planes and dataset 2 has 9 Z-planes."
    log = []
    mp_apply.execute_plan(plan, log=log.append)
    merged = json.loads((dest / "in" / "acquisition.json").read_text())
    assert merged["timepoints"]["0h"]["z_planes"] is None
    assert merged["timepoints"]["0h"]["z_step_um"] == 0.5
    assert [r["timepoints"]["0h"]["z_planes"] for r in merged["source_records"]] == [11, 9]
    assert "Note: Dataset 1 has 11 Z-planes and dataset 2 has 9 Z-planes." in log


KEPT_FIRST = ("Dataset 1's stacks were kept and dataset 2's were max-projected at import, so dataset "
              "2's wells will be measured on projections whatever Analyze is asked.")
KEPT_SECOND = ("Dataset 1's stacks were max-projected at import and dataset 2's were kept, so dataset "
               "1's wells will be measured on projections whatever Analyze is asked.")


@pytest.mark.parametrize("import1, import2, sentence", [
    ("kept", "max_projection", KEPT_FIRST),
    ("max_projection", "kept", KEPT_SECOND),
])
def test_kept_and_projected_merge_and_warn(tmp_path, import1, import2, sentence):
    ds1, ds2, dest = _pair(tmp_path, {"z_planes": 11, "z_import": import1}, {"z_planes": 11, "z_import": import2})
    plan = mpc.build_plate_merge_plan(ds1, ds2, dest)
    assert plan.z_warning == sentence


def test_a_cut_dataset_compares_by_what_it_holds(tmp_path):
    cut = {"z_planes": 11, "z_plane_indices_kept": [0, 1, 2, 3, 4], "z_import": "kept"}
    ds1, ds2, dest = _pair(tmp_path, cut, {"z_planes": 5, "z_import": "kept"})
    plan = mpc.build_plate_merge_plan(ds1, ds2, dest)
    assert plan.z_warning is None
    assert mpc.source_z_line(ds1) == "5 Z-planes, Z step not recorded"
    mp_apply.execute_plan(plan)
    meta = json.loads((dest / "in" / "acquisition.json").read_text())["timepoints"]["0h"]
    # 11 acquired against 5 acquired: neither is claimed for the merged plate.
    assert (meta["z_planes"], meta["z_plane_indices_kept"]) == (None, None)


def test_a_cut_dataset_against_an_uncut_one_warns_and_claims_no_depth(tmp_path):
    cut = {"z_planes": 11, "z_plane_indices_kept": [0, 1, 2, 3, 4], "z_import": "kept"}
    ds1, ds2, dest = _pair(tmp_path, cut, {"z_planes": 11, "z_import": "kept"})
    plan = mpc.build_plate_merge_plan(ds1, ds2, dest)
    assert plan.z_warning == "Dataset 1 has 5 Z-planes and dataset 2 has 11 Z-planes."
    mp_apply.execute_plan(plan)
    meta = json.loads((dest / "in" / "acquisition.json").read_text())["timepoints"]["0h"]
    # Neither 11 planes nor a kept list is claimed for wells holding 5 and wells holding 11.
    assert (meta["z_planes"], meta["z_plane_indices_kept"]) == (None, None)


def test_an_unknown_z_step_merges_with_a_known_one_and_says_so(tmp_path):
    ds1, ds2, dest = _pair(tmp_path, {}, {"z_planes": 11, "z_step_um": 0.5})
    old = json.loads((ds1 / "in" / "acquisition.json").read_text())
    for key in ("z_planes", "z_import", "z_step_um", "z_plane_indices_kept", "z_step_reason", "z_step_acquired_um"):
        old["timepoints"]["0h"].pop(key, None)
    (ds1 / "in" / "acquisition.json").write_text(json.dumps(old))
    plan = mpc.build_plate_merge_plan(ds1, ds2, dest)
    assert plan.z_warning == "The Z step (0.5 µm) is recorded for dataset 2 only, so the merged record states none."
    mp_apply.execute_plan(plan)
    merged = json.loads((dest / "in" / "acquisition.json").read_text())
    assert merged["timepoints"]["0h"]["z_step_um"] is None
    assert merged["source_records"][1]["timepoints"]["0h"]["z_step_um"] == 0.5


def test_a_flat_plate_merges_with_a_stack_and_warns_only_about_depth(tmp_path):
    ds1, ds2, dest = _pair(tmp_path, {"z_planes": 1, "z_step_um": None}, {"z_planes": 11, "z_step_um": 0.5})
    plan = mpc.build_plate_merge_plan(ds1, ds2, dest)
    assert plan.z_warning == "Dataset 1 has 1 Z-plane and dataset 2 has 11 Z-planes."


def test_identical_z_records_merge_silently(tmp_path):
    z = {"z_planes": 11, "z_step_um": 0.5, "z_import": "kept", "z_plane_indices_kept": [0, 2, 4]}
    ds1, ds2, dest = _pair(tmp_path, z, dict(z))
    plan = mpc.build_plate_merge_plan(ds1, ds2, dest)
    assert plan.z_warning is None
    mp_apply.execute_plan(plan)
    meta = json.loads((dest / "in" / "acquisition.json").read_text())["timepoints"]["0h"]
    assert (meta["z_planes"], meta["z_import"], meta["z_plane_indices_kept"]) == (11, "kept", [0, 2, 4])


def test_a_record_without_z_keys_merges_with_one_that_has_them(tmp_path):
    ds1, ds2, dest = _pair(tmp_path, {}, {"z_planes": 1, "z_step_um": None})
    # A record written before the Z keys existed has none of them at all.
    old = json.loads((ds1 / "in" / "acquisition.json").read_text())
    for key in ("z_planes", "z_import", "z_step_um", "z_plane_indices_kept", "z_step_reason",
                "z_step_acquired_um"):
        old["timepoints"]["0h"].pop(key, None)
    (ds1 / "in" / "acquisition.json").write_text(json.dumps(old))
    plan = mpc.build_plate_merge_plan(ds1, ds2, dest)
    assert plan.z_warning is None


def test_the_merged_page0_wells_are_the_union_with_dataset_2_remapped(tmp_path):
    block1 = {"z": {"handling": "max", "page0_wells": ["A01"]}}
    block2 = {"z": {"handling": "max", "page0_wells": ["C05"]}}
    ds1, ds2, dest = _pair(tmp_path, None, None, extra1=block1, extra2=block2)
    plan = mpc.build_plate_merge_plan(ds1, ds2, dest, well_map={"C05": "D07"})
    assert plan.merged_info["z"]["page0_wells"] == ["A01", "D07"]
    assert plan.merged_info["z"]["handling"] == "max"
    # Dataset 1's own sidecar block is not edited in place.
    assert block1["z"]["page0_wells"] == ["A01"]


def test_the_page_states_each_source(qapp, tmp_path):
    from datasets.merge_plates.controller import MergePlatesController

    ds1, ds2, dest = _pair(
        tmp_path, {"z_planes": 11, "z_step_um": 0.5}, {"z_planes": 9, "z_step_um": 0.5},
        extra1={"z": {"handling": "max", "page0_wells": []}})
    ctrl = MergePlatesController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    page._ds1_field.set_path(str(ds1))
    page._ds2_field.set_path(str(ds2))
    page._dest_field.set_path(str(dest))
    page._on_input_changed()
    assert page._z_lines.text() == ("Dataset 1: 11 Z-planes, 0.5 µm apart, measured on max projection\n"
                                    "Dataset 2: 9 Z-planes, 0.5 µm apart")
    assert page._z_warning.text() == "Dataset 1 has 11 Z-planes and dataset 2 has 9 Z-planes."
    assert not page._z_lines.isHidden()
    assert not page._z_warning.isHidden()
    # An invalid dataset field hides both again.
    page._ds2_field.set_path(str(tmp_path / "nowhere"))
    page._on_input_changed()
    assert page._z_lines.isHidden() and page._z_warning.isHidden()
    ctrl.shutdown()


def _merged_timepoint(first, second):
    from util.acquisition_record import merge_plate_records, validate_record

    merged = merge_plate_records(_record("A01", **first), _record("C05", **second), {})
    assert validate_record(merged).ok
    return merged["timepoints"]["0h"]


_KEPT = {"z_planes": 6, "z_import": "kept", "z_plane_indices_kept": None}


def test_a_stepless_plate_merged_with_a_stepped_one_says_the_plates_disagree():
    meta = _merged_timepoint({**_KEPT, "z_step_um": None, "z_step_acquired_um": None,
                              "z_step_reason": "the source states no Z step"},
                             {**_KEPT, "z_step_um": 0.3, "z_step_acquired_um": 0.3})
    assert meta["z_step_um"] is None
    assert meta["z_step_reason"] == "the merged plates do not state one Z step"


def test_an_old_uncut_stepless_plate_merged_with_a_new_one_says_the_source_states_no_step():
    meta = _merged_timepoint({**_KEPT, "z_step_um": None, "z_step_acquired_um": None, "z_step_reason": None},
                             {**_KEPT, "z_step_um": None, "z_step_acquired_um": None,
                              "z_step_reason": "the source states no Z step"})
    assert meta["z_step_um"] is None and meta["z_step_reason"] == "the source states no Z step"


def test_merging_projected_or_flat_plates_invents_no_reason():
    projected = {"z_planes": 6, "z_import": "max_projection", "z_step_um": None, "z_step_acquired_um": None}
    assert _merged_timepoint(projected, dict(projected))["z_step_reason"] is None
    flat = {"z_planes": 1, "z_step_um": None}
    assert _merged_timepoint(flat, dict(flat))["z_step_reason"] is None
