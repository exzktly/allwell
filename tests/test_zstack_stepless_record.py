"""A source that states no Z step records the same reason whether or not planes were cut (tracker row I15).

Every case converts the same stepless source twice, uncut and strided, through the converter's real record builder
(``pipeline.converter_record.build_record`` for OME, ``record_plane_cut`` for the CZI record), because the defect was a
difference between the two paths: the cut path wrote ``z_step_reason`` and the uncut path wrote ``None``.
"""

from __future__ import annotations

import numpy as np
import pytest

from pipeline.converter_record import TileSource, build_record
from tests.test_zstack_plane_plan import _ome_record, _record_meta
from util.acquisition_record import validate_record

NO_STEP = "the source states no Z step"


def _meta(kept, *, step=None, z_import="kept"):
    tile = TileSource(None, (0.65, 0.65), (8, 8), step, 6, z_import, kept)
    record = build_record("s", {("A01", "f0", "0h"): tile})
    assert validate_record(record).ok
    return record["timepoints"]["0h"]


def test_an_uncut_and_a_strided_stepless_source_give_the_same_reason():
    uncut, strided = _meta(None), _meta((0, 2, 4))
    assert uncut["z_step_um"] is None and uncut["z_step_acquired_um"] is None
    assert strided["z_step_um"] is None and strided["z_step_acquired_um"] is None
    assert uncut["z_step_reason"] == NO_STEP
    assert strided["z_step_reason"] == NO_STEP


def test_a_stepless_projection_states_no_step_reason_either_way():
    # A projected stack stores one plane, so no step is owed; neither path invents one.
    assert _meta(None, z_import="max_projection")["z_step_reason"] is None
    assert _meta((0, 2, 4), z_import="max_projection")["z_step_reason"] is None


def test_a_flat_source_records_no_reason():
    meta = _meta(None, z_import=None)
    assert meta["z_step_um"] is None and meta["z_step_reason"] is None


def test_a_source_with_a_step_records_no_reason_cut_or_not():
    uncut, strided = _meta(None, step=0.3), _meta((0, 2, 4), step=0.3)
    assert (uncut["z_step_um"], uncut["z_step_reason"]) == (pytest.approx(0.3), None)
    assert (strided["z_step_um"], strided["z_step_reason"]) == (pytest.approx(0.6), None)


def test_an_uneven_pick_keeps_its_own_reason():
    meta = _meta((0, 1, 4), step=0.3)
    assert meta["z_step_um"] is None
    assert meta["z_step_reason"] == "the kept planes are not evenly spaced (planes 1, 2, 5)"


def test_ome_uncut_and_strided_stepless_conversions_agree(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    uncut, _ = _ome_record(tmp_path / "a", monkeypatch, (5, 5), step=None)
    strided, _ = _ome_record(tmp_path / "b", monkeypatch, (5, 5), step=None, z_plane_stride=2)
    assert uncut["z_plane_indices_kept"] is None and strided["z_plane_indices_kept"] == [0, 2, 4]
    assert uncut["z_step_um"] is None and strided["z_step_um"] is None
    assert uncut["z_step_reason"] == NO_STEP
    assert strided["z_step_reason"] == NO_STEP


def test_ome_with_a_step_records_no_reason_uncut(tmp_path, monkeypatch):
    uncut, _ = _ome_record(tmp_path, monkeypatch, (5, 5), step=0.3)
    assert uncut["z_step_um"] == pytest.approx(0.3) and uncut["z_step_reason"] is None


def _czi_stepless(tmp_path, **kw):
    from pipeline.czi_explode import explode_czi
    from tests._czi_fixture import Tile, plate_metadata_xml, write_czi

    xml = plate_metadata_xml(scene_wells={0: "A01"}, channels=["GFP"])
    tiles = [Tile(np.full((3, 4), k, "uint16"), c=0, z=k) for k in range(4)]
    src = write_czi(tmp_path / "stepless.czi", tiles, xml=xml)
    explode_czi(src, tmp_path / "out" / "in", workers=1, **kw)
    return _record_meta(tmp_path / "out" / "in")


def test_czi_uncut_and_strided_stepless_conversions_agree(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    uncut = _czi_stepless(tmp_path / "a")
    strided = _czi_stepless(tmp_path / "b", z_plane_stride=2)
    assert uncut["z_import"] == strided["z_import"] == "kept"
    assert uncut["z_plane_indices_kept"] is None and strided["z_plane_indices_kept"] == [0, 2]
    assert uncut["z_step_um"] is None and strided["z_step_um"] is None
    assert uncut["z_step_reason"] == NO_STEP
    assert strided["z_step_reason"] == NO_STEP
