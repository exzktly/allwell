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
from datasets.concatenate.in_place import append_in_place, build_append_plan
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
    # the exchange archive names its well inside, so it is not carried under a new name
    assert sorted(got) == sorted(n for n in _files_of("C05") if "exchange" not in n)
    for kind in ("links.csv.gz", "tracks.csv.gz", "edits.json"):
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
            division_filter=record["provenance"]["division_filter"],
            tile_max_cells=record["parameters"]["tile_max_cells"], z=record["provenance"]["z"]), fov
    assert [line for line in logs if "cell tracks" in line] == [CARRIED]
    assert [line for line in logs if "exchange" in line] == [
        "The exchange files of 1 renamed well(s) were not carried; their tracks are kept, and the exchange file can be made again by running the well with Track cells."]
    assert not (dest / "out" / ".aw_roundtrip").exists()


def test_merge_plates_carries_the_first_datasets_tracks_unrenamed_and_logs_each_plate(tmp_path):
    ds1, ds2, dest, logs = _merge(tmp_path)
    got = _tracks(dest / "out")
    # B01 keeps its name, so its exchange archive comes with it, byte for byte; C05 was renamed, so its does not
    assert sorted(got) == sorted([n for n in _files_of("B01") if "edits" not in n]
                                 + [n for n in _files_of("C05") if "exchange" not in n])
    assert got["B01_links.csv.gz"] == _tracks(ds1.out_dir)["B01_links.csv.gz"]
    assert got["B01_exchange.zip"] == _tracks(ds1.out_dir)["B01_exchange.zip"]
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


# --- Validate never raises because of tracking ------------------------------------------------------------------


def test_a_corrupt_label_archive_makes_the_tracks_unverified_and_the_report_still_comes_back(tracked):
    (tracked.out_dir / "A01_out.zip").write_bytes(b"this is not a zip archive")
    found = [(s, c, m) for s, c, m in _tracking(build_report(tracked.root)) if m.startswith("A01:")]
    assert len(found) == 1
    severity, code, message = found[0]
    assert (severity, code) == ("info", "tracks_unverified")
    assert message.startswith("A01: tracks present; they cannot be checked because A01_out.zip cannot be read (")
    assert "A01_out.zip cannot be opened as an archive" in message


def test_two_label_images_for_one_frame_make_the_tracks_unverified_and_the_report_still_comes_back(tracked):
    archive = tracked.out_dir / "A01_out.zip"
    with zipfile.ZipFile(archive, "a") as zf:
        zf.writestr("exp_DAPI_A01_001_00h00m_labels.tiff", b"second label image of the same frame")
    found = [(s, c, m) for s, c, m in _tracking(build_report(tracked.root)) if m.startswith("A01:")]
    assert [(s, c) for s, c, _m in found] == [("info", "tracks_unverified")]
    assert "A01_out.zip cannot be read (" in found[0][2] and "holds two label images" in found[0][2]


def test_any_track_error_from_the_digest_is_a_finding_and_not_a_failed_scan(tracked, monkeypatch):
    class Odd(tt.TrackError):
        pass

    def boom(*_a, **_k):
        raise Odd("odd failure")

    monkeypatch.setattr(tt, "field_digests", boom)
    report = build_report(tracked.root)
    assert [(s, c, m) for s, c, m in _tracking(report)] == [
        ("info", "tracks_unverified",
         f"{w}: tracks present; they cannot be checked because {w}_out.zip cannot be read (odd failure).")
        for w in ("A01", "A02", "B01")]


# --- Validate: the other states ---------------------------------------------------------------------------------


def test_files_without_a_record_are_named(tracked):
    folder = tracked.out_dir / "tracks"
    (folder / "A01_record.json").unlink()
    messages = [(s, c, m) for s, c, m in _tracking(build_report(tracked.root)) if m.startswith("A01:")]
    assert messages == [("warning", "tracks_record_missing",
                         "A01: tracks/ holds A01_links.csv.gz, A01_tracks.csv.gz and no tracking record.")]


def test_orphan_files_without_a_record_are_an_orphan_warning(tracked):
    shutil.copy(tracked.out_dir / "tracks" / "B01_links.csv.gz", tracked.out_dir / "tracks" / "D04_links.csv.gz")
    found = [(s, c, m) for s, c, m in _tracking(build_report(tracked.root)) if "D04" in m]
    assert found == [("warning", "tracks_orphan", "tracks/ holds files for D04, a well this dataset does not have.")]


def test_a_well_whose_every_field_failed_is_not_reported_as_zero_of_two_tracked(tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", copies={}, failed=("A01",))
    found = [(s, c, m) for s, c, m in _tracking(build_report(ds.root)) if m.startswith("A01:")]
    # a record naming no tracked field has no links file, and that is "no tracks", not "links missing"
    assert found == [("warning", "tracks_none",
                      "A01: tracking did not produce tracks for this well (2 field(s): 2 failed, 0 skipped).")]


def _edit_record(ds: TrackedDataset, well: str, edit) -> None:
    path = ds.out_dir / "tracks" / f"{well}_record.json"
    record = json.loads(path.read_text())
    edit(record)
    path.write_text(json.dumps(record))


def test_tracks_ok_counts_the_tracked_fields_out_of_all_the_records_fields(tracked):
    def one_failed(record):
        record["fields"]["002"] = {**record["fields"]["002"], "status": "failed", "reason": "out of memory"}

    _edit_record(tracked, "A01", one_failed)
    found = [(s, c, m) for s, c, m in _tracking(build_report(tracked.root)) if m.startswith("A01:")]
    assert found == [("info", "tracks_ok", "A01: tracks present for 1 of 2 field(s).")]


def test_a_field_with_no_label_images_left_in_the_archive_is_stale(tracked):
    archive = tracked.out_dir / "A01_out.zip"
    tmp = archive.with_name("A01_out.zip.new")
    with zipfile.ZipFile(archive) as old, zipfile.ZipFile(tmp, "w") as new:
        for item in old.infolist():
            if "_002_" not in item.filename:
                new.writestr(item, old.read(item.filename))
    tmp.replace(archive)
    found = [(s, c, m) for s, c, m in _tracking(build_report(tracked.root)) if m.startswith("A01:")]
    assert [c for _s, c, _m in found] == ["tracks_stale", "tracks_ok"]
    assert "field(s) 002 were made" in found[0][2]
    assert found[1][2] == "A01: tracks present for 1 of 2 field(s)."


def test_the_label_archive_is_found_under_either_spelling_of_the_well(tracked):
    (tracked.out_dir / "A01_out.zip").rename(tracked.out_dir / "A1_out.zip")
    found = [(s, c, m) for s, c, m in _tracking(build_report(tracked.root)) if m.startswith("A01:")]
    assert found == [("info", "tracks_ok", "A01: tracks present for 2 of 2 field(s).")]


def test_which_spelling_wins_when_both_are_on_disk(tmp_path):
    folder = tmp_path / "out" / "tracks"
    folder.mkdir(parents=True)
    for stem in ("A1", "A01"):
        (folder / f"{stem}_record.json").write_text("{}")
    assert wells_with_track_files(tmp_path / "out") == {"A01": "A01"}


# --- Atomic copy ----------------------------------------------------------------------------------------------


def test_a_copy_is_written_beside_its_destination_and_a_failure_leaves_nothing_under_the_final_name(
        source, tmp_path, monkeypatch):
    """The bytes go to a staging name; only a rename publishes the final one. A crash that cleans nothing up (the
    process killed) would therefore leave no half-written file under a name a reader trusts."""
    written: list[Path] = []

    def fails_after_writing_some(_src, dst, **_kw):
        written.append(Path(dst))
        Path(dst).write_bytes(b"half")
        raise OSError("disk full")

    monkeypatch.setattr(track_files.shutil, "copyfile", fails_after_writing_some)
    dest_out = tmp_path / "dest" / "out"
    with pytest.raises(OSError, match="disk full"):
        carry_track_files(source.out_dir, dest_out, {"A01": "A01"})
    assert [p.name for p in written] == ["A01_links.csv.gz.tmp"]       # staged, not written under the final name
    assert _tracks(dest_out) == {}                                     # and cleaned up


# --- The tracking block ----------------------------------------------------------------------------------------


def _block(ds: TrackedDataset, model: str) -> dict:
    block = {"format_version": 1, "mode": "greedy", "model": model}
    path = ds.out_dir / "pipeline_info.json"
    info = json.loads(path.read_text())
    path.write_text(json.dumps({**info, "tracking": block}))
    return block


def _info(dest: Path) -> dict:
    return json.loads((dest / "out" / "pipeline_info.json").read_text())


def test_merge_plates_takes_the_tracking_block_of_the_first_plate_that_had_a_tracked_well_carried(tmp_path):
    ds1 = build_tracked_dataset(tmp_path / "ds1", wells=("B01",), copies={}, untracked=("B01",))
    ds2 = build_tracked_dataset(tmp_path / "ds2", wells=("A01",), copies={})
    _block(ds1, "plate one")
    wanted = _block(ds2, "plate two")
    merge_execute(build_plate_merge_plan(ds1.root, ds2.root, tmp_path / "dest", well_map={"A01": "C05"}))
    assert _info(tmp_path / "dest")["tracking"] == wanted


def test_merge_plates_prefers_the_first_plates_block_when_both_plates_carried_tracks(tmp_path):
    ds1 = build_tracked_dataset(tmp_path / "ds1", wells=("B01",), copies={})
    ds2 = build_tracked_dataset(tmp_path / "ds2", wells=("A01",), copies={})
    first = _block(ds1, "plate one")
    _block(ds2, "plate two")
    merge_execute(build_plate_merge_plan(ds1.root, ds2.root, tmp_path / "dest"))
    assert _info(tmp_path / "dest")["tracking"] == first


def test_merge_plates_drops_the_block_when_no_track_was_carried(tmp_path):
    ds1 = build_tracked_dataset(tmp_path / "ds1", wells=("B01",), copies={}, untracked=("B01",))
    ds2 = build_tracked_dataset(tmp_path / "ds2", wells=("A01",), copies={}, untracked=("A01",))
    _block(ds1, "plate one")
    _block(ds2, "plate two")
    merge_execute(build_plate_merge_plan(ds1.root, ds2.root, tmp_path / "dest"))
    assert "tracking" not in _info(tmp_path / "dest")


def test_subset_keeps_the_block_for_a_wells_only_subset_and_drops_it_for_a_cut(source, tmp_path):
    wanted = _block(source, "the source")
    _subset(source, tmp_path / "wells", SubsetFilter(wells=frozenset({"A01"})))
    assert _info(tmp_path / "wells")["tracking"] == wanted
    _subset(source, tmp_path / "cut", SubsetFilter(timepoint_labels=frozenset({"00h00m"})))
    assert "tracking" not in _info(tmp_path / "cut")
    # a subset with no tracked kept well holds no record, so it keeps no block either
    plain = build_tracked_dataset(tmp_path / "plain", untracked=("B01",))
    _block(plain, "plain")
    _subset(plain, tmp_path / "plain_dest", SubsetFilter(wells=frozenset({"B01"})))
    assert "tracking" not in _info(tmp_path / "plain_dest")


def test_a_subset_naming_every_timepoint_and_field_cuts_nothing_and_carries_the_tracks(source, tmp_path):
    wanted = _block(source, "the source")
    logs = _subset(source, tmp_path / "all", SubsetFilter(
        wells=frozenset({"A01"}), timepoint_labels=frozenset(source.timepoints), fovs=frozenset({"001", "002"})))
    assert sorted(_tracks(tmp_path / "all" / "out")) == sorted(_files_of("A01"))
    assert [line for line in logs if "cell tracks" in line] == [CARRIED]
    assert _info(tmp_path / "all")["tracking"] == wanted


def test_a_subset_missing_one_timepoint_or_one_field_is_a_cut(source, tmp_path):
    missing_timepoint = frozenset(source.timepoints[:-1])
    logs = _subset(source, tmp_path / "t", SubsetFilter(wells=frozenset({"A01"}), timepoint_labels=missing_timepoint))
    assert _tracks(tmp_path / "t" / "out") == {}
    assert "A01: tracks not carried, the subset changes its timepoints, fields or channels." in logs
    _subset(source, tmp_path / "f", SubsetFilter(wells=frozenset({"A01"}), fovs=frozenset({"001"})))
    assert _tracks(tmp_path / "f" / "out") == {}


def test_orphan_track_files_are_dropped_with_one_sentence_by_merge_and_by_subset(tmp_path):
    ds1 = build_tracked_dataset(tmp_path / "ds1", wells=("B01",), copies={})
    ds2 = build_tracked_dataset(tmp_path / "ds2", wells=("A01",), copies={})
    (ds1.out_dir / "tracks" / "D04_links.csv.gz").write_bytes(b"orphan")
    logs: list[str] = []
    merge_execute(build_plate_merge_plan(ds1.root, ds2.root, tmp_path / "dest"), log=logs.append)
    assert [line for line in logs if "Track files for" in line] == [
        "Track files for 1 well(s) that dataset 1 does not hold were not carried: D04."]
    assert not any(name.startswith("D04") for name in _tracks(tmp_path / "dest" / "out"))
    logs = _subset(ds1, tmp_path / "sub", SubsetFilter(wells=frozenset({"B01"})))
    assert [line for line in logs if "Track files for" in line] == [
        "Track files for 1 well(s) the source dataset does not hold were not carried: D04."]
    assert not any(name.startswith("D04") for name in _tracks(tmp_path / "sub" / "out"))


# --- Concatenate, every mode -----------------------------------------------------------------------------------


def _raw_plate(root: Path, *, wells, timepoints=("00h00m", "00h30m"), fovs=("001", "002")) -> Path:
    (root / "in").mkdir(parents=True)
    for well in wells:
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w") as archive:
            for tp in timepoints:
                for fov in fovs:
                    for channel in ("DAPI", "GFP"):
                        name = f"exp_{channel}_{well}_{fov}_{tp}.tif"
                        archive.writestr(name, f"raw:{name}".encode() * 10)
    return root


SENTENCE = "tracks not carried, concatenation makes a new movie. Run the result with Track cells to track it."


def test_concatenate_analysed_plus_analysed_drops_the_block_and_the_tracks(tmp_path):
    first = build_tracked_dataset(tmp_path / "d1", wells=("A01",), copies={})
    second = build_tracked_dataset(tmp_path / "d2", wells=("B01",), copies={})
    _block(first, "one")
    _block(second, "two")
    logs: list[str] = []
    concat_apply.execute_plan(build_merge_plan(first.root, second.root, tmp_path / "dest"), log=logs.append)
    assert not (tmp_path / "dest" / "out" / "tracks").exists()
    assert "tracking" not in _info(tmp_path / "dest")
    assert [line for line in logs if "tracks not carried" in line] == [f"A01: {SENTENCE}", f"B01: {SENTENCE}"]


def test_concatenate_analysed_plus_raw_new_dataset_drops_the_block_and_the_tracks(tmp_path):
    first = build_tracked_dataset(tmp_path / "d1", wells=("A01", "B01"), copies={}, with_images=True)
    _block(first, "one")
    _raw_plate(tmp_path / "d2", wells=("A01",))
    plan = build_merge_plan(first.root, tmp_path / "d2", tmp_path / "dest")
    logs: list[str] = []
    concat_apply.execute_plan(plan, log=logs.append)
    assert not (tmp_path / "dest" / "out" / "tracks").exists()
    assert "tracking" not in _info(tmp_path / "dest")
    assert [line for line in logs if "tracks not carried" in line] == [f"A01: {SENTENCE}", f"B01: {SENTENCE}"]


def test_concatenate_in_place_removes_the_tracks_of_the_wells_it_changes_and_names_each_once(tmp_path):
    first = build_tracked_dataset(tmp_path / "d1", wells=("A01", "B01"), copies={}, with_images=True)
    wanted = _block(first, "one")
    _raw_plate(tmp_path / "d2", wells=("A01",))
    plan = build_append_plan(first.root, tmp_path / "d2")
    logs: list[str] = []
    append_in_place(plan, logs.append)
    assert [line for line in logs if "tracks not carried" in line] == [f"A01: {SENTENCE}"]
    assert sorted(_tracks(first.out_dir)) == sorted(n for n in _files_of("B01") if "edits" not in n and "exchange" not in n)
    # B01 was not touched and still has a record, so the block stays, unchanged
    assert _info(first.root)["tracking"] == wanted


def test_concatenate_in_place_drops_the_block_with_the_last_track_record(tmp_path):
    first = build_tracked_dataset(tmp_path / "d1", wells=("A01",), copies={}, with_images=True)
    _block(first, "one")
    _raw_plate(tmp_path / "d2", wells=("A01",))
    append_in_place(build_append_plan(first.root, tmp_path / "d2"), lambda _m: None)
    assert not (first.out_dir / "tracks").exists()
    assert "tracking" not in _info(first.root)


def test_concatenate_in_place_leaves_an_untracked_dataset_alone(tmp_path):
    first = build_tracked_dataset(tmp_path / "d1", wells=("A01",), copies={}, untracked=("A01",), with_images=True)
    before = (first.out_dir / "pipeline_info.json").read_bytes()
    _raw_plate(tmp_path / "d2", wells=("A01",))
    logs: list[str] = []
    append_in_place(build_append_plan(first.root, tmp_path / "d2"), logs.append)
    assert (first.out_dir / "pipeline_info.json").read_bytes() == before
    assert not [line for line in logs if "tracks" in line.lower()]
