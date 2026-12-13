"""The tracking step reads a stack input as the run reduced it (row K0).

The fixture is a two-field, two-timepoint well whose raw nuclear members are five-plane stacks written with
``photometric="minisblack"`` (tifffile stores a three- or four-plane array as one planar-RGB page without it). Plane
*k* holds the frame's disc mask times ``100 * (k + 1)`` plus a background of ``k``. Plane 2 is the sharp one; every
other plane is the same discs blurred with a Gaussian of sigma 2, so page 0, the brightest plane (4) and the sharpest
plane (2) are three different frames, and a reduction that took the wrong one gives other numbers.
"""

from __future__ import annotations

import io
import json
import warnings
import zipfile

import numpy as np
import pytest
import tifffile
from scipy import ndimage

from pipeline import track_tables as tt
from pipeline import tracking as trk
from pipeline.zstack import ZSpec
from tests import _track_well_fixture as wf

PLANES = 5
SHARP = 2
BRIGHTEST = 4
SHAPE = (48, 48)
TIMEPOINTS = ("T2", "T10")
FIELDS = ("1", "2")
#: Where each member's discs sit, so every member's frame is its own.
SHIFT = {("1", "T2"): 0, ("1", "T10"): 3, ("2", "T2"): 6, ("2", "T10"): 9}


def _mask(fov: str, tp: str) -> np.ndarray:
    rows, cols = np.mgrid[0 : SHAPE[0], 0 : SHAPE[1]]
    shift = SHIFT[(fov, tp)]
    big = (rows - 24) ** 2 + (cols - 20 - shift) ** 2 <= 8**2
    small = (rows - 8) ** 2 + (cols - 8 - shift) ** 2 <= 3**2
    return big | small


def _plane(k: int, fov: str, tp: str) -> np.ndarray:
    image = _mask(fov, tp).astype(np.float64) * 100 * (k + 1)
    if k != SHARP:
        image = ndimage.gaussian_filter(image, 2)
    return np.rint(image + k).astype(np.uint16)


def _stack(fov: str, tp: str) -> np.ndarray:
    return np.stack([_plane(k, fov, tp) for k in range(PLANES)])


def _labels(fov: str, tp: str) -> np.ndarray:
    mask = _mask(fov, tp)
    labels = np.zeros(SHAPE, dtype=np.uint16)
    labels[mask] = 1
    labels[(np.mgrid[0:48, 0:48][0] < 20) & mask] = 2
    return labels


def _build(folder, *, raw_of):
    """A well whose raw nuclear member of each field and timepoint is ``raw_of(fov, tp)`` (an array)."""
    folder.mkdir(parents=True, exist_ok=True)
    in_zip, out_zip = folder / f"{wf.WELL}.zip", folder / f"{wf.WELL}_out.zip"
    with zipfile.ZipFile(in_zip, "w") as raw, zipfile.ZipFile(out_zip, "w") as out:
        for fov in FIELDS:
            for tp in TIMEPOINTS:
                array = raw_of(fov, tp)
                raw.writestr(wf.raw_member(fov, tp), wf.stack_tif(array) if array.ndim == 3 else wf.tif(array))
                out.writestr(wf.label_member(fov, tp), wf.tif(_labels(fov, tp)))
    return in_zip, out_zip


@pytest.fixture
def stack_well(tmp_path):
    return _build(tmp_path / "stacks", raw_of=_stack)


def _frames(in_zip, out_zip):
    return trk.list_well_frames(in_zip, out_zip, schema=wf.SCHEMA, sep=wf.SEP, nuclear_token=wf.TOKEN)


def _read(well, z_spec, *, phase=False, fov="1"):
    in_zip, out_zip = well
    return trk.read_field_stacks(in_zip, out_zip, _frames(in_zip, out_zip), fov, z_spec=z_spec, phase=phase)


def _expected(fov, fn):
    return np.stack([fn(_stack(fov, tp)) for tp in TIMEPOINTS])


def test_the_three_planes_the_tests_tell_apart_are_three_different_frames():
    """The fixture's own premise: if page 0, the brightest and the sharpest agreed no test below could tell them apart."""
    stack = _stack("1", "T2")
    assert not np.array_equal(stack[0], stack[SHARP])
    assert not np.array_equal(stack[BRIGHTEST], stack[SHARP])
    assert not np.array_equal(stack[0], stack[BRIGHTEST])
    assert not np.array_equal(stack.max(axis=0), stack[BRIGHTEST])
    assert int(stack[BRIGHTEST][24, 20]) > int(stack[SHARP][24, 20]) > int(stack[0][24, 20])


def test_no_handling_reads_plane_zero_as_before(stack_well):
    stacks = _read(stack_well, None)
    assert stacks.images.dtype == np.uint16
    assert np.array_equal(stacks.images, _expected("1", lambda s: s[0]))
    assert stacks.plane_indices == (0, 0)
    assert stacks.z_planes == PLANES
    # A request whose handling is unset is the same read.
    again = _read(stack_well, ZSpec())
    assert np.array_equal(again.images, stacks.images) and again.plane_indices == (0, 0)


def test_a_two_d_input_has_no_plane_index_and_one_plane(tmp_path):
    well = _build(tmp_path / "flat", raw_of=lambda fov, tp: _stack(fov, tp)[SHARP])
    for spec in (None, ZSpec("max"), ZSpec("best_focus")):
        stacks = _read(well, spec)
        assert stacks.plane_indices == (None, None) and stacks.z_planes == 1
        assert np.array_equal(stacks.images, _expected("1", lambda s: s[SHARP]))


def test_max_reads_the_brightest_plane(stack_well):
    stacks = _read(stack_well, ZSpec("max"))
    expected = _expected("1", lambda s: s.max(axis=0))
    assert stacks.images.dtype == np.uint16
    np.testing.assert_array_equal(stacks.images, expected)
    # The disc's centre is plane 4's value, not plane 0's.
    assert int(stacks.images[0, 24, 20]) == int(_stack("1", "T2")[BRIGHTEST][24, 20])
    assert int(stacks.images[0, 24, 20]) != int(_stack("1", "T2")[0][24, 20])
    assert stacks.plane_indices == (None, None)


def test_mean_reads_the_mean_in_float32(stack_well):
    stacks = _read(stack_well, ZSpec("mean"))
    expected = _expected("1", lambda s: (s.astype(np.float64).sum(axis=0) / PLANES).astype(np.float32))
    assert stacks.images.dtype == np.float32
    np.testing.assert_array_equal(stacks.images, expected)
    assert stacks.plane_indices == (None, None)


def test_plane_reads_the_named_plane(stack_well):
    stacks = _read(stack_well, ZSpec("plane", plane_index=3))
    assert stacks.images.dtype == np.uint16
    np.testing.assert_array_equal(stacks.images, _expected("1", lambda s: s[3]))
    assert stacks.plane_indices == (3, 3)


def test_best_focus_takes_the_plane_the_run_measured(stack_well, tmp_path):
    """Both sides choose the plane themselves, on the same member with the same function; this fails if either
    changes how it chooses."""
    import process_microscopy as pm

    in_zip, _ = stack_well
    with zipfile.ZipFile(in_zip) as archive:
        member = wf.raw_member("1", "T2")
        frame, index = trk._read_raw_plane(archive, member, SHAPE, ZSpec("best_focus"))
        on_disk = tmp_path / "member.tif"
        on_disk.write_bytes(archive.read(member))
    _, _, acquisition, _ = pm._load_image_group(
        on_disk, [], [], z_spec=ZSpec("best_focus"), nuclear_token=wf.TOKEN, phase_token="")
    assert acquisition["best_focus_plane_index"] == SHARP
    assert index == SHARP
    np.testing.assert_array_equal(frame, _stack("1", "T2")[SHARP])
    assert frame.dtype == np.uint16


def test_range_and_stride_choose_the_planes(stack_well):
    """Range 1:3, every second plane: planes 1 and 3 are considered; plane 4, the brightest, never reaches it."""
    stacks = _read(stack_well, ZSpec("max", range_index=(1, 3), step_every=2))
    expected = _expected("1", lambda s: np.maximum(s[1], s[3]))
    np.testing.assert_array_equal(stacks.images, expected)
    assert not np.array_equal(stacks.images, _expected("1", lambda s: s.max(axis=0)))
    assert not np.array_equal(stacks.images, _expected("1", lambda s: np.maximum(s[1], s[2])))  # the stride is applied


def test_best_focus_is_chosen_among_the_range_and_not_over_all_planes(stack_well):
    """With plane 2 outside the range the sharpest planes left are blurred ones; the choice must come from them."""
    stacks = _read(stack_well, ZSpec("best_focus", range_index=(3, 4)))
    assert all(index in (3, 4) for index in stacks.plane_indices)


def test_a_labelfree_run_takes_the_phase_plane_under_max(stack_well):
    stacks = _read(stack_well, ZSpec("max"), phase=True)
    np.testing.assert_array_equal(stacks.images, _expected("1", lambda s: s[SHARP]))
    assert stacks.images.dtype == np.uint16
    assert stacks.plane_indices == (SHARP, SHARP)
    assert not np.array_equal(stacks.images, _read(stack_well, ZSpec("max")).images)


def test_a_kept_stack_under_max_tracks_like_a_plate_projected_at_import(tmp_path, stack_well):
    """The oracle: a plate projected to 2-D members at import and tracked with no handling is handed the same arrays."""
    projected = _build(tmp_path / "projected", raw_of=lambda fov, tp: _stack(fov, tp).max(axis=0))
    from_stacks = _read(stack_well, ZSpec("max"))
    from_flat = _read(projected, None)
    assert from_stacks.images.dtype == from_flat.images.dtype == np.uint16
    assert np.array_equal(from_stacks.images, from_flat.images)
    assert np.array_equal(from_stacks.labels, from_flat.labels)


def test_a_range_beyond_the_stack_skips_the_field_with_the_reason(stack_well):
    with pytest.raises(trk.FieldSkipped) as err:
        _read(stack_well, ZSpec("plane", plane_index=7))
    message = str(err.value)
    assert wf.raw_member("1", "T2") in message and "Plane 8 is not in this stack (5 planes)" in message
    with pytest.raises(trk.FieldSkipped) as err:
        _read(stack_well, ZSpec("max", range_index=(2, 9)))
    assert "Plane 10 is not in this stack (5 planes)" in str(err.value)


def test_the_memory_check_counts_the_planes(stack_well, monkeypatch):
    flat = trk.field_memory_bytes(2, (100, 100), 2)
    assert trk.field_memory_bytes(2, (100, 100), 2, stack_planes=5, stack_itemsize=2) == flat + 5 * 100 * 100 * 6
    assert trk.field_memory_bytes(2, (100, 100), 2, stack_planes=1, stack_itemsize=2) == flat
    # A limit the 2-D figure fits under and the stack's does not: refused before any plane is decoded.
    in_zip, out_zip = stack_well
    frames = _frames(in_zip, out_zip)
    two_d = trk.field_memory_bytes(2, SHAPE, 2)
    with_stack = trk.field_memory_bytes(2, SHAPE, 2, stack_planes=PLANES, stack_itemsize=2)
    assert two_d < with_stack
    from pipeline import io as pio
    from pipeline import zstack

    def refuse(*a, **k):
        pytest.fail("a pixel was read before the refusal")

    monkeypatch.setattr(zstack, "read_stack", refuse)
    monkeypatch.setattr(zstack, "read_plane", refuse)
    monkeypatch.setattr(pio, "load_2d_reduced", refuse)
    with pytest.raises(trk.FieldSkipped) as err:
        trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=two_d, z_spec=ZSpec("max"))
    assert str(err.value) == (
        f"the field's stacks need {trk._size_text(with_stack)} and the limit here is {trk._size_text(two_d)} "
        "(ALLWELL_TRACK_MAX_STACK_GB)")
    monkeypatch.undo()
    # The same limit reads the field once the figure fits.
    assert trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=with_stack, z_spec=ZSpec("max")).z_planes == PLANES


def test_mean_counts_a_float32_frame_in_the_memory_check(stack_well):
    in_zip, out_zip = stack_well
    frames = _frames(in_zip, out_zip)
    need = trk.field_memory_bytes(2, SHAPE, 4, stack_planes=PLANES, stack_itemsize=2)
    with pytest.raises(trk.FieldSkipped):
        trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=need - 1, z_spec=ZSpec("mean"))
    assert trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=need, z_spec=ZSpec("mean")).images.dtype == np.float32


# --- the step itself -----------------------------------------------------------------------------------------------


def _record(tracks_dir):
    return json.loads(tt.record_path(tracks_dir, wf.WELL).read_text())


def test_the_step_tracks_a_stack_well_end_to_end(tmp_path, monkeypatch):
    linker = wf.install_stubs(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well", stack_planes=PLANES)
    code = trk.main(wf.argv(in_zip, out_zip, tmp_path / "tracks", "--z_handling", "max"))
    assert code == 0
    record = _record(tmp_path / "tracks")
    assert {e["status"] for e in record["fields"].values()} == {"tracked"}
    assert record["format_version"] == 2
    assert record["provenance"]["z"] == {
        "handling": "max", "plane_index": None, "range_index": None, "step_every": 1, "phase_plane": False}
    for entry in record["fields"].values():
        assert entry["z_planes"] == PLANES
        assert entry["plane_index_by_timepoint"] is None
    # Field 1's first disc is centred at (10, 10); plane 4 of a stack is five times the single-plane frame (1000).
    first = linker.images[0]
    assert first.shape[0] == 6 and int(first[0, 10, 10]) == 1000 * PLANES
    assert int(first[0, 0, 0]) == 100 * PLANES


def test_the_step_without_a_handling_links_plane_zero_and_says_so_in_the_record(tmp_path, monkeypatch):
    linker = wf.install_stubs(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well", stack_planes=PLANES)
    assert trk.main(wf.argv(in_zip, out_zip, tmp_path / "tracks")) == 0
    assert int(linker.images[0][0, 10, 10]) == 1000                      # plane 0: the single-plane frame
    record = _record(tmp_path / "tracks")
    assert record["provenance"]["z"]["handling"] is None
    assert all(e["plane_index_by_timepoint"] == {t: 0 for t in e["timepoints"]} for e in record["fields"].values())


def test_best_focus_records_the_plane_per_timepoint(tmp_path, monkeypatch):
    wf.install_stubs(monkeypatch)
    well = _build(tmp_path / "w", raw_of=_stack)
    assert trk.main(wf.argv(*well, tmp_path / "tracks", "--z_handling", "best_focus")) == 0
    record = _record(tmp_path / "tracks")
    for fov in FIELDS:
        assert record["fields"][fov]["status"] == "tracked", record["fields"][fov]["reason"]
        assert record["fields"][fov]["plane_index_by_timepoint"] == {"T2": SHARP, "T10": SHARP}
        assert record["fields"][fov]["z_planes"] == PLANES


def test_the_phase_token_reaches_the_step_through_its_flags_and_the_record(tmp_path, monkeypatch):
    linker = wf.install_stubs(monkeypatch)
    well = _build(tmp_path / "w", raw_of=_stack)
    argv = wf.argv(*well, tmp_path / "tracks", "--z_handling", "max", "--phase_token", wf.TOKEN)
    assert trk.main(argv) == 0
    record = _record(tmp_path / "tracks")
    assert record["provenance"]["z"]["phase_plane"] is True
    np.testing.assert_array_equal(linker.images[0], _expected("1", lambda s: s[SHARP]))
    # A phase token naming another channel changes nothing about the nuclear frame, and is not recorded as a rule.
    linker.images.clear()
    other = tmp_path / "other"
    assert trk.main(wf.argv(*well, other, "--z_handling", "max", "--phase_token", "BF")) == 0
    assert _record(other)["provenance"]["z"]["phase_plane"] is False
    np.testing.assert_array_equal(linker.images[0], _expected("1", lambda s: s.max(axis=0)))


def test_an_unreachable_plane_skips_each_field_with_the_reason_and_the_step_exits_3(tmp_path, monkeypatch):
    wf.install_stubs(monkeypatch)
    well = _build(tmp_path / "w", raw_of=_stack)
    assert trk.main(wf.argv(*well, tmp_path / "tracks", "--z_handling", "plane", "--z_plane_index", "7")) == 3
    for entry in _record(tmp_path / "tracks")["fields"].values():
        assert entry["status"] == "skipped" and "Plane 8 is not in this stack (5 planes)" in entry["reason"]


def test_a_format_1_record_is_linked_again_once_and_the_well_says_so(tmp_path, monkeypatch, capsys):
    linker = wf.install_stubs(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well", stack_planes=PLANES)
    argv = wf.argv(in_zip, out_zip, tmp_path / "tracks", "--z_handling", "max")
    assert trk.main(argv) == 0 and len(linker.calls) == 3
    assert trk.main(argv) == 0 and len(linker.calls) == 3          # unchanged: kept, and nothing is said
    assert "linked again once" not in capsys.readouterr().err
    path = tt.record_path(tmp_path / "tracks", wf.WELL)
    record = json.loads(path.read_text())
    record["format_version"] = 1
    del record["provenance"]["z"]
    for entry in record["fields"].values():
        del entry["z_planes"], entry["plane_index_by_timepoint"]
    path.write_text(json.dumps(record))
    linker.calls.clear()
    assert trk.main(argv) == 0
    assert linker.fields_linked() == [10, 12, 12]
    assert (f"well {wf.WELL}: its tracks are linked again once, because the tracking record's format changed "
            "(format 1, now 2).") in capsys.readouterr().err
    assert _record(tmp_path / "tracks")["format_version"] == 2


# --- the record's Z helpers ----------------------------------------------------------------------------------------


def test_z_provenance_spells_the_request_one_way():
    assert trk.z_provenance(None, False) == {
        "handling": None, "plane_index": None, "range_index": None, "step_every": 1, "phase_plane": False}
    assert trk.z_provenance(ZSpec(), True)["phase_plane"] is False
    spec = ZSpec("best_focus", range_index=(2, 8), step_every=2)
    assert trk.z_provenance(spec, True) == {
        "handling": "best_focus", "plane_index": None, "range_index": [2, 8], "step_every": 2, "phase_plane": True}
    # Under `plane` every channel takes the named plane, so the phase rule changes nothing and is not recorded.
    assert trk.z_provenance(ZSpec("plane", plane_index=3), True) == {
        "handling": "plane", "plane_index": 3, "range_index": None, "step_every": 1, "phase_plane": False}


def test_z_spec_from_record_reads_what_z_provenance_wrote():
    for spec, phase in ((ZSpec("max"), True), (ZSpec("plane", plane_index=3, range_index=(1, 4)), False),
                        (ZSpec("mean", step_every=3), False)):
        record = {"provenance": {"z": trk.z_provenance(spec, phase)}}
        got_spec, got_phase = trk.z_spec_from_record(record)
        assert got_spec == spec and got_phase == trk.z_provenance(spec, phase)["phase_plane"]


def test_a_format_1_record_or_a_run_with_no_handling_reads_as_no_handling():
    assert trk.z_spec_from_record({"provenance": {"mode": "greedy"}}) == (None, False)
    assert trk.z_spec_from_record({}) == (None, False)
    assert trk.z_spec_from_record({"provenance": {"z": trk.z_provenance(None, False)}}) == (None, False)


def test_the_parser_takes_the_runs_z_flags_and_volume_but_not_planes():
    args = trk.build_parser().parse_args([
        "--z_handling", "plane", "--z_plane_index", "3", "--z_range_index", "1:4", "--z_step_every", "2",
        "--phase_token", "BF"])
    assert (args.z_handling, args.z_plane_index, args.z_range_index, args.z_step_every, args.phase_token) == (
        "plane", 3, "1:4", 2, "BF")
    assert trk.build_parser().parse_args([]).z_handling is None
    assert trk.build_parser().parse_args(["--z_handling", "volume"]).z_handling == "volume"
    with pytest.raises(SystemExit):
        trk.build_parser().parse_args(["--z_handling", "planes"])


def test_the_read_does_not_import_a_stack_reader_at_module_scope():
    """``pipeline.tracking`` must stay importable without tifffile: the heavy imports are inside the functions."""
    import ast
    from pathlib import Path

    from tests._repo_scan import parse_source

    tree = parse_source(Path(trk.__file__))
    top = {n.module for n in tree.body if isinstance(n, ast.ImportFrom)} | {
        a.name for n in tree.body if isinstance(n, ast.Import) for a in n.names}
    assert not {m for m in top if m and (m.startswith(("pipeline.zstack", "pipeline.io", "pipeline.output_images"))
                                         or m == "tifffile")}


def test_a_bundle_stack_buffer_is_still_a_buffer():
    """Guard for the fixture's own helper: ``stack_tif`` writes pages, not one planar-RGB page."""
    with tifffile.TiffFile(io.BytesIO(wf.stack_tif(np.zeros((3, 4, 5), dtype=np.uint16)))) as tif:
        assert len(tif.pages) == 3


def _refused_zyx() -> bytes:
    """Three planes labelled ``ZYX`` with no photometric: tifffile stores one planar-RGB page the reader will not guess at."""
    buffer = io.BytesIO()
    with warnings.catch_warnings():      # tifffile warns that it will stop storing this shape this way: that is the point
        warnings.simplefilter("ignore", DeprecationWarning)
        tifffile.imwrite(buffer, np.zeros((3, *SHAPE), np.uint8), metadata={"axes": "ZYX"})
    return buffer.getvalue()


def _refused_czyx() -> bytes:
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, np.zeros((2, 3, *SHAPE), np.uint8), photometric="minisblack", metadata={"axes": "CZYX"})
    return buffer.getvalue()


@pytest.mark.parametrize("make", [_refused_zyx, _refused_czyx], ids=["ZYX-no-photometric", "CZYX"])
def test_a_label_member_the_reader_refuses_is_a_skipped_field_naming_it(tmp_path, make):
    """It was a bare ``ValueError`` out of the header peek: the pipeline recorded 'failed' and the bundle step, which
    catches only ``FieldSkipped``, died on it."""
    in_zip, out_zip = _build(tmp_path / "w", raw_of=lambda fov, tp: _mask(fov, tp).astype(np.uint16))
    bad = wf.label_member("1", "T2")
    rewritten = tmp_path / "w" / "bad_out.zip"
    with zipfile.ZipFile(out_zip) as src, zipfile.ZipFile(rewritten, "w") as dst:
        for name in src.namelist():
            dst.writestr(name, make() if name == bad else src.read(name))
    with pytest.raises(trk.FieldSkipped) as err:
        trk.read_field_stacks(in_zip, rewritten, _frames(in_zip, rewritten), "1")
    assert bad in str(err.value)
