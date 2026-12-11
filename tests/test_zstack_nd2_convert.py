"""Converting an ND2 keeps every Z plane of each image, unless asked to project it.

A stacked source is written one multi-page member per image, page ``z`` being the source's
plane ``z``; ``z_import="max_projection"`` writes the one projected plane; a 2-D source writes
the same bytes either way, and its markers carry no ``z_import`` key, so a folder an earlier
version left half-converted still resumes. The fixture's own ``plate_value`` varies with Z in
its units digit, so a repeated, reversed or dropped plane is a different number.
"""

from __future__ import annotations

import io
import json
import re
import tracemalloc
import zipfile

import pytest
import tifffile

from tests._nd2_fixture import plate_value, write_nd2

pytest.importorskip("nd2")

from datasets.core import convert_marker as marker  # noqa: E402
from datasets.nd2_import import apply  # noqa: E402
from datasets.nd2_import.nd2_import_compute import (  # noqa: E402
    _MAPPING_FIELDS,
    IN_PROGRESS_MARKER,
    ConversionParams,
    resolved_params,
    resume_state,
)
from pipeline.nd2_explode import explode_nd2  # noqa: E402
from pipeline.nd2_read import Nd2Reader, read_nd2_layout  # noqa: E402

N_Z = 5


def _stacked(tmp_path, n_z=N_Z):
    # Two positions (the well's two fields) and two timepoints, so a read_stack that ignores
    # the position or the timepoint reads another image's planes and is a different number.
    return write_nd2(tmp_path / "Stack.nd2", n_pos=2, n_t=2, n_c=2, n_z=n_z,
                     well_names=["B02", "B02"], channel_names=["DAPI", "GFP"], loop_order="PTZ")


def _members(archive_path) -> dict[str, bytes]:
    with zipfile.ZipFile(archive_path) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def _pages(data: bytes):
    with tifffile.TiffFile(io.BytesIO(data)) as tif:
        return [page.asarray() for page in tif.pages]


def _coordinates(name: str) -> tuple[int, int, int]:
    """``(position, timepoint, channel)`` a member name stands for, in this fixture."""
    match = re.search(r"_(DAPI|GFP)_B02_f(\d+)_t(\d+)\.tif$", name)
    assert match, name
    return int(match.group(2)), int(match.group(3)), ("DAPI", "GFP").index(match.group(1))


def test_kept_members_hold_every_plane_in_source_order(tmp_path):
    src = _stacked(tmp_path)
    result = explode_nd2(src, tmp_path / "out", experiment="E", z_import="kept")
    members = _members(tmp_path / "out" / "B02.zip")
    assert len(members) == 8
    for name, data in members.items():
        pos, t, c = _coordinates(name)
        pages = _pages(data)
        assert len(pages) == N_Z, f"member {name} holds {len(pages)} planes, expected {N_Z}"
        for z, page in enumerate(pages):
            assert (page == plate_value(pos, t, c, z)).all(), (
                f"{name} page {z} is not source plane {z}: "
                f"holds {sorted(set(page.ravel().tolist()))}")
    assert result.z_planes == N_Z


def test_the_default_keeps_the_planes(tmp_path):
    explode_nd2(_stacked(tmp_path), tmp_path / "out", experiment="E")
    assert {len(_pages(d)) for d in _members(tmp_path / "out" / "B02.zip").values()} == {N_Z}


def test_max_projection_writes_the_maximum(tmp_path):
    result = explode_nd2(_stacked(tmp_path), tmp_path / "out", experiment="E",
                         z_import="max_projection")
    for name, data in _members(tmp_path / "out" / "B02.zip").items():
        pos, t, c = _coordinates(name)
        pages = _pages(data)
        assert len(pages) == 1
        assert (pages[0] == plate_value(pos, t, c, N_Z - 1)).all()
    assert result.z_planes == 1


def test_a_two_d_nd2_is_byte_identical_either_way(tmp_path):
    src = write_nd2(tmp_path / "Flat.nd2", n_pos=2, n_t=2, n_c=2,
                    well_names=["A01", "A02"], channel_names=["DAPI", "GFP"])
    explode_nd2(src, tmp_path / "kept", experiment="E", z_import="kept")
    explode_nd2(src, tmp_path / "proj", experiment="E", z_import="max_projection")
    for well in ("A01", "A02"):
        kept = _members(tmp_path / "kept" / f"{well}.zip")
        proj = _members(tmp_path / "proj" / f"{well}.zip")
        assert kept.keys() == proj.keys() and kept
        assert kept == proj


def test_kept_planes_survive_the_reader_closing(tmp_path):
    src = _stacked(tmp_path)
    layout = read_nd2_layout(src)
    with Nd2Reader(src, layout) as reader:
        stack = reader.read_stack(1, 1, 1)
    assert stack.shape[0] == N_Z
    # Summed after the handle closed: a view into the memory map would crash here. Position 1
    # and timepoint 1, so a reader that ignores either returns other values.
    assert [int(plane.max()) for plane in stack] == [plate_value(1, 1, 1, z) for z in range(N_Z)]
    assert int(stack.sum()) == sum(plate_value(1, 1, 1, z) for z in range(N_Z)) * stack[0].size


def test_read_stack_holds_one_stack_not_two(tmp_path):
    depth, side = 10, 256
    src = write_nd2(tmp_path / "Big.nd2", n_pos=1, n_t=1, n_c=1, n_z=depth, width=side,
                    height=side, well_names=["B02"], loop_order="PTZ")
    layout = read_nd2_layout(src)
    stack_bytes = depth * side * side * 2
    with Nd2Reader(src, layout) as reader:
        tracemalloc.start()
        try:
            stack = reader.read_stack(0, 0, 0)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
    assert stack.nbytes == stack_bytes
    assert peak <= stack_bytes + 2 * side * side * 2 + 64 * 1024, (
        f"read_stack peaked at {peak / stack_bytes:.2f}x one stack; expected about 1x")


def test_the_marker_records_the_resolved_choice(tmp_path):
    src = _stacked(tmp_path)
    dest = tmp_path / "dest"
    apply.convert(src, dest, ConversionParams(experiment="E"))
    done = json.loads((dest / marker.DONE_MARKER).read_text())
    assert done["z_import"] == "kept"
    # And the run wrote what the marker says: every member of the archive holds every plane.
    members = _members(dest / "in" / "B02.zip")
    assert len(members) == 8
    assert {len(_pages(data)) for data in members.values()} == {N_Z}


def test_an_interrupted_stacked_run_resumes_when_the_page_resolves_the_same_choice(tmp_path):
    src = write_nd2(tmp_path / "Stack2.nd2", n_pos=2, n_t=1, n_c=1, n_z=3, loop_order="PTZ",
                    well_names=["A01", "A02"], channel_names=["DAPI"])
    dest = tmp_path / "dest"
    params = ConversionParams(experiment="E")
    apply.convert(src, dest, params)
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    layout = read_nd2_layout(src)
    assert layout.size_z == 3
    # What the run writes for an interrupted stacked conversion: the resolved choice.
    marker.write_run_marker(dest, IN_PROGRESS_MARKER, marker.mapping_signature(
        src, resolved_params(params, layout), _MAPPING_FIELDS))
    # The page asks with the form's unset choice. Resolved the way the run resolves it, the
    # marker is its own and the folder resumes; unresolved it reads as a different mapping.
    assert resume_state(dest, src, resolved_params(params, layout)).resumable is True
    assert resume_state(dest, src, params).resumable is False


def test_a_two_d_conversion_interrupted_before_this_work_resumes_through_apply(tmp_path):
    src = write_nd2(tmp_path / "Flat.nd2", n_pos=2, n_t=1, n_c=1,
                    well_names=["A01", "A02"], channel_names=["DAPI"])
    dest = tmp_path / "dest"
    params = ConversionParams(experiment="E")
    apply.convert(src, dest, params)
    kept_archive = dest / "in" / "A01.zip"
    kept_bytes = kept_archive.read_bytes()
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    # The marker an earlier version wrote: the mapping, and no ``z_import`` key at all.
    legacy = marker.mapping_signature(src, params, _MAPPING_FIELDS)
    legacy.pop("z_import", None)
    assert "z_import" not in legacy
    (dest / IN_PROGRESS_MARKER).write_text(json.dumps(legacy))

    logged: list[str] = []
    summary = apply.convert(src, dest, params, log=logged.append)

    assert "1 kept from an interrupted run" in summary
    assert kept_archive.read_bytes() == kept_bytes
    assert (dest / "in" / "A02.zip").is_file()
    assert any("Resuming: 1 of 2 well(s)" in line for line in logged)


# ── the page agrees with the run about one folder ────────────────────────────

@pytest.fixture
def page_controller(qapp):
    from datasets.nd2_import.controller import Nd2ImportController

    ctrl = Nd2ImportController(on_open_in_analyze=lambda *_a: None,
                               on_add_to_queue=lambda *_a: None)
    try:
        yield ctrl
    finally:
        ctrl.shutdown()
        ctrl.page.deleteLater()


def _interrupted_stacked_folder(tmp_path, src):
    """A destination one well of a stacked source was converted into, run marker as the run writes it."""
    dest = tmp_path / "dest"
    apply.convert(src, dest, ConversionParams())
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    layout = read_nd2_layout(src)
    marker.write_run_marker(dest, IN_PROGRESS_MARKER, marker.mapping_signature(
        src, resolved_params(ConversionParams(), layout), _MAPPING_FIELDS))
    assert json.loads((dest / IN_PROGRESS_MARKER).read_text())["z_import"] == "kept"
    return dest


def test_the_page_hint_and_the_destination_rule_agree_on_an_interrupted_stacked_run(
        page_controller, tmp_path):
    from tests._packed_import_page import _settle

    src = write_nd2(tmp_path / "Stack2.nd2", n_pos=2, n_t=1, n_c=1, n_z=3, loop_order="PTZ",
                    well_names=["A01", "A02"], channel_names=["DAPI"])
    dest = _interrupted_stacked_folder(tmp_path, src)
    page = page_controller.page
    page.set_source_path(str(src))
    page.set_destination_path(str(dest))
    _settle(page)

    assert "Resuming an interrupted run" in page._verdict.text()
    shown = page._dest_field._hint.text()
    assert shown == "", f"the destination field shows a refusal of the folder the verdict resumes: {shown!r}"
    assert page._run_btn.isEnabled()


def test_a_stacked_scan_is_not_used_to_resolve_the_next_source(page_controller, tmp_path):
    """Switching from a stacked file to a 2-D one resolves against the new file's depth."""
    from tests._packed_import_page import _settle

    stacked = write_nd2(tmp_path / "Stack2.nd2", n_pos=2, n_t=1, n_c=1, n_z=3, loop_order="PTZ",
                        well_names=["A01", "A02"], channel_names=["DAPI"])
    flat = write_nd2(tmp_path / "Flat2.nd2", n_pos=2, n_t=1, n_c=1,
                     well_names=["A01", "A02"], channel_names=["DAPI"])
    dest = tmp_path / "dest"
    apply.convert(flat, dest, ConversionParams())
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    legacy = marker.mapping_signature(flat, ConversionParams(), _MAPPING_FIELDS)
    assert "z_import" not in legacy
    (dest / IN_PROGRESS_MARKER).write_text(json.dumps(legacy))

    page = page_controller.page
    page.set_source_path(str(stacked))
    page.set_destination_path(str(dest))
    _settle(page)
    # The source box now names the 2-D file but the page has not rescanned: the layout in hand
    # is the stacked file's, and the destination rule must not resolve against it.
    page._src_field.set_path(str(flat))
    assert page._dest_rule(str(dest)) == ""
    page.set_source_path(str(flat))
    _settle(page)

    assert page._dest_field._hint.text() == ""
    assert "Resuming an interrupted run" in page._verdict.text()
    assert page._run_btn.isEnabled()
