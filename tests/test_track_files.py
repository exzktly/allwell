"""What each Datasets tool does with a dataset's ``out/tracks/`` files (tracker row C6).

Every case builds J13's dataset (``tests/fixtures/tracked_dataset.py``), runs the tool's own entry point, and
reads the files back. Merge plates carries tracks under a renamed well, Subset carries them only for a subset by
wells, Concatenate never carries and says so once per well, and Validate reports their state without ever making a
dataset unclean. Stays in every build: nothing here imports ``review``.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest

from datasets.concatenate import apply as concat_apply
from datasets.concatenate.concatenate_compute import build_merge_plan
from datasets.core import track_files
from datasets.core.track_files import carry_track_files, has_track_files, wells_with_track_files
from datasets.merge_plates.apply import execute_plan as merge_execute
from datasets.merge_plates.merge_plates_compute import build_plate_merge_plan
from datasets.subset.apply import execute_plan as subset_execute
from datasets.subset.subset_compute import SubsetFilter, build_subset_plan
from datasets.validate.validate_compute import build_report
from pipeline import track_tables as tt
from tests._repo_scan import parse_source
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, TrackedDataset, build_tracked_dataset

EDIT = {"id": "e1", "source": "manual", "written_at": "2026-01-01T00:00:00Z", "kind": "delete",
        "fov": "001", "timepoint": "00h00m", "nucleus_id": 1}
CARRIED = "Carried cell tracks for 1 well(s)."


def _tracks(out_dir: Path) -> dict[str, bytes]:
    folder = Path(out_dir) / tt.TRACKS_DIR
    return {p.name: p.read_bytes() for p in sorted(folder.glob("*"))} if folder.is_dir() else {}


def _files_of(well: str) -> list[str]:
    return [f"{well}_{kind}" for kind in ("links.csv.gz", "tracks.csv.gz", "exchange.zip", "edits.json",
                                           "record.json")]


def _with_exchange(ds: TrackedDataset) -> TrackedDataset:
    """The fixture writes no exchange file (the step does); add one per tracked well, different for each well, so a
    copy of the wrong well's file or none at all cannot pass."""
    for well in ds.wells:
        if (ds.out_dir / tt.TRACKS_DIR / f"{well}_record.json").is_file():
            with zipfile.ZipFile(tt.exchange_path(ds.out_dir / tt.TRACKS_DIR, well), "w") as zf:
                zf.writestr("nodes.csv", f"well\n{well}\n")
    return ds


@pytest.fixture
def source(tmp_path) -> TrackedDataset:
    return _with_exchange(build_tracked_dataset(tmp_path / "src", edits={"A01": [EDIT]}))


# --- carry_track_files ---------------------------------------------------------------------------------------


def test_carry_finds_an_unpadded_spelling_and_leaves_a_neighbouring_well_alone(tmp_path):
    src_out, dest_out = tmp_path / "s" / "out", tmp_path / "d" / "out"
    folder = src_out / "tracks"
    folder.mkdir(parents=True)
    for name, body in (("A1_links.csv.gz", b"one"), ("A1_edits.json", b"{}"), ("A10_links.csv.gz", b"ten"),
                       ("A10_record.json", json.dumps({"format_version": 1, "well": "A10"}))):
        (folder / name).write_bytes(body if isinstance(body, bytes) else body.encode())
    (folder / "A1_record.json").write_text(json.dumps({"format_version": 1, "well": "A1", "k": [1]}))
    (src_out / ".aw_roundtrip").mkdir()
    (src_out / ".aw_roundtrip" / "bundle.json").write_text("{}")

    assert wells_with_track_files(src_out) == {"A01": "A1", "A10": "A10"}
    assert has_track_files(src_out, "A1") and has_track_files(src_out, "A01") and not has_track_files(src_out, "B02")

    assert carry_track_files(src_out, dest_out, {"A01": "B02"}) == ["B02"]
    assert sorted(_tracks(dest_out)) == ["B02_edits.json", "B02_links.csv.gz", "B02_record.json"]
    assert _tracks(dest_out)["B02_links.csv.gz"] == b"one"
    assert json.loads(_tracks(dest_out)["B02_record.json"]) == {"format_version": 1, "well": "B02", "k": [1]}
    assert not (dest_out / ".aw_roundtrip").exists()


def test_carry_returns_sorted_destination_wells_and_skips_wells_the_map_does_not_name(source, tmp_path):
    dest_out = tmp_path / "dest" / "out"
    assert carry_track_files(source.out_dir, dest_out, {"B01": "H12", "A01": "C05"}) == ["C05", "H12"]
    assert sorted({n.split("_")[0] for n in _tracks(dest_out)}) == ["C05", "H12"]  # A02 was not named


def test_a_record_that_does_not_parse_is_copied_as_it_is(tmp_path):
    src_out, dest_out = tmp_path / "s" / "out", tmp_path / "d" / "out"
    (src_out / "tracks").mkdir(parents=True)
    (src_out / "tracks" / "A01_record.json").write_bytes(b"{not json")
    assert carry_track_files(src_out, dest_out, {"A01": "C05"}) == ["C05"]
    assert _tracks(dest_out) == {"C05_record.json": b"{not json"}


def test_track_files_imports_nothing_from_review():
    tree = parse_source(Path(track_files.__file__))
    modules = []
    for node in __import__("ast").walk(tree):
        if isinstance(node, __import__("ast").Import):
            modules += [a.name for a in node.names]
        elif isinstance(node, __import__("ast").ImportFrom):
            modules.append(node.module or "")
    assert modules
    assert [m for m in modules if m.split(".")[0] in ("review", "widgets", "ui", "analyze")] == []


# --- Merge plates ----------------------------------------------------------------------------------------------


def _merge(tmp_path, *, ds1_untracked=()):
    ds1 = _with_exchange(build_tracked_dataset(tmp_path / "ds1", wells=("B01",), copies={},
                                               untracked=ds1_untracked))
    ds2 = _with_exchange(build_tracked_dataset(tmp_path / "ds2", wells=("A01",), copies={}, edits={"A01": [EDIT]}))
    # a round-trip bundle in the source is never carried
    (ds2.out_dir / ".aw_roundtrip").mkdir()
    (ds2.out_dir / ".aw_roundtrip" / "bundle.json").write_text("{}")
    dest = tmp_path / "dest"
    logs: list[str] = []
    merge_execute(build_plate_merge_plan(ds1.root, ds2.root, dest, well_map={"A01": "C05"}), log=logs.append)
    return ds1, ds2, dest, logs


def test_merge_plates_carries_a_renamed_wells_tracks_inside_the_files_and_in_their_names(tmp_path):
    ds1, ds2, dest, logs = _merge(tmp_path, ds1_untracked=("B01",))
    got = _tracks(dest / "out")
    src = _tracks(ds2.out_dir)
    assert sorted(got) == sorted(_files_of("C05"))
    for kind in ("links.csv.gz", "tracks.csv.gz", "exchange.zip", "edits.json"):
        assert got[f"C05_{kind}"] == src[f"A01_{kind}"]
    assert json.loads(got["C05_edits.json"])["ops"] == [EDIT]
    record = json.loads(got["C05_record.json"])
    assert record["well"] == "C05"
    assert record == {**json.loads(src["A01_record.json"]), "well": "C05"}
    # tracks still describe the archive they now sit beside
    digests = tt.field_digests(dest / "out" / "C05_out.zip", schema=SCHEMA, sep=SEPARATOR)
    assert sorted(digests) == ["001", "002"]
    for fov in digests:
        assert tt.field_is_current(
            record, fov, labels_digest=digests[fov], mode=record["provenance"]["mode"],
            model=record["provenance"]["model"], weights_hash=record["provenance"]["weights_hash"],
            trackastra_version=record["provenance"]["trackastra_version"],
            drift_correction=record["provenance"]["drift_correction"],
            tile_max_cells=record["parameters"]["tile_max_cells"]), fov
    assert [line for line in logs if "cell tracks" in line] == [CARRIED]
    assert not (dest / "out" / ".aw_roundtrip").exists()


def test_merge_plates_carries_the_first_datasets_tracks_unrenamed_and_logs_each_plate(tmp_path):
    ds1, ds2, dest, logs = _merge(tmp_path)
    got = _tracks(dest / "out")
    assert sorted(got) == sorted([n for n in _files_of("B01") if "edits" not in n] + _files_of("C05"))  # B01 has no edits
    assert got["B01_links.csv.gz"] == _tracks(ds1.out_dir)["B01_links.csv.gz"]
    assert "A01_record.json" not in got
    assert [line for line in logs if "cell tracks" in line] == [CARRIED, CARRIED]


def test_merging_untracked_datasets_writes_no_tracks_folder_and_no_line(tmp_path):
    ds1 = build_tracked_dataset(tmp_path / "ds1", wells=("B01",), copies={}, untracked=("B01",))
    ds2 = build_tracked_dataset(tmp_path / "ds2", wells=("A01",), copies={}, untracked=("A01",))
    logs: list[str] = []
    dest = tmp_path / "dest"
    merge_execute(build_plate_merge_plan(ds1.root, ds2.root, dest), log=logs.append)
    assert not (dest / "out" / "tracks").exists()
    assert not [line for line in logs if "track" in line.lower()]


# --- Subset ------------------------------------------------------------------------------------------------------


def _subset(source: TrackedDataset, dest: Path, filt: SubsetFilter):
    logs: list[str] = []
    subset_execute(build_subset_plan(source.root, dest, filt), log=logs.append)
    return logs


def test_a_subset_by_wells_alone_carries_the_kept_wells_tracks_byte_for_byte(source, tmp_path):
    dest = tmp_path / "dest"
    logs = _subset(source, dest, SubsetFilter(wells=frozenset({"A01", "B01"})))
    got, src = _tracks(dest / "out"), _tracks(source.out_dir)
    assert sorted(got) == sorted(_files_of("A01") + [n for n in src if n.startswith("B01_")])
    assert not any(n.startswith("A02_") for n in got)
    for name in got:
        if not name.endswith("_record.json"):
            assert got[name] == src[name], name
    assert json.loads(got["A01_record.json"]) == json.loads(src["A01_record.json"])
    assert [line for line in logs if "cell tracks" in line] == ["Carried cell tracks for 2 well(s)."]


@pytest.mark.parametrize("filt", [
    SubsetFilter(timepoint_labels=frozenset({"00h00m"})),
    SubsetFilter(fovs=frozenset({"001"})),
], ids=["one timepoint", "one field"])
def test_a_subset_that_cuts_inside_a_well_carries_no_tracks_and_says_so_for_each_tracked_well(source, tmp_path, filt):
    dest = tmp_path / "dest"
    logs = _subset(source, dest, SubsetFilter(
        wells=frozenset({"A01", "B01"}), timepoint_labels=filt.timepoint_labels, fovs=filt.fovs))
    assert _tracks(dest / "out") == {}
    said = [line for line in logs if "tracks not carried" in line]
    assert said == [f"{w}: tracks not carried, the subset changes its timepoints, fields or channels."
                    for w in ("A01", "B01")]
    assert not [line for line in logs if "Carried cell tracks" in line]


def test_a_subset_of_an_untracked_dataset_says_nothing_about_tracks(tmp_path):
    src = build_tracked_dataset(tmp_path / "src", untracked=("A01", "A02", "B01"))
    logs = _subset(src, tmp_path / "dest", SubsetFilter(timepoint_labels=frozenset({"00h00m"})))
    assert not [line for line in logs if "track" in line.lower()]
    assert not (tmp_path / "dest" / "out" / "tracks").exists()


# --- Concatenate -------------------------------------------------------------------------------------------------


def test_concatenate_carries_no_tracks_and_names_each_tracked_well_once_the_shared_one_included(tmp_path):
    first = build_tracked_dataset(tmp_path / "d1", wells=("A01", "B01"), copies={})
    second = build_tracked_dataset(tmp_path / "d2", wells=("A01", "C02"), copies={})
    dest = tmp_path / "dest"
    logs: list[str] = []
    concat_apply.execute_plan(build_merge_plan(first.root, second.root, dest), log=logs.append)
    assert _tracks(dest / "out") == {}
    sentence = "tracks not carried, concatenation makes a new movie. Run the result with Track cells to track it."
    assert [line for line in logs if "tracks not carried" in line] == [
        f"A01: {sentence}", f"B01: {sentence}", f"C02: {sentence}"]


def test_concatenate_of_untracked_datasets_is_silent_about_tracks(tmp_path):
    first = build_tracked_dataset(tmp_path / "d1", wells=("A01",), copies={}, untracked=("A01",))
    second = build_tracked_dataset(tmp_path / "d2", wells=("A01",), copies={}, untracked=("A01",))
    logs: list[str] = []
    concat_apply.execute_plan(build_merge_plan(first.root, second.root, tmp_path / "dest"), log=logs.append)
    assert not [line for line in logs if "track" in line.lower()]


# --- Validate & Repair -------------------------------------------------------------------------------------------


def _tracking(report):
    return [(f.severity, f.code, f.message) for f in report.findings if f.code.startswith("tracks_")]


@pytest.fixture
def tracked(tmp_path) -> TrackedDataset:
    return build_tracked_dataset(tmp_path / "ds", copies={})


def test_validate_reports_one_tracks_ok_per_tracked_well_and_no_warning(tracked):
    report = build_report(tracked.root)
    assert _tracking(report) == [("info", "tracks_ok", f"{w}: tracks present for 2 of 2 field(s).")
                                 for w in ("A01", "A02", "B01")]


def _replace_label(out_zip: Path, fov: str) -> None:
    """Rewrite one field's label member with other bytes, as a re-segmentation would."""
    tmp = out_zip.with_name(out_zip.name + ".new")
    with zipfile.ZipFile(out_zip) as old, zipfile.ZipFile(tmp, "w") as new:
        changed = False
        for item in old.infolist():
            data = old.read(item.filename)
            if not changed and f"_{fov}_" in item.filename and "_labels" in item.filename:
                data, changed = data + b"\0", True
            new.writestr(item, data)
    assert changed
    tmp.replace(out_zip)


def test_validate_names_a_field_whose_labels_changed_and_counts_the_rest(tracked):
    _replace_label(tracked.out_dir / "A01_out.zip", "002")
    report = build_report(tracked.root)
    assert _tracking(report)[0] == (
        "warning", "tracks_stale",
        "A01: the tracks of field(s) 002 were made from other label images than this dataset holds and are not "
        "shown. Run the well again with Track cells.")
    assert _tracking(report)[1] == ("info", "tracks_ok", "A01: tracks present for 1 of 2 field(s).")
    assert [c for _s, c, _m in _tracking(report)[2:]] == ["tracks_ok", "tracks_ok"]
    assert not any(f.severity == "error" and f.code.startswith("tracks_") for f in report.findings)


def test_validate_says_tracks_are_unverified_when_the_archive_is_gone(tracked):
    (tracked.out_dir / "A02_out.zip").unlink()
    messages = [m for _s, c, m in _tracking(build_report(tracked.root)) if c == "tracks_unverified"]
    assert messages == ["A02: tracks present; they cannot be checked because A02_out.zip is not here."]


def test_validate_reports_a_newer_record_and_an_unreadable_one_and_a_missing_links_file(tracked):
    folder = tracked.out_dir / "tracks"
    newer = json.loads((folder / "A01_record.json").read_text())
    (folder / "A01_record.json").write_text(json.dumps({**newer, "format_version": tt.RECORD_FORMAT_VERSION + 1}))
    (folder / "A02_record.json").write_text("{not json")
    (folder / "B01_links.csv.gz").unlink()
    found = {m.split(":")[0]: (s, c) for s, c, m in _tracking(build_report(tracked.root))}
    assert found == {"A01": ("warning", "tracks_newer"), "A02": ("warning", "tracks_unreadable"),
                     "B01": ("warning", "tracks_links_missing")}
    unreadable = [m for _s, c, m in _tracking(build_report(tracked.root)) if c == "tracks_unreadable"][0]
    assert unreadable.startswith("A02: the tracking record cannot be read (") and unreadable.endswith(").")


def test_validate_reports_the_launchers_not_tracked_reason_and_an_orphan_record(tracked):
    folder = tracked.out_dir / "tracks"
    (folder / "A01_record.json").write_text(json.dumps({
        "format_version": 1, "well": "A01", "fields": {},
        "not_tracked": {"status": "skipped", "reason": "the tracking environment is not ready on this host"}}))
    shutil.copy(folder / "B01_record.json", folder / "D04_record.json")
    found = {m.split(":")[0].split(" ")[0]: (s, c, m) for s, c, m in _tracking(build_report(tracked.root))}
    assert found["A01"] == ("info", "tracks_not_run",
                            "A01: not tracked (the tracking environment is not ready on this host).")
    assert found["tracks/"] == ("warning", "tracks_orphan",
                                "tracks/ holds files for D04, a well this dataset does not have.")


def test_validate_gives_no_tracking_finding_for_a_dataset_with_no_tracks_folder(tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", copies={}, untracked=("A01", "A02", "B01"))
    assert _tracking(build_report(ds.root)) == []


def test_tracking_findings_never_change_whether_a_dataset_is_clean(tracked):
    folder = tracked.out_dir / "tracks"
    moved = tracked.root / "moved_tracks"
    folder.rename(moved)
    baseline = build_report(tracked.root).is_clean
    moved.rename(folder)
    # a missing links file, an unreadable record, a newer record and an orphan: four warnings, none an error
    (folder / "B01_links.csv.gz").unlink()
    (folder / "A02_record.json").write_text("{not json")
    newer = json.loads((folder / "A01_record.json").read_text())
    (folder / "A01_record.json").write_text(json.dumps({**newer, "format_version": tt.RECORD_FORMAT_VERSION + 1}))
    shutil.copy(folder / "A01_edits.json" if (folder / "A01_edits.json").exists() else folder / "A01_tracks.csv.gz",
                folder / "A01_extra.json")
    (folder / "D04_record.json").write_text(json.dumps({"format_version": 1, "well": "D04", "fields": {}}))
    report = build_report(tracked.root)
    kinds = sorted(c for _s, c, _m in _tracking(report))
    assert kinds == ["tracks_links_missing", "tracks_newer", "tracks_orphan", "tracks_unreadable"]
    assert report.is_clean is baseline
