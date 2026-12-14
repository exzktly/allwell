"""Converting a CZI keeps every Z plane of each image, unless asked to project it.

A stacked coordinate is written as one multi-page member, page ``k`` being the plane stored at
the coordinate's ``k``-th Z index, with the original indices in its metadata. A coordinate with a
single plane stays 2-D; one holding fewer planes than its own channel does elsewhere is written as
it is, counted and never padded; ``z_import="max_projection"`` writes the bytes it always did; a
split set whose files differ in depth is refused when kept and joined when projected. The page and
the run agree about whether a folder is a continuation of another.

The fixture's own value (``plate_tiles``) is derived from every coordinate including Z, so a
repeated, reversed, dropped or padded plane is a different number. Builds a real page in its last
tests (``CziImportController``), as the other converter page tests do.
"""

from __future__ import annotations

import io
import json
import tracemalloc
import zipfile

import numpy as np
import pytest
import tifffile

from datasets.core import convert_marker as marker
from datasets.czi_import import apply
from datasets.czi_import.czi_import_compute import (
    _MAPPING_FIELDS,
    IN_PROGRESS_MARKER,
    ConversionParams,
    _signature,
    resolved_params,
    resume_state,
)
from pipeline.czi_explode import explode_czi
from pipeline.czi_read import CziReader, read_czi_layout
from pipeline.czi_set import _disagreement, read_czi_set
from pipeline.explode_common import encode_tiff
from tests._czi_fixture import Tile, plate_metadata_xml, plate_tiles, write_czi

DEPTH = 4


def _value(scene, tile, t, c, z):
    """The fill ``plate_tiles`` gives the plane at these coordinates."""
    return (((scene * 10 + tile) * 10 + t) * 10 + c) * 10 + z


def _plate(tmp_path, *, wells=2, fovs=2, timepoints=2, channels=2, z=DEPTH, drop=(), name="Plate.czi"):
    """A stacked plate whose scenes name the wells A01, A02, …; *drop* lists ``(s, m, t, c, z)`` to leave out."""
    tiles = [tile for tile in plate_tiles(wells=wells, fovs=fovs, timepoints=timepoints,
                                          channels=channels, z=z)
             if (tile.scene, tile.tile, tile.t, tile.c, tile.z) not in set(drop)]
    return write_czi(
        tmp_path / name, tiles,
        xml=plate_metadata_xml(scene_wells={i: f"A{i + 1:02d}" for i in range(wells)},
                               channels=["GFP", "BF"][:channels] if channels <= 2 else None))


def _members(archive_path) -> dict[str, bytes]:
    with zipfile.ZipFile(archive_path) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def _pages(data: bytes):
    with tifffile.TiffFile(io.BytesIO(data)) as tif:
        return [page.asarray() for page in tif.pages]


def _stored_indices(data: bytes):
    with tifffile.TiffFile(io.BytesIO(data)) as tif:
        return json.loads(tif.pages[0].tags["ImageDescription"].value).get("plane_indices")


def _coordinates(name: str):
    """``(scene, tile, t, c)`` of a member of this fixture: ``E_<GFP|BF>_A0<s+1>_f<m>_<t>h.tif``."""
    stem = name[:-4].split("_")
    channel = ("GFP", "BF").index(stem[1])
    return int(stem[2][1:]) - 1, int(stem[3][1:]), int(stem[4].rstrip("h").lstrip("t")), channel


def test_kept_members_hold_every_plane(tmp_path):
    src = _plate(tmp_path)
    result = explode_czi(src, tmp_path / "out", experiment="E", z_import="kept")
    seen = 0
    for well in ("A01", "A02"):
        for name, data in _members(tmp_path / "out" / f"{well}.zip").items():
            scene, tile, t, c = _coordinates(name)
            pages = _pages(data)
            assert len(pages) == DEPTH, f"member {name} holds {len(pages)} planes, expected {DEPTH}"
            for z, page in enumerate(pages):
                assert (page == _value(scene, tile, t, c, z)).all(), (
                    f"{name} page {z} holds {sorted(set(page.ravel().tolist()))}")
            assert _stored_indices(data) == list(range(DEPTH))
            seen += 1
    assert seen == 2 * 2 * 2 * 2
    assert result.z_planes == DEPTH
    assert result.z_planes_by_channel == {}
    assert result.z_short == {}


def test_the_default_keeps_the_planes(tmp_path):
    explode_czi(_plate(tmp_path, wells=1, fovs=1, timepoints=1), tmp_path / "out", experiment="E")
    assert {len(_pages(d)) for d in _members(tmp_path / "out" / "A01.zip").values()} == {DEPTH}


def _stack_beside_one_plane(tmp_path):
    tiles = []
    for tile in plate_tiles(wells=1, fovs=1, timepoints=1, channels=2, z=DEPTH):
        if tile.c == 1 and tile.z > 0:
            continue
        tiles.append(tile)
    return write_czi(tmp_path / "Mixed.czi", tiles,
                     xml=plate_metadata_xml(scene_wells={0: "A01"}, channels=["GFP", "BF"]))


def test_a_single_plane_channel_beside_a_stack_is_two_d(tmp_path):
    src = _stack_beside_one_plane(tmp_path)
    layout = read_czi_layout(src)
    assert layout.z_planes_by_channel == {0: DEPTH, 1: 1}
    assert layout.missing_images == 0 and layout.short_stacks == 0
    assert "GFP 4 Z-planes, BF 1 kept" in layout.describe()
    assert "max-projected" in layout.describe("max_projection")

    result = explode_czi(src, tmp_path / "out", experiment="E")
    members = _members(tmp_path / "out" / "A01.zip")
    brightfield = members["E_BF_A01_f0_0h.tif"]
    assert len(_pages(brightfield)) == 1
    assert brightfield == encode_tiff(np.full((4, 6), _value(0, 0, 0, 1, 0), dtype="uint16"))
    assert len(_pages(members["E_GFP_A01_f0_0h.tif"])) == DEPTH
    assert result.z_planes == DEPTH
    assert result.z_planes_by_channel == {"GFP": DEPTH, "BF": 1}
    assert result.z_short == {} and result.images_missing == {}


def test_a_short_stack_is_kept_and_counted_not_missing(tmp_path):
    # Well A01, field 0, timepoint 0, GFP holds planes 0, 1 and 3 of its 4.
    src = _plate(tmp_path, drop=[(0, 0, 0, 0, 2)])
    layout = read_czi_layout(src)
    assert layout.short_stacks == 1
    assert layout.missing_images == 0
    logged: list[str] = []
    result = explode_czi(src, tmp_path / "out", experiment="E", log_fn=logged.append)

    short = _members(tmp_path / "out" / "A01.zip")["E_GFP_A01_f0_t0.tif"]
    pages = _pages(short)
    assert len(pages) == 3, f"the short stack holds {len(pages)} pages, expected 3"
    assert [int(page[0, 0]) for page in pages] == [_value(0, 0, 0, 0, z) for z in (0, 1, 3)]
    assert _stored_indices(short) == [0, 1, 3], (
        f"stored plane indices {_stored_indices(short)}, expected [0, 1, 3]")
    assert result.z_short == {"A01": 1}
    assert result.images_missing == {}
    assert any("A01: GFP, field 0, t0 holds 3 of 4 Z-planes — kept as is" in line for line in logged)
    assert any("1 stack(s) hold fewer Z-planes" in line for line in logged)
    # Every other member is whole.
    others = {name: data for name, data in _members(tmp_path / "out" / "A01.zip").items()
              if name != "E_GFP_A01_f0_t0.tif"}
    assert {len(_pages(data)) for data in others.values()} == {DEPTH}


def _split_set(tmp_path):
    folder = tmp_path / "depths"
    folder.mkdir()
    for name, well, depth in (("a_A01.czi", "A01", DEPTH), ("b_A02.czi", "A02", 3)):
        write_czi(folder / name,
                  plate_tiles(wells=1, fovs=1, timepoints=1, channels=1, z=depth),
                  xml=plate_metadata_xml(scene_wells={0: well}, channels=["GFP"]))
    return folder


def test_a_split_set_of_different_depth_is_refused_when_kept_and_joined_when_projected(tmp_path):
    folder = _split_set(tmp_path)
    kept = read_czi_set(folder, z_import="kept")
    assert "disagree about the number of Z-planes per channel: GFP 4 against GFP 3" in kept.problem
    assert "set Z stacks to Max projection only" in kept.problem
    assert read_czi_set(folder, z_import="max_projection").problem == ""
    # The unresolved choice keeps a stacked source, so it is compared too.
    assert "number of Z-planes" in read_czi_set(folder, z_import=None).problem

    first, second = (read_czi_layout(folder / "a_A01.czi"), read_czi_layout(folder / "b_A02.czi"))
    assert "number of Z-planes" in _disagreement(first, folder / "a_A01.czi", second, folder / "b_A02.czi")
    assert _disagreement(first, folder / "a_A01.czi", second, folder / "b_A02.czi",
                         z_import="max_projection") == ""

    with pytest.raises(ValueError, match="number of Z-planes per channel"):
        explode_czi(folder, tmp_path / "kept", experiment="E", z_import="kept")
    explode_czi(folder, tmp_path / "proj", experiment="E", z_import="max_projection")
    assert (tmp_path / "proj" / "A02.zip").is_file()


def _depth_file(folder, name, well, depths):
    """A single-scene file whose channel ``c`` holds ``depths[c]`` planes (channels GFP, BF)."""
    folder.mkdir(exist_ok=True)
    tiles = [Tile(pixels=np.full((4, 6), 100 * (c + 1) + z, dtype="uint16"), c=c, z=z)
             for c, depth in enumerate(depths) for z in range(depth)]
    return write_czi(folder / name, tiles,
                     xml=plate_metadata_xml(scene_wells={0: well}, channels=["GFP", "BF"]))


@pytest.mark.parametrize("first, second, want", [
    # The deepest stack is 4 in both files; only BF differs.
    ((4, 1), (4, 4), "GFP 4, BF 1 against GFP 4, BF 4"),
    # BF is 4 in both and GFP is the shorter in the second file: its 3 planes must not pass as whole.
    ((4, 4), (3, 4), "GFP 4, BF 4 against GFP 3, BF 4"),
])
def test_a_split_set_of_different_per_channel_depth_is_refused_when_kept(tmp_path, first, second, want):
    folder = tmp_path / "set"
    _depth_file(folder, "a_A01.czi", "A01", first)
    _depth_file(folder, "b_A02.czi", "A02", second)
    problem = read_czi_set(folder, z_import="kept").problem
    assert f"disagree about the number of Z-planes per channel: {want}" in problem, problem
    assert "set Z stacks to Max projection only" in problem
    assert "number of Z-planes" in read_czi_set(folder, z_import=None).problem
    assert read_czi_set(folder, z_import="max_projection").problem == ""
    with pytest.raises(ValueError, match="per channel"):
        explode_czi(folder, tmp_path / "out", experiment="E")


def test_a_one_plane_remnant_of_a_deeper_channel_keeps_its_index(tmp_path):
    # GFP is 4 deep; the first field's timepoint holds only plane 2 (index 2) of it.
    drop = [(0, 0, 0, 0, z) for z in (0, 1, 3)]
    src = _plate(tmp_path, wells=1, fovs=1, timepoints=1, drop=drop)
    result = explode_czi(src, tmp_path / "out", experiment="E")
    members = _members(tmp_path / "out" / "A01.zip")
    remnant = members["E_GFP_A01_f0_0h.tif"]
    assert _stored_indices(remnant) == [2]
    pages = _pages(remnant)
    assert len(pages) == 1 and int(pages[0][0, 0]) == _value(0, 0, 0, 0, 2)
    assert result.z_short == {"A01": 1}
    # Brightfield of the same plate is a full stack here; a depth-1 channel stays 2-D (see above).
    assert _stored_indices(members["E_BF_A01_f0_0h.tif"]) == list(range(DEPTH))


def test_short_stacks_are_recorded_beside_the_dataset(tmp_path):
    src = _plate(tmp_path, wells=1, fovs=1, timepoints=1, drop=[(0, 0, 0, 0, 2)])
    dest = tmp_path / "dest"
    apply.convert(src, dest, ConversionParams(experiment="E"))
    text = (dest / "INCOMPLETE_WELLS.txt").read_text(encoding="utf-8")
    assert "A01\tGFP, field 0, 0h: planes 1 to 2, 4 of 4" in text.splitlines(), text
    # The counts section is for missing images only, and a short stack is not one.
    from datasets.core.convert_marker import read_gap_record

    assert read_gap_record(dest) == {}


def _ragged_plate(tmp_path):
    tiles = [Tile(pixels=np.full((6, 8) if z == 1 else (8, 8), z + 1, dtype="uint16"), z=z)
             for z in range(3)]
    # A whole second channel, so the well still has a member to publish once the ragged one is skipped.
    tiles.append(Tile(pixels=np.full((8, 8), 9, dtype="uint16"), c=1))
    return write_czi(tmp_path / "Ragged.czi", tiles,
                     xml=plate_metadata_xml(scene_wells={0: "A01"}, channels=["GFP", "BF"]))


@pytest.mark.parametrize("z_import", ["kept", "max_projection"])
def test_planes_that_differ_in_shape_are_skipped_with_the_readers_reason(tmp_path, z_import):
    """Plane 1 is 6x8 and the others 8x8. The image is skipped, and the reason recorded is the
    reader's own sentence rather than "no data". (Projected, this image used to raise for the
    whole run; it is now skipped like any unreadable image.)"""
    src = _ragged_plate(tmp_path)
    dest = tmp_path / "dest"
    logged: list[str] = []
    summary = apply.convert(src, dest, ConversionParams(experiment="E", z_import=z_import),
                            log=logged.append)
    record = (dest / "INCOMPLETE_WELLS.txt").read_text(encoding="utf-8")
    assert "differ in shape or pixel type" in record, record
    assert "A01\tGFP, field 0, 0h: skipped — " in record
    assert any("differ in shape or pixel type" in line for line in logged)
    assert "could not be read" in summary and "had no data in the source" not in summary.split(
        "(")[0]
    assert set(_members(dest / "in" / "A01.zip")) == {"E_BF_A01_f0_0h.tif"}


def test_max_projection_is_unchanged(tmp_path):
    src = _plate(tmp_path)
    explode_czi(src, tmp_path / "out", experiment="E", z_import="max_projection")
    for well in ("A01", "A02"):
        for name, data in _members(tmp_path / "out" / f"{well}.zip").items():
            scene, tile, t, c = _coordinates(name)
            # Computed from the fixture's own values, not through the reader: the projection of
            # a stack whose fill rises with Z is its last plane.
            assert data == encode_tiff(np.full((4, 6), _value(scene, tile, t, c, DEPTH - 1), dtype="uint16"))


def test_a_two_d_czi_is_byte_identical_either_way(tmp_path):
    src = _plate(tmp_path, z=1)
    explode_czi(src, tmp_path / "kept", experiment="E", z_import="kept")
    explode_czi(src, tmp_path / "proj", experiment="E", z_import="max_projection")
    for well in ("A01", "A02"):
        kept, proj = _members(tmp_path / "kept" / f"{well}.zip"), _members(tmp_path / "proj" / f"{well}.zip")
        assert kept.keys() == proj.keys() and kept
        assert kept == proj


def test_read_stack_returns_the_planes_it_has_in_order(tmp_path):
    src = _plate(tmp_path, drop=[(1, 1, 1, 1, 1)])
    with CziReader(src) as reader:
        stack = reader.read_stack(1, 1, 1, 1)
        assert reader.z_indices(1, 1, 1, 1) == [0, 2, 3]
        assert [int(plane[0, 0]) for plane in stack] == [_value(1, 1, 1, 1, z) for z in (0, 2, 3)]
        assert int(reader.read_projection(1, 1, 1, 1)[0, 0]) == _value(1, 1, 1, 1, 3)
    with CziReader(src) as reader, pytest.raises(Exception, match="holds no image"):
        reader.read_stack(5, 0, 0, 0)


def test_read_stack_holds_one_stack_not_two(tmp_path):
    depth, side = 10, 256
    tiles = [Tile(pixels=np.full((side, side), z + 1, dtype="uint16"), z=z) for z in range(depth)]
    src = write_czi(tmp_path / "Big.czi", tiles)
    stack_bytes = depth * side * side * 2
    with CziReader(src) as reader:
        tracemalloc.start()
        try:
            stack = reader.read_stack(0, 0, 0, 0)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
    assert stack.nbytes == stack_bytes
    # One stack, plus the plane being decoded (its raw bytes and the array over them).
    assert peak <= stack_bytes + 4 * side * side * 2 + 64 * 1024, (
        f"read_stack peaked at {peak / stack_bytes:.2f}x one stack; expected about 1x")


# ── the markers record what was done ─────────────────────────────────────────

def test_the_marker_records_the_resolved_choice(tmp_path):
    src = _plate(tmp_path, wells=1, fovs=1, timepoints=1)
    dest = tmp_path / "dest"
    apply.convert(src, dest, ConversionParams(experiment="E"))
    done = json.loads((dest / marker.DONE_MARKER).read_text())
    assert done["z_import"] == "kept"
    members = _members(dest / "in" / "A01.zip")
    assert len(members) == 2
    assert {len(_pages(data)) for data in members.values()} == {DEPTH}


def test_the_summary_names_the_short_stacks(tmp_path):
    src = _plate(tmp_path, wells=1, fovs=1, timepoints=1, drop=[(0, 0, 0, 0, 2)])
    summary = apply.convert(src, tmp_path / "dest", ConversionParams(experiment="E"))
    assert "1 stack(s) hold fewer Z-planes than their channel does elsewhere" in summary
    assert "A01 (1)" in summary


def test_an_interrupted_stacked_run_resumes_when_the_page_resolves_the_same_choice(tmp_path):
    src = _plate(tmp_path, wells=2, fovs=1, timepoints=1)
    dest = tmp_path / "dest"
    params = ConversionParams(experiment="E")
    apply.convert(src, dest, params)
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    source = read_czi_set(src)
    assert source.layout.size_z == DEPTH
    marker.write_run_marker(dest, IN_PROGRESS_MARKER, _signature(src, resolved_params(params, source)))
    assert resume_state(dest, src, resolved_params(params, source)).resumable is True
    assert resume_state(dest, src, params).resumable is False


def test_a_two_d_conversion_interrupted_before_this_work_resumes_through_apply(tmp_path):
    src = _plate(tmp_path, wells=2, fovs=1, timepoints=1, z=1)
    dest = tmp_path / "dest"
    params = ConversionParams(experiment="E")
    apply.convert(src, dest, params)
    kept_archive = dest / "in" / "A01.zip"
    kept_bytes = kept_archive.read_bytes()
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    # The marker an earlier version wrote: the mapping and the source's identity, no ``z_import``.
    legacy = _signature(src, params)
    legacy.pop("z_import", None)
    assert "z_import" not in legacy and "source_set" in legacy
    (dest / IN_PROGRESS_MARKER).write_text(json.dumps(legacy))

    logged: list[str] = []
    summary = apply.convert(src, dest, params, log=logged.append)

    assert "1 kept from an interrupted run" in summary
    assert kept_archive.read_bytes() == kept_bytes
    assert (dest / "in" / "A02.zip").is_file()
    assert any("Resuming: 1 of 2 well(s)" in line for line in logged)


def test_mapping_fields_name_z_import():
    assert "z_import" in _MAPPING_FIELDS


# ── the page agrees with the run about one folder ────────────────────────────

@pytest.fixture
def page_controller(qapp):
    from datasets.czi_import.controller import CziImportController

    ctrl = CziImportController(on_open_in_analyze=lambda *_a: None,
                               on_add_to_queue=lambda *_a: None)
    try:
        yield ctrl
    finally:
        ctrl.shutdown()
        ctrl.page.deleteLater()


def _interrupted_stacked_folder(tmp_path, src):
    dest = tmp_path / "dest"
    apply.convert(src, dest, ConversionParams())
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    marker.write_run_marker(dest, IN_PROGRESS_MARKER, _signature(
        src, resolved_params(ConversionParams(), read_czi_set(src))))
    assert json.loads((dest / IN_PROGRESS_MARKER).read_text())["z_import"] == "kept"
    return dest


def test_the_page_hint_and_the_destination_rule_agree_on_an_interrupted_stacked_run(
        page_controller, tmp_path):
    from tests._packed_import_page import _settle

    src = _plate(tmp_path, wells=2, fovs=1, timepoints=1)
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

    # In folders of their own: the page widens a lone file to its folder when the folder looks
    # like one plate, and the two files must not be each other's siblings.
    (tmp_path / "s").mkdir()
    (tmp_path / "f").mkdir()
    stacked = _plate(tmp_path / "s", wells=2, fovs=1, timepoints=1, name="Stacked.czi")
    flat = _plate(tmp_path / "f", wells=2, fovs=1, timepoints=1, z=1, name="Flat.czi")
    dest = tmp_path / "dest"
    apply.convert(flat, dest, ConversionParams())
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    legacy = _signature(flat, ConversionParams())
    legacy.pop("z_import", None)
    (dest / IN_PROGRESS_MARKER).write_text(json.dumps(legacy))

    page = page_controller.page
    page.set_source_path(str(stacked))
    page.set_destination_path(str(dest))
    _settle(page)
    # The source box now names the 2-D file but the page has not rescanned: the read in hand is
    # the stacked file's, and the destination rule must not resolve against it.
    page._src_field.set_path(str(flat))
    assert page._dest_rule(str(dest)) == ""
    page.set_source_path(str(flat))
    _settle(page)

    assert page._dest_field._hint.text() == ""
    assert "Resuming an interrupted run" in page._verdict.text()
    assert page._run_btn.isEnabled()


def _interrupt_after_a01(src, dest, params):
    """Leave *dest* as a run killed after A01 was published: A02 absent, no record, no done marker."""
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    (dest / "INCOMPLETE_WELLS.txt").unlink(missing_ok=True)
    marker.write_run_marker(dest, IN_PROGRESS_MARKER,
                            _signature(src, resolved_params(params, read_czi_set(src))))


def test_a_resumed_conversion_keeps_the_short_stacks_of_the_wells_it_kept(tmp_path):
    """A01 has a gap at plane index 2 and is kept; A02 has only plane 3 of GFP and is redone.

    The interrupted run wrote no record, so the kept A01's note is worked out again from the
    layout: a resumed run that records only the wells it wrote leaves A01's gap out of the
    folder, which then holds a short stack and no record of it.
    """
    drop = [(0, 0, 0, 0, 2)] + [(1, 0, 0, 0, z) for z in (0, 1, 2)]
    src = _plate(tmp_path, wells=2, fovs=1, timepoints=1, drop=drop)
    dest = tmp_path / "dest"
    params = ConversionParams(experiment="E")
    apply.convert(src, dest, params)
    _interrupt_after_a01(src, dest, params)
    summary = apply.convert(src, dest, params)
    lines = (dest / "INCOMPLETE_WELLS.txt").read_text(encoding="utf-8").splitlines()
    assert "A01\tGFP, field 0, 0h: planes 1 to 2, 4 of 4" in lines
    assert "A02\tGFP, field 0, 0h: plane 4 only, of 4" in lines
    assert "(1 kept from an interrupted run)" in summary
    assert "2 stack(s) hold fewer Z-planes than their channel does elsewhere" in summary
    assert "A01 (1), A02 (1)" in summary


def test_a_resumed_conversion_of_whole_wells_writes_no_record(tmp_path):
    src = _plate(tmp_path, wells=2, fovs=1, timepoints=1)
    dest = tmp_path / "dest"
    params = ConversionParams(experiment="E")
    apply.convert(src, dest, params)
    _interrupt_after_a01(src, dest, params)
    apply.convert(src, dest, params)
    assert not (dest / "INCOMPLETE_WELLS.txt").exists()


def test_a_one_plane_remnant_is_worded_as_one_plane(tmp_path):
    drop = [(0, 0, 0, 0, z) for z in (0, 1, 2)]
    src = _plate(tmp_path, wells=1, fovs=1, timepoints=1, drop=drop)
    dest = tmp_path / "dest"
    apply.convert(src, dest, ConversionParams(experiment="E"))
    lines = (dest / "INCOMPLETE_WELLS.txt").read_text(encoding="utf-8").splitlines()
    assert "A01\tGFP, field 0, 0h: plane 4 only, of 4" in lines
    assert not any("planes 4 of 4" in line for line in lines)


def test_the_closing_sentence_does_not_blame_missing_data_when_every_skip_was_unreadable(tmp_path):
    summary = apply.convert(_ragged_plate(tmp_path), tmp_path / "dest",
                            ConversionParams(experiment="E"))
    assert "some because they had no data" not in summary
    assert "1 image(s) were skipped because they could not be read" in summary


def test_the_closing_sentence_keeps_both_reasons_when_the_skips_differ(tmp_path):
    # A01 GFP planes differ in shape (unreadable); A02 GFP holds no plane at all (no data).
    tiles = [Tile(pixels=np.full((6, 8) if z == 1 else (8, 8), z + 1, dtype="uint16"), z=z)
             for z in range(3)]
    tiles += [Tile(pixels=np.full((8, 8), 9, dtype="uint16"), c=1)]
    tiles += [Tile(pixels=np.full((8, 8), 9, dtype="uint16"), scene=1, c=1)]
    src = write_czi(tmp_path / "Mixed.czi", tiles,
                    xml=plate_metadata_xml(scene_wells={0: "A01", 1: "A02"}, channels=["GFP", "BF"]))
    summary = apply.convert(src, tmp_path / "dest", ConversionParams(experiment="E"))
    assert ("2 image(s) were skipped, some because they had no data in the source and 1 because "
            "they could not be read") in summary
