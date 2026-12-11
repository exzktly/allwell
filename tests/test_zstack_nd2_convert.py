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
    return write_nd2(tmp_path / "Stack.nd2", n_pos=1, n_t=1, n_c=2, n_z=n_z,
                     well_names=["B02"], channel_names=["DAPI", "GFP"], loop_order="PTZ")


def _members(archive_path) -> dict[str, bytes]:
    with zipfile.ZipFile(archive_path) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def _pages(data: bytes):
    with tifffile.TiffFile(io.BytesIO(data)) as tif:
        return [page.asarray() for page in tif.pages]


def _member(members: dict[str, bytes], channel: str) -> bytes:
    (name,) = [n for n in members if f"_{channel}_" in n]
    return members[name]


def test_kept_members_hold_every_plane_in_source_order(tmp_path):
    src = _stacked(tmp_path)
    result = explode_nd2(src, tmp_path / "out", experiment="E", z_import="kept")
    members = _members(tmp_path / "out" / "B02.zip")
    for c, channel in enumerate(("DAPI", "GFP")):
        pages = _pages(_member(members, channel))
        assert len(pages) == N_Z, f"member {channel} holds {len(pages)} planes, expected {N_Z}"
        for z, page in enumerate(pages):
            assert (page == plate_value(0, 0, c, z)).all(), (
                f"channel {channel} page {z} is not source plane {z}: "
                f"holds {sorted(set(page.ravel().tolist()))}")
    assert result.z_planes == N_Z


def test_the_default_keeps_the_planes(tmp_path):
    explode_nd2(_stacked(tmp_path), tmp_path / "out", experiment="E")
    pages = _pages(_member(_members(tmp_path / "out" / "B02.zip"), "DAPI"))
    assert len(pages) == N_Z


def test_max_projection_writes_the_maximum(tmp_path):
    result = explode_nd2(_stacked(tmp_path), tmp_path / "out", experiment="E",
                         z_import="max_projection")
    members = _members(tmp_path / "out" / "B02.zip")
    for c, channel in enumerate(("DAPI", "GFP")):
        pages = _pages(_member(members, channel))
        assert len(pages) == 1
        assert (pages[0] == plate_value(0, 0, c, N_Z - 1)).all()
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
        stack = reader.read_stack(0, 0, 1)
    assert stack.shape[0] == N_Z
    # Summed after the handle closed: a view into the memory map would crash here.
    assert [int(plane.max()) for plane in stack] == [plate_value(0, 0, 1, z) for z in range(N_Z)]
    assert int(stack.sum()) == sum(plate_value(0, 0, 1, z) for z in range(N_Z)) * stack[0].size


def test_the_marker_records_the_resolved_choice(tmp_path):
    src = _stacked(tmp_path)
    dest = tmp_path / "dest"
    apply.convert(src, dest, ConversionParams(experiment="E"))
    done = json.loads((dest / marker.DONE_MARKER).read_text())
    assert done["z_import"] == "kept"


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
