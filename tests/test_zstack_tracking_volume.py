"""The tracking step reads a whole-volume run's stacks: ``FieldStacks`` carries ``(T, Z, Y, X)`` (row K1).

The fixture is ``tests/_track_well_fixture.build_well``: raw members of five planes whose plane *k* holds
``1000 * (k + 1)`` inside every disc, and label members that are stacks (as a ``--z_handling volume`` run writes them)
holding each disc on some of their pages. Every raw plane differs, so taking the wrong planes, or the right ones in the
wrong order, changes the array.
"""

from __future__ import annotations

import io
import re
import zipfile

import numpy as np
import pytest

from pipeline import tracking as trk
from pipeline.zstack import ZSpec, write_stack
from tests import _track_well_fixture as wf

VOLUME = ZSpec("volume")
FIRST_DISC = (10, 10)          # field "1", T1: the centre of disc 1


def _frames(in_zip, out_zip):
    return trk.list_well_frames(in_zip, out_zip, schema=wf.SCHEMA, sep=wf.SEP, nuclear_token=wf.TOKEN)


def _read(well, z_spec=VOLUME, *, fov="1", **kwargs):
    in_zip, out_zip = well
    return trk.read_field_stacks(in_zip, out_zip, _frames(in_zip, out_zip), fov, z_spec=z_spec, **kwargs)


def _rewrite(zip_path, member, data):
    """*zip_path* with *member* replaced by *data*."""
    with zipfile.ZipFile(zip_path) as source:
        kept = {name: source.read(name) for name in source.namelist()}
    kept[member] = data
    with zipfile.ZipFile(zip_path, "w") as target:
        for name, content in kept.items():
            target.writestr(name, content)


def _stack_bytes(planes: int, **kwargs) -> bytes:
    buffer = io.BytesIO()
    write_stack(buffer, np.ones((planes, *wf.SHAPE), dtype=np.uint16), z_step_um=None, **kwargs)
    return buffer.getvalue()


def test_a_volume_field_reads_as_t_z_y_x(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=5, label_extent=(1, 3))
    stacks = _read(well)
    r, c = FIRST_DISC
    assert stacks.is_volume
    assert stacks.labels.shape == stacks.images.shape == (6, 5, 48, 48)
    assert stacks.labels.dtype == np.int32
    assert stacks.shape_px == (48, 48)
    assert stacks.z_planes == 5
    assert stacks.z_plane_indices == (0, 1, 2, 3, 4)
    assert stacks.images[0, :, r, c].tolist() == [1000, 2000, 3000, 4000, 5000]
    assert stacks.labels[0, :, r, c].tolist() == [0, 1, 1, 1, 0]       # the disc spans planes 1 to 3 only


def test_a_range_reads_the_raw_planes_the_labels_hold(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=3)
    stacks = _read(well, ZSpec("volume", range_index=(1, 3)))
    r, c = FIRST_DISC
    assert stacks.images.shape == (6, 3, 48, 48)
    assert stacks.images[0, :, r, c].tolist() == [2000, 3000, 4000]
    assert stacks.z_plane_indices == (1, 2, 3)


def test_a_label_stack_that_names_its_planes_is_paired_by_those_indices(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=2, label_indices=(2, 4))
    stacks = _read(well)
    r, c = FIRST_DISC
    assert stacks.z_plane_indices == (2, 4)
    assert stacks.images[0, :, r, c].tolist() == [3000, 5000]


def test_a_cut_raw_member_is_read_at_the_pages_that_hold_the_label_planes(tmp_path):
    # The raw members kept acquisition planes 1, 3 and 5, in pages 0, 1 and 2. The labels are planes 3 and 5: pages 1, 2.
    well = wf.build_well(tmp_path, stack_planes=3, raw_indices=(1, 3, 5), label_planes=2, label_indices=(3, 5))
    stacks = _read(well)
    r, c = FIRST_DISC
    assert stacks.z_plane_indices == (3, 5)
    assert stacks.images[0, :, r, c].tolist() == [2000, 3000]


def _refused(well, pattern: str) -> str:
    """The message of the ``FieldSkipped`` reading *well* raises, which must match *pattern*.

    Anything else is an ``AssertionError`` saying what happened instead: a check that was removed lets the read go on
    until numpy refuses the shapes with a ``ValueError``, and that must read as the missing refusal, not as an error
    in the test.
    """
    try:
        _read(well)
    except trk.FieldSkipped as exc:
        assert re.search(pattern, str(exc)), f"the refusal says {str(exc)!r}, which does not match {pattern!r}"
        return str(exc)
    except Exception as exc:  # noqa: BLE001 - reported as the failure it is
        raise AssertionError(f"expected the field to be skipped, but reading it raised {type(exc).__name__}: {exc}") from exc
    raise AssertionError("expected the field to be skipped, but reading it succeeded")


def test_labels_and_raw_of_different_depth_skip_the_field_with_both_numbers(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=3)
    with pytest.raises(trk.FieldSkipped, match=r"holds 3 planes.*names 5 planes.*5 planes"):
        _read(well)


def test_a_raw_member_that_lacks_a_label_plane_skips_the_field(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=3, label_planes=2, label_indices=(1, 4))
    with pytest.raises(trk.FieldSkipped, match=r"Plane 5 is not in this stack \(3 planes\)"):
        _read(well)


def test_a_frame_of_another_depth_skips_the_field(tmp_path):
    in_zip, out_zip = wf.build_well(tmp_path, stack_planes=5, label_planes=5)
    _rewrite(out_zip, wf.label_member("1", "T3"), _stack_bytes(4, plane_indices=[0, 1, 2, 3]))
    with pytest.raises(trk.FieldSkipped, match=r"T3_labels.tif holds 4 planes, the field's other frames hold 5"):
        _read((in_zip, out_zip))


def test_a_single_page_label_in_a_volume_run_skips_the_field(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5)
    with pytest.raises(trk.FieldSkipped, match=r"is a single plane"):
        _read(well)


def test_a_frame_whose_label_planes_are_other_planes_skips_the_field_naming_both_sets(tmp_path):
    in_zip, out_zip = wf.build_well(tmp_path, stack_planes=5, label_planes=2, label_indices=(2, 4))
    _rewrite(out_zip, wf.label_member("1", "T3"), _stack_bytes(2, plane_indices=[0, 1]))
    _refused((in_zip, out_zip), r"T3_labels.tif has the planes \(0, 1\), the field's other frames have \(2, 4\)")


def test_a_frame_of_another_shape_skips_the_field_naming_both_shapes(tmp_path):
    in_zip, out_zip = wf.build_well(tmp_path, stack_planes=5, label_planes=2, label_indices=(2, 4))
    other = (wf.SHAPE[0] + 4, wf.SHAPE[1])
    buffer = io.BytesIO()
    write_stack(buffer, np.ones((2, *other), dtype=np.uint16), z_step_um=None, plane_indices=[2, 4])
    _rewrite(out_zip, wf.label_member("1", "T3"), buffer.getvalue())
    _rewrite(in_zip, wf.raw_member("1", "T3"), wf.stack_tif(np.ones((5, *other), dtype=np.uint16)))
    _refused((in_zip, out_zip), re.escape(f"T3_labels.tif is {other}, the field's other frames are {wf.SHAPE}"))


def test_a_raw_member_of_another_shape_than_its_labels_skips_the_field(tmp_path):
    in_zip, out_zip = wf.build_well(tmp_path, stack_planes=5, label_planes=2, label_indices=(2, 4))
    other = (wf.SHAPE[0] + 4, wf.SHAPE[1])
    _rewrite(in_zip, wf.raw_member("1", "T3"), wf.stack_tif(np.ones((5, *other), dtype=np.uint16)))
    _refused((in_zip, out_zip), re.escape(f"T3.tif is {other}, ") + ".*" + re.escape(f"T3_labels.tif is {wf.SHAPE}"))


def test_z_planes_of_a_volume_field_is_the_deepest_raw_member_not_the_label_depth(tmp_path):
    stacks = _read(wf.build_well(tmp_path, stack_planes=5, label_planes=3, label_indices=(0, 2, 4)))
    assert stacks.labels.shape[1] == 3
    assert stacks.z_planes == 5


def test_the_memory_check_multiplies_by_the_depth(tmp_path, monkeypatch):
    flat = trk.field_memory_bytes(2, (100, 100), 2)
    assert trk.field_memory_bytes(2, (100, 100), 2, depth=5) == 5 * flat
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=5)
    need = trk.field_memory_bytes(6, wf.SHAPE, 2, depth=5)

    def forbidden(*args, **kwargs):
        raise AssertionError("a pixel was read before the memory check refused the field")

    monkeypatch.setattr("pipeline.zstack.read_stack", forbidden)
    monkeypatch.setattr("pipeline.zstack.StackSource.plane", forbidden)
    with pytest.raises(trk.FieldSkipped, match="the field's stacks need"):
        _read(well, max_bytes=need - 1)
    monkeypatch.undo()
    assert _read(well, max_bytes=need).images.shape == (6, 5, 48, 48)


def test_a_2d_run_still_refuses_a_stack_of_labels(tmp_path):
    well = wf.build_well(tmp_path, stack_planes=5, label_planes=5)
    with pytest.raises(trk.FieldSkipped, match="is not a 2-D image"):
        _read(well, ZSpec("max"))


def test_track_field_refuses_a_volume_until_linking_is_built(tmp_path):
    stacks = _read(wf.build_well(tmp_path, stack_planes=5, label_planes=5, label_extent=(1, 3)))
    with pytest.raises(ValueError, match=r"track_field takes a \(T, Y, X\) stack; volume tracking is rows K2-K4"):
        trk.track_field(stacks, wf.WELL_TIMEPOINTS, mode="greedy", model="general_2d", drift_correction=False)
    with pytest.raises(ValueError, match=r"correct_stacks takes a \(T, Y, X\) stack"):
        trk.correct_stacks(stacks, np.zeros((6, 2)))


def test_the_step_records_a_volume_field_as_failed_with_that_sentence(tmp_path, monkeypatch):
    import json

    wf.install_stubs(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well", stack_planes=5, label_planes=5, label_extent=(1, 3))
    code = trk.main(wf.argv(in_zip, out_zip, tmp_path / "tracks", "--z_handling", "volume"))
    record = json.loads(next((tmp_path / "tracks").rglob("*record*.json")).read_text())
    assert code == 0
    assert {e["status"] for e in record["fields"].values()} == {"failed"}
    assert all("volume tracking is rows K2-K4" in e["reason"] for e in record["fields"].values())
