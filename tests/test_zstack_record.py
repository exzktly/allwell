"""What a run records about its Z handling (tracker row P3): the ``z`` block, each field's plane, the reader.

The stacks are built so that the right and the wrong record differ: field 1 is sharp at plane 3 and field 2 at plane 1,
so a constant, a page-0 value or the first field's plane copied to the second is a different number.
"""
from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

import pytest
import tifffile

import process_microscopy as pm
from pipeline.field_quality_record import FOCUS_PLANE_KEY, recorded_focus_plane
from pipeline.zstack_record import BLOCK_KEYS, recorded_z_step, z_block_for_run
from review.domain.viewer_state import read_pipeline_info
from tests._pipeline_plate import run_main, stubbed_segmenter  # noqa: F401 (fixture)
from tests.test_zstack_reduce_run import _stack

DEPTH = 11
RULED_KEYS = {"handling", "planes_total", "plane_indices", "plane_index", "range_index", "step_every", "z_step_um",
              "pixel_size_um", "volume_method", "smfish_filter_z", "smfish_sigma", "blank_reduction", "fallbacks", "outputs",
              "page0_wells"}


def _opts(**kw) -> dict:
    base = {"z_handling": None, "z_plane_index": None, "z_range_index": None, "z_step_every": None}
    return {**base, **kw}


def test_the_block_holds_every_ruled_key():
    block = z_block_for_run(_opts(z_handling="max"), planes_total=DEPTH, z_step_um=0.5)
    assert set(block) == RULED_KEYS == set(BLOCK_KEYS)
    assert block["fallbacks"] == [] and block["page0_wells"] == []
    assert block["volume_method"] is None and block["smfish_filter_z"] is None
    assert block["pixel_size_um"] is None and block["outputs"] is None      # stated by a whole-volume run only
    assert block["smfish_sigma"] is None and block["blank_reduction"] is None


def test_blank_reduction_is_written_only_by_a_volume_run_that_reads_reference_frames():
    volume = _opts(z_handling="volume")
    assert z_block_for_run(volume, planes_total=DEPTH, z_step_um=0.5)["blank_reduction"] is None
    for extra in ({"flatfield": "empty_well"}, {"flatfield": "basic"}, {"background": "empty_well"}):
        assert z_block_for_run({**volume, **extra}, planes_total=DEPTH, z_step_um=0.5)["blank_reduction"] == "mean", extra
    for extra in ({"flatfield": "gaussian", "background": "sliding_disk"}, {"flatfield": "none", "background": "none"}):
        assert z_block_for_run({**volume, **extra}, planes_total=DEPTH, z_step_um=0.5)["blank_reduction"] is None, extra
    assert z_block_for_run(_opts(z_handling="max", flatfield="basic"), planes_total=DEPTH, z_step_um=0.5)["blank_reduction"] is None


def test_plane_indices_follow_range_and_stride():
    block = z_block_for_run(_opts(z_handling="max", z_range_index="2:8", z_step_every=2), planes_total=DEPTH,
                            z_step_um=0.5)
    assert block["plane_indices"] == [2, 4, 6, 8]          # acquisition indices, not 0..3
    assert (block["range_index"], block["step_every"], block["planes_total"], block["z_step_um"]) == ([2, 8], 2, 11, 0.5)


def test_one_plane_records_that_plane_alone():
    block = z_block_for_run(_opts(z_handling="plane", z_plane_index=5), planes_total=DEPTH, z_step_um=None)
    assert (block["plane_indices"], block["plane_index"], block["z_step_um"]) == ([5], 5, None)


def test_no_handling_records_page_zero_as_the_plane_read():
    block = z_block_for_run(_opts(), planes_total=DEPTH, z_step_um=None)
    assert (block["handling"], block["plane_indices"], block["planes_total"]) == (None, [0], DEPTH)


def _sidecar(tmp_path, **extra) -> Path:
    path = tmp_path / "pipeline_info.json"
    path.write_text(json.dumps({"input_dir": "x", "schema": ["a"], **extra}))
    return path


def test_an_absent_block_reads_as_no_handling(tmp_path):
    info = read_pipeline_info(_sidecar(tmp_path).parent)[-1]
    assert info["z"] == {"handling": None}


def test_a_present_block_survives_read_pipeline_info(tmp_path):
    block = z_block_for_run(_opts(z_handling="best_focus", z_range_index="2:8", z_step_every=2), planes_total=DEPTH,
                            z_step_um=0.5)
    block["page0_wells"] = ["A01"]
    block["fallbacks"] = [{"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"}]
    assert read_pipeline_info(_sidecar(tmp_path, z=block).parent)[-1]["z"] == block


def _stack_plate(tmp_path, *, step: float | None = None) -> Path:
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    with ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for fov, sharp in (("F001", 3), ("F002", 1)):
            for channel in ("DAPI", "GFP"):
                tif = tmp_path / "frame.tif"
                tifffile.imwrite(str(tif), _stack(sharp=sharp, depth=DEPTH, size=48), photometric="minisblack")
                zf.write(tif, f"exp_{channel}_C01_{fov}_0h.tif")
    if step is not None:
        from util.acquisition_record import new_record, new_timepoint, write_record

        record = new_record()
        record["timepoints"]["0h"] = {**new_timepoint(), "z_step_um": step, "z_planes": DEPTH, "z_import": "kept"}
        record["tiles"] = [{"well": "C01", "field": fov, "timepoint": "0h", "mosaic_xy_px": [0, 0],
                            "stage_xy_um": [0.0, 0.0]} for fov in ("F001", "F002")]
        write_record(plate, record)
    return plate


def _plate_run(tmp_path, monkeypatch, *extra, step: float | None = None):
    plate = _stack_plate(tmp_path, step=step)
    assert run_main(monkeypatch, plate, extra=extra) == 0
    return json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())


def test_the_chosen_plane_is_in_each_field_record(tmp_path, monkeypatch, stubbed_segmenter):
    info = _plate_run(tmp_path, monkeypatch, "--z_handling", "best_focus")
    block = info["field_quality"]
    fields = {f["fov"]: f for f in block["wells"]["C01"]["fields"]}
    assert (fields["F001"][FOCUS_PLANE_KEY], fields["F002"][FOCUS_PLANE_KEY]) == (3, 1)
    assert [recorded_focus_plane(fields[f]) for f in ("F001", "F002")] == [3, 1]
    assert info["z"]["handling"] == "best_focus" and info["z"]["planes_total"] == DEPTH
    assert info["z"]["plane_indices"] == list(range(DEPTH))
    assert set(info["z"]) == RULED_KEYS


def test_a_run_records_range_and_stride_as_indices(tmp_path, monkeypatch, stubbed_segmenter):
    info = _plate_run(tmp_path, monkeypatch, "--z_handling", "max", "--z_range_index", "2:8", "--z_step_every", "2")
    z = info["z"]
    assert (z["plane_indices"], z["range_index"], z["step_every"]) == ([2, 4, 6, 8], [2, 8], 2)


def test_a_run_without_a_handling_on_a_stack_says_what_it_did(tmp_path, monkeypatch, stubbed_segmenter):
    z = _plate_run(tmp_path, monkeypatch)["z"]
    # It read page 0 of every stack: the block says so by naming the depth, no handling, plane 0 as the plane read, and the
    # well whose own record says it read page 0.
    assert (z["handling"], z["planes_total"], z["plane_indices"], z["page0_wells"]) == (None, DEPTH, [0], ["C01"])


def test_a_flat_input_with_no_handling_writes_no_block(tmp_path, monkeypatch, stubbed_segmenter):
    from tests.test_a_resumed_run_keeps_its_field_quality import _plate

    plate = _plate(tmp_path)
    assert run_main(monkeypatch, plate) == 0
    assert "z" not in json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())


def test_z_step_comes_from_the_acquisition_record(tmp_path, monkeypatch, stubbed_segmenter):
    with_record = _plate_run(tmp_path / "a", monkeypatch, "--z_handling", "max", step=0.5)
    assert with_record["z"]["z_step_um"] == 0.5
    without = _plate_run(tmp_path / "b", monkeypatch, "--z_handling", "max")
    assert without["z"]["z_step_um"] is None


@pytest.mark.parametrize("step", [0.5, 1.25])
def test_the_step_reader_returns_the_recorded_number(tmp_path, step):
    _stack_plate(tmp_path, step=step)
    assert recorded_z_step(tmp_path / "plate" / "in") == step
    assert recorded_z_step(tmp_path / "plate" / "in" / "nowhere") is None


def test_the_focus_reader_answers_only_for_a_record_that_holds_a_plane():
    assert recorded_focus_plane({"fov": "F1", FOCUS_PLANE_KEY: 4}) == 4
    assert recorded_focus_plane({"fov": "F1", FOCUS_PLANE_KEY: 0}) == 0
    assert recorded_focus_plane({"fov": "F2"}) is None
    assert recorded_focus_plane({"fov": "F3", FOCUS_PLANE_KEY: True}) is None
    assert recorded_focus_plane(None) is None


def test_the_sidecar_block_is_not_a_user_side_block():
    from pipeline.sidecar import USER_SIDE_BLOCKS

    assert "z" not in USER_SIDE_BLOCKS


def test_planes_total_is_the_deepest_field_when_the_first_image_is_flat(tmp_path, monkeypatch, stubbed_segmenter):
    """The plate's first image (F001) is 2-D and F002 is a 3-page stack: the probe of the first image says 1, the
    field records say 3, and the block must not contradict the run that measured a stack."""
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    with ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for fov, depth in (("F001", 1), ("F002", 3)):
            for channel in ("DAPI", "GFP"):
                tif = tmp_path / "frame.tif"
                data = _stack(sharp=1, depth=3, size=48)[:depth]
                tifffile.imwrite(str(tif), data[0] if depth == 1 else data, photometric="minisblack")
                zf.write(tif, f"exp_{channel}_C01_{fov}_0h.tif")
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max")) == 0
    z = json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())["z"]
    assert z["planes_total"] == 3 and z["plane_indices"] == [0, 1, 2]


def test_the_step_reader_reads_equal_steps_and_refuses_a_disagreement(tmp_path):
    from util.acquisition_record import new_record, new_timepoint, write_record

    def _write(steps):
        folder = tmp_path / f"p{'-'.join(map(str, steps))}"
        record = new_record()
        record["timepoints"] = {f"{i}h": {**new_timepoint(), "z_step_um": st, "z_planes": 5, "z_import": "kept"}
                                for i, st in enumerate(steps)}
        record["tiles"] = [{"well": "C01", "field": "F001", "timepoint": f"{i}h", "mosaic_xy_px": [0, 0],
                            "stage_xy_um": [0.0, 0.0]} for i in range(len(steps))]
        write_record(folder, record)
        return folder / "in"

    assert recorded_z_step(_write([0.5, 0.5])) == 0.5
    assert recorded_z_step(_write([0.5, 1.0])) is None
