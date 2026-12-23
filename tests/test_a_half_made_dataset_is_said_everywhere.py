"""A dataset that a tool did not finish, what a repair may sweep, two plates' pixel sizes, and a destination inside a source.

Each was met while the Datasets tools were given to an agent, which refused what the pages took without a word."""

from __future__ import annotations

import json
import os
import time
import zipfile
from types import SimpleNamespace

import pytest

from agent.protocol import PlanMergePlates
from datasets import agent_change
from datasets.concatenate import concatenate_compute as cc
from datasets.core.dataset_paths import destination_clash
from datasets.merge_plates import controls as merge_controls
from datasets.merge_plates.apply import execute_plan as merge
from datasets.merge_plates.merge_plates_compute import MergePlatesError, build_plate_merge_plan, z_preview
from datasets.subset import controls as subset_controls
from datasets.subset.apply import execute_plan as subset
from datasets.subset.subset_compute import SubsetError, SubsetFilter, build_subset_plan
from datasets.validate.apply import apply_repairs
from datasets.validate.validate_compute import build_report
from domain.unfinished_dataset import IN_PLACE, marker_of, unfinished_note
from pipeline.converter_record import TileSource, build_record
from services.input_resolution_service import unfinished_dataset_note
from tests.fixtures.dataset_builder import build_dataset
from tests.test_subset_raw import _raw
from util.acquisition_record import write_record
from util.zip_write import staging_path

T0 = SubsetFilter(timepoint_labels=frozenset({"0h"}))
SAYS = "Subset / Split in Datasets was writing this dataset and has not finished, so some wells may be missing."


def _stopped(tmp_path):
    """What the person's Cancel leaves of a raw Subset: whole archives of some wells."""
    asked = iter([False, False] + [True] * 9)
    with pytest.raises(SubsetError, match="Cancelled"):
        subset(build_subset_plan(_raw(tmp_path / "src"), tmp_path / "half", T0), is_cancelled=lambda: next(asked), workers=1)
    wells = sorted(p.stem for p in (tmp_path / "half" / "in").glob("*.zip"))
    assert 0 < len(wells) < 3
    return tmp_path / "half"


# ── a half-made dataset ─────────────────────────────────────────────────────

def test_half_a_raw_dataset_is_no_source_and_can_still_be_finished(tmp_path):
    half, later = _stopped(tmp_path), _raw(tmp_path / "later")
    assert unfinished_note(half).startswith(SAYS) and unfinished_dataset_note(half / "in") == unfinished_note(half)
    with pytest.raises(cc.ConcatError, match=SAYS + ".*delete the hidden file .aw_subset_in_progress"):
        cc.build_merge_plan(half, later, tmp_path / "joined", gap_hours=24.0)
    with pytest.raises(cc.ConcatError, match="Dataset 2 .*" + SAYS):
        cc.build_merge_plan(later, half, tmp_path / "joined", gap_hours=24.0)
    with pytest.raises(SubsetError, match=SAYS):
        build_subset_plan(half, tmp_path / "again", T0)
    # What the pages show under the field, before anything is started.
    from datasets.concatenate.controls import is_dataset as concatenate_takes

    assert SAYS in concatenate_takes(half) and SAYS in subset_controls.is_dataset(half)
    # The same subset again clears it and makes the whole.
    subset(build_subset_plan(tmp_path / "src", half, T0))
    assert marker_of(half) is None and concatenate_takes(half) == "" == subset_controls.is_dataset(half)
    assert len(cc.build_merge_plan(half, later, tmp_path / "joined", gap_hours=24.0).wells_both) == 3


def test_half_an_analysed_dataset_is_no_source_and_validate_says_so(tmp_path):
    whole, half = (build_dataset(tmp_path / name, wells=[well], timepoints=["0h"], fovs=["1"]) for name, well in (("a", "A01"), ("b", "B01")))
    marker = half / ".aw_merge_in_progress"
    marker.touch()
    says = "Merge Plates in Datasets was writing this dataset"
    for one, two in ((whole, half), (half, whole)):
        with pytest.raises(MergePlatesError, match=says):
            build_plate_merge_plan(one, two, tmp_path / "merged")
        with pytest.raises(cc.ConcatError, match=says):
            cc.build_merge_plan(one, two, tmp_path / "joined", gap_hours=24.0)
    with pytest.raises(SubsetError, match=says):
        build_subset_plan(half, tmp_path / "cut", T0)
    assert says in merge_controls.is_whole_dataset(half) and merge_controls.is_whole_dataset(whole) == ""
    report = build_report(half)
    assert report.findings[0].code == "unfinished_dataset" and report.findings[0].message.startswith(says) and not report.is_clean
    marker.unlink()
    assert "unfinished_dataset" not in {f.code for f in build_report(half).findings}


def test_a_dataset_that_was_being_cut_is_only_taken_where_the_cut_is_finished(tmp_path):
    half = _raw(tmp_path / "half")
    (half / IN_PLACE).write_text(json.dumps({"schema": "", "separator": "", "filter": T0.as_json()}))
    says = "was changing this dataset in place and has not finished"
    with pytest.raises(cc.ConcatError, match=says):
        cc.build_merge_plan(half, _raw(tmp_path / "later"), tmp_path / "joined", gap_hours=24.0)
    assert says in unfinished_dataset_note(half / "in") and subset_controls.is_dataset(half) == ""
    build_subset_plan(half, half, T0, in_place=True)


def test_review_says_it_too(tmp_path):
    from review.core.load_controller import _report_unfinished_dataset

    said = []
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(data_dir=tmp_path / "out")), notify=SimpleNamespace(
        set_status=said.append, toast=lambda text, **_how: said.append(text)))
    (tmp_path / "out").mkdir()
    _report_unfinished_dataset(ctx)
    assert said == []
    (tmp_path / ".aw_concat_in_progress").touch()
    _report_unfinished_dataset(ctx)
    assert said == [unfinished_note(tmp_path)] * 2 and said[0].startswith("Concatenate Datasets in Datasets was writing this dataset")
    ctx.state.dataset.data_dir = None
    _report_unfinished_dataset(ctx)
    assert len(said) == 2


def test_a_load_ends_with_it(tmp_path, monkeypatch):
    """Through what the loader calls last, with the other reports silent."""
    from review.core import idle_memory
    from review.core import load_controller as loads

    for other in ("_report_incomplete_wells", "_report_unusable_fov_labels", "_report_persistence_doc_state"):
        monkeypatch.setattr(loads, other, lambda _ctx: None)
    monkeypatch.setattr(idle_memory, "install", lambda _ctx: None)
    said = []
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(data_dir=tmp_path / "out")), notify=SimpleNamespace(
        set_status=said.append, toast=lambda text, **_how: None))
    (tmp_path / "out").mkdir()
    (tmp_path / ".aw_concat_in_progress").touch()
    loads._say_loaded(ctx, SimpleNamespace(_set_status=said.append), 2, "plate", False)
    assert said == ["Loaded 2 well(s) — plate", unfinished_note(tmp_path)]


def test_every_tool_that_leaves_a_file_is_named_as_its_page_is():
    from datasets.import_loose.resume import IN_PROGRESS_MARKER as loose
    from datasets.tab import _FEATURES
    from datasets.czi_import.czi_import_compute import IN_PROGRESS_MARKER as czi
    from datasets.merge_plates.merge_plates_compute import IN_PROGRESS_MARKER as merging
    from datasets.nd2_import.nd2_import_compute import IN_PROGRESS_MARKER as nd2
    from datasets.ome_import.ome_import_compute import IN_PROGRESS_MARKER as ome
    from datasets.subset.subset_compute import IN_PLACE_MARKER, IN_PROGRESS_MARKER as cut
    from domain import unfinished_dataset as said

    kinds = {czi: "czi_import", nd2: "nd2_import", ome: "ome_import", loose: "import_loose", cut: "subset", merging: "merge_plates",
             cc.IN_PROGRESS_MARKER: "concatenate"}
    pages = {feature.kind: feature.name for feature in _FEATURES}
    assert said._WRITERS == {marker: pages[kind] for marker, kind in kinds.items()} and IN_PLACE == IN_PLACE_MARKER


def test_a_file_of_a_tool_this_version_does_not_know_is_said_too(tmp_path):
    (tmp_path / ".aw_new_in_progress").touch()
    assert unfinished_note(tmp_path).startswith("A tool in Datasets was writing this dataset")


# ── the unfinished files a repair removes ───────────────────────────────────

def _aged(path, hours):
    path.write_bytes(b"half")
    os.utime(path, (time.time() - hours * 3600,) * 2)
    return path


def test_a_repair_removes_what_was_listed_and_nothing_that_is_being_written(tmp_path):
    root = build_dataset(tmp_path / "d", wells=["A01"], timepoints=["0h"], fovs=["1"])
    mine = _aged(staging_path(root / "in" / "A01.zip"), 0)                     # this process: it is there
    mine_for_hours = _aged(staging_path(root / "in" / "B01.zip"), 5)
    fresh = _aged(root / "out" / "__aw_tmp_pipeline_info.json.x1.tmp", 0.5)    # no process in the name: another computer, perhaps
    gone = _aged(root / "out" / "__aw_tmp_A01_out.zip.pid999999999", 2)
    raw = _aged(root / "in" / "__aw_tmp_C01.zip.pid999999999", 2)
    recycled = _aged(staging_path(root / "in" / "D01.zip"), 25)                # the number belongs to another process by now
    report = build_report(root)
    said = {f.code: f for f in report.findings}
    assert set(report.leftover_files) == {f"in/{raw.name}", f"in/{recycled.name}", f"out/{gone.name}"} and report.repairable
    assert "3 unfinished file(s) that a killed process left behind: in/" in said["leftover_files"].message
    assert "3 file(s) may be being written right now" in said["files_being_written"].message
    assert report.is_clean, "a leftover file is no reason to doubt the results"
    after_the_scan = _aged(root / "out" / "__aw_tmp_late.zip.pid999999999", 2)
    done = apply_repairs(root, report)
    assert done.swept_staging_files == 3 and "swept 3 leftover" in done.summary
    assert all(p.exists() for p in (mine, mine_for_hours, fresh, after_the_scan)) and not any(p.exists() for p in (gone, raw, recycled))


def test_a_file_that_was_taken_up_again_since_the_scan_is_kept(tmp_path):
    root = build_dataset(tmp_path / "d", wells=["A01"], timepoints=["0h"], fovs=["1"])
    path = _aged(root / "out" / "__aw_tmp_A01_out.zip.pid999999999", 2)
    report = build_report(root)
    os.utime(path)
    assert apply_repairs(root, report).swept_staging_files == 0 and path.exists()


# ── two plates imaged at two magnifications ─────────────────────────────────

def _plate(root, well, timepoint, um):
    build_dataset(root, wells=[well], timepoints=[timepoint], fovs=["1"])
    write_record(root, build_record("p.czi", {(well, "1", timepoint): TileSource((0.0, 0.0), um, (8, 8))}))
    return root


@pytest.mark.parametrize("sizes, says", [
    (((0.5, 0.5), (1.3, 1.3)), "different pixel sizes (x: 0.5 and 1.3 µm per pixel)"),
    (((0.5, 0.5), (0.5, 1.3)), "different pixel sizes (y: 0.5 and 1.3 µm per pixel)"),
    (((0.5, 0.5), (0.5001, 0.5)), None), (((0.5, 0.5), (None, None)), None)])
def test_merging_two_plates_of_different_pixel_sizes_is_said(tmp_path, sizes, says):
    one, two = _plate(tmp_path / "a", "A01", "0h", sizes[0]), _plate(tmp_path / "b", "B01", "24h", sizes[1])
    plan, log = build_plate_merge_plan(one, two, tmp_path / "merged"), []
    merge(plan, log=log.append)
    shown = z_preview(one, two)[2] or ""
    told = agent_change.plan(PlanMergePlates(str(one), str(two), str(tmp_path / "for_an_agent")))
    for text in (plan.scale_warning, "\n".join(log), shown, " ".join(told["warnings"])):
        assert (says in text) if says else ("pixel sizes" not in text)


# ── a destination inside a source ───────────────────────────────────────────

def test_a_destination_among_a_source_s_images_or_results_is_refused(tmp_path):
    one, two = _plate(tmp_path / "a", "A01", "0h", (0.5, 0.5)), _plate(tmp_path / "b", "B01", "0h", (0.5, 0.5))
    (tmp_path / "link").symlink_to(one / "in")
    (tmp_path / "same").symlink_to(two)
    for dest, says in ((one / "in" / "new", "inside the 'in' folder of a"), (two / "out" / "deep" / "new", "inside the 'out' folder of b"),
                       (tmp_path / "link" / "new", "inside the 'in' folder of a"), (tmp_path / "x" / ".." / "a" / "in" / "new", "'in' folder of a"),
                       (tmp_path / "same", "a different folder from b")):
        assert says in destination_clash(dest, one, two)
        with pytest.raises(MergePlatesError, match=says):
            build_plate_merge_plan(one, two, dest)
        with pytest.raises(cc.ConcatError, match=says):
            cc.build_merge_plan(one, two, dest, gap_hours=24.0)
        with pytest.raises(SubsetError, match=says.replace(" of b", "").replace(" from b", "")):
            build_subset_plan(two if says.endswith("b") else one, dest, T0)
        assert not (one / "in" / "new").exists()
    assert destination_clash(one / "new", one, two) == "" == destination_clash(tmp_path / "new", one, tmp_path / "gone")
    with zipfile.ZipFile(one / "in" / "A01.zip") as archive:
        assert archive.namelist()


@pytest.mark.parametrize("module, page", [("concatenate", "ConcatenatePage"), ("merge_plates", "MergePlatesPage")])
def test_the_page_says_it_before_the_run(qapp, tmp_path, module, page):
    import importlib

    one, two = _plate(tmp_path / "a", "A01", "0h", (0.5, 0.5)), _plate(tmp_path / "b", "B01", "24h", (0.5, 0.5))
    shown = getattr(importlib.import_module(f"datasets.{module}.view"), page)()
    shown.set_dataset1_path(str(one))
    shown.set_dataset2_path(str(two))
    shown.set_destination_path(str(two / "in" / "new"))
    assert "inside the 'in' folder of b" in shown._cross_message() and not shown._run_btn.isEnabled()
    shown.set_destination_path(str(tmp_path / "new"))
    assert shown._cross_message() == ""
