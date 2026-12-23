"""A whole-volume run stores each cell's Z position and the tables' distances are in micrometres.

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

NO_Z_STEP_SENTENCE = "3-D distances need the Z step, which is not recorded."
NO_PIXEL_SIZE_SENTENCE = "3-D distances need the pixel size, which is not recorded."
NO_SCALE_SENTENCE = "3-D distances need the Z step and the pixel size, which are not recorded."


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
    # With no step every timepoint agrees on, a typed Z step is the scale
    assert um_per_plane_index(record, 4.0) == 4.0
    assert um_per_plane_index(None) is None and um_per_plane_index(new_record()) is None
    unstated = _record(acquired=None)
    assert um_per_plane_index(unstated) is None


def test_without_a_z_step_distances_are_xy_and_the_record_says_why(tmp_path, monkeypatch):
    unstated = _record(acquired=None, kept=None, planes=5)
    _linker, tracks, record = _run(tmp_path, monkeypatch, unstated, stack_planes=5, label_planes=5, label_extent=(1, 3))
    parameters = record["parameters"]
    assert parameters["um_per_px"] == 0.5 and parameters["um_per_plane_index"] is None
    assert parameters["distances_3d_reason"] == NO_Z_STEP_SENTENCE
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


def test_a_run_with_no_pixel_size_records_the_pixel_size_sentence(tmp_path, monkeypatch):
    record = _record(pixel=None, kept=None, planes=5)
    _linker, tracks, written = _run(tmp_path, monkeypatch, record, stack_planes=5, label_planes=5)
    assert written["parameters"]["um_per_px"] is None
    assert written["parameters"]["um_per_plane_index"] == 2.0
    # a Z step is recorded; it is the pixel size that is not, and the record says so (the Spatial page's sentence)
    assert written["parameters"]["distances_3d_reason"] == NO_PIXEL_SIZE_SENTENCE
    assert not any("_um" in c for c in tt.read_links(tt.links_path(tracks, wf.WELL)).columns)


def test_a_missing_or_unreadable_record_is_not_a_failure(tmp_path, monkeypatch, capsys):
    _linker, _tracks, written = _run(tmp_path, monkeypatch, None, stack_planes=5, label_planes=5)
    assert written["parameters"]["um_per_px"] is None and written["parameters"]["distances_3d_reason"] == NO_SCALE_SENTENCE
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
    units = pytest.importorskip("review.features.tracking.units_compute", reason="the Tracking feature is not in this build")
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


# --- K5 round 2: one Z step, in every table --------------------------------------------------

from types import SimpleNamespace  # noqa: E402

from pipeline.zstack_volume import plan_volume  # noqa: E402
from util import acquisition_record as ar  # noqa: E402
from util.acquisition_record import (  # noqa: E402
    ENTERED_Z_STEP_NOTE, entered_z_step_note, filter_record_to_planes, timepoint_acquired_step,
)
from util.distances_3d_reason import reason_3d  # noqa: E402


def _volume_args(**kw) -> SimpleNamespace:
    base = dict(segmentation_method="classical_threshold", z_handling="volume", z_plane_index=None, z_range_index=None,
                z_step_every=None, z_volume_method=None, z_step_um=None, pixel_size_um=None)
    return SimpleNamespace(**{**base, **kw})


def _scales(tmp_path, record, volume=True) -> dict:
    """What the tracking step reads from *record* (written beside a well's archive), through ``well_scales``."""
    folder = tmp_path / "scales"
    folder.mkdir(parents=True, exist_ok=True)
    _write_record(folder, record)
    return trk.well_scales(folder / "A01.zip", list(wf.WELL_TIMEPOINTS), volume=volume)


def test_a_typed_z_step_that_differs_from_the_record_gives_the_same_micrometres_in_the_cell_and_track_tables(tmp_path):
    """The record says 2.0 µm between original planes, 3.0 is typed. The cell table (``VolumePlan.z_index_um``), the 3-D scale
    (a gap of 2 planes between the two measured planes: 4.0) and the track tables' ``um_per_plane_index`` all say 2.0 / 4.0 and
    none says 3.0 / 6.0 (the typed step winning, which is what the cell table did before the ruling)."""
    record = _record(kept=None, acquired=2.0, planes=5)
    plan = plan_volume(_volume_args(z_step_um=3.0, pixel_size_um=0.5, z_range_index="0:2", z_step_every=2), record, depth=5)
    scales = _scales(tmp_path, record)
    assert plan.z_index_um == 2.0 and scales["um_per_plane_index"] == 2.0
    assert plan.scale.z_um == 4.0 and plan.scale.anisotropy == 8.0
    assert plan.z_step_um == 2.0                       # what the z block records as the step the run used


def test_the_run_says_which_z_step_it_used_when_a_typed_one_differs():
    record = _record(kept=None, acquired=2.0, planes=5)
    assert entered_z_step_note(record, 3.0) == "Z step 3 µm entered; the acquisition record says 2 µm, which is used."
    assert entered_z_step_note(record, 3.0) == ENTERED_Z_STEP_NOTE.format(entered=3.0, recorded=2.0)
    assert entered_z_step_note(record, 2.0) == "" and entered_z_step_note(record, None) == ""
    assert entered_z_step_note(None, 3.0) == ""


def test_an_uneven_cut_gets_micrometres_in_the_cell_and_track_tables(tmp_path):
    """Planes 3, 5 and 8 (indices 2, 4, 7) kept: the stored step is null (no one number), yet the record's acquired 2.0 µm per
    original plane index still gives both tables their micrometres, and the cell table's Z position is index x 2.0."""
    record = _record(kept=(2, 4, 7), acquired=2.0, planes=8)
    assert record["timepoints"][wf.WELL_TIMEPOINTS[0]]["z_step_um"] is None
    plan = plan_volume(_volume_args(pixel_size_um=0.5), record, depth=3)
    scales = _scales(tmp_path, record)
    assert plan.z_index_um == 2.0 and scales["um_per_plane_index"] == 2.0
    assert scales["distances_3d_reason"] is None
    assert plan.scale.z_um is None and plan.fallbacks[0]["reason"].startswith(ar.UNEVEN_KEPT_PLANES)   # no one spacing to segment on
    # two measured planes of the three (indices 2 and 7, a gap of 5) do have one: 5 x 2.0
    two = plan_volume(_volume_args(pixel_size_um=0.5, z_range_index="2:7", z_step_every=2), record, depth=3)
    assert two.scale.z_um == 10.0


def test_a_typed_z_step_is_used_only_when_the_record_states_none(tmp_path):
    """No Z step in the record: the typed one is the spacing between stored planes, divided by the kept planes' gap (2 here)."""
    record = _record(kept=(0, 2, 4), acquired=None, planes=5)
    assert record["timepoints"][wf.WELL_TIMEPOINTS[0]]["z_step_um"] is None
    plan = plan_volume(_volume_args(z_step_um=3.0, pixel_size_um=0.5), record, depth=3)
    assert plan.z_index_um == 1.5 and plan.z_step_um == 3.0
    assert plan.scale.z_um == 3.0                                   # two stored planes apart: 2 original indices of 1.5
    assert entered_z_step_note(record, 3.0) == ""                   # nothing recorded to contradict
    assert plan_volume(_volume_args(pixel_size_um=0.5), record, depth=3).z_index_um is None
    assert _scales(tmp_path, record)["um_per_plane_index"] is None  # the tracking step has no Z-step flag: the record alone
    assert um_per_plane_index(None, 4.0) == 4.0 and um_per_plane_index(None) is None


def test_the_acquired_step_of_a_record_whose_cut_was_never_recorded_is_its_z_step():
    """No ``z_plane_indices_kept`` and only ``z_step_um``: nothing was dropped, so that is the acquired spacing; with a cut
    recorded and no acquired key it is not (the stored step is then a multiple of it)."""
    uncut = {"z_step_um": 0.4, "z_step_acquired_um": None, "z_plane_indices_kept": None}
    cut = {"z_step_um": 0.8, "z_step_acquired_um": None, "z_plane_indices_kept": [0, 2, 4]}
    assert timepoint_acquired_step(uncut) == 0.4 and timepoint_acquired_step(cut) is None
    uncut_record = new_record()
    uncut_record["timepoints"]["T1"] = {**new_timepoint(), **uncut, "z_import": "kept", "z_planes": 5}
    assert um_per_plane_index(uncut_record) == 0.4
    # ``filter_record_to_planes`` starts from the same reading, so cutting that record keeps the 0.4 acquired step
    cut_record = filter_record_to_planes(uncut_record, [0, 2, 4])
    assert cut_record["timepoints"]["T1"]["z_step_acquired_um"] == 0.4
    assert cut_record["timepoints"]["T1"]["z_step_um"] == 0.8
    assert um_per_plane_index(cut_record) == 0.4


def test_no_second_copy_of_the_z_step_or_distance_sentences_exists():
    """Each sentence is defined once (``util``), and every other module imports it."""
    root = Path(__file__).resolve().parents[1]
    for sentence, home in (("3-D distances need", "util/distances_3d_reason.py"),
                           ("entered; the acquisition record says", "util/acquisition_record.py")):
        homes = [str(p.relative_to(root)) for folder in ("pipeline", "review", "util", "services", "analyze")
                 for p in (root / folder).rglob("*.py") if sentence in p.read_text(encoding="utf-8")]
        assert homes == [home], f"{sentence!r} is written in {homes}, not only in {home}"


@pytest.mark.parametrize(
    ("no_step", "no_pixel", "want"),
    [(False, False, None), (True, False, NO_Z_STEP_SENTENCE), (False, True, NO_PIXEL_SIZE_SENTENCE),
     (True, True, NO_SCALE_SENTENCE)])
def test_the_spatial_page_and_the_tracking_record_choose_their_sentence_with_one_rule(no_step, no_pixel, want):
    assert reason_3d(no_step=no_step, no_pixel=no_pixel) == want


def test_the_tracking_record_and_the_spatial_page_say_the_same_thing_for_the_same_missing_scale(tmp_path):
    from review.features.spatial import distances_compute as sp

    assert sp.NO_Z_STEP == NO_Z_STEP_SENTENCE and sp.NO_PIXEL_SIZE == NO_PIXEL_SIZE_SENTENCE and sp.NO_SCALE == NO_SCALE_SENTENCE
    assert _scales(tmp_path / "p", _record(pixel=None, kept=None, planes=5))["distances_3d_reason"] == NO_PIXEL_SIZE_SENTENCE
    assert _scales(tmp_path / "x", _record(acquired=None, kept=None, planes=5))["distances_3d_reason"] == NO_Z_STEP_SENTENCE


def test_a_2d_run_has_no_3d_reason(tmp_path):
    assert _scales(tmp_path, _record(pixel=None, acquired=None), volume=False)["distances_3d_reason"] is None


# --- a stage-1 record is carried, not refused ---------------------------------------------------------------------


def _drop_shape_vox(tracks, well=wf.WELL):
    """The record as a run before ``shape_vox`` existed wrote it: the same format, without that key in any field entry."""
    path = tt.record_path(tracks, well)
    record = json.loads(path.read_text())
    for entry in record["fields"].values():
        del entry["shape_vox"]
    path.write_text(json.dumps(record))


def test_a_2d_well_whose_earlier_record_has_no_shape_vox_is_carried_with_none(tmp_path, monkeypatch):
    linker, tracks, _first = _run(tmp_path, monkeypatch, None, z_handling=None)
    _drop_shape_vox(tracks)
    linked = len(linker.calls)
    in_zip, out_zip = tmp_path / "well" / "A01.zip", tmp_path / "well" / "A01_out.zip"
    assert trk.main(wf.argv(in_zip, out_zip, tracks)) == 0
    rewritten = json.loads(tt.record_path(tracks, wf.WELL).read_text())
    assert len(linker.calls) == linked                                     # carried: nothing linked again
    assert {e["status"] for e in rewritten["fields"].values()} == {"tracked"}
    assert {e["shape_vox"] for e in rewritten["fields"].values()} == {None}


def test_a_volume_field_whose_earlier_record_has_no_shape_vox_is_linked_again(tmp_path, monkeypatch):
    linker, tracks, _first = _run(tmp_path, monkeypatch, _record(), stack_planes=5, label_planes=5)
    _drop_shape_vox(tracks)
    linked = len(linker.calls)
    in_zip, out_zip = tmp_path / "well" / "A01.zip", tmp_path / "well" / "A01_out.zip"
    assert trk.main(wf.argv(in_zip, out_zip, tracks, "--z_handling", "volume")) == 0
    rewritten = json.loads(tt.record_path(tracks, wf.WELL).read_text())
    assert len(linker.calls) > linked
    assert {tuple(e["shape_vox"]) for e in rewritten["fields"].values()} == {(5, 48, 48)}


# --- z_index is counted from 0, the Z bar from 1 -------------------------------------------------------------------


def test_z_index_counts_original_planes_from_zero_and_the_bar_shows_one_more(monkeypatch):
    from pipeline.zstack import plane_number

    stacks = _two_frame_stacks((0, 2, 4), [slice(0, 1)])
    links, _entry = _track_with_no_linking(monkeypatch, stacks)
    assert links["z_index"].iloc[0] == 0.0 and plane_number(int(links["z_index"].iloc[0])) == 1      # the bar's first plane
    meaning = tt.describe_columns(volume=True)["links"]["z_index"]["meaning"]
    assert "counted from 0" in meaning and "the Z bar shows this plus 1" in meaning


# --- the pixel size must be a finite number -----------------------------------------------------------------------


@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), float("nan")])
def test_a_pixel_size_that_is_not_finite_is_not_stated(bad):
    record = _pixel_record((bad, bad))
    # the reader of each timepoint's stated size refuses it itself: the readers above it would also drop an infinite size, but
    # only because ``inf - inf`` is NaN and fails their agreement test, which is no reason to rely on
    assert ar._stated_pixel_sizes(record, "x", None) == [None] == ar._stated_pixel_sizes(record, "y", ["T1"])
    assert dataset_pixel_size_um(record) == {"x": None, "y": None}
    assert square_pixel_size_um(record, tolerance=0.001) is None
    assert dataset_pixel_size_um(_pixel_record((bad, 0.5), (0.5, 0.5)), tolerance=0.001)["x"] is None


def test_a_z_step_that_is_not_finite_is_not_stated():
    assert um_per_plane_index(_record(acquired=float("inf"), kept=None, planes=5)) is None


# --- a typed Z step reaches the tracking step, locally and on a host ---------------------------


def _launch_argv(tmp_path, *flags, folder="well") -> list[str]:
    """The step's own argument list, made by the launcher from the options the run's real parser gives: the sequence
    ``tracking_options_from_args`` -> ``tracking_launch._step_argv`` -> ``pipeline.tracking``'s parser."""
    from pipeline import tracking_launch as tl
    from pipeline.cli_args import build_parser, tracking_options_from_args

    args = build_parser().parse_args(
        ["--input_dir", "a", "--output_dir", "b", "--track", "greedy", "--z_handling", "volume", *flags])

    def refuse(message):
        raise AssertionError(message)

    options = tracking_options_from_args(args, refuse)
    options["python"], options["schema"], options["sep"], options["nuclear_token"] = "py", wf.SCHEMA, wf.SEP, wf.TOKEN
    options["drift"] = False
    base = tmp_path / folder
    argv = tl._step_argv(well=wf.WELL, in_zip=base / "A01.zip", out_zip=base / "A01_out.zip",
                         tracks_dir=tmp_path / f"{folder}_tracks", options=options)
    return argv[3:]                                                  # past "py -m pipeline.tracking"


def _launch_and_track(tmp_path, monkeypatch, record, *flags):
    linker = wf.install_stubs(monkeypatch)
    folder = tmp_path / "well"
    wf.build_well(folder, stack_planes=5, label_planes=5)
    if record is not None:
        _write_record(folder, record)
    assert trk.main(_launch_argv(tmp_path, *flags)) == 0
    del linker
    return json.loads(tt.record_path(tmp_path / "well_tracks", wf.WELL).read_text())["parameters"]


def test_a_typed_z_step_with_no_recorded_one_gives_the_track_tables_the_cell_tables_micrometres(tmp_path, monkeypatch):
    """The record has a pixel size and no Z step; 3.0 is typed. The step is given it through the launcher's argument list, and
    the track tables' ``um_per_plane_index`` is the figure the cell table's plan has for the same arguments."""
    record = _record(acquired=None, kept=None, planes=5)
    parameters = _launch_and_track(tmp_path, monkeypatch, record, "--z_step_um", "3.0")
    plan = plan_volume(_volume_args(z_step_um=3.0, pixel_size_um=0.5), record, depth=5)
    assert plan.z_index_um == 3.0
    assert parameters["um_per_plane_index"] == plan.z_index_um == 3.0
    assert parameters["distances_3d_reason"] is None


def test_a_typed_z_step_does_not_override_a_recorded_one_in_the_track_tables(tmp_path, monkeypatch):
    parameters = _launch_and_track(tmp_path, monkeypatch, _record(acquired=2.0, kept=None, planes=5), "--z_step_um", "3.0")
    assert parameters["um_per_plane_index"] == 2.0


def test_without_a_typed_step_the_launcher_adds_no_flag_and_the_track_tables_have_no_z_scale(tmp_path, monkeypatch):
    assert "--z_step_um" not in _launch_argv(tmp_path)
    argv = _launch_argv(tmp_path, "--z_step_um", "3.0")
    assert argv[argv.index("--z_step_um") + 1] == "3.0"
    parameters = _launch_and_track(tmp_path, monkeypatch, _record(acquired=None, kept=None, planes=5))
    assert parameters["um_per_plane_index"] is None and parameters["distances_3d_reason"] == NO_Z_STEP_SENTENCE


def test_the_typed_z_step_survives_the_remote_command_to_the_hosts_tracking_options(tmp_path):
    """``build_pipeline_args`` -> ``RemoteRunner._build_remote_argv`` -> the host's parser -> ``tracking_options_from_args``
    -> the step's argument list."""
    from pipeline.cli_args import build_parser, tracking_options_from_args
    from services.pipeline_service import build_pipeline_args
    from services.remote_config import RemoteHost
    from services.remote_runner import LocalInputMode, OutputFilter, RemoteRunner

    local = build_pipeline_args(Path("process_microscopy.py"), Path("/local/in"), Path("/local/out"),
                                {"nuclear_token": wf.TOKEN, "fluor_tokens": ["GFP"], "csv_prefix": "r",
                                 "filename_schema": wf.SCHEMA, "filename_sep": wf.SEP,
                                 "z_handling": "volume", "z_step_um": "3.0", "pixel_size_um": "0.5"})
    local = [*local, "--track", "greedy"]
    remote = RemoteRunner(RemoteHost(name="h", ssh_alias="h"))._build_remote_argv(
        local, "/r/in", "/r/out", OutputFilter.FULL, LocalInputMode.ZIP)
    args = build_parser().parse_args([*remote[remote.index("--input_dir"):], "--track_python", "/host/python"])
    options = tracking_options_from_args(args, lambda message: pytest.fail(message))
    assert options["z_step_um"] == 3.0 and options["pixel_size_um"] == 0.5 and options["z"]["handling"] == "volume"
    from pipeline import tracking_launch as tl

    argv = tl._step_argv(well="A01", in_zip=tmp_path / "i.zip", out_zip=tmp_path / "o.zip", tracks_dir=tmp_path / "t",
                         options=options)
    assert argv[argv.index("--z_step_um") + 1] == "3.0" and argv[argv.index("--pixel_size_um") + 1] == "0.5"


def test_an_uneven_cut_with_a_typed_step_uses_the_acquired_step_in_both_tables(tmp_path):
    """Planes 3, 5 and 8 kept (indices 2, 4, 7), 2.0 µm acquired, 3.0 typed: the record always wins, so the cell table's plan and
    the track tables' scale both say 2.0 (a typed step winning on an uneven cut, the first branch of
    ``um_per_plane_index``, would say 3.0 in both, or no number at all)."""
    record = _record(kept=(2, 4, 7), acquired=2.0, planes=8)
    plan = plan_volume(_volume_args(z_step_um=3.0, pixel_size_um=0.5), record, depth=3)
    folder = tmp_path / "uneven"
    folder.mkdir()
    _write_record(folder, record)
    tracked = trk.well_scales(folder / "A01.zip", list(wf.WELL_TIMEPOINTS), volume=True, entered_z_step_um=3.0)
    assert plan.z_index_um == 2.0 and tracked["um_per_plane_index"] == 2.0
    assert um_per_plane_index(record, 3.0) == 2.0


# --- a typed pixel size reaches the step, and wins over the record -----------------------------------------


def test_a_typed_pixel_size_wins_over_the_record_as_in_the_run_s_own_scale(tmp_path, monkeypatch):
    """0.75 typed beats a recorded 0.5, and the step's figure is the one ``stated_scale`` gives the run for the same arguments;
    with none typed the record's is used, and with neither there is none."""
    typed_only = _launch_and_track(tmp_path / "a", monkeypatch, _record(pixel=None, acquired=2.0, planes=5),
                                   "--pixel_size_um", "0.75")
    assert typed_only["um_per_px"] == 0.75
    record = _record(pixel=0.5, acquired=2.0, planes=5)
    both = _launch_and_track(tmp_path / "b", monkeypatch, record, "--pixel_size_um", "0.75")
    from pipeline.zstack_volume import stated_scale

    assert both["um_per_px"] == 0.75 == stated_scale(_volume_args(pixel_size_um=0.75), record).pixel_size_um
    from_record = _launch_and_track(tmp_path / "c", monkeypatch, record)
    assert from_record["um_per_px"] == 0.5 == stated_scale(_volume_args(), record).pixel_size_um
    untyped = _launch_and_track(tmp_path / "d", monkeypatch, _record(pixel=None, acquired=2.0, planes=5))
    assert untyped["um_per_px"] is None and untyped["distances_3d_reason"] == NO_PIXEL_SIZE_SENTENCE


def test_the_launcher_hands_the_step_the_typed_pixel_size_and_no_flag_when_none_was_typed(tmp_path):
    assert "--pixel_size_um" not in _launch_argv(tmp_path)
    argv = _launch_argv(tmp_path, "--pixel_size_um", "0.75")
    assert argv[argv.index("--pixel_size_um") + 1] == "0.75"


def test_a_typed_pixel_size_that_is_not_a_positive_number_counts_as_none():
    from util.acquisition_record import pixel_size_um_in_force

    assert [pixel_size_um_in_force(value, 0.5) for value in (0.75, 0.0, -1.0, float("nan"), True, None)] == [
        0.75, 0.5, 0.5, 0.5, 0.5, 0.5]


def _px_record(*sizes):
    """A record whose timepoint *k* states the pixel ``(x, y)`` ``sizes[k]``, for the well's timepoints in order."""
    record = _record(pixel=None, acquired=2.0, planes=5)
    for token, (x, y) in zip(wf.WELL_TIMEPOINTS, sizes):
        record["timepoints"][token]["pixel_size_um"] = {"x": x, "y": y}
    return record


def _both_pixel_sizes(tmp_path, record, entered=None):
    """``(the run's, the tracking step's)`` pixel size for one record, through ``stated_scale`` and ``well_scales``."""
    from pipeline.zstack_volume import stated_scale

    folder = tmp_path / "px"
    folder.mkdir(exist_ok=True)
    _write_record(folder, record)
    run = stated_scale(_volume_args(pixel_size_um=entered), record).pixel_size_um
    step = trk.well_scales(folder / "A01.zip", list(wf.WELL_TIMEPOINTS), volume=True, entered_pixel_size_um=entered)["um_per_px"]
    return run, step


def test_a_record_that_is_not_square_gives_the_run_and_the_step_its_x(tmp_path):
    """0.5 x 0.6: the run has always read the record's x, and the tracking step reads the same number."""
    sizes = [(0.5, 0.6)] * len(wf.WELL_TIMEPOINTS)
    assert _both_pixel_sizes(tmp_path, _px_record(*sizes)) == (0.5, 0.5)
    assert _both_pixel_sizes(tmp_path, _px_record(*sizes), entered=0.75) == (0.75, 0.75)


def test_timepoints_that_differ_by_jitter_give_the_run_and_the_step_the_same_size(tmp_path):
    """The run's reading has no tolerance (0.5 and 0.5002 disagree, so no size) and the step reads it identically, as it does
    sizes that differ by more."""
    jitter = [(0.5, 0.5)] + [(0.5002, 0.5002)] * (len(wf.WELL_TIMEPOINTS) - 1)
    assert _both_pixel_sizes(tmp_path, _px_record(*jitter)) == (None, None)
    apart = [(0.5, 0.5)] + [(0.6, 0.6)] * (len(wf.WELL_TIMEPOINTS) - 1)
    assert _both_pixel_sizes(tmp_path, _px_record(*apart)) == (None, None)


def test_an_x_only_and_a_non_square_record_still_plan_3d_and_seed_in_micrometres():
    """Pins that no run moved: a record stating only x, or x and a different y, gives the plan the 3-D method (anisotropy 2.0 at
    0.5 um pixels and 1.0 um planes) and the classical seeding its micrometre basis, as before the tracking step took the size."""
    from pipeline.classical_segment import classical_seeding
    from pipeline.zstack_volume import plan_volume, stated_scale

    for x, y in ((0.5, 0.6), (0.5, None)):
        record = new_record()
        for token in ("T1", "T2"):
            stamp = new_timepoint()
            stamp["pixel_size_um"] = {"x": x, "y": y}
            stamp["z_step_um"], stamp["z_planes"] = 1.0, 5
            record["timepoints"][token] = stamp
        args = _volume_args()
        plan = plan_volume(args, record, depth=5)
        assert (x, y, stated_scale(args, record).pixel_size_um) == (x, y, 0.5)
        assert (plan.volume_method, plan.scale.anisotropy, plan.fallbacks) == ("3d", 2.0, ())
        assert classical_seeding(stated_scale(args, record).pixel_size_um, "li_otsu_switch", None, 10.0).record()["basis"] == "micrometres"


def test_a_pixel_size_the_page_fell_back_to_does_not_make_the_record_s_lengths_3d():
    # The tracking record states a Z scale and no pixel size, so it derived no µm columns: its lengths are XY pixels. The page
    # finds a pixel size in the acquisition record and converts them, but they stay 2-D, and the record's reason ("3-D distances
    # need the pixel size…") is what it says. Before the fix ``distances_3d`` read True here, MSD went 3-D and the note
    # contradicted the page.
    track_store = pytest.importorskip("review.data.track_store", reason="the Tracking feature is not in this build")
    uc = pytest.importorskip("review.features.tracking.units_compute", reason="the Tracking feature is not in this build")
    from util.distances_3d_reason import reason_3d

    record = {"fields": {"1": {"status": "tracked", "shape_vox": [5, 64, 64]}},
              "parameters": {"um_per_px": None, "um_per_plane_index": 2.0,
                             "distances_3d_reason": reason_3d(no_step=False, no_pixel=True)}}
    assert track_store.record_scales(record) == {}
    units = uc.make_units(0.5, "", None, volume=True, um_per_plane_index=track_store.record_z_scale(record),
                          distances_3d_reason=record["parameters"]["distances_3d_reason"],
                          scales_recorded=bool(track_store.record_scales(record)))
    assert units.distances_3d is False and units.length == "µm"
    both = {**record, "parameters": {**record["parameters"], "um_per_px": 0.5, "distances_3d_reason": None}}
    stated = uc.make_units(0.5, "", None, volume=True, um_per_plane_index=track_store.record_z_scale(both),
                           scales_recorded=bool(track_store.record_scales(both)))
    assert stated.distances_3d is True
