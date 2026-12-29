"""The tracked test dataset (``tests/fixtures/tracked_dataset.py``) holds exactly what row J13 says it holds.

Every later Review-side test of cell tracking quotes ids, positions and values from this dataset, so the
literals asserted here are the contract those tests rely on. The tables are read back through the module's own
readers, and the dataset's ``expected`` (derived from the script alone) is compared with what the real writers
produced, so the two implementations check each other.

The assertions that go through ``review.data.track_store.load_well_tracks`` (every field ``tracked``, a ``stale``
well every field ``stale``, an untracked well untracked) are ``test_the_store_reads_the_wells_as_tracked_stale_
untracked_and_failed`` at the end of this file; the ones above them go through ``pipeline.track_tables.
labels_match``, the staleness check the store is built on, so the fixture and the store check each other.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile

import pandas as pd
import pytest

from pipeline import track_tables as tt
from tests.fixtures.tracked_dataset import (
    SCHEMA,
    SEPARATOR,
    build_tracked_dataset,
    timepoint_token,
)

pytest.importorskip("tifffile")


def _tracks(ds, well):
    d = ds.out_dir / "tracks"
    return (
        tt.read_links(tt.links_path(d, well)),
        tt.read_table(tt.tracks_path(d, well)),
        tt.read_record(tt.record_path(d, well)),
    )


def _csv(ds, well):
    with (ds.out_dir / f"measurements_{well}.csv").open(newline="") as handle:
        return list(csv.DictReader(handle))


def _current(ds, well):
    """Per field: whether the record's digest equals the digest of the label images on disk now."""
    record = tt.read_record(tt.record_path(ds.out_dir / "tracks", well))
    digests = tt.field_digests(ds.out_dir / f"{well}_out.zip", schema=SCHEMA, sep=SEPARATOR)
    return {fov: tt.labels_match(record, fov, digests[fov]) for fov in record["fields"]}


def test_the_nine_tracks_of_the_first_field(tracked_dataset):
    _, table, _ = _tracks(tracked_dataset, "A01")
    first = table[table["fov"] == "001"].set_index("track_id")
    assert list(first.index) == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert first["start"].tolist() == [
        "first_frame", "first_frame", "first_frame", "first_frame", "appeared", "born", "born", "born", "born",
    ]
    assert first["fate"].tolist() == [
        "present_at_end", "divided", "left_field", "lost", "lost", "divided", "present_at_end",
        "present_at_end", "present_at_end",
    ]
    cycles = first["cycle_frames"]
    assert cycles.loc[6] == 4
    assert cycles.drop(index=6).isna().all()
    assert first["parent_track_id"].dropna().astype(int).to_dict() == {6: 2, 7: 2, 8: 6, 9: 6}
    assert first["n_cells"].tolist() == [12, 4, 6, 7, 1, 4, 8, 4, 4]
    # track 1 walks 2 px a step for eleven steps, track 3 walks 7 px a step for five: both straight
    assert first.loc[[1, 3], ["path_px", "straightness"]].values.tolist() == [[22.0, 1.0], [35.0, 1.0]]


def test_every_cell_is_on_its_track_and_numbers_follow_the_rule(tracked_dataset):
    """Nucleus to track id for copy 0, read from the links file."""
    links, _, _ = _tracks(tracked_dataset, "A01")
    one = links[links["fov"] == "001"]
    got = {int(n): sorted(set(g["track_id"].astype(int))) for n, g in one.groupby("nucleus_id")}
    assert got == {1: [1], 2: [2], 3: [6], 4: [7], 5: [8], 6: [9], 7: [3], 8: [4], 9: [5]}
    # the first cell of a daughter is linked to its mother, and the mother's track is its parent
    cell = one[(one["nucleus_id"] == 5) & (one["timepoint"] == timepoint_token(8))].iloc[0]
    assert (cell["prev_timepoint"], int(cell["prev_nucleus_id"]), int(cell["parent_track_id"])) == ("03h30m", 3, 6)


def test_the_gap_field_splits_nucleus_one_into_two_tracks(tracked_dataset):
    links, table, record = _tracks(tracked_dataset, "A01")
    second = table[table["fov"] == "002"].set_index("track_id")
    assert second.loc[10, ["start", "fate"]].tolist() == ["first_frame", "before_gap"]
    assert second.loc[17, ["start", "fate"]].tolist() == ["after_gap", "present_at_end"]
    assert second.loc[[10, 17], ["first_timepoint", "last_timepoint"]].values.tolist() == [
        ["00h00m", "02h30m"], ["03h30m", "05h30m"],
    ]
    assert list(second.index) == list(range(10, 22))
    field = links[links["fov"] == "002"]
    assert timepoint_token(6) not in set(field["timepoint"])  # no cell, so no row, at the gap
    after = field[field["timepoint"] == timepoint_token(7)]
    # nuclei 1, 3 and 4 and no other are present at index 7; none of them is linked across the gap
    assert sorted(after["nucleus_id"].astype(int)) == [1, 3, 4]
    assert after["prev_timepoint"].isna().all()
    assert record["fields"]["002"]["gaps"] == [timepoint_token(6)]
    assert record["fields"]["001"]["gaps"] == []
    assert len(record["fields"]["002"]["timepoints"]) == 11
    assert record["fields"]["002"]["status"] == "tracked"


def test_a_well_with_ten_copies_has_ten_times_the_tracks(tracked_dataset):
    _, small, _ = _tracks(tracked_dataset, "A01")
    _, big, record = _tracks(tracked_dataset, "A02")
    assert (len(small), len(big)) == (21, 210)
    assert record["fields"]["001"]["shape_px"] == [64, 640]
    assert tracked_dataset.expected["A02"]["n_tracks"] == 210


def test_expected_agrees_with_what_the_real_writers_produced(tracked_dataset):
    """``expected`` is derived from the script alone; the tables come from ``pipeline.track_tables``."""
    for well in tracked_dataset.wells:
        _, table, _ = _tracks(tracked_dataset, well)
        want = tracked_dataset.expected[well]
        by_id = table.set_index("track_id")
        assert len(table) == want["n_tracks"]
        assert by_id["start"].to_dict() == want["start"]
        assert by_id["fate"].to_dict() == want["fate"]
        got_cycle = {k: (None if pd.isna(v) else int(v)) for k, v in by_id["cycle_frames"].to_dict().items()}
        assert got_cycle == want["cycle_frames"]
        assert int((table["start"] == "born").sum()) == want["n_born"]
        assert int(((table["start"] == "born") & (table["fate"] == "divided")).sum()) == want["n_complete"]
    first = tracked_dataset.expected["A01"]
    assert first["track_ids"]["001"] == {
        1: (1,), 2: (2,), 3: (6,), 4: (7,), 5: (8,), 6: (9,), 7: (3,), 8: (4,), 9: (5,),
    }
    assert first["track_ids"]["002"][1] == (10, 17)
    assert first["lineage_of_track_2"]["001"] == (2, 6, 7, 8, 9)
    assert (first["n_tracks"], first["n_born"], first["n_complete"]) == (21, 8, 1)


def test_the_digest_makes_a_tracked_well_current_and_a_stale_well_not(tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", stale=("B01",), untracked=("A02",))
    assert _current(ds, "A01") == {"001": True, "002": True}
    assert _current(ds, "B01") == {"001": False, "002": False}
    assert not tt.record_path(ds.out_dir / "tracks", "A02").exists()
    assert not tt.links_path(ds.out_dir / "tracks", "A02").exists()
    assert (ds.out_dir / "A02_out.zip").exists() and (ds.out_dir / "measurements_A02.csv").exists()


def test_a_failed_well_has_a_record_of_failures_and_no_links(tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", failed=("A02",))
    tracks = ds.out_dir / "tracks"
    record = tt.read_record(tt.record_path(tracks, "A02"))
    assert not tt.links_path(tracks, "A02").exists()
    assert not tt.tracks_path(tracks, "A02").exists()
    one, two = record["fields"]["001"], record["fields"]["002"]
    assert (one["status"], one["reason"], one["gaps"], one["shape_px"], one["drift"], one["tiling"], one["n_cells"]) == (
        "failed", "out of memory", [], None, {}, None, 0,
    )
    assert len(one["timepoints"]) == 12 and len(two["timepoints"]) == 11
    assert tt.read_record(tt.record_path(tracks, "A01"))["fields"]["001"]["status"] == "tracked"


def test_corrected_is_the_raw_centroid_plus_the_drift(tracked_dataset):
    """Field 002 at index 5: the corrected column is the CSV's centroid column minus 5, never the same."""
    links, _, record = _tracks(tracked_dataset, "A01")
    rows = {(r["fov"], r["timepoint"], int(r["nucleus_id"])): r for r in _csv(tracked_dataset, "A01")}
    token = timepoint_token(5)
    cell = links[(links["fov"] == "002") & (links["timepoint"] == token) & (links["nucleus_id"] == 1)].iloc[0]
    raw = rows[("002", token, 1)]
    assert float(raw["shape_centroid_col"]) == 23.0  # the script's column 8 + 2 * 5, plus the drift's 5
    assert float(cell["corrected_col_px"]) == float(raw["shape_centroid_col"]) - 5 == 18.0
    assert float(cell["corrected_row_px"]) == float(raw["shape_centroid_row"]) == 8.0
    assert record["fields"]["002"]["drift"][token] == [0, -5]
    assert {tuple(v) for v in record["fields"]["001"]["drift"].values()} == {(0, 0)}
    first = links[(links["fov"] == "001") & (links["timepoint"] == token) & (links["nucleus_id"] == 1)].iloc[0]
    assert float(first["corrected_col_px"]) == float(rows[("001", token, 1)]["shape_centroid_col"]) == 18.0


def test_the_label_images_hold_each_nucleus_at_its_raw_position(tracked_dataset):
    tifffile = pytest.importorskip("tifffile")
    with zipfile.ZipFile(tracked_dataset.out_dir / "A01_out.zip") as z:
        names = z.namelist()
        assert len(names) == 12 + 11  # one label per field and timepoint, none at the gap
        assert "exp_DAPI_A01_002_03h00m_labels.tif" not in names
        label = tifffile.imread(io.BytesIO(z.read("exp_DAPI_A01_002_02h30m_labels.tif")))
    assert label.shape == (64, 64)
    # nucleus 1 at index 5, field 002: corrected (8, 18), drift -5, so raw (8, 23), a 5 x 5 square of id 1
    assert (label[6:11, 21:26] == 1).all() and int((label == 1).sum()) == 25
    # nucleus 7: corrected (5, 40), raw (5, 45)
    assert (label[3:8, 43:48] == 7).all() and int((label == 7).sum()) == 25
    assert sorted(set(label.ravel().tolist())) == [0, 1, 3, 4, 7, 8]


def test_the_per_cell_csv_and_pipeline_info(tracked_dataset):
    rows = _csv(tracked_dataset, "A01")
    assert list(rows[0]) == [
        "filename", "experiment", "channel", "well", "fov", "timepoint", "timepoint_hours", "nucleus_id", "area_px",
        "gfp_mean_intensity", "dapi_mean_intensity", "shape_centroid_row", "shape_centroid_col", "shape_circularity",
    ]
    assert len(rows) == 50 + 46
    cell = next(r for r in rows if (r["fov"], r["timepoint"], r["nucleus_id"]) == ("001", "02h30m", "1"))
    assert (cell["timepoint_hours"], cell["area_px"], cell["dapi_mean_intensity"]) == ("2.5", "25", "50.0")
    assert cell["filename"] == "exp_DAPI_A01_001_02h30m.tif"
    assert float(cell["gfp_mean_intensity"]) == 100 + 10 * 5 + 1
    info = json.loads((tracked_dataset.out_dir / "pipeline_info.json").read_text())
    assert (info["schema"], info["separator"], info["nuclear_token"], info["fluor_tokens"]) == (
        SCHEMA, SEPARATOR, "DAPI", ["DAPI", "GFP"],
    )
    assert info["available_timepoints"][:3] == ["00h00m", "00h30m", "01h00m"]
    assert info["available_fovs"] == ["001", "002"]


def test_the_wells_means_at_index_zero(tracked_dataset):
    """104.5, 304.5, and the pool of both with A02 weighted by its ten times as many tracks: 286.32."""

    def at_zero(well):
        return [
            float(r["gfp_mean_intensity"]) for r in _csv(tracked_dataset, well)
            if r["timepoint"] == "00h00m" and r["fov"] == "001"
        ]

    a01, a02, b01 = at_zero("A01"), at_zero("A02"), at_zero("B01")
    assert sorted(a01) == [101.0, 102.0, 107.0, 108.0]
    assert (sum(a01) / len(a01), sum(a02) / len(a02), sum(b01) / len(b01)) == (104.5, 304.5, 204.5)
    assert (len(a01), len(a02)) == (4, 40)
    assert round((sum(a01) + sum(a02)) / (len(a01) + len(a02)), 2) == 286.32


def test_the_record_says_what_made_the_tracks(tracked_dataset):
    _, _, record = _tracks(tracked_dataset, "A01")
    assert record["provenance"] == {
        "mode": "greedy", "model": "fixture", "drift_correction": True, "division_filter": True, "weights_hash": "0" * 20,
        "trackastra_version": "0", "frame_interval_min": 30, "nuclear_token": "DAPI",
        "z": {"handling": None, "plane_index": None, "range_index": None, "step_every": 1, "phase_plane": False},
    }
    assert record["parameters"]["filename_schema"] == SCHEMA
    assert record["parameters"]["filename_sep"] == SEPARATOR
    assert record["timepoints"] == list(tracked_dataset.timepoints) and len(record["timepoints"]) == 12
    one, two = record["fields"]["001"], record["fields"]["002"]
    assert (one["n_cells"], two["n_cells"], one["n_unlinked"], two["n_unlinked"]) == (50, 46, 1, 1)


def test_images_calibration_and_edits_are_written_when_asked(tmp_path):
    tifffile = pytest.importorskip("tifffile")
    op = {
        "id": "a" * 32, "op": "delete", "cell": ["001", "00h30m", 1], "frames": {}, "source": "motile",
        "written_at": "2026-12-06T19:18:53Z",
    }
    ds = build_tracked_dataset(
        tmp_path / "ds", wells=("A01",), with_images=True, pixel_size_um=0.65, edits={"A01": [op]}
    )
    with zipfile.ZipFile(ds.in_dir / "A01.zip") as z:
        assert len(z.namelist()) == 2 * 2 * 12  # channel, field, timepoint: the gap's raw image is there too
        image = tifffile.imread(io.BytesIO(z.read("exp_GFP_A01_002_01h00m.tif")))
    assert image.dtype.name == "uint16" and image.shape == (64, 64)
    # index 2, field 002: nuclei 1, 2, 7, 8 are present (9 is not); nucleus 1 is corrected (8, 12), raw (8, 14)
    assert (image[6:11, 12:17] == 1000 + 100 * 2).all() and image[0, 0] == 100
    assert int((image == 1200).sum()) == 4 * 25
    with zipfile.ZipFile(ds.out_dir / "A01_out.zip") as z:
        assert sum(n.endswith("_tophat.tif") for n in z.namelist()) == 2 * 2 * 12
    from util.acquisition_record import read_record

    record = read_record(ds.root)
    assert (ds.in_dir / "acquisition.json").exists()
    assert record["timepoints"]["00h30m"]["pixel_size_um"] == {"x": 0.65, "y": 0.65}
    assert record["timepoints"]["00h30m"]["started_at"] is None
    on_disk = json.loads(tt.edits_path(ds.out_dir / "tracks", "A01").read_text())
    assert on_disk == {"format_version": 1, "ops": [op]}


def test_the_options_change_the_dataset(tmp_path):
    ds = build_tracked_dataset(
        tmp_path / "ds", wells=("B01", "A01"), fovs=("001",), n_timepoints=8, gap_fov=None, copies={"B01": 2}
    )
    assert ds.wells == ("B01", "A01") and len(ds.timepoints) == 8 and ds.timepoints[-1] == "03h30m"
    _, table, record = _tracks(ds, "B01")
    # eight timepoints: nuclei 5 and 6 would be born at index 8 and never exist, so seven tracks a copy
    assert len(table) == 14 and record["fields"]["001"]["gaps"] == []
    assert record["fields"]["001"]["shape_px"] == [64, 128]
    gfp = {
        int(r["nucleus_id"]): float(r["gfp_mean_intensity"]) for r in _csv(ds, "B01") if r["timepoint"] == "00h00m"
    }
    # B01 is listed first so its base is 100; copy 1's nucleus 11 repeats nucleus 1
    assert gfp[11] == gfp[1] == 101.0


# ---------------------------------------------------------------------------------------------------------------
# The contents the Review-side tests read: pixels, hours, centroids, the record's agreement with the archives.


def _read_tif(archive, member):
    tifffile = pytest.importorskip("tifffile")
    with zipfile.ZipFile(archive) as z:
        return tifffile.imread(io.BytesIO(z.read(member)))


def test_the_acquisition_record_agrees_with_every_archive(tmp_path):
    """A tile for every well, field and timepoint: the app's own cross-check finds nothing to report."""
    from util.acquisition_record import read_record, validate_against_archives

    ds = build_tracked_dataset(tmp_path / "ds", with_images=True, pixel_size_um=0.65)
    validation = validate_against_archives(ds.root, read_record(ds.root))
    assert validation.issues == ()
    assert len(read_record(ds.root)["tiles"]) == 3 * 2 * 12  # wells x fields x timepoints, the gap's included


def test_more_timepoints_than_the_script_has_is_refused(tmp_path):
    with pytest.raises(ValueError, match="n_timepoints must be from 1 to 12"):
        build_tracked_dataset(tmp_path / "a", n_timepoints=13)
    with pytest.raises(ValueError, match="n_timepoints must be from 1 to 12"):
        build_tracked_dataset(tmp_path / "b", n_timepoints=0)


def test_every_well_has_its_own_gfp_base(tmp_path):
    wells = ("A01", "A02", "B01", "B02", "C01", "C02")
    ds = build_tracked_dataset(tmp_path / "ds", wells=wells, fovs=("001",), n_timepoints=1, gap_fov=None)
    bases = [
        next(float(r["gfp_mean_intensity"]) for r in _csv(ds, w) if r["nucleus_id"] == "1") - 1 for w in wells
    ]
    assert bases == [100.0, 300.0, 200.0, 400.0, 500.0, 600.0]
    assert len(set(bases)) == len(bases)


def test_the_raw_dapi_images_hold_what_the_viewer_crops(tmp_path):
    """Row K1 reads 1400, 1600 and 1500 at a nucleus's centre; everything else is 100."""
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), with_images=True)
    archive = ds.in_dir / "A01.zip"

    def at(tp):
        return _read_tif(archive, f"exp_DAPI_A01_001_{tp}.tif")

    four, six, five = at(timepoint_token(4)), at(timepoint_token(6)), at(timepoint_token(5))
    assert (four.dtype.name, four.shape) == ("uint16", (64, 64))
    assert four[20, 12] == 1400  # track 6, nucleus 3, at its first frame
    assert six[20, 12] == 1600  # the same nucleus two frames on
    assert five[8, 18] == 1500  # track 1, nucleus 1, which has moved 2 px a step
    # nuclei 1, 3, 4, 7 and 8 at index 5: five squares of 1500 and nothing else but the background
    assert sorted(set(five.ravel().tolist())) == [100, 1500] and int((five == 1500).sum()) == 5 * 25
    assert sorted(set(four.ravel().tolist())) == [100, 1400] and int((four == 1400).sum()) == 5 * 25
    gfp = _read_tif(archive, f"exp_GFP_A01_001_{timepoint_token(4)}.tif")
    assert gfp[20, 12] == 1400


def test_the_tophat_images_hold_the_same_squares(tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), with_images=True)
    archive = ds.out_dir / "A01_out.zip"
    top = _read_tif(archive, f"exp_DAPI_A01_001_{timepoint_token(5)}_tophat.tif")
    assert (top.dtype.name, top.shape) == ("uint16", (64, 64))
    assert (top[6:11, 16:21] == 1500).all()  # nucleus 1 at index 5, corrected (8, 18)
    assert sorted(set(top.ravel().tolist())) == [100, 1500] and int((top == 1500).sum()) == 5 * 25
    # field 002 is shifted by the drift: nucleus 1 at index 5 is at raw (8, 23)
    second = _read_tif(archive, f"exp_GFP_A01_002_{timepoint_token(5)}_tophat.tif")
    assert (second[6:11, 21:26] == 1500).all() and second[8, 18] == 100


def test_the_gap_frame_has_cells_in_its_raw_image_and_no_label(tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), with_images=True)
    token = timepoint_token(6)
    raw = _read_tif(ds.in_dir / "A01.zip", f"exp_DAPI_A01_002_{token}.tif")
    # nuclei 1, 3, 4 and 8 are in the script at index 6 (nucleus 1 corrected (8, 20), raw col 26; nucleus 3 (20, 12),
    # raw col 18); nothing was segmented, so there is no label and no per-cell row
    assert sorted(set(raw.ravel().tolist())) == [100, 1600] and int((raw == 1600).sum()) == 4 * 25
    assert raw[8, 26] == 1600 and raw[20, 18] == 1600
    with zipfile.ZipFile(ds.out_dir / "A01_out.zip") as z:
        assert f"exp_DAPI_A01_002_{token}_labels.tif" not in z.namelist()
    assert not [r for r in _csv(ds, "A01") if r["fov"] == "002" and r["timepoint"] == token]
    top = _read_tif(ds.out_dir / "A01_out.zip", f"exp_DAPI_A01_002_{token}_tophat.tif")
    assert sorted(set(top.ravel().tolist())) == [100, 1600] and int((top == 1600).sum()) == 4 * 25


def test_ten_copies_sit_side_by_side_without_touching(tracked_dataset):
    label = _read_tif(tracked_dataset.out_dir / "A02_out.zip", "exp_DAPI_A02_001_00h00m_labels.tif")
    assert label.shape == (64, 640)
    centre = {1: (8, 8), 2: (24, 12), 7: (40, 40), 8: (44, 24)}  # the nuclei present at index 0
    want = {n + 10 * c: (centre[n][0], centre[n][1] + 64 * c) for n in centre for c in range(10)}
    assert sorted(set(label.ravel().tolist())) == [0] + sorted(want)
    for nucleus_id, (row, col) in want.items():
        rows, cols = (label == nucleus_id).nonzero()
        assert (rows.min(), rows.max(), cols.min(), cols.max()) == (row - 2, row + 2, col - 2, col + 2)
        assert len(rows) == 25
        assert cols.min() // 64 == cols.max() // 64 == nucleus_id // 10  # inside its own copy's block of columns


def _script_centre(n, i):
    return {
        1: (8, 8 + 2 * i), 2: (24, 12), 3: (20, 12), 4: (30, 12), 5: (17, 12), 6: (23, 12),
        7: (40 - 7 * i, 40), 8: (44, 24), 9: (44, 44),
    }[n]


@pytest.mark.parametrize("well", ["A01", "A02"])
def test_every_row_has_its_hours_and_its_centroid(tracked_dataset, well):
    """Hours are index / 2 for every row, including after the gap; centroids are the script's, raw."""
    tokens = list(tracked_dataset.timepoints)
    rows = _csv(tracked_dataset, well)
    seen = {"001": set(), "002": set()}
    for r in rows:
        i = tokens.index(r["timepoint"])
        seen[r["fov"]].add(i)
        assert float(r["timepoint_hours"]) == i * 0.5
        nucleus = int(r["nucleus_id"])
        n, copy = nucleus % 10, nucleus // 10
        row, col = _script_centre(n, i)
        shift = i if r["fov"] == "002" else 0  # raw = corrected - drift, and the drift is -i in field 002
        assert (float(r["shape_centroid_row"]), float(r["shape_centroid_col"])) == (row, col + 64 * copy + shift), r
        assert float(r["shape_circularity"]) == 0.785
    assert seen["001"] == set(range(12)) and seen["002"] == set(range(12)) - {6}
    after_gap = {float(r["timepoint_hours"]) for r in rows if r["fov"] == "002" and tokens.index(r["timepoint"]) > 6}
    assert after_gap == {3.5, 4.0, 4.5, 5.0, 5.5}


def test_the_store_reads_the_wells_as_tracked_stale_untracked_and_failed(tmp_path):
    """Row J13's assertions through ``load_well_tracks``, given the two values the fixture wrote into its sidecar."""
    from review.data import track_store

    ds = build_tracked_dataset(
        tmp_path / "ds", wells=("A01", "B01", "C01", "D01"), stale=("B01",), untracked=("C01",), failed=("D01",)
    )
    info = json.loads((ds.out_dir / "pipeline_info.json").read_text())
    track_store.clear_memo()
    try:
        read = {
            well: track_store.load_well_tracks(ds.out_dir, well, schema=info["schema"], sep=info["separator"])
            for well in ds.wells
        }
    finally:
        track_store.clear_memo()
    assert read["A01"].field_states == {"001": "tracked", "002": "tracked"}
    assert read["B01"].field_states == {"001": "stale", "002": "stale"}
    assert read["C01"].record is None and read["C01"].field_states == {}
    assert read["D01"].field_states == {"001": "failed", "002": "failed"}
    assert [track_store.well_kind(read[w]) for w in ds.wells] == [
        ("tracked", ""), ("tracked", ""), ("untracked", ""), ("tracked", "")]
    # a stale well shows none of its tracks, a tracked one all of them: nine in field 001 and twelve in field 002
    assert len(read["A01"].table) == 21 and read["B01"].table.empty and read["B01"].links.empty
    assert read["A01"].table["track_id"].tolist() == list(range(1, 22))
    # the store derives the ids the writers stored
    stored = tt.read_links(tt.links_path(ds.out_dir / "tracks", "A01"))
    assert read["A01"].links["track_id"].tolist() == stored["track_id"].tolist()
