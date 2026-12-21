"""Row L3: the bundle one field is sent to Motile Tracker in, written and read back.

Two sources of cells. The first is J13, the synthetic tracked dataset with its images: ``A02`` is built three blocks
wide (a field of 64 rows by 192 columns, so a swapped axis is a different shape and not the same pixels), field
``002`` has a gap at index 6 and the cumulative drift ``[0, -i]``, and its raw frames are ``uint16`` with a constant
background of 100 and ``1000 + 100 * i`` inside each nucleus's square. The second is a hand-built well of tiny frames
(``_mini``) for what J13 cannot say: tokens whose string order is not their time order, and a movie so long that a
node id sits exactly on the editor's limit.

Every file is read back here with ``tifffile``, ``pandas``, ``json`` and ``zipfile`` and compared with numbers taken
from the script of the dataset or from its per-cell CSV, never with what ``write_bundle`` computed.

Numbers for field ``002`` of ``A02`` (script copy 0, three copies): nucleus 1 is at corrected ``(8, 8 + 2 i)``, so at
index 5 its corrected column is 18 and its raw column ``18 - (-5) = 23``; nucleus 3 is born from nucleus 2 at index 4.
Per copy the field has 46 cells and 38 links (the gap at index 6 breaks four tracks' continuity), so 138 and 114.
"""

from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pipeline import track_tables as tt
from review.data import track_store
from review.features.tracking import bundle_compute as bc
from review.persistence.track_edits import append_ops
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset

tifffile = pytest.importorskip("tifffile")

WELL, FOV = "A02", "002"

@pytest.fixture(autouse=True)
def _room_for_the_stacks(monkeypatch):
    """Preparing a field caps its stacks at half the memory still available
    (``pipeline.tracking.stack_limit_bytes``). Read from this machine, that is whatever the other test workers
    have left, and under a parallel run it fell to 0.0 GB and refused fields for a reason no test here is about."""
    from pipeline import nanowell_parallel
    monkeypatch.setattr(nanowell_parallel, "memory_available", lambda *a, **k: 64 * 2**30)

BASE = 1_000_000
SESSION = "0123456789abcdef0123456789abcdef"
CREATED = "2026-01-02T03:04:05Z"
FILES = ["bundle.json", "labels.tif", "links.csv", "nuclear.tif"]

#: Per script copy, field 002 (gap at index 6): cells and links, worked out by hand from the script.
CELLS_PER_COPY, LINKS_PER_COPY = 46, 38


@pytest.fixture
def memo():
    track_store.clear_memo()
    yield
    track_store.clear_memo()


def _junk_into(zip_path: Path) -> None:
    """What a Finder-made archive carries beside the images: a ``.DS_Store``, an AppleDouble twin, a folder."""
    with zipfile.ZipFile(zip_path, "a") as archive:
        archive.writestr(".DS_Store", b"\x00\x00\x00\x01Bud1")
        archive.writestr("._exp_DAPI_A02_002_00h00m.tif", b"\x00\x05\x16\x07not a tiff")
        archive.writestr("__MACOSX/._exp_DAPI_A02_002_00h30m.tif", b"junk")
        archive.writestr("notes/", b"")


def _dataset(tmp_path, **kwargs):
    kwargs.setdefault("wells", (WELL,))
    kwargs.setdefault("copies", {WELL: 3})
    ds = build_tracked_dataset(tmp_path / "ds", with_images=True, **kwargs)
    _junk_into(ds.in_dir / f"{WELL}.zip")
    return ds


def _load(ds):
    track_store.invalidate(ds.out_dir, WELL)
    return track_store.load_well_tracks(ds.out_dir, WELL, schema=SCHEMA, sep=SEPARATOR)


def _record(tracks) -> dict:
    """A deep copy of the well's record, for a test that changes it."""
    return json.loads(json.dumps(tracks.record))


def _sums(ds):
    return tt.frame_checksums(ds.out_dir / f"{WELL}_out.zip", schema=SCHEMA, sep=SEPARATOR)


def _write(ds, tracks, dest: Path, *, record=None, fov=FOV, cells=None, sums=None, session=SESSION, **ids):
    dest.mkdir(parents=True, exist_ok=True)
    return bc.write_bundle(
        dest, well=WELL, fov=fov, in_zip=ds.in_dir / f"{WELL}.zip", out_zip=ds.out_dir / f"{WELL}_out.zip",
        record=_record(tracks) if record is None else record,
        cells=tracks.links if cells is None else cells,
        frame_checksums=_sums(ds) if sums is None else sums, session=session, created_at=CREATED, **ids,
    )


@pytest.fixture
def sent(tmp_path, memo):
    """An unedited bundle of ``A02`` field ``002``: the dataset, its tracks, the folder and what was returned."""
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    dest = tmp_path / "bundle"
    info = _write(ds, tracks, dest)
    return ds, tracks, dest, info


def _csv_text(dest: Path) -> str:
    return (dest / "links.csv").read_bytes().decode("utf-8")


def _rows(dest: Path) -> pd.DataFrame:
    return pd.read_csv(dest / "links.csv", dtype={"parent_node_id": "Int64"})


def _measurements(ds) -> pd.DataFrame:
    return pd.read_csv(ds.out_dir / f"measurements_{WELL}.csv", dtype={"fov": str, "timepoint": str})


# ── the folder, the stacks ─────────────────────────────────────────────────────────────────────────────────


def test_the_folder_holds_exactly_the_four_files(sent):
    _ds, _tracks, dest, _info = sent
    assert sorted(os.listdir(dest)) == FILES


def test_the_nuclear_stack_is_the_raw_uint16_frames_in_time_row_column_order(sent):
    ds, _tracks, dest, _info = sent
    nuclear = tifffile.imread(dest / "nuclear.tif")
    assert nuclear.dtype == np.uint16 and nuclear.shape == (12, 64, 192)
    # nucleus 1 at index 5: raw centre (row 8, col 23); the corrected column is 18
    assert nuclear[5, 8, 23] == 1500          # a raw pixel, not a background-corrected one
    assert nuclear[5, 0, 0] == 100            # the raw background, untouched
    assert nuclear[5, 8, 18] == 100           # the corrected position is empty in the raw image
    assert nuclear[5, 23, 8] == 100           # a transposed stack would hold the nucleus here
    # the very bytes of the member in the input archive
    with zipfile.ZipFile(ds.in_dir / f"{WELL}.zip") as archive:
        member = tifffile.imread(io.BytesIO(archive.read(f"exp_DAPI_{WELL}_{FOV}_{ds.timepoints[5]}.tif")))
    assert np.array_equal(nuclear[5], member)


def test_the_label_stack_is_int32_with_the_images_label_values_unchanged(sent):
    ds, _tracks, dest, _info = sent
    labels = tifffile.imread(dest / "labels.tif")
    assert labels.dtype == np.int32 and labels.shape == (12, 64, 192)
    with zipfile.ZipFile(ds.out_dir / f"{WELL}_out.zip") as archive:
        for i, token in enumerate(ds.timepoints):
            name = f"exp_DAPI_{WELL}_{FOV}_{token}_labels.tif"
            if i == 6:
                assert name not in archive.namelist()
                continue
            assert np.array_equal(labels[i], tifffile.imread(io.BytesIO(archive.read(name))))
    # the values are nucleus ids, the ones the per-cell CSV has for that frame (not node ids)
    per_cell = _measurements(ds)
    at = per_cell[(per_cell["fov"] == FOV) & (per_cell["timepoint"] == ds.timepoints[5])]["nucleus_id"]
    assert sorted(np.unique(labels[5])[1:].tolist()) == sorted(at.tolist())
    assert sorted(at.tolist()) == [1, 3, 4, 7, 8, 11, 13, 14, 17, 18, 21, 23, 24, 27, 28]


def test_both_stacks_have_one_frame_per_well_timepoint_and_the_gap_is_zero(sent):
    ds, tracks, dest, _info = sent
    nuclear = tifffile.imread(dest / "nuclear.tif")
    labels = tifffile.imread(dest / "labels.tif")
    n = len(tracks.record["timepoints"])
    assert n == 12 and len(nuclear) == n and len(labels) == n
    # the field has 11 frames; the index of every later frame is still its well timepoint index
    assert not nuclear[6].any() and not labels[6].any()
    assert nuclear[7, 8, 8 + 3 * 7] == 1700 and labels[7, 8, 8 + 3 * 7] == 1
    for i in range(12):
        if i != 6:
            assert nuclear[i].any() and labels[i].any()


# ── links.csv ──────────────────────────────────────────────────────────────────────────────────────────────


def test_links_csv_is_utf8_with_unix_line_ends_and_the_exact_header(sent):
    _ds, _tracks, dest, info = sent
    text = _csv_text(dest)
    assert "\r" not in text and text.endswith("\n") and not text.endswith("\n\n")
    lines = text.split("\n")[:-1]
    assert lines[0] == "node_id,t,y,x,nucleus_id,parent_node_id"
    assert len(lines) - 1 == info.n_nodes == 3 * CELLS_PER_COPY


def test_named_cells_have_the_exact_node_id_parent_and_image_position(sent):
    ds, tracks, dest, _info = sent
    lines = _csv_text(dest).split("\n")
    # nucleus 1 at index 5, drifting field: image column 23, not the corrected 18
    assert "5000001,5,8.000,23.000,1,4000001" in lines
    corrected = tracks.links[(tracks.links["fov"] == FOV) & (tracks.links["timepoint"] == ds.timepoints[5])
                             & (tracks.links["nucleus_id"] == 1)]
    assert corrected["corrected_col_px"].item() == 18.0
    # a division: nucleus 3 is born from nucleus 2 one frame earlier
    assert "4000003,4,20.000,16.000,3,3000002" in lines
    # a track's first cell has no parent: the raw text ends in the comma; so does the one after the gap
    assert "1,0,8.000,8.000,1," in lines
    assert "7000001,7,8.000,29.000,1," in lines
    # copy 2 (nucleus 27) at index 2: row 40 - 7 * 2, corrected column 168, raw 170
    assert "2000027,2,26.000,170.000,27,1000027" in lines


def test_every_row_agrees_with_the_per_cell_csv_and_the_store(sent):
    ds, tracks, dest, info = sent
    rows = _rows(dest)
    per_cell = _measurements(ds)
    mine = per_cell[per_cell["fov"] == FOV]
    index = {token: i for i, token in enumerate(ds.timepoints)}
    expected = {
        index[r.timepoint] * BASE + r.nucleus_id: (index[r.timepoint], r.shape_centroid_row, r.shape_centroid_col,
                                                   r.nucleus_id)
        for r in mine.itertuples()
    }
    assert rows["node_id"].tolist() == sorted(expected)
    got = {r.node_id: (r.t, r.y, r.x, r.nucleus_id) for r in rows.itertuples()}
    assert got == expected                               # the raw centroids, not the corrected ones
    links = tracks.links[tracks.links["fov"] == FOV]
    parent = {
        index[r.timepoint] * BASE + int(r.nucleus_id):
            None if pd.isna(r.prev_nucleus_id) else index[r.prev_timepoint] * BASE + int(r.prev_nucleus_id)
        for r in links.itertuples()
    }
    by_row = {r.node_id: (None if pd.isna(r.parent_node_id) else int(r.parent_node_id)) for r in rows.itertuples()}
    assert by_row == parent
    assert info.n_nodes == len(rows) == 3 * CELLS_PER_COPY
    assert info.n_links == int(rows["parent_node_id"].notna().sum()) == 3 * LINKS_PER_COPY


def test_a_cell_of_another_field_is_not_in_the_bundle(sent):
    ds, _tracks, dest, _info = sent
    per_cell = _measurements(ds)
    other = per_cell[(per_cell["fov"] == "001") & (per_cell["timepoint"] == ds.timepoints[6])]
    assert len(other) > 0                                  # field 001 has frames at the index field 002 lacks
    assert not (_rows(dest)["t"] == 6).any()


# ── bundle.json ────────────────────────────────────────────────────────────────────────────────────────────


def test_bundle_json_is_the_expected_dictionary(sent):
    ds, tracks, dest, info = sent
    written = json.loads((dest / "bundle.json").read_text(encoding="utf-8"))
    created = written.pop("created_at")
    assert created == CREATED
    frames = []
    with zipfile.ZipFile(ds.out_dir / f"{WELL}_out.zip") as archive:
        for token in ds.timepoints:
            name = f"exp_DAPI_{WELL}_{FOV}_{token}_labels.tif"
            if name in archive.namelist():
                entry = archive.getinfo(name)
                frames.append(f"{token}:{entry.CRC:08x}:{entry.file_size}")
            else:
                frames.append(None)
    assert written == {
        "format_version": 1,
        "session": SESSION,
        "well": WELL,
        "fov": FOV,
        "timepoints": list(ds.timepoints),
        "frames": frames,
        "node_id_base": 1_000_000,
        "shape_px": [64, 192],
        "n_nodes": 138,
        "n_links": 114,
        "nuclear_dtype": "uint16",
        "labels_dtype": "int32",
        "nuclear_token": "DAPI",
        "track_op_ids": [],
        "mask_op_ids": [],
    }
    assert frames[6] is None and sum(f is None for f in frames) == 1
    assert info == bc.BundleInfo(n_nodes=138, n_links=114, shape_px=(64, 192))


def test_the_manifest_records_the_ids_of_the_track_operations_it_was_sent_with_and_the_mask_ones_it_applied(tmp_path, memo):
    ds = _dataset(tmp_path)
    dest = tmp_path / "with-ids"
    _write(ds, _load(ds), dest, track_op_ids=["a" * 32, "b" * 32])
    written = json.loads((dest / "bundle.json").read_text(encoding="utf-8"))
    assert (written["track_op_ids"], written["mask_op_ids"]) == (["a" * 32, "b" * 32], [])


def test_a_record_on_another_base_gives_ids_on_that_base(tmp_path, memo):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    record = _record(tracks)
    record["parameters"]["node_id_base"] = 10_000_000
    dest = tmp_path / "wide"
    _write(ds, tracks, dest, record=record)
    lines = _csv_text(dest).split("\n")
    assert "50000001,5,8.000,23.000,1,40000001" in lines
    assert "40000003,4,20.000,16.000,3,30000002" in lines
    assert json.loads((dest / "bundle.json").read_text())["node_id_base"] == 10_000_000


# ── a stack plate, tracked under a Z handling ──────────────────────────────────────────────────────────────


def _as_two_plane_stacks(zip_path: Path, *, boost: int) -> None:
    """Replace each raw nuclear member of field ``002`` by two planes: the member itself, then it plus *boost*."""
    prefix = f"exp_DAPI_{WELL}_{FOV}_"
    with zipfile.ZipFile(zip_path) as archive:
        members = [(info.filename, archive.read(info.filename)) for info in archive.infolist()]
    with zipfile.ZipFile(zip_path, "w") as archive:
        for name, data in members:
            if name.startswith(prefix) and name.endswith(".tif"):
                frame = tifffile.imread(io.BytesIO(data))
                buffer = io.BytesIO()
                tifffile.imwrite(buffer, np.stack([frame, frame + np.uint16(boost)]), photometric="minisblack",
                                 metadata={"axes": "ZYX"})
                data = buffer.getvalue()
            archive.writestr(name, data)


def test_the_bundle_sends_the_frames_the_step_linked(tmp_path, memo):
    """A well tracked under ``max`` is sent as the maximum projection the step linked, not as page 0."""
    ds = _dataset(tmp_path)
    _as_two_plane_stacks(ds.in_dir / f"{WELL}.zip", boost=700)
    tracks = _load(ds)
    record = _record(tracks)
    record["provenance"]["z"] = {
        "handling": "max", "plane_index": None, "range_index": None, "step_every": 1, "phase_plane": False}
    dest = tmp_path / "max"
    _write(ds, tracks, dest, record=record)
    nuclear = tifffile.imread(dest / "nuclear.tif")
    assert nuclear.dtype == np.uint16
    assert nuclear[5, 8, 23] == 1500 + 700        # plane 1 is brighter everywhere, so the maximum is plane 1
    assert nuclear[5, 0, 0] == 100 + 700
    # Under `plane` 0 the same bundle holds plane 0, so the frames really do follow the record's handling.
    record["provenance"]["z"] = {**record["provenance"]["z"], "handling": "plane", "plane_index": 0}
    other = tmp_path / "plane0"
    _write(ds, tracks, other, record=record)
    assert tifffile.imread(other / "nuclear.tif")[5, 8, 23] == 1500


_FOCUS_BLUR = 5


def _as_focus_stacks(zip_path: Path) -> None:
    """Replace each raw nuclear member of field ``002`` by three planes: the member blurred, the member itself (the
    sharp plane) and the member blurred and raised by 700 (the brightest).

    The blur is wide enough that the shared best-focus score (``pipeline.zstack.best_focus_index``, a LoG at nucleus
    scale) picks the sharp plane; a narrow blur leaves a blob the LoG answers to more strongly than to the sharp
    frame's small features, and the test would then measure the score rather than which plane the bundle sends."""
    from scipy import ndimage

    prefix = f"exp_DAPI_{WELL}_{FOV}_"
    with zipfile.ZipFile(zip_path) as archive:
        members = [(info.filename, archive.read(info.filename)) for info in archive.infolist()]
    with zipfile.ZipFile(zip_path, "w") as archive:
        for name, data in members:
            if name.startswith(prefix) and name.endswith(".tif"):
                frame = tifffile.imread(io.BytesIO(data))
                blurred = np.rint(ndimage.gaussian_filter(frame.astype(np.float64), _FOCUS_BLUR)).astype(np.uint16)
                buffer = io.BytesIO()
                tifffile.imwrite(buffer, np.stack([blurred, frame, blurred + np.uint16(700)]),
                                 photometric="minisblack", metadata={"axes": "ZYX"})
                data = buffer.getvalue()
            archive.writestr(name, data)


def test_the_bundle_sends_the_phase_channels_own_plane_when_the_step_took_it(tmp_path, memo):
    ds = _dataset(tmp_path)
    _as_focus_stacks(ds.in_dir / f"{WELL}.zip")
    tracks = _load(ds)
    record = _record(tracks)
    z = {"handling": "max", "plane_index": None, "range_index": None, "step_every": 1, "phase_plane": True}
    record["provenance"]["z"] = z
    dest = tmp_path / "phase"
    _write(ds, tracks, dest, record=record)
    nuclear = tifffile.imread(dest / "nuclear.tif")
    assert nuclear[5, 8, 23] == 1500 and nuclear[5, 0, 0] == 100      # the sharp plane, exactly
    record["provenance"]["z"] = {**z, "phase_plane": False}
    other = tmp_path / "nophase"
    _write(ds, tracks, other, record=record)
    assert tifffile.imread(other / "nuclear.tif")[5, 0, 0] == 800     # the maximum projection: the raised plane


def test_a_record_with_no_z_sends_page_zero_as_a_format_1_record_always_did(tmp_path, memo):
    ds = _dataset(tmp_path)
    _as_two_plane_stacks(ds.in_dir / f"{WELL}.zip", boost=700)
    tracks = _load(ds)
    record = _record(tracks)
    record["format_version"] = 1
    del record["provenance"]["z"]
    dest = tmp_path / "format1"
    _write(ds, tracks, dest, record=record)
    assert tifffile.imread(dest / "nuclear.tif")[5, 8, 23] == 1500


# ── corrections already applied ────────────────────────────────────────────────────────────────────────────


def test_applied_corrections_are_in_the_links_and_a_deleted_cell_has_no_row_but_keeps_its_mask(tmp_path, memo):
    ds = _dataset(tmp_path)
    sums = _sums(ds)
    cut = (FOV, ds.timepoints[5], 1)
    gone = (FOV, ds.timepoints[3], 2)          # the mother of nuclei 3 and 4
    append_ops(ds.out_dir, WELL, [
        {"op": "cut", "cell": list(cut), "frames": {cut[1]: sums[(FOV, cut[1])]}},
        {"op": "delete", "cell": list(gone), "frames": {gone[1]: sums[(FOV, gone[1])]}},
    ])
    tracks = _load(ds)
    assert tracks.edit_report.applied and not tracks.edit_report.not_applicable
    dest = tmp_path / "edited"
    info = _write(ds, tracks, dest)
    lines = _csv_text(dest).split("\n")
    assert "5000001,5,8.000,23.000,1," in lines                   # the cut child: empty parent
    assert not [ln for ln in lines if ln.startswith("3000002,")]  # the deleted cell has no row
    assert "4000003,4,20.000,16.000,3," in lines                  # its two daughters lost their parent
    assert "4000004,4,30.000,16.000,4," in lines
    assert "2000002,2,24.000,14.000,2,1000002" in lines           # the cell before it is untouched
    assert info.n_nodes == 137 and info.n_links == 110
    labels = tifffile.imread(dest / "labels.tif")
    assert 2 in np.unique(labels[3])                              # its mask is still in the stack
    assert json.loads((dest / "bundle.json").read_text())["n_nodes"] == 137


# ── what is refused, and writes nothing ────────────────────────────────────────────────────────────────────


def test_a_record_without_the_nuclear_token_is_refused_with_that_sentence_and_writes_nothing(tmp_path, memo):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    record = _record(tracks)
    del record["provenance"]["nuclear_token"]
    dest = tmp_path / "none"
    with pytest.raises(bc.BundleRefused) as caught:
        _write(ds, tracks, dest, record=record)
    assert str(caught.value) == (
        "The tracking record of A02 does not say how its images are named, so the field cannot be sent."
    )
    assert os.listdir(dest) == []


@pytest.mark.parametrize(("where", "key"), [("parameters", "filename_schema"), ("parameters", "filename_sep")])
def test_a_record_without_the_schema_or_separator_is_refused_the_same_way(tmp_path, memo, where, key):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    record = _record(tracks)
    del record[where][key]
    dest = tmp_path / "none"
    with pytest.raises(bc.BundleRefused, match="does not say how its images are named"):
        _write(ds, tracks, dest, record=record)
    assert os.listdir(dest) == []


def test_a_field_the_reader_skips_is_refused_with_the_readers_own_sentence(tmp_path, memo):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    source = ds.in_dir / f"{WELL}.zip"
    stripped = tmp_path / "stripped" / f"{WELL}.zip"
    stripped.parent.mkdir()
    dropped = f"exp_DAPI_{WELL}_{FOV}_{ds.timepoints[0]}.tif"
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(stripped, "w") as after:
        for info in before.infolist():
            if info.filename != dropped:
                after.writestr(info, before.read(info.filename))
    dest = tmp_path / "none"
    dest.mkdir()
    with pytest.raises(bc.BundleRefused) as caught:
        bc.write_bundle(dest, well=WELL, fov=FOV, in_zip=stripped, out_zip=ds.out_dir / f"{WELL}_out.zip",
                        record=_record(tracks), cells=tracks.links, frame_checksums=_sums(ds),
                        session=SESSION, created_at=CREATED)
    assert str(caught.value) == (
        f"no raw image {dropped} in {WELL}.zip for exp_DAPI_{WELL}_{FOV}_{ds.timepoints[0]}_labels.tif"
    )
    assert os.listdir(dest) == []


def _refused(ds, tracks, tmp_path, sentence, **kwargs):
    """Write with what the keyword arguments change; the refusal is exactly *sentence* and nothing was written."""
    dest = tmp_path / "refused"
    try:
        _write(ds, tracks, dest, **kwargs)
    except bc.BundleRefused as err:
        assert str(err) == sentence
    else:
        raise AssertionError(f"the bundle was written; it should have been refused with: {sentence}")
    assert os.listdir(dest) == []


def _tp5_cell(tracks, **changes):
    """The link table with nucleus 1 of field 002 at index 5 changed as *changes* say."""
    cells = tracks.links.copy()
    at = (cells["fov"] == FOV) & (cells["nucleus_id"] == 1) & (cells["timepoint"] == "02h30m")
    assert at.sum() == 1
    for column, value in changes.items():
        cells.loc[at, column] = value
    return cells


def test_a_cell_with_no_drift_entry_is_refused_and_not_given_a_zero_shift(tmp_path, memo):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    record = _record(tracks)
    del record["fields"][FOV]["drift"]["02h30m"]
    _refused(ds, tracks, tmp_path, "The tracking record of A02 has no drift for field 002 at 02h30m, so the "
             "cells' positions in the images cannot be given.", record=record)


def test_a_frame_with_no_checksum_is_refused_and_not_written_as_a_missing_frame(tmp_path, memo):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    sums = {key: value for key, value in _sums(ds).items() if key != (FOV, "02h30m")}
    _refused(ds, tracks, tmp_path, "Field 002 at 02h30m has no checksum, so the field cannot be sent.", sums=sums)


def test_a_cell_at_a_timepoint_the_well_does_not_have_is_refused(tmp_path, memo):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    _refused(ds, tracks, tmp_path, "Cell 1 of field 002 is at 99h99m, which is not a timepoint of the well.",
             cells=_tp5_cell(tracks, timepoint="99h99m"))


def test_a_parent_at_a_timepoint_the_well_does_not_have_is_refused_and_not_dropped(tmp_path, memo):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    _refused(ds, tracks, tmp_path,
             "Cell 1 of field 002 follows a cell at 99h99m, which is not a timepoint of the well.",
             cells=_tp5_cell(tracks, prev_timepoint="99h99m"))


def test_a_parent_with_no_row_is_refused_and_not_written_as_a_dangling_id(tmp_path, memo):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    cells = tracks.links
    gone = (cells["fov"] == FOV) & (cells["nucleus_id"] == 1) & (cells["timepoint"] == "02h00m")
    assert gone.sum() == 1
    _refused(ds, tracks, tmp_path,
             "Cell 1 of field 002 follows a cell that is not in the field's tracks, so the field cannot be sent.",
             cells=cells[~gone])


@pytest.mark.parametrize("session", ["", "0123456789ABCDEF0123456789ABCDEF", "0123456789abcdef", "0" * 33, "g" * 32])
def test_a_session_that_is_not_32_lower_case_hex_digits_is_refused_and_nothing_is_written(tmp_path, memo, session):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    _refused(ds, tracks, tmp_path, "The bundle's session must be 32 lower-case hexadecimal digits.", session=session)


def test_bundle_json_is_written_last_and_after_the_three_files_it_describes(tmp_path, memo, monkeypatch):
    ds = _dataset(tmp_path)
    tracks = _load(ds)
    dest = tmp_path / "order"
    seen = []
    real = bc.write_json_atomic

    def spy(path, data, **kwargs):
        seen.append(sorted(os.listdir(dest)))
        return real(path, data, **kwargs)

    monkeypatch.setattr(bc, "write_json_atomic", spy)
    _write(ds, tracks, dest)
    assert seen == [["labels.tif", "links.csv", "nuclear.tif"]]


# ── a hand-built well: string order, and the editor's limit ────────────────────────────────────────────────


def _mini(tmp_path, tokens, field_tokens, *, fov="001", value=lambda t: 7, label=lambda t: 5, size=4, base=BASE,
          nucleus=lambda t: 5):
    """A one-well, one-field archive pair of ``size`` x ``size`` frames and the record and links that describe it.

    The raw frame at timepoint ``t`` is filled with ``value(t)``, its label frame with ``label(t)``. The link table
    holds one cell per field timepoint, each the successor of the one before.
    """
    in_zip, out_zip = tmp_path / "A01.zip", tmp_path / "A01_out.zip"
    with zipfile.ZipFile(in_zip, "w") as zin, zipfile.ZipFile(out_zip, "w") as zout:
        for token in field_tokens:
            raw, lab = io.BytesIO(), io.BytesIO()
            tifffile.imwrite(raw, np.full((size, size), value(token), np.uint16))
            tifffile.imwrite(lab, np.full((size, size), label(token), np.int32))
            zin.writestr(f"exp_DAPI_A01_{fov}_{token}.tif", raw.getvalue())
            zout.writestr(f"exp_DAPI_A01_{fov}_{token}_labels.tif", lab.getvalue())
    record = {
        "well": "A01", "timepoints": list(tokens),
        "provenance": {"nuclear_token": "DAPI"},
        "parameters": {"node_id_base": base, "filename_schema": SCHEMA, "filename_sep": "_"},
        "fields": {fov: {"drift": {t: [0, 0] for t in field_tokens}}},
    }
    cells = pd.DataFrame({
        "fov": pd.array([fov] * len(field_tokens), dtype="string"),
        "timepoint": pd.array(list(field_tokens), dtype="string"),
        "nucleus_id": pd.array([nucleus(t) for t in field_tokens], dtype="Int64"),
        "prev_timepoint": pd.array([None, *field_tokens[:-1]], dtype="string"),
        "prev_nucleus_id": pd.array([None, *[nucleus(t) for t in field_tokens[:-1]]], dtype="Int64"),
        "corrected_row_px": [1.0] * len(field_tokens),
        "corrected_col_px": [2.0] * len(field_tokens),
    })
    sums = tt.frame_checksums(out_zip, schema=SCHEMA, sep="_")
    return in_zip, out_zip, record, cells, sums


def _mini_write(dest, in_zip, out_zip, record, cells, sums, fov="001"):
    dest.mkdir(exist_ok=True)
    return bc.write_bundle(dest, well="A01", fov=fov, in_zip=in_zip, out_zip=out_zip, record=record, cells=cells,
                           frame_checksums=sums, session=SESSION, created_at=CREATED)


def test_a_three_timepoint_field_is_written_as_three_pages(tmp_path):
    """Three timepoints is the depth at which tifffile stores a (3, H, W) array as ONE planar-RGB page."""
    tokens = ["T1", "T2", "T3"]
    in_zip, out_zip, record, cells, sums = _mini(tmp_path, tokens, tokens)
    dest = tmp_path / "b"
    _mini_write(dest, in_zip, out_zip, record, cells, sums)
    for name in ("labels.tif", "nuclear.tif"):
        with tifffile.TiffFile(dest / name) as tif:
            assert len(tif.pages) == 3, name
            assert "S" not in tif.series[0].axes, name


def test_frames_are_placed_by_timepoint_not_by_string_order_or_by_position(tmp_path):
    well = [f"T{i}" for i in range(1, 12)]            # T1 ... T11: as strings T10 and T11 sort before T2
    field = ["T2", "T10"]
    in_zip, out_zip, record, cells, sums = _mini(
        tmp_path, well, field, value=lambda t: {"T2": 7, "T10": 9}[t], label=lambda t: {"T2": 2, "T10": 10}[t],
        nucleus=lambda t: {"T2": 2, "T10": 10}[t])
    dest = tmp_path / "b"
    _mini_write(dest, in_zip, out_zip, record, cells, sums)
    nuclear = tifffile.imread(dest / "nuclear.tif")
    labels = tifffile.imread(dest / "labels.tif")
    assert nuclear.shape == labels.shape == (11, 4, 4)
    assert {i: int(nuclear[i, 0, 0]) for i in range(11)} == {**{i: 0 for i in range(11)}, 1: 7, 9: 9}
    assert {i: int(labels[i, 0, 0]) for i in range(11)} == {**{i: 0 for i in range(11)}, 1: 2, 9: 10}
    frames = json.loads((dest / "bundle.json").read_text())["frames"]
    assert [f is not None for f in frames] == [i in (1, 9) for i in range(11)]
    assert _csv_text(dest) == (
        "node_id,t,y,x,nucleus_id,parent_node_id\n"
        "1000002,1,1.000,2.000,2,\n"
        "9000010,9,1.000,2.000,10,1000002\n"
    )


def test_the_largest_node_id_the_editor_can_hold_is_written_and_one_more_is_refused(tmp_path):
    well = [f"T{i}" for i in range(1, 216)]           # 215 timepoints: the last has index 214
    base = 10_000_000
    exact = 7_483_647                                 # 214 * 10_000_000 + 7_483_647 == 2_147_483_647
    assert 214 * base + exact == tt.MAX_EDITOR_NODE_ID

    in_zip, out_zip, record, cells, sums = _mini(
        tmp_path, well, ["T1", "T215"], base=base, nucleus=lambda t: exact if t == "T215" else 3,
        label=lambda t: exact if t == "T215" else 3)
    other_field = cells.iloc[[1]].assign(fov=pd.array(["002"], dtype="string"),
                                         nucleus_id=pd.array([base - 1], dtype="Int64"))
    both = pd.concat([cells, other_field], ignore_index=True)
    assert bc.max_node_id(both, record, "001") == tt.MAX_EDITOR_NODE_ID       # field 002's id is not counted
    dest = tmp_path / "fits"
    try:
        _mini_write(dest, in_zip, out_zip, record, both, sums)
    except bc.BundleRefused as err:
        raise AssertionError(f"a node id of exactly {tt.MAX_EDITOR_NODE_ID} fits and was refused: {err}") from err
    rows = _rows(dest)
    assert rows["node_id"].tolist() == [3, tt.MAX_EDITOR_NODE_ID]
    assert tifffile.imread(dest / "labels.tif").dtype == np.int32

    over = both.copy()
    over.loc[over["fov"] == "001", "nucleus_id"] = pd.array([3, exact + 1], dtype="Int64")
    assert bc.max_node_id(over, record, "001") == tt.MAX_EDITOR_NODE_ID + 1 == 2_147_483_648
    refused = tmp_path / "over"
    refused.mkdir()
    with pytest.raises(bc.BundleRefused) as caught:
        bc.write_bundle(refused, well="A01", fov="001", in_zip=tmp_path / "missing.zip",
                        out_zip=tmp_path / "missing_out.zip", record=record, cells=over, frame_checksums=sums,
                        session=SESSION, created_at=CREATED)
    assert str(caught.value) == (
        "This field cannot be sent for correction: its movie has more timepoints than Motile Tracker can number."
    )
    assert os.listdir(refused) == []


def test_max_node_id_is_the_last_timepoint_times_the_base_plus_the_largest_nucleus_of_the_field():
    cells = pd.DataFrame({
        "fov": pd.array(["001", "001", "002"], dtype="string"),
        "nucleus_id": pd.array([4, 9, 77], dtype="Int64"),
    })
    record = {"timepoints": ["a", "b", "c", "d"], "parameters": {"node_id_base": 1000}}
    assert bc.max_node_id(cells, record, "001") == 3 * 1000 + 9
    assert bc.max_node_id(cells, record, "002") == 3 * 1000 + 77
    assert bc.max_node_id(cells, record, "003") == 3 * 1000      # no cell: the largest nucleus counts as 0


# ── reading the return ─────────────────────────────────────────────────────────────────────────────────────


def _returned(dest: Path, *, session=SESSION, shape=(12, 64, 192), links="node_id,t,parent_node_id\n1,0,\n"):
    folder = dest / "returned"
    folder.mkdir(exist_ok=True)
    (folder / "links.csv").write_text(links, encoding="utf-8")
    tifffile.imwrite(folder / "labels.tif", np.full(shape, 3, np.int32))
    (folder / "done.json").write_text(json.dumps({"format_version": 1, "session": session, "n_nodes": 1}))


def test_nothing_is_returned_until_done_json_exists(sent):
    _ds, _tracks, dest, _info = sent
    assert bc.read_returned(dest) is None
    (dest / "returned").mkdir()
    (dest / "returned" / "links.csv").write_text("node_id,t,parent_node_id\n")
    tifffile.imwrite(dest / "returned" / "labels.tif", np.zeros((12, 64, 192), np.int32))
    assert bc.read_returned(dest) is None            # files without done.json are a return still being written


def test_a_return_of_this_bundle_is_read_as_integers_with_na_for_a_missing_parent(sent):
    _ds, _tracks, dest, _info = sent
    _returned(dest, links="node_id,t,parent_node_id\n1,0,\n2000001,2,1000001\n2000001,2,1000002\n")
    got = bc.read_returned(dest)
    assert got.done == {"format_version": 1, "session": SESSION, "n_nodes": 1}
    assert got.links.columns.tolist() == ["node_id", "t", "parent_node_id"]
    assert [str(d) for d in got.links.dtypes] == ["Int64", "Int64", "Int64"]
    assert got.links["node_id"].tolist() == [1, 2000001, 2000001]
    assert got.links["parent_node_id"].tolist() == [pd.NA, 1000001, 1000002]
    assert got.labels.dtype == np.int32 and got.labels.shape == (12, 64, 192) and (got.labels == 3).all()


def test_a_return_of_another_session_is_rejected_with_that_sentence(sent):
    _ds, _tracks, dest, _info = sent
    _returned(dest, session="f" * 32)
    with pytest.raises(bc.ReturnRejected) as caught:
        bc.read_returned(dest)
    assert str(caught.value) == "The returned files do not belong to this bundle and were not read."


@pytest.mark.parametrize("shape", [(11, 64, 192), (12, 192, 64), (12, 64, 191)], ids=["frames", "transposed", "column"])
def test_a_returned_stack_of_another_shape_is_rejected_even_when_it_has_as_many_pixels(sent, shape):
    _ds, _tracks, dest, _info = sent
    _returned(dest, shape=shape)
    with pytest.raises(bc.ReturnRejected) as caught:
        bc.read_returned(dest)
    assert str(caught.value) == (
        "The returned label stack has a different size from the one that was sent and was not read."
    )


def test_a_return_that_lacks_a_file_is_rejected_and_not_read(sent):
    _ds, _tracks, dest, _info = sent
    _returned(dest)
    (dest / "returned" / "links.csv").unlink()
    with pytest.raises(bc.ReturnRejected) as caught:
        bc.read_returned(dest)
    assert str(caught.value) == "The returned files are incomplete and were not read."


def _expect_incomplete(dest):
    with pytest.raises(bc.ReturnRejected) as caught:
        bc.read_returned(dest)
    assert str(caught.value) == "The returned files are incomplete and were not read."


def test_a_returned_labels_file_that_is_not_a_tiff_is_rejected_not_leaked(sent):
    _ds, _tracks, dest, _info = sent
    _returned(dest)
    (dest / "returned" / "labels.tif").write_bytes(b"this is not a tiff file at all")
    _expect_incomplete(dest)


def test_a_returned_labels_file_that_is_missing_is_rejected(sent):
    _ds, _tracks, dest, _info = sent
    _returned(dest)
    (dest / "returned" / "labels.tif").unlink()
    _expect_incomplete(dest)


@pytest.mark.parametrize("links", [
    "node_id,t,parent_node_id\n1.5,0,\n",        # an id that is not an integer
    "node_id,t\n1,0\n",                          # no parent column
    "node_id,t,parent_node_id,extra\n1,0,,9\n",  # a column that is not expected
    "node_id,parent_node_id,t\n1,,0\n",          # the columns in another order
], ids=["non-integer", "no-parent-column", "extra-column", "other-order"])
def test_returned_links_of_another_shape_are_rejected_not_leaked(sent, links):
    _ds, _tracks, dest, _info = sent
    _returned(dest, links=links)
    _expect_incomplete(dest)


@pytest.mark.parametrize("shape_px", [["a", 2], [64], "64x192", [64.5, 192], None], ids=str)
def test_a_bundle_json_with_a_malformed_shape_is_rejected_not_leaked(sent, shape_px):
    _ds, _tracks, dest, _info = sent
    manifest = json.loads((dest / "bundle.json").read_text())
    manifest["shape_px"] = shape_px
    (dest / "bundle.json").write_text(json.dumps(manifest))
    _returned(dest)
    _expect_incomplete(dest)


# ── the effective masks (row R1, decision 8) ──────────────────────────────────────────────────────────────────


EDITED_INDEX = 5       # field 002's index 5 holds nucleus 1 (see the label-stack test above)


def _archive_frame(ds, index: int) -> np.ndarray:
    with zipfile.ZipFile(ds.out_dir / f"{WELL}_out.zip") as archive:
        name = f"exp_DAPI_{WELL}_{FOV}_{ds.timepoints[index]}_labels.tif"
        return tifffile.imread(io.BytesIO(archive.read(name)))


def _mask_op(ds, index: int, kind: str = "delete", **keys) -> dict:
    from review.persistence import mask_edits

    token = ds.timepoints[index]
    op = {"op": kind, "fov": FOV, "timepoint": token, "frames": {token: _sums(ds)[(FOV, token)]},
          "source": "all-well", "batch": "b1", **keys}
    (op_id,) = mask_edits.append_ops(ds.out_dir, WELL, [op])
    return dict(op, id=op_id)


def test_an_edited_mask_is_in_the_bundle_s_labels_pixel_for_pixel_and_its_id_is_recorded(tmp_path, memo):
    """Delete nucleus 1 at one frame, send, read labels.tif back: that frame is the archive's with the cell's pixels
    zeroed, every other frame is the archive's untouched, and the manifest names the operation."""
    ds = _dataset(tmp_path)
    original = _archive_frame(ds, EDITED_INDEX)
    assert (original == 1).sum() > 0
    op = _mask_op(ds, EDITED_INDEX, label=1)
    dest = tmp_path / "edited"
    _write(ds, _load(ds), dest)

    labels = tifffile.imread(dest / "labels.tif")
    expected = original.copy()
    expected[expected == 1] = 0
    assert np.array_equal(labels[EDITED_INDEX], expected) and not np.array_equal(labels[EDITED_INDEX], original)
    for i in range(len(ds.timepoints)):
        if i not in (EDITED_INDEX, 6):
            assert np.array_equal(labels[i], _archive_frame(ds, i)), i
    assert json.loads((dest / "bundle.json").read_text(encoding="utf-8"))["mask_op_ids"] == [op["id"]]


def test_a_stale_operation_is_not_sent_and_its_id_is_not_recorded(tmp_path, memo):
    from review.persistence import mask_edits

    ds = _dataset(tmp_path)
    original = _archive_frame(ds, EDITED_INDEX)
    stale = _mask_op(ds, EDITED_INDEX, label=1)
    path = mask_edits.mask_edits_path(ds.out_dir, WELL)       # the operation was made on an image that has since changed
    document = json.loads(path.read_text(encoding="utf-8"))
    document["ops"][0]["frames"] = {ds.timepoints[EDITED_INDEX]: "deadbeef"}
    path.write_text(json.dumps(document), encoding="utf-8")
    live = _mask_op(ds, 4, label=1)                          # and one that applies, on another frame
    dest = tmp_path / "stale"
    _write(ds, _load(ds), dest)
    labels = tifffile.imread(dest / "labels.tif")
    assert np.array_equal(labels[EDITED_INDEX], original)
    assert (labels[4] == 1).sum() == 0 and (_archive_frame(ds, 4) == 1).sum() > 0
    assert json.loads((dest / "bundle.json").read_text(encoding="utf-8"))["mask_op_ids"] == [live["id"]]
    assert stale["id"] != live["id"]


def test_an_operation_addressing_the_field_by_its_normalised_token_is_applied_and_recorded(tmp_path, memo):
    ds = _dataset(tmp_path)
    op = _mask_op(ds, EDITED_INDEX, label=1, fov="2")
    dest = tmp_path / "normalised"
    _write(ds, _load(ds), dest)
    assert not (tifffile.imread(dest / "labels.tif")[EDITED_INDEX] == 1).any()
    assert json.loads((dest / "bundle.json").read_text(encoding="utf-8"))["mask_op_ids"] == [op["id"]]


@pytest.mark.parametrize("text, reason", [
    ('{"format_version": 99, "ops": []}', "was written by a newer All-Well and is not applied"),
    ("{not json", "could not be read and is not applied"),
])
def test_a_field_whose_mask_file_cannot_be_used_is_refused_and_nothing_is_written(tmp_path, memo, text, reason):
    from review.persistence import mask_edits

    ds = _dataset(tmp_path)
    mask_edits.mask_edits_path(ds.out_dir, WELL).write_text(text, encoding="utf-8")
    dest = tmp_path / "refused-mask-file"
    with pytest.raises(bc.BundleRefused, match=reason) as caught:
        _write(ds, _load(ds), dest)
    assert f"The mask corrections file for {WELL}" in str(caught.value)
    assert str(caught.value).endswith(f"so field {FOV} cannot be sent.")
    assert os.listdir(dest) == []


def test_the_viewer_and_the_bundle_see_the_same_pixels_of_an_edited_frame(tmp_path, memo, monkeypatch):
    """``_film_load`` reads its mask through ``load_effective_mask``; the bundle writes ``effective_frame``'s. Both read
    the archive's frame and the same file, so the two images must be one."""
    from types import SimpleNamespace

    from review.data import effective_mask, frame_load

    ds = _dataset(tmp_path)
    _mask_op(ds, EDITED_INDEX, label=1)
    dest = tmp_path / "same"
    _write(ds, _load(ds), dest)
    sent = tifffile.imread(dest / "labels.tif")[EDITED_INDEX]
    monkeypatch.setattr(frame_load, "load_mask_array", lambda *a, **k: _archive_frame(ds, EDITED_INDEX).astype(np.int32))
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(
        data_dir=str(ds.out_dir), pipeline_info={"schema": SCHEMA, "separator": SEPARATOR})))
    seen = effective_mask.load_effective_mask(ctx, {}, WELL, ds.timepoints[EDITED_INDEX], FOV)
    assert np.array_equal(seen, sent) and not (seen == 1).any() and (_archive_frame(ds, EDITED_INDEX) == 1).any()


def test_the_editor_and_the_bundle_see_the_same_pixels_of_an_edited_frame(tmp_path, memo, monkeypatch):
    """The editor draws from ``controller.frame_mask``, which reads through ``load_effective_mask`` as the viewer does;
    the bundle writes ``effective_frame``'s. An editor that applied the saved operations its own way, or not at all,
    would draw a frame Motile Tracker never receives."""
    from types import SimpleNamespace

    from review.data import frame_load
    from review.features.tracking import _frame_masks, controller

    ds = _dataset(tmp_path)
    _mask_op(ds, EDITED_INDEX, label=1)
    dest = tmp_path / "same"
    _write(ds, _load(ds), dest)
    sent = tifffile.imread(dest / "labels.tif")[EDITED_INDEX]
    monkeypatch.setattr(frame_load, "load_mask_array", lambda *a, **k: _archive_frame(ds, EDITED_INDEX).astype(np.int32))
    monkeypatch.setattr(_frame_masks, "_prime", lambda *a, **k: None)          # the listing scan; the archive read is stubbed above
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(
        data_dir=str(ds.out_dir), pipeline_info={"schema": SCHEMA, "separator": SEPARATOR})))
    drawn = controller.frame_mask(ctx, WELL, FOV, ds.timepoints[EDITED_INDEX])
    assert np.array_equal(drawn, sent) and not (drawn == 1).any() and (_archive_frame(ds, EDITED_INDEX) == 1).any()


# ── a whole-volume run's field (row K9) ───────────────────────────────────────────────────────────────────

VOLUME_FOV = "001"


def _volume_dataset(tmp_path, **kwargs):
    """K11's volume fixture, five timepoints (cell 1 sinks one plane at index 4 and cell 7 rises one at index 3), depth 5, a
    Z step of 2.0 µm and a pixel size of 0.65 µm, one copy of the script (field ``001`` is 64 x 64, with no drift)."""
    kwargs.setdefault("n_timepoints", 5)
    kwargs.setdefault("depth", 5)
    kwargs.setdefault("z_step_um", 2.0)
    kwargs.setdefault("pixel_size_um", 0.65)
    kwargs.setdefault("gap_fov", None)
    return _dataset(tmp_path, copies={WELL: 1}, **kwargs)


def _volume_bundle(tmp_path, **kwargs):
    ds = _volume_dataset(tmp_path, **kwargs)
    tracks = _load(ds)
    dest = tmp_path / "volume-bundle"
    info = _write(ds, tracks, dest, fov=VOLUME_FOV)
    return ds, tracks, dest, info


def test_a_volume_bundle_is_four_dimensional_with_its_scale(tmp_path, memo):
    """Rules out: a bundle that stays ``(T, Y, X)`` (it cannot be built: the writer raised), one that is four-dimensional
    and states no scale (Motile Tracker then draws every plane one pixel apart), and one that states a hard-coded scale."""
    ds, _tracks, dest, info = _volume_bundle(tmp_path)
    nuclear, labels = tifffile.imread(dest / "nuclear.tif"), tifffile.imread(dest / "labels.tif")
    assert nuclear.shape == labels.shape == (5, 5, 64, 64)
    assert nuclear.dtype == np.uint16 and labels.dtype == np.int32
    manifest = json.loads((dest / "bundle.json").read_text(encoding="utf-8"))
    assert manifest["format_version"] == 2
    assert manifest["shape_vox"] == [5, 64, 64] and manifest["shape_px"] == [64, 64]
    assert manifest["plane_indices"] == [0, 1, 2, 3, 4]
    assert manifest["scale"] == [1.0, 2.0, 0.65, 0.65]          # t, z, y, x: the record's 2.0 µm and 0.65 µm
    assert info.shape_px == (64, 64)
    assert sorted(p.name for p in dest.iterdir()) == FILES


def test_a_volume_bundle_holds_each_cell_on_the_planes_the_script_puts_it(tmp_path, memo):
    """Cell 1 (nucleus 1, centre row 8, column 8 + 2 i) is a box three planes deep centred on plane 1 and, from index 4, on
    plane 2 (the fixture script's ``_zpos``); cell 7 (row 40 - 7 i, column 40) rises from plane 3 to plane 2 at index 3. The
    labels say it where the script does, and the cell that moved in Z is on different planes at the two timepoints."""
    _ds, _tracks, dest, _info = _volume_bundle(tmp_path)
    labels = tifffile.imread(dest / "labels.tif")
    assert labels[0, :, 8, 8].tolist() == [1, 1, 1, 0, 0]
    assert labels[3, :, 8, 14].tolist() == [1, 1, 1, 0, 0]
    assert labels[4, :, 8, 16].tolist() == [0, 1, 1, 1, 0]      # sank one plane
    assert labels[2, :, 26, 40].tolist() == [0, 0, 7, 7, 7]
    assert labels[3, :, 19, 40].tolist() == [0, 7, 7, 7, 0]   # rose one plane


def test_the_z_scale_is_per_stored_plane_when_planes_were_cut_evenly(tmp_path, memo):
    """Planes 2, 4, 6, 8, 10 of an acquisition 2.0 µm apart are 4.0 µm apart. Rules out a scale that is the record's per-
    acquired-plane step unmultiplied by the gap (2.0), and one that is the stored step taken from the typed Z step."""
    ds = _volume_dataset(tmp_path, plane_indices=(1, 3, 5, 7, 9))
    dest = tmp_path / "cut"
    _write(ds, _load(ds), dest, fov=VOLUME_FOV)
    manifest = json.loads((dest / "bundle.json").read_text(encoding="utf-8"))
    assert manifest["plane_indices"] == [1, 3, 5, 7, 9]
    assert manifest["scale"] == [1.0, 4.0, 0.65, 0.65]


def test_a_volume_without_a_pixel_size_is_sent_in_voxels_and_says_no_scale(tmp_path, memo):
    """The record states no pixel size, so it states no scale: ``null`` and not a scale of 1 µm a pixel. Rules out a
    manifest that invents the missing number."""
    ds = _volume_dataset(tmp_path, pixel_size_um=None)
    dest = tmp_path / "no-pixel-size"
    _write(ds, _load(ds), dest, fov=VOLUME_FOV)
    manifest = json.loads((dest / "bundle.json").read_text(encoding="utf-8"))
    assert manifest["format_version"] == 2 and manifest["scale"] is None


def test_an_unevenly_cut_volume_is_refused_with_the_reason_and_nothing_is_written(tmp_path, memo):
    """Planes 3, 5, 6, 8 and 11 have no one spacing. Rules out the uncaught ``ValueError`` the writer raised on every volume, a
    refusal that names the planes by index (2, 4, 5, 7, 10), and one that sends the stack with a wrong scale."""
    ds = _volume_dataset(tmp_path, plane_indices=(2, 4, 5, 7, 10))
    dest = tmp_path / "uneven"
    dest.mkdir()
    with pytest.raises(bc.BundleRefused) as refused:
        bc.write_bundle(
            dest, well=WELL, fov=VOLUME_FOV, in_zip=ds.in_dir / f"{WELL}.zip", out_zip=ds.out_dir / f"{WELL}_out.zip",
            record=_record(_load(ds)), cells=_load(ds).links, frame_checksums=_sums(ds), session=SESSION, created_at=CREATED)
    assert str(refused.value) == "Motile Tracker needs evenly spaced planes; this dataset keeps planes 3, 5 to 6, 8, 11."
    assert list(dest.iterdir()) == []


def test_a_2d_bundle_is_still_format_1(sent):
    """Rules out bumping the format for a 2-D bundle too, which would make an older launcher refuse every 2-D run, and a 2-D
    manifest that gains a volume key."""
    _ds, _tracks, dest, _info = sent
    manifest = json.loads((dest / "bundle.json").read_text(encoding="utf-8"))
    assert manifest["format_version"] == 1
    assert not {"shape_vox", "plane_indices", "scale"} & set(manifest)
    assert tifffile.imread(dest / "labels.tif").shape == (12, 64, 192)


def test_a_volume_bundle_applies_a_saved_pixel_correction_to_the_acquisition_plane_it_names(tmp_path, memo):
    """A correction drawn on acquisition plane 5 lands on the page that holds plane 5 (the third of 1, 3, 5, 7, 9), not on page
    5 (which does not exist). Rules out sending the effective volume with its pages addressed by position."""
    from review.persistence import mask_edits

    ds = _volume_dataset(tmp_path, plane_indices=(1, 3, 5, 7, 9))
    token = ds.timepoints[0]
    op = {"op": "paint", "fov": VOLUME_FOV, "timepoint": token, "label": 30, "plane_index": 5,
          "rle": [4 * 64 + 4, 2], "frames": {token: _sums(ds)[(VOLUME_FOV, token)]}, "source": "all-well", "batch": "b1"}
    (op_id,) = mask_edits.append_ops(ds.out_dir, WELL, [op])
    dest = tmp_path / "corrected"
    _write(ds, _load(ds), dest, fov=VOLUME_FOV)
    edited = tifffile.imread(dest / "labels.tif")[0]
    assert edited[2, 4, 4:6].tolist() == [30, 30]                  # page 2 holds acquisition plane 5
    assert (edited == 30).sum() == 2
    assert json.loads((dest / "bundle.json").read_text(encoding="utf-8"))["mask_op_ids"] == [op_id]
