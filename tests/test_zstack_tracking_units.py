"""A whole-volume run stores each cell's Z position and the tables' distances are in micrometres (row K5).

What is stored and what is derived: the links file holds ``z_index`` (a cell's Z centroid in **original** plane indices) and
only pixels and planes; ``step_um``, ``path_um``, ``net_um``, ``mean_step_um`` and ``msd_um2`` are made on read from the
record's ``um_per_px`` and ``um_per_plane_index``, in 3-D when both are known and in XY when the Z step is not. The numbers
below are chosen so that each wrong formula gives another number.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pipeline import track_tables as tt
from pipeline import tracking as trk
from tests import _track_well_fixture as wf
from tests.fixtures import tracked_dataset as fixture
from util.acquisition_record import (
    dataset_pixel_size_um, new_record, new_timepoint, record_plane_cut, square_pixel_size_um, um_per_plane_index,
    write_record_file,
)

ZERO_FILLED_SENTENCE = "3-D distances need the Z step, which is not recorded."


# --- the record the step reads --------------------------------------------------------------------------------


def _record(tokens=wf.WELL_TIMEPOINTS, *, pixel=0.5, acquired=2.0, kept=None, planes=None) -> dict:
    """An acquisition record as the importers write a kept stack: *acquired* is the source's own spacing between adjacent
    planes, ``z_step_um`` the effective step ``record_plane_cut`` makes of it for the planes *kept*."""
    payload = new_record()
    for token in tokens:
        stamp = new_timepoint()
        if pixel is not None:
            stamp["pixel_size_um"] = {"x": float(pixel), "y": float(pixel)}
        stamp["z_import"] = "kept"
        stamp["z_planes"] = planes if planes is not None else (kept[-1] + 1 if kept else 5)
        stamp["z_step_um"] = acquired
        stamp["z_step_acquired_um"] = acquired
        record_plane_cut(stamp, None if kept is None else list(kept), z_import="kept")
        payload["timepoints"][token] = stamp
        for fov in wf.FIELD_TIMEPOINTS:
            payload["tiles"].append(
                {"well": wf.WELL, "field": fov, "timepoint": token, "mosaic_xy_px": None, "stage_xy_um": None}
            )
    return payload


def _write_record(folder: Path, payload: dict) -> None:
    write_record_file(folder / "acquisition.json", payload)


def _run(tmp_path, monkeypatch, record=None, *, name="well", z_handling="volume", **build):
    """Track a well built by ``_track_well_fixture`` through ``main``; returns ``(linker, tracks_dir, record_json)``."""
    linker = wf.install_stubs(monkeypatch)
    folder = tmp_path / name
    in_zip, out_zip = wf.build_well(folder, **build)
    if record is not None:
        _write_record(folder, record)
    tracks = tmp_path / f"{name}_tracks"
    extra = ["--z_handling", z_handling] if z_handling else []
    assert trk.main(wf.argv(in_zip, out_zip, tracks, *extra)) == 0
    return linker, tracks, json.loads(tt.record_path(tracks, wf.WELL).read_text())


# --- the stored Z position -----------------------------------------------------------------------------------


def _two_frame_stacks(indices, boxes):
    """``(T=2, Z, 20, 20)`` labels holding object *k* (id k + 1) on the stack planes of ``boxes[k]`` (a slice)."""
    labels = np.zeros((2, len(indices), 20, 20), dtype=np.int32)
    for k, planes in enumerate(boxes):
        labels[:, planes, 2 + 6 * k : 4 + 6 * k, 2:4] = k + 1
    return trk.FieldStacks(
        fov="1", timepoints=("T1", "T2"), labels=labels, images=(labels > 0).astype(np.uint16) * 100,
        shape_px=(20, 20), plane_indices=(None, None), z_planes=indices[-1] + 1, z_plane_indices=tuple(indices),
    )


def _track_with_no_linking(monkeypatch, stacks):
    monkeypatch.setattr(trk, "_link_runs", lambda *a, **k: (trk._empty_edges(), 0))
    return trk.track_field(stacks, tuple(stacks.timepoints), mode="greedy", model="ctc", drift_correction=False)


def test_z_index_is_in_original_plane_indices(monkeypatch):
    """Planes (0, 2, 4), an object on stack position 1 only: its plane is original index 2. Another object on positions 0 to 2
    is at (0 + 2 + 4) / 3 = 2.0 too, so a second one on positions 1 and 2 (3.0) tells the means apart from the centre."""
    stacks = _two_frame_stacks((0, 2, 4), [slice(1, 2), slice(0, 3), slice(1, 3)])
    links, entry = _track_with_no_linking(monkeypatch, stacks)
    at = links[links["timepoint"] == "T1"].set_index("nucleus_id")
    assert at["z_index"].tolist() == [2.0, 2.0, 3.0]            # the stack position of object 1 is 1, its index 2
    assert at["z_index"].tolist() != [1.0, 1.0, 1.5]            # the label stack's own axis, which is the wrong answer
    assert entry["shape_vox"] == [3, 20, 20]


def test_on_an_uneven_cut_the_stored_z_index_is_the_mean_of_the_voxels_indices(monkeypatch):
    """Kept planes (1, 2, 5), an object evenly on all three: 8/3 = 2.667 (stored to three decimals), where np.interp of the mean
    position 1.0 would give 2.0, and the object on stack position 2 alone is at 5.0."""
    stacks = _two_frame_stacks((1, 2, 5), [slice(0, 3), slice(2, 3)])
    links, _entry = _track_with_no_linking(monkeypatch, stacks)
    assert links["z_index"].tolist() == [2.667, 5.0, 2.667, 5.0]
    assert tt.z_index_from_stack_position([0, 1, 2], (1, 2, 5)) == pytest.approx(8 / 3)
    assert tt.z_index_from_stack_position(2, (1, 2, 5)) == 5.0


def test_the_shared_helper_and_the_step_say_one_z(monkeypatch):
    """Review's editor maps a created row's voxels with ``z_index_from_stack_position``; the step's number must be that."""
    stacks = _two_frame_stacks((1, 2, 5), [slice(0, 1), slice(0, 3)])
    stacks.labels[:, 0, 2:4, 2:4] = 1                       # object 1 has 4 voxels on position 0 ...
    stacks.labels[:, 2, 2:6, 2:4] = 1                       # ... and 8 on position 2: (4 x 1 + 8 x 5) / 12
    links, _entry = _track_with_no_linking(monkeypatch, stacks)
    voxels = np.nonzero(stacks.labels[0] == 1)[0]
    assert tt.z_index_from_stack_position(voxels, (1, 2, 5)) == pytest.approx(44 / 12)
    assert links[(links["timepoint"] == "T1") & (links["nucleus_id"] == 1)]["z_index"].iloc[0] == pytest.approx(44 / 12, abs=5e-4)


def test_a_2d_field_stores_no_z_index_and_no_voxel_shape(monkeypatch):
    stacks = trk.FieldStacks(
        fov="1", timepoints=("T1", "T2"), labels=np.pad(np.ones((2, 4, 4), np.int32), ((0, 0), (2, 2), (2, 2))),
        images=np.ones((2, 8, 8), np.uint16), shape_px=(8, 8), plane_indices=(None, None),
    )
    links, entry = _track_with_no_linking(monkeypatch, stacks)
    assert "z_index" not in links.columns and entry["shape_vox"] is None


# --- what a 2-D run writes is what it wrote before ----------------------------------------------------------------

#: SHA-256 of the decompressed links and tracks files of ``build_tracked_dataset(dest)`` written by the tree before this row
#: (``origin/zstack/pr-next`` at 972bc0e93): A01 and B01 are the same script, A02 is ten copies of it.
GOLDEN_2D = {
    ("A01", "links"): "6ddf8a8c5e1be369b3968c4fecaaa2caa6b0f8de3a88738339a0c45a8f9912f7",
    ("A01", "tracks"): "71eef9219783efa794253a280e92b46f8b8e3ca81abc24a842aa0bf8378ebcc2",
    ("A02", "links"): "9d4c902b10c7bb3db9f87f83ef5b60eb95fae6f7ea66b85577ebaa913d423bab",
    ("A02", "tracks"): "3f943756267de8a1a07db1be1f34879fe704e605cb5cf015cfaebd540d09a495",
    ("B01", "links"): "6ddf8a8c5e1be369b3968c4fecaaa2caa6b0f8de3a88738339a0c45a8f9912f7",
    ("B01", "tracks"): "71eef9219783efa794253a280e92b46f8b8e3ca81abc24a842aa0bf8378ebcc2",
}


def test_a_2d_run_writes_the_links_file_unchanged(tmp_path):
    ds = fixture.build_tracked_dataset(tmp_path / "ds")
    found = {}
    for (well, kind) in GOLDEN_2D:
        path = (tt.links_path if kind == "links" else tt.tracks_path)(ds.out_dir / tt.TRACKS_DIR, well)
        found[(well, kind)] = hashlib.sha256(gzip.decompress(path.read_bytes())).hexdigest()
    assert found == GOLDEN_2D
    header = gzip.decompress(tt.links_path(ds.out_dir / tt.TRACKS_DIR, "A01").read_bytes()).decode().splitlines()[0]
    assert header.split(",") == list(tt.LINK_COLUMNS)


def test_the_step_writes_a_2d_well_with_no_z_index_and_no_micrometre_column(tmp_path, monkeypatch):
    _linker, tracks, record = _run(tmp_path, monkeypatch, _record(), z_handling=None)
    links = tt.read_links(tt.links_path(tracks, wf.WELL))
    assert list(links.columns) == list(tt.LINK_COLUMNS)
    assert list(tt.read_table(tt.tracks_path(tracks, wf.WELL)).columns) == list(tt.TRACK_COLUMNS)
    assert "z_index" not in record["columns"]["links"]
    parameters = record["parameters"]
    assert (parameters["um_per_px"], parameters["um_per_plane_index"], parameters["distances_3d_reason"]) == (0.5, None, None)
    assert {e["shape_vox"] for e in record["fields"].values()} == {None}


# --- reading a links file ------------------------------------------------------------------------------------------


def test_an_older_links_file_without_z_index_still_reads(tmp_path):
    ds = fixture.build_tracked_dataset(tmp_path / "ds", wells=("A01",), copies={}, depth=5, plane_indices=(0, 2, 4, 6, 8),
                                       z_step_um=1.0)
    path = tt.links_path(ds.out_dir / tt.TRACKS_DIR, "A01")
    with_z = tt.read_links(path)
    assert with_z["z_index"].dtype == "float64" and list(with_z.columns).index("z_index") == 3 + 4
    frame = pd.read_csv(gzip.open(path), dtype=str, keep_default_na=False).drop(columns=["z_index"])
    older = tmp_path / "older.csv.gz"
    older.write_bytes(gzip.compress(frame.to_csv(index=False, lineterminator="\n").encode()))
    back = tt.read_links(older)
    assert list(back.columns) == list(tt.LINK_COLUMNS)
    pd.testing.assert_frame_equal(back, with_z.drop(columns=["z_index"]))


def test_z_index_is_never_required(tmp_path):
    ds = fixture.build_tracked_dataset(tmp_path / "ds", wells=("A01",), copies={})
    links = tt.read_links(tt.links_path(ds.out_dir / tt.TRACKS_DIR, "A01"))
    assert "z_index" not in links.columns
    assert "z_index" not in tt.derive_track_columns(links, list(ds.timepoints)).columns


def test_a_volume_run_s_record_describes_z_index_and_a_2d_run_s_does_not():
    two, three = tt.describe_columns(), tt.describe_columns(volume=True)
    assert "z_index" not in two["links"] and list(three["links"]) == tt.link_columns(volume=True)
    entry = three["links"]["z_index"]
    assert entry["kind"] == "stored" and entry["unit"] == "plane" and "original plane indices" in entry["meaning"]
    assert tt.describe_um_columns()["links"]["step_um"]["unit"] == "um"
    assert set(tt.describe_um_columns()["tracks"]) == set(tt.TRACK_UM_COLUMNS)


# --- the distances ---------------------------------------------------------------------------------------------


def _moving_object(n_frames=4, *, with_z=True) -> pd.DataFrame:
    """One object that moves 3 px in X and 2 original planes in Z every frame, from (10, 10) at plane 1."""
    tokens = [f"T{i + 1}" for i in range(n_frames)]
    return pd.DataFrame({
        "fov": pd.array(["1"] * n_frames, dtype="string"),
        "timepoint": pd.array(tokens, dtype="string"),
        "nucleus_id": pd.array([1] * n_frames, dtype="Int64"),
        "prev_timepoint": pd.array([None, *tokens[:-1]], dtype="string"),
        "prev_nucleus_id": pd.array([pd.NA] + [1] * (n_frames - 1), dtype="Int64"),
        "corrected_row_px": [10.0] * n_frames,
        "corrected_col_px": [10.0 + 3 * i for i in range(n_frames)],
        **({"z_index": [1.0 + 2 * i for i in range(n_frames)]} if with_z else {}),
    })


def _fields(n_frames=4):
    tokens = [f"T{i + 1}" for i in range(n_frames)]
    return tokens, {"1": {"timepoints": tokens, "gaps": [], "drift": {t: [0, 0] for t in tokens}, "shape_px": [100, 100]}}


def test_three_d_steps_in_micrometres():
    """3 px = 1.5 µm in X and 2 planes = 4.0 µm in Z per frame: a 2-D answer is 1.5, a pixel-only 3-D answer is hypot(3, 2)
    = 3.606 and the right one hypot(1.5, 4.0) = 4.272. The Z scale is the record's, for planes (0, 2, 4) kept from a source
    spaced 2 µm: the stored step is 4.0 µm and one original plane is 2.0 µm."""
    record = _record(kept=(0, 2, 4), acquired=2.0)
    assert record["timepoints"]["T1"]["z_step_um"] == 4.0
    scale = um_per_plane_index(record)
    tokens, fields = _fields()
    links = tt.derive_track_columns(_moving_object(), tokens, um_per_px=0.5, um_per_plane_index=scale)
    expected = math.hypot(1.5, 4.0)
    assert links["step_um"].isna().tolist() == [True, False, False, False]
    assert links["step_um"].dropna().tolist() == [round(expected, 3)] * 3
    table = tt.track_table(links, well_timepoints=tokens, fields=fields, um_per_px=0.5, um_per_plane_index=scale)
    assert table["path_um"].tolist() == [round(3 * expected, 3)]
    assert table["net_um"].tolist() == [round(math.hypot(4.5, 12.0), 3)] and table["mean_step_um"].tolist() == [round(expected, 3)]
    assert list(table.columns) == [*tt.TRACK_COLUMNS, *tt.TRACK_UM_COLUMNS]
    msd = tt.mean_squared_displacement(links, well_timepoints=tokens, max_lag=2, um_per_px=0.5, um_per_plane_index=scale)
    assert msd["msd_um2"].tolist() == [pytest.approx(expected**2), pytest.approx(4 * expected**2)]
    assert msd["msd_px2"].tolist() == [9.0, 36.0]           # the pixel column is XY pixels, as it was


def test_the_stride_is_divided_out_of_the_z_step():
    """The record's ``z_step_um`` is the spacing between stored planes, 4.0 for planes (0, 2, 4) of a 2.0 µm source, and a
    track's ``z_index`` counts original planes, so a plane index is worth 2.0 µm: the stored step used per index doubles every Z
    distance."""
    record = _record(kept=(0, 2, 4), acquired=2.0)
    assert record["timepoints"]["T1"]["z_step_um"] == 4.0
    assert um_per_plane_index(record) == 2.0
    uncut = _record(acquired=2.0)
    assert uncut["timepoints"]["T1"]["z_step_um"] == 2.0 and um_per_plane_index(uncut) == 2.0
    assert um_per_plane_index(_record(kept=(0, 3, 6, 9), acquired=0.5)) == 0.5


def test_an_uneven_cut_still_has_a_micrometre_per_original_plane():
    """Kept planes (1, 2, 5) have no one stored step (``z_step_um`` is null), but ``z_index`` is on the original axis, whose
    spacing the record states."""
    record = _record(kept=(1, 2, 5), acquired=2.0)
    assert record["timepoints"]["T1"]["z_step_um"] is None
    assert um_per_plane_index(record) == 2.0


def test_a_record_whose_timepoints_disagree_has_no_z_scale():
    record = _record()
    record["timepoints"]["T3"]["z_step_um"] = record["timepoints"]["T3"]["z_step_acquired_um"] = 3.0
    assert um_per_plane_index(record) is None
    assert um_per_plane_index(None) is None and um_per_plane_index(new_record()) is None
    unstated = _record(acquired=None)
    assert um_per_plane_index(unstated) is None


def test_without_a_z_step_distances_are_xy_and_the_record_says_why(tmp_path, monkeypatch):
    unstated = _record(acquired=None, kept=None, planes=5)
    _linker, tracks, record = _run(tmp_path, monkeypatch, unstated, stack_planes=5, label_planes=5, label_extent=(1, 3))
    parameters = record["parameters"]
    assert parameters["um_per_px"] == 0.5 and parameters["um_per_plane_index"] is None
    assert parameters["distances_3d_reason"] == ZERO_FILLED_SENTENCE
    links = tt.read_links(tt.links_path(tracks, wf.WELL))
    assert (links["z_index"] == 2.0).all()
    # the same links, moving in Z as well: the XY distance is the answer whatever the Z column says
    moving = links.assign(z_index=links["timepoint"].map({t: float(i * 2) for i, t in enumerate(wf.WELL_TIMEPOINTS)}).astype(float))
    derived = tt.derive_track_columns(moving, list(wf.WELL_TIMEPOINTS), um_per_px=parameters["um_per_px"],
                                      um_per_plane_index=parameters["um_per_plane_index"])
    xy = tt.derive_track_columns(links.drop(columns=["z_index"]), list(wf.WELL_TIMEPOINTS), um_per_px=0.5)
    assert derived["step_um"].dropna().tolist() == xy["step_um"].dropna().tolist()
    assert derived["step_um"].notna().any() and not (derived["step_um"].dropna() == 0).all()
    steps = derived.dropna(subset=["step_px"])
    assert steps["step_um"].tolist() == pytest.approx((steps["step_px"] * 0.5).tolist(), abs=2e-3)


def test_a_volume_run_with_both_scales_says_nothing_about_3d(tmp_path, monkeypatch):
    _linker, _tracks, record = _run(tmp_path, monkeypatch, _record(kept=(0, 2, 4, 6, 8), acquired=2.0), stack_planes=5,
                                    raw_indices=(0, 2, 4, 6, 8), label_planes=5, label_indices=(0, 2, 4, 6, 8),
                                    label_extent=(1, 3))
    parameters = record["parameters"]
    assert (parameters["um_per_px"], parameters["um_per_plane_index"], parameters["distances_3d_reason"]) == (0.5, 2.0, None)
    assert {tuple(e["shape_vox"]) for e in record["fields"].values()} == {(5, 48, 48)}
    assert "z_index" in record["columns"]["links"]


def test_without_a_pixel_size_no_micrometre_columns():
    """Absent, not zero (§7 #3): there is no ``step_um`` to read, so nothing can draw a zero for a distance never measured."""
    tokens, fields = _fields()
    links = tt.derive_track_columns(_moving_object(), tokens, um_per_plane_index=2.0)
    assert "step_um" not in links.columns and list(links.columns) == tt.link_columns(links)
    table = tt.track_table(links, well_timepoints=tokens, fields=fields, um_per_plane_index=2.0)
    assert list(table.columns) == list(tt.TRACK_COLUMNS)
    assert "msd_um2" not in tt.mean_squared_displacement(links, well_timepoints=tokens, max_lag=2, um_per_plane_index=2.0).columns


def test_a_run_with_no_pixel_size_records_none(tmp_path, monkeypatch):
    record = _record(pixel=None, kept=None, planes=5)
    _linker, tracks, written = _run(tmp_path, monkeypatch, record, stack_planes=5, label_planes=5)
    assert written["parameters"]["um_per_px"] is None
    assert written["parameters"]["um_per_plane_index"] == 2.0
    assert written["parameters"]["distances_3d_reason"] is None     # a Z step is recorded; it is the pixel size that is not
    assert not any("_um" in c for c in tt.read_links(tt.links_path(tracks, wf.WELL)).columns)


def test_a_missing_or_unreadable_record_is_not_a_failure(tmp_path, monkeypatch, capsys):
    _linker, _tracks, written = _run(tmp_path, monkeypatch, None, stack_planes=5, label_planes=5)
    assert written["parameters"]["um_per_px"] is None and written["parameters"]["distances_3d_reason"] == ZERO_FILLED_SENTENCE
    folder = tmp_path / "broken"
    in_zip, out_zip = wf.build_well(folder, stack_planes=5, label_planes=5)
    (folder / "acquisition.json").write_text("{not json")
    wf.install_stubs(monkeypatch)
    assert trk.main(wf.argv(in_zip, out_zip, tmp_path / "broken_tracks", "--z_handling", "volume")) == 0
    assert "acquisition.json is not used for distances in micrometres" in capsys.readouterr().err


# --- the pixel size has one reader -------------------------------------------------------------------------------


def _pixel_record(*sizes):
    payload = new_record()
    for i, (x, y) in enumerate(sizes):
        stamp = new_timepoint()
        stamp["pixel_size_um"] = {"x": x, "y": y}
        payload["timepoints"][f"T{i + 1}"] = stamp
    return payload


@pytest.mark.parametrize(
    "sizes, expected",
    [
        ([(0.5, 0.5)] * 3, 0.5),
        ([(0.5, 0.5), (0.5002, 0.5002), (0.5, 0.5)], 0.5),       # within 0.1%: one size
        ([(0.5, 0.5), (0.51, 0.51), (0.5, 0.5)], None),          # the pixel size changes between timepoints
        ([(0.5, 0.52)] * 3, None),                               # the pixels are not square
        ([(0.5, 0.5), (None, None), (0.5, 0.5)], None),          # a timepoint that states none
    ],
)
def test_units_and_the_step_read_one_pixel_size(sizes, expected):
    units = pytest.importorskip("review.features.tracking.units_compute")
    PIXEL_TOLERANCE, pixel_size_um = units.PIXEL_TOLERANCE, units.pixel_size_um

    record = _pixel_record(*sizes)
    tokens = [f"T{i + 1}" for i in range(len(sizes))]
    shown, why = pixel_size_um(record, tokens)
    step = square_pixel_size_um(record, tokens, tolerance=PIXEL_TOLERANCE)
    assert shown == step == expected
    assert (why == "") == (expected is not None)


def test_the_dataset_reading_is_exact_without_a_tolerance_and_keeps_its_old_answers():
    assert dataset_pixel_size_um(_pixel_record((0.5, 0.5)) | {}) == {"x": 0.5, "y": 0.5}
    assert dataset_pixel_size_um(_pixel_record((0.5, 0.5), (0.5002, 0.5))) == {"x": None, "y": 0.5}
    assert dataset_pixel_size_um(new_record()) == {"x": None, "y": None}
    assert dataset_pixel_size_um(_pixel_record((0.5, 0.5), (0.5002, 0.5)), tolerance=0.001) == {"x": 0.5, "y": 0.5}
    assert dataset_pixel_size_um(_pixel_record((0.5, 0.5)), ["T1", "T9"]) == {"x": None, "y": None}


# --- the scales are not reuse keys -------------------------------------------------------------------------------


def test_a_corrected_pixel_size_takes_effect_without_relinking(tmp_path, monkeypatch):
    linker, tracks, first = _run(tmp_path, monkeypatch, _record(pixel=0.5), stack_planes=5, label_planes=5)
    links_before = tt.links_path(tracks, wf.WELL).read_bytes()
    linked = len(linker.calls)
    assert linked > 0 and first["parameters"]["um_per_px"] == 0.5
    _write_record(tmp_path / "well", _record(pixel=0.25, acquired=3.0, kept=None, planes=5))
    in_zip, out_zip = tmp_path / "well" / "A01.zip", tmp_path / "well" / "A01_out.zip"
    assert trk.main(wf.argv(in_zip, out_zip, tracks, "--z_handling", "volume")) == 0
    assert len(linker.calls) == linked                            # nothing was linked again
    second = json.loads(tt.record_path(tracks, wf.WELL).read_text())
    assert (second["parameters"]["um_per_px"], second["parameters"]["um_per_plane_index"]) == (0.25, 3.0)
    assert tt.links_path(tracks, wf.WELL).read_bytes() == links_before


def test_a_volume_field_is_linked_again_when_the_earlier_links_have_no_z_index(tmp_path, monkeypatch):
    linker, tracks, _first = _run(tmp_path, monkeypatch, _record(), stack_planes=5, label_planes=5)
    path = tt.links_path(tracks, wf.WELL)
    frame = tt.read_links(path).drop(columns=["z_index"])
    path.write_bytes(gzip.compress(frame.to_csv(index=False, lineterminator="\n").encode()))
    linked = len(linker.calls)
    in_zip, out_zip = tmp_path / "well" / "A01.zip", tmp_path / "well" / "A01_out.zip"
    assert trk.main(wf.argv(in_zip, out_zip, tracks, "--z_handling", "volume")) == 0
    assert len(linker.calls) > linked and "z_index" in tt.read_links(path).columns


# --- the fixture's independently derived answers, through the real writers --------------------------------------

CUT = (1, 3, 5, 7, 9)
UNEVEN = (0, 1, 2, 5, 9)


@pytest.mark.parametrize("cut", [CUT, UNEVEN], ids=["even_cut", "uneven_cut"])
def test_the_tables_agree_with_the_fixture_s_arithmetic(tmp_path, cut):
    """K11's volume fixture writes the links' ``z_index`` and the record's scales through ``write_well_tracks``; the micrometre
    columns derived from them are its ``expected`` numbers, worked there by plain arithmetic, on an even and an uneven cut."""
    ds = fixture.build_tracked_dataset(tmp_path / "ds", wells=("A01",), copies={}, depth=5, z_step_um=1.0,
                                       plane_indices=cut, pixel_size_um=0.75)
    tracks_dir = ds.out_dir / tt.TRACKS_DIR
    record, links = tt.read_record(tt.record_path(tracks_dir, "A01")), tt.read_links(tt.links_path(tracks_dir, "A01"))
    parameters = record["parameters"]
    assert (parameters["um_per_px"], parameters["um_per_plane_index"], parameters["distances_3d_reason"]) == (0.75, 1.0, None)
    assert {tuple(e["shape_vox"]) for e in record["fields"].values()} == {(5, 64, 64)}
    volume = ds.expected["A01"]["volume"]
    derived = tt.derive_track_columns(
        links, list(ds.timepoints), field_timepoints={f: e["timepoints"] for f, e in record["fields"].items()},
        um_per_px=parameters["um_per_px"], um_per_plane_index=parameters["um_per_plane_index"],
    )
    index_of = {t: i for i, t in enumerate(ds.timepoints)}
    assert len(derived) == len(volume["cells"])
    for row in derived.itertuples():
        want = volume["cells"][(row.fov, index_of[row.timepoint], int(row.nucleus_id))]
        assert row.z_index == pytest.approx(want["z_index"], abs=5e-4)
        if want["step_um"] is None:
            assert pd.isna(row.step_um)
        else:
            assert row.step_um == pytest.approx(want["step_um"], abs=2e-3)
    table = tt.track_table(derived, well_timepoints=list(ds.timepoints), fields=record["fields"],
                           um_per_px=0.75, um_per_plane_index=1.0)
    assert len(table) == len(volume["tracks"])
    for row in table.itertuples():
        want = volume["tracks"][int(row.track_id)]
        assert (row.fov, row.path_um) == (want["fov"], pytest.approx(want["path_um"], abs=5e-3))
        assert row.net_um == pytest.approx(want["net_um"], abs=5e-3)
