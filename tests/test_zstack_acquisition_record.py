"""The acquisition record carries the Z step and the plane count (tracker row S4).

Every fixture states a Z step that differs from the X/Y scale and a depth that differs from the timepoint
count, so a reader that took the wrong axis, the wrong unit or the wrong dimension names a different number
than the one asserted (CLAUDE.md §7.8 rule 2).
"""

from __future__ import annotations

import contextlib
from types import SimpleNamespace

import numpy as np
import pytest

from pipeline.converter_record import TileSource, build_record
from pipeline.czi_explode import explode_czi
from pipeline.czi_read import read_czi_layout
from pipeline.ome_acquisition import ome_tile_sources, tile_source
from tests._czi_fixture import Tile, plate_metadata_xml, write_czi
from util.acquisition_record import (
    new_record, new_timepoint, read_record_file, validate_record,
)


# ── the record itself ───────────────────────────────────────────────────────
def test_a_timepoint_has_z_keys_defaulting_to_none():
    meta = new_timepoint()
    assert meta["z_step_um"] is None
    assert meta["z_planes"] is None


def test_a_record_without_z_keys_still_validates():
    record = new_record(source_files=["a.czi"])
    meta = new_timepoint()
    del meta["z_step_um"], meta["z_planes"]            # a record written before the keys existed
    record["timepoints"]["0h"] = meta
    record["tiles"].append({"well": "A01", "field": "f0", "timepoint": "0h", "mosaic_xy_px": None,
                            "stage_xy_um": None, "source_file": "a.czi"})
    assert validate_record(record).ok


def _record_with(**z):
    record = new_record(source_files=["a.czi"])
    meta = new_timepoint()
    meta.update(z)
    record["timepoints"]["0h"] = meta
    record["tiles"].append({"well": "A01", "field": "f0", "timepoint": "0h", "mosaic_xy_px": None,
                            "stage_xy_um": None, "source_file": "a.czi"})
    return record


def test_valid_z_values_validate():
    assert validate_record(_record_with(z_step_um=0.5, z_planes=11)).ok


@pytest.mark.parametrize("z, fragment", [
    ({"z_step_um": 0}, "Invalid z_step_um: 0"),
    ({"z_step_um": -1}, "Invalid z_step_um: -1"),
    ({"z_step_um": float("nan")}, "Invalid z_step_um: nan"),
    ({"z_step_um": "0.5"}, "Invalid z_step_um: '0.5'"),
    ({"z_planes": 0}, "Invalid z_planes: 0"),
    ({"z_planes": 2.5}, "Invalid z_planes: 2.5"),
])
def test_invalid_z_values_are_refused(z, fragment):
    checked = validate_record(_record_with(**z))
    assert not checked.ok
    assert any(fragment in issue for issue in checked.issues), checked.issues


# ── build_record's agreement rule ───────────────────────────────────────────
def _tiles(*sources):
    return {("A01", f"f{i}", "0h"): s for i, s in enumerate(sources)}


def _src(step, planes):
    return TileSource(None, (0.65, 0.65), (8, 8), step, planes)


def test_build_record_agrees_z_like_pixel_size():
    meta = build_record("s", _tiles(_src(0.5, 11), _src(0.5, 11), _src(0.5, 11)))["timepoints"]["0h"]
    assert (meta["z_step_um"], meta["z_planes"]) == (0.5, 11)
    meta = build_record("s", _tiles(_src(0.5, 11), _src(0.5, 11), _src(0.6, 11)))["timepoints"]["0h"]
    assert (meta["z_step_um"], meta["z_planes"]) == (None, 11)
    meta = build_record("s", _tiles(_src(0.5, 11), _src(0.5, 11), _src(None, 11)))["timepoints"]["0h"]
    assert (meta["z_step_um"], meta["z_planes"]) == (None, 11)


def test_a_ragged_depth_is_recorded_as_unknown_not_as_one_tile_s_depth():
    meta = build_record("s", _tiles(_src(0.5, 11), _src(0.5, 11), _src(0.5, 9)))["timepoints"]["0h"]
    assert meta["z_planes"] is None
    assert meta["z_step_um"] == 0.5


def test_a_source_that_states_no_z_builds_with_three_fields():
    meta = build_record("s", _tiles(TileSource(None, None, None)))["timepoints"]["0h"]
    assert (meta["z_step_um"], meta["z_planes"]) == (None, None)


# ── CZI ─────────────────────────────────────────────────────────────────────
def _scaling_xml(z: str | None) -> str:
    items = ('<Distance Id="X"><Value>1.6e-7</Value></Distance>'
             '<Distance Id="Y"><Value>1.6e-7</Value></Distance>')
    if z is not None:
        items += f'<Distance Id="Z"><Value>{z}</Value></Distance>'
    return f"<ImageDocument><Metadata><Scaling><Items>{items}</Items></Scaling></Metadata></ImageDocument>"


def test_czi_reads_the_z_distance(tmp_path):
    tile = [Tile(np.zeros((3, 4), "uint16"))]
    layout = read_czi_layout(write_czi(tmp_path / "z.czi", tile, xml=_scaling_xml("5e-7")))
    assert layout.z_step_um == pytest.approx(0.5, rel=1e-12)
    assert layout.pixel_size_um == pytest.approx({"x": 0.16, "y": 0.16}, rel=1e-12)
    bare = read_czi_layout(write_czi(tmp_path / "noz.czi", tile, xml=_scaling_xml(None)))
    assert bare.z_step_um is None


def test_a_czi_z_step_survives_the_scan_cache_round_trip(tmp_path):
    from pipeline import scan_cache
    from pipeline.czi_read import _PlateMetadata

    layout = read_czi_layout(write_czi(tmp_path / "z.czi", [Tile(np.zeros((3, 4), "uint16"))],
                                       xml=_scaling_xml("5e-7")))
    assert scan_cache._decode(scan_cache._encode(layout)).z_step_um == pytest.approx(0.5)
    assert scan_cache._decode(scan_cache._encode(_PlateMetadata(z_step_um=0.35))).z_step_um == 0.35


def _czi_stack_source(tmp_path, depths_by_channel, z):
    xml = plate_metadata_xml(scene_wells={0: "A01"}, channels=["c0", "c1"][:len(depths_by_channel)])
    xml = xml.replace("</Metadata>", _scaling_xml(z).split("<Metadata>")[1].split("</Metadata>")[0] + "</Metadata>")
    tiles = [Tile(np.full((3, 4), 10 * c + k, "uint16"), c=c, z=k)
             for c, depth in enumerate(depths_by_channel) for k in range(depth)]
    return write_czi(tmp_path / "stack.czi", tiles, xml=xml)


def test_the_written_czi_record_carries_z(tmp_path):
    source = _czi_stack_source(tmp_path, [3], "5e-7")
    explode_czi(source, tmp_path / "out" / "in", workers=1)
    meta = next(iter(read_record_file(tmp_path / "out" / "in" / "acquisition.json")["timepoints"].values()))
    assert (meta["z_step_um"], meta["z_planes"]) == (pytest.approx(0.5), 3)


def test_a_czi_with_channels_of_different_depth_records_the_deepest(tmp_path):
    source = _czi_stack_source(tmp_path, [3, 2], "5e-7")
    explode_czi(source, tmp_path / "out" / "in", workers=1)
    meta = next(iter(read_record_file(tmp_path / "out" / "in" / "acquisition.json")["timepoints"].values()))
    assert meta["z_planes"] == 3
    assert meta["z_planes_by_channel"] == {"c0": 3, "c1": 2}
    assert meta["z_step_um"] == pytest.approx(0.5)


# ── ND2 ─────────────────────────────────────────────────────────────────────
def _nd2_handle(*, z_flag, z_value, loop_step, xy_flag=True):
    loops = []
    if loop_step is not None:
        loops.append(SimpleNamespace(type="ZStackLoop", parameters=SimpleNamespace(stepUm=loop_step)))
    volume = SimpleNamespace(axesCalibrated=(xy_flag, xy_flag, z_flag), axesCalibration=(0.65, 0.65, z_value))
    return SimpleNamespace(experiment=loops, metadata=SimpleNamespace(channels=[SimpleNamespace(volume=volume)]))


def _stage_calibration(monkeypatch, handle):
    from pipeline import nd2_read

    monkeypatch.setattr(nd2_read, "_open", lambda path: contextlib.nullcontext(handle))
    return nd2_read.read_stage_calibration("x.nd2")


def test_nd2_uses_the_z_calibration_only_when_flagged(monkeypatch):
    # Flagged: the calibration wins over a different loop step.
    assert _stage_calibration(monkeypatch, _nd2_handle(z_flag=True, z_value=0.3, loop_step=0.4))[2] == 0.3
    # aryeh/multipoint.nd2: Z flag false, placeholder 1.0, loop step 0.5 -> the loop step, never 1.0.
    assert _stage_calibration(monkeypatch, _nd2_handle(z_flag=False, z_value=1.0, loop_step=0.5))[2] == 0.5
    # Neither: the placeholder is not recorded.
    assert _stage_calibration(monkeypatch, _nd2_handle(z_flag=False, z_value=1.0, loop_step=None))[2] is None


def test_nd2_z_step_does_not_need_the_xy_calibration(monkeypatch):
    stages, pixel, z = _stage_calibration(
        monkeypatch, _nd2_handle(z_flag=True, z_value=0.3, loop_step=None, xy_flag=False))
    assert (pixel, z) == (None, 0.3)


def test_the_written_nd2_record_carries_the_plane_count(tmp_path):
    pytest.importorskip("nd2")
    from pipeline.nd2_explode import explode_nd2
    from tests._nd2_fixture import write_nd2

    src = write_nd2(tmp_path / "plate.nd2", n_pos=2, n_t=1, n_z=3, loop_order="PTZ")
    explode_nd2(src, tmp_path / "in", well_source="grid", grid_rows=1, grid_cols=2, fovs_per_well=1,
                experiment="exp")
    meta = next(iter(read_record_file(tmp_path / "in" / "acquisition.json")["timepoints"].values()))
    assert meta["z_planes"] == 3
    # The fixture's Z loop steps 1.0 and the file flags no Z calibration: the record carries the loop's step.
    assert meta["z_step_um"] == 1.0


# ── OME ─────────────────────────────────────────────────────────────────────
def _ome(pixels_attrs: str) -> str:
    return ('<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Image ID="Image:0">'
            f'<Pixels ID="Pixels:0" DimensionOrder="XYZCT" Type="uint16" SizeX="8" SizeY="8" SizeZ="7" '
            f'SizeC="1" SizeT="1" {pixels_attrs}/></Image></OME>')


def test_ome_reads_physical_size_z_with_its_unit():
    source = tile_source(ome_tile_sources(_ome('PhysicalSizeZ="500" PhysicalSizeZUnit="nm"')), 0, 0)
    assert (source.z_step_um, source.z_planes) == (0.5, 7)
    source = tile_source(ome_tile_sources(_ome('PhysicalSizeZ="0.5"')), 0, 0)
    assert source.z_step_um == 0.5                      # OME's default unit is µm


def test_ome_without_physical_size_z_states_none():
    source = tile_source(ome_tile_sources(_ome("")), 0, 0)
    assert (source.z_step_um, source.z_planes) == (None, 7)


def test_ome_with_an_unusable_z_size_states_none():
    for bad in ('PhysicalSizeZ="0"', 'PhysicalSizeZ="-1"', 'PhysicalSizeZ="x"'):
        assert tile_source(ome_tile_sources(_ome(bad)), 0, 0).z_step_um is None, bad


def test_the_written_ome_record_carries_z(tmp_path):
    tifffile = pytest.importorskip("tifffile")
    from pipeline.ome_explode import explode_ome_tiff

    path = tmp_path / "plate.ome.tif"
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        for pos in range(2):
            tw.write(np.full((2, 3, 6, 8), pos + 1, np.uint16),
                     metadata={"axes": "TZYX", "PhysicalSizeX": 0.65, "PhysicalSizeY": 0.65,
                               "PhysicalSizeZ": 0.4, "PhysicalSizeZUnit": "µm"})
    explode_ome_tiff(path, tmp_path / "in", grid_rows=1, grid_cols=2, fovs_per_well=1, experiment="exp")
    meta = next(iter(read_record_file(tmp_path / "in" / "acquisition.json")["timepoints"].values()))
    assert (meta["z_step_um"], meta["z_planes"]) == (pytest.approx(0.4), 3)
