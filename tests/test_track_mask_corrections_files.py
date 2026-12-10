"""Row X4: the Datasets tools handle ``<WELL>_mask_corrections.json`` as they handle ``<WELL>_edits.json``.

The segmentation corrections file sits in ``out/tracks/`` beside the track corrections. Merge plates carries it under
the destination well's name (copied byte for byte: it names cells by field, timepoint and label, no well), in-place
Concatenate deletes it with the rest of the well's tracking files, and Validate & Repair counts it among a well's
files (named when the record is missing, an orphan when the well is not in the dataset). Stays in every build:
nothing here imports ``review``.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from datasets.concatenate.in_place import append_in_place, build_append_plan
from datasets.core.track_files import carry_track_files, drop_track_files, track_file_names
from datasets.merge_plates.apply import execute_plan as merge_execute
from datasets.merge_plates.merge_plates_compute import build_plate_merge_plan
from datasets.validate.validate_compute import build_report
from pipeline import track_tables as tt
from tests.fixtures.tracked_dataset import build_tracked_dataset

MASK_DOC = {"format_version": 1, "ops": [{"id": "a" * 32, "op": "delete", "fov": "001", "timepoint": "00h00m",
                                          "label": 3, "frames": {}}]}


def _write_mask_file(out_dir: Path, well: str) -> Path:
    path = tt.mask_corrections_path(out_dir / "tracks", well)
    path.write_text(json.dumps(MASK_DOC), encoding="utf-8")
    return path


def _tracks(out_dir: Path) -> dict[str, bytes]:
    folder = Path(out_dir) / tt.TRACKS_DIR
    return {p.name: p.read_bytes() for p in sorted(folder.glob("*"))}


def test_the_path_is_the_one_name_the_persistence_layer_writes():
    assert tt.mask_corrections_path(Path("o/tracks"), "A01") == Path("o/tracks/A01_mask_corrections.json")


def test_carry_copies_the_file_byte_for_byte_under_the_destination_well(tmp_path):
    ds = build_tracked_dataset(tmp_path / "src", wells=("A01",), copies={})
    src = _write_mask_file(ds.out_dir, "A01")
    carried = carry_track_files(ds.out_dir, tmp_path / "dest" / "out", {"A01": "C05"})
    assert carried == ["C05"]
    got = _tracks(tmp_path / "dest" / "out")
    assert got["C05_mask_corrections.json"] == src.read_bytes()
    assert "A01_mask_corrections.json" not in got


def test_merge_plates_carries_it_with_the_wells_other_track_files(tmp_path):
    ds1 = build_tracked_dataset(tmp_path / "ds1", wells=("B01",), copies={}, untracked=("B01",))
    ds2 = build_tracked_dataset(tmp_path / "ds2", wells=("A01",), copies={})
    src = _write_mask_file(ds2.out_dir, "A01")
    dest = tmp_path / "dest"
    merge_execute(build_plate_merge_plan(ds1.root, ds2.root, dest, well_map={"A01": "C05"}), log=lambda _m: None)
    got = _tracks(dest / "out")
    assert got["C05_mask_corrections.json"] == src.read_bytes()
    assert "C05_record.json" in got


def test_drop_removes_it_with_the_rest_of_the_wells_files_and_leaves_another_well_alone(tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "B01"), copies={})
    _write_mask_file(ds.out_dir, "A01")
    _write_mask_file(ds.out_dir, "B01")
    assert drop_track_files(ds.out_dir, ["A01"]) == ["A01"]
    names = sorted(_tracks(ds.out_dir))
    assert names and all(n.startswith("B01_") for n in names)
    assert "B01_mask_corrections.json" in names


def test_concatenate_in_place_deletes_it_with_the_wells_tracks(tmp_path):
    first = build_tracked_dataset(tmp_path / "d1", wells=("A01", "B01"), copies={}, with_images=True)
    _write_mask_file(first.out_dir, "A01")
    _write_mask_file(first.out_dir, "B01")
    second = tmp_path / "d2"
    (second / "in").mkdir(parents=True)
    with zipfile.ZipFile(second / "in" / "A01.zip", "w") as archive:
        for tp in ("00h00m", "00h30m"):
            for fov in ("001", "002"):
                for channel in ("DAPI", "GFP"):
                    name = f"exp_{channel}_A01_{fov}_{tp}.tif"
                    archive.writestr(name, f"raw:{name}".encode() * 10)
    append_in_place(build_append_plan(first.root, second), lambda _m: None)
    names = sorted(_tracks(first.out_dir))
    assert names and all(n.startswith("B01_") for n in names)
    assert "B01_mask_corrections.json" in names


def test_validate_names_it_when_the_record_is_missing_and_reports_an_orphan(tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", copies={})
    _write_mask_file(ds.out_dir, "A01")
    _write_mask_file(ds.out_dir, "D04")                     # a well the dataset does not have
    (ds.out_dir / "tracks" / "A01_record.json").unlink()
    assert "A01_mask_corrections.json" in track_file_names(ds.out_dir)["A01"]
    findings = [(f.severity, f.code, f.message) for f in build_report(ds.root).findings if f.code.startswith("tracks_")]
    found = [f for f in findings if "D04" in f[2] or f[2].startswith("A01:")]
    assert found == [
        ("warning", "tracks_record_missing",
         "A01: tracks/ holds A01_links.csv.gz, A01_mask_corrections.json, A01_tracks.csv.gz and no tracking record."),
        ("warning", "tracks_orphan", "tracks/ holds files for D04, a well this dataset does not have."),
    ]
