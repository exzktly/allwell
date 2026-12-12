"""The dataset records what the conversion did to Z (tracker row I5).

Every fixture is built so the right and the wrong answer differ: a stacked source is converted once kept and
once projected (a record that says ``None`` for the projected one cannot be told from a 2-D plate), a depth is
chosen that is neither the timepoint nor the channel count, and two timepoints disagree about the step.
"""

from __future__ import annotations

import json
import zipfile

import numpy as np
import pytest

from datasets.core import convert_marker as marker
from pipeline.converter_record import TileSource, build_record
from pipeline.czi_explode import explode_czi
from tests._czi_fixture import Tile, plate_metadata_xml, write_czi
from tests.test_zstack_acquisition_record import _czi_stack_source
from util.acquisition_record import (
    dataset_z, new_record, new_timepoint, read_record_file, validate_record, write_record_file,
)


def _record(**z) -> dict:
    record = new_record(source_files=["a.czi"])
    meta = new_timepoint()
    meta.update(z)
    record["timepoints"]["0h"] = meta
    record["tiles"].append({"well": "A01", "field": "f0", "timepoint": "0h", "mosaic_xy_px": None,
                            "stage_xy_um": None, "source_file": "a.czi"})
    return record


# ── the record itself ───────────────────────────────────────────────────────
def test_new_keys_validate_and_round_trip(tmp_path):
    record = _record(z_import="kept", z_planes=11, z_step_um=0.5, z_plane_indices_kept=None,
                     z_step_acquired_um=0.5, z_planes_by_channel={"GFP": 11, "BF": 1})
    assert validate_record(record).ok
    path = tmp_path / "in" / "acquisition.json"
    write_record_file(path, record)
    assert read_record_file(path)["timepoints"]["0h"] == record["timepoints"]["0h"]
    kept = _record(z_import="max_projection", z_planes=11, z_step_um=None, z_step_reason="uneven spacing",
                   z_plane_indices_kept=[0, 2, 7])
    assert validate_record(kept).ok


@pytest.mark.parametrize("z, text", [
    ({"z_import": "kept "}, "Invalid z_import: 'kept '"),
    ({"z_plane_indices_kept": [0, 0, 2], "z_planes": 11}, "Invalid z_plane_indices_kept: [0, 0, 2]"),
    ({"z_plane_indices_kept": [0, 11], "z_planes": 11}, "Invalid z_plane_indices_kept: [0, 11]"),
    ({"z_plane_indices_kept": [-1, 2]}, "Invalid z_plane_indices_kept: [-1, 2]"),
    ({"z_step_reason": "uneven", "z_step_um": 0.5}, "z_step_reason is set beside a z_step_um number"),
    ({"z_step_reason": "  "}, "Invalid z_step_reason: '  '"),
    ({"z_step_acquired_um": 0}, "Invalid z_step_acquired_um: 0"),
    ({"z_planes_by_channel": {"GFP": 0}}, "Invalid z_planes_by_channel"),
])
def test_bad_values_are_refused(z, text):
    issues = validate_record(_record(**z)).issues
    assert len(issues) == 1 and text in issues[0], issues


def test_an_old_record_reads_as_no_z():
    record = _record()
    for key in ("z_import", "z_plane_indices_kept", "z_step_reason", "z_step_acquired_um"):
        del record["timepoints"]["0h"][key]
    assert validate_record(record).ok
    assert dataset_z(record) == {"z_import": None, "z_planes": None, "z_step_um": None, "kept": None,
                                 "kept_differs": False, "z_planes_by_channel": None, "kept_depth": None,
                                 "agreed": True}
    assert dataset_z(new_record())["z_import"] is None and dataset_z(None)["agreed"] is True


def test_disagreeing_timepoints_read_as_not_agreed():
    record = _record(z_import="kept", z_planes=11, z_step_um=0.5)
    record["timepoints"]["1h"] = {**record["timepoints"]["0h"], "z_step_um": 1.0}
    z = dataset_z(record)
    assert (z["z_step_um"], z["agreed"]) == (None, False)
    assert (z["z_import"], z["z_planes"]) == ("kept", 11)


def test_build_record_states_the_choice_for_a_projection_too():
    for choice in ("kept", "max_projection", None):
        tiles = {("A01", "f0", "0h"): TileSource(None, (0.65, 0.65), (8, 8), 0.5, 11, choice)}
        meta = build_record("s", tiles)["timepoints"]["0h"]
        assert meta["z_import"] == choice, f"record says z_import={meta['z_import']!r} for {choice!r}"
        assert meta["z_step_acquired_um"] == 0.5


# ── the converters ──────────────────────────────────────────────────────────
def _nd2_zimport(tmp_path, choice):
    pytest.importorskip("nd2")
    from pipeline.nd2_explode import explode_nd2
    from tests._nd2_fixture import write_nd2

    src = write_nd2(tmp_path / f"{choice}.nd2", n_pos=2, n_t=1, n_z=3, loop_order="PTZ")
    out = tmp_path / f"out_{choice}"
    explode_nd2(src, out, well_source="grid", grid_rows=1, grid_cols=1, fovs_per_well=2, experiment="E",
                z_import=choice)
    return dataset_z(read_record_file(out / "acquisition.json"))


def _ome_zimport(tmp_path, choice):
    pytest.importorskip("tifffile")
    from pipeline.ome_explode import explode_ome_tiff
    from tests.test_zstack_ome_convert import _write_multi

    src = _write_multi(tmp_path / f"{choice}.ome.tif", depths=(3, 3))
    out = tmp_path / f"out_{choice}"
    explode_ome_tiff(src, out, grid_rows=1, grid_cols=1, fovs_per_well=2, experiment="E", z_import=choice)
    return dataset_z(read_record_file(out / "acquisition.json"))


@pytest.mark.parametrize("converter", [_nd2_zimport, _ome_zimport], ids=["nd2", "ome"])
@pytest.mark.parametrize("choice", ["kept", "max_projection"])
def test_nd2_and_ome_records_state_the_choice(tmp_path, converter, choice):
    z = converter(tmp_path, choice)
    assert (z["z_import"], z["z_planes"]) == (choice, 3), (
        f"record says z_import={z['z_import']!r} for a {choice} stack of 3 planes")


def test_a_flat_source_records_no_z_whatever_was_asked(tmp_path):
    pytest.importorskip("nd2")
    from pipeline.nd2_explode import explode_nd2
    from tests._nd2_fixture import write_nd2

    src = write_nd2(tmp_path / "flat.nd2", n_pos=2, n_t=1, n_z=1, loop_order="PTZ")
    explode_nd2(src, tmp_path / "out", well_source="grid", grid_rows=1, grid_cols=1, fovs_per_well=2,
                experiment="E", z_import="max_projection")
    assert dataset_z(read_record_file(tmp_path / "out" / "acquisition.json"))["z_import"] is None


def test_czi_record_states_per_channel_depth(tmp_path):
    for choice in ("kept", "max_projection"):
        source = _czi_stack_source(tmp_path, [4, 1], "5e-7")
        out = tmp_path / f"out_{choice}"
        explode_czi(source, out / "in", workers=1, z_import=choice)
        meta = next(iter(read_record_file(out / "in" / "acquisition.json")["timepoints"].values()))
        assert meta["z_planes"] == 4
        assert meta["z_planes_by_channel"] == {"c0": 4, "c1": 1}
        assert meta["z_import"] == choice
        assert meta["z_step_acquired_um"] == pytest.approx(0.5)


def test_a_projected_split_set_of_different_depth_still_says_it_was_projected(tmp_path):
    from datasets.czi_import import apply
    from datasets.czi_import.czi_import_compute import ConversionParams
    from tests._czi_fixture import plate_tiles

    folder = tmp_path / "set"
    folder.mkdir()
    for name, well, depth in (("a_A01.czi", "A01", 4), ("b_A02.czi", "A02", 3)):
        write_czi(folder / name, plate_tiles(wells=1, fovs=1, timepoints=1, channels=1, z=depth),
                  xml=plate_metadata_xml(scene_wells={0: well}, channels=["GFP"]))
    for choice in ("max_projection", "kept"):
        dest = tmp_path / choice
        try:
            apply.convert(folder, dest, ConversionParams(experiment="E", z_import=choice), log=lambda _m: None)
        except ValueError:
            assert choice == "kept"          # differing depths cannot be kept and joined
            continue
        z = dataset_z(read_record_file(dest / "in" / "acquisition.json"))
        assert (z["z_import"], z["z_planes"]) == ("max_projection", None), (
            f"record says z_import={z['z_import']!r} for a projected set of 4- and 3-plane files")


def test_dataset_z_reports_per_channel_depth(tmp_path):
    source = _czi_stack_source(tmp_path, [4, 1], "5e-7")
    explode_czi(source, tmp_path / "in", workers=1)
    z = dataset_z(read_record_file(tmp_path / "in" / "acquisition.json"))
    assert z["z_planes_by_channel"] == {"c0": 4, "c1": 1} and z["z_planes"] == 4
    assert dataset_z(_record(z_planes=3))["z_planes_by_channel"] is None
    record = _record(z_planes_by_channel={"GFP": 3, "BF": 1})
    record["timepoints"]["1h"] = {**record["timepoints"]["0h"], "z_planes_by_channel": {"GFP": 4, "BF": 1}}
    z = dataset_z(record)
    assert (z["z_planes_by_channel"], z["agreed"]) == (None, False)


def test_a_czi_of_equal_depths_has_no_per_channel_entry(tmp_path):
    source = _czi_stack_source(tmp_path, [3, 3], "5e-7")
    explode_czi(source, tmp_path / "in", workers=1)
    meta = next(iter(read_record_file(tmp_path / "in" / "acquisition.json")["timepoints"].values()))
    assert "z_planes_by_channel" not in meta and (meta["z_planes"], meta["z_import"]) == (3, "kept")


# ── the done marker ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("written, expected", [
    ({"z_import": "kept"}, "kept"), ({"z_import": "max_projection"}, "max_projection"),
    ({"experiment": "E"}, None), ({"z_import": "bogus"}, None),
])
def test_z_import_of_reads_the_done_marker(tmp_path, written, expected):
    marker.write_done_marker(tmp_path, written)
    assert marker.z_import_of(tmp_path) == expected


def test_a_projected_conversion_reads_none_from_its_done_marker_like_a_flat_one(tmp_path):
    """``OMITTED_AT`` drops ``max_projection`` from the signature, so the marker cannot tell it from a 2-D plate."""
    from types import SimpleNamespace

    params = SimpleNamespace(z_import="max_projection", experiment="E")
    marker.write_done_marker(tmp_path, marker.mapping_signature(tmp_path, params, ("z_import", "experiment")))
    assert "z_import" not in marker.read_done_marker(tmp_path)
    assert marker.z_import_of(tmp_path) is None


def test_z_import_of_a_folder_with_no_marker_is_none(tmp_path):
    assert marker.z_import_of(tmp_path) is None


# ── the gap record's header (reproduced from a CZI with one unreadable plane) ─
def _first_line(dest) -> str:
    return (dest / marker.GAP_RECORD).read_text(encoding="utf-8").splitlines()[0]


def test_the_gap_header_says_unreadable_when_every_skipped_image_was_unreadable(tmp_path):
    marker.write_gap_record(tmp_path, {"A01": 1}, unreadable={"A01": 1})
    assert _first_line(tmp_path) == "Some images could not be read from the source and were skipped."
    assert marker.read_gap_record(tmp_path) == {"A01": 1}
    assert marker.read_gap_unreadable(tmp_path) == {"A01": 1}


def test_the_gap_header_says_both_in_a_mixed_conversion_and_missing_when_none_was_unreadable(tmp_path):
    marker.write_gap_record(tmp_path, {"A01": 3, "A02": 2}, unreadable={"A01": 1})
    assert _first_line(tmp_path) == ("Some images were missing from the source and some could not be read; "
                                     "all were skipped.")
    assert marker.read_gap_record(tmp_path) == {"A01": 3, "A02": 2}
    marker.write_gap_record(tmp_path, {"A01": 3})
    assert _first_line(tmp_path) == "Some images were missing from the source and were skipped."


def test_a_top_up_keeps_the_earlier_wells_unreadable_counts_in_the_header(tmp_path):
    marker.write_gap_record(tmp_path, {"A01": 1}, unreadable={"A01": 1})
    marker.write_gap_record(tmp_path, {"B01": 2}, ["B01"])          # a later run: B01 simply had no plane
    assert _first_line(tmp_path).startswith("Some images were missing from the source and some could not")
    assert marker.read_gap_unreadable(tmp_path) == {"A01": 1}
    marker.write_gap_record(tmp_path, {}, ["B01"])                  # B01 now whole: only the unreadable remain
    assert _first_line(tmp_path) == "Some images could not be read from the source and were skipped."


def test_a_real_czi_conversion_with_only_an_unreadable_plane_writes_the_true_header(tmp_path):
    from datasets.czi_import import apply
    from datasets.czi_import.czi_import_compute import ConversionParams

    tiles = [Tile(pixels=np.full((8, 8) if z != 1 else (6, 8), z + 1, dtype="uint16"), z=z) for z in range(3)]
    tiles += [Tile(pixels=np.full((8, 8), 9, dtype="uint16"), z=z, c=1) for z in range(3)]
    src = write_czi(tmp_path / "P.czi", tiles,
                    xml=plate_metadata_xml(scene_wells={0: "A01"}, channels=["GFP", "BF"]))
    dest = tmp_path / "dest"
    apply.convert(src, dest, ConversionParams(experiment="E"), log=lambda _m: None)
    assert _first_line(dest) == "Some images could not be read from the source and were skipped."
    with zipfile.ZipFile(dest / "in" / "A01.zip") as zf:
        assert zf.namelist() == ["E_BF_A01_f0_0h.tif"]
    assert json.loads((dest / marker.DONE_MARKER).read_text())["z_import"] == "kept"
    assert marker.z_import_of(dest) == "kept"
