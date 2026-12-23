"""Concatenate, Subset, Merge plates and Repair for an agent (``datasets/agent_change.py``): plan, start, and the job.

Every image's bytes name the dataset, well, channel, field and timepoint they were written for, and every measured area is
another number, so an image or a row that lands in a wrong well or at a wrong time is seen in the new dataset itself. The
sources are compared byte for byte around everything.
"""

from __future__ import annotations

import csv
import dataclasses
import io
import json
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from agent import jobs, plans
from agent import protocol as P
from agent.job_process import Failed, Job, Stopped
from agent.unfinished import COPIES, refuse_unfinished_copy
from analyze.agent_run import plan as plan_run
from datasets import agent_change as A
from datasets.concatenate import concatenate_compute
from datasets.merge_plates import merge_plates_compute
from datasets.subset import subset_compute
from datasets.validate.apply import apply_repairs
from datasets.validate.validate_compute import build_report
from pipeline.converter_record import TileSource, build_record
from tests._agent_worker import AgentProcess
from tests._append_crash import crash_append
from tests.fixtures.dataset_builder import build_dataset
from util import zip_append
from util.acquisition_record import write_record


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_DESKTOP", "1")


def _bytes(root) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(Path(root).rglob("*")) if p.is_file()}


def _members(path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _raw(root, *, wells=("A01", "C02"), timepoints=("0h", "6h"), fields=("f0", "f1"), channels=("DAPI", "GFP"), started=None,
         pixel=None):
    (root / "in").mkdir(parents=True)
    for well in wells:
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w") as archive:
            for name in (f"E_{c}_{well}_{f}_{t}.tif" for t in timepoints for f in fields for c in channels):
                archive.writestr(name, f"{root.name}|{name}")
    if started or pixel:
        tiles = {(w, f, t): TileSource((1.0, 2.0), (pixel or 0.5, pixel or 0.5), (4, 4)) for w in wells for f in fields
                 for t in timepoints}
        record = build_record(f"{root.name}.nd2", tiles)
        for token in timepoints:
            record["timepoints"][token]["started_at"] = started[token] if started else None
        write_record(root, record)
    return root


def _analysed(root, first_area=100, **what):
    what = {"wells": ["A01", "B02"], "timepoints": ["0h", "24h"], "fovs": ("F001", "F002"), **what}
    build_dataset(root, **what)
    for path in [*(root / "in").glob("*.zip"), *(root / "out").glob("*.zip")]:
        names = list(_members(path))
        with zipfile.ZipFile(path, "w") as archive:
            for name in names:
                archive.writestr(name, f"{root.name}|{name}")
    for table in sorted((root / "out").glob("*.csv")):
        rows = list(csv.DictReader(table.open()))
        for row in rows:
            row["area_px"], first_area = first_area, first_area + 1
        with table.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    return root


def _areas(root, well) -> dict[tuple[str, str], int]:
    return {(r["fov"], r["timepoint"]): int(r["area_px"])
            for r in csv.DictReader((root / "out" / f"measurements_{well}.csv").open())}


def _join(one, two, dest, **more):
    return A.plan(P.PlanConcatenate(str(one), str(two), str(dest), **more))


def _cut(source, dest, **more):
    return A.plan(P.PlanSubset(str(source), str(dest), **more))


def _merge(one, two, dest, **more):
    return A.plan(P.PlanMergePlates(str(one), str(two), str(dest), **more))


def _run(tmp_path, plan, job=None):
    """The planned work, in this process."""
    folder = tmp_path / "job"
    folder.mkdir(exist_ok=True)
    return A.run({"plan_id": plan["plan_id"]}, job or Job(folder))


class StopsAfter(Job):
    """A job that is asked to stop when the work has looked *times* times. Each tool looks once before each well."""

    def __init__(self, folder, times) -> None:
        folder.mkdir(exist_ok=True)
        super().__init__(folder)
        self.times, self.looked = times, 0

    def stop_asked(self) -> bool:
        self.looked += 1
        return self.looked > self.times


# ── through the real worker and a real job ──────────────────────────────────

def _through_the_worker(tmp_path, method, **params) -> tuple[dict, dict]:
    with AgentProcess(tmp_path) as worker:
        plan = worker.ask(method, **params)["result"]
        shown = worker.ask("start_dataset_change", plan_id=plan["plan_id"])["result"]
        assert shown["plan_id"] == plan["plan_id"] and "job_id" not in shown and not jobs._all()
        begun = worker.ask("start_dataset_change", plan_id=plan["plan_id"], approved=True)["result"]
        deadline = time.monotonic() + 60
        while (got := worker.ask("job_status", job_id=begun["job_id"])["result"])["state"] in jobs.LIVE:
            assert time.monotonic() < deadline
            time.sleep(0.05)
    assert got["state"] == "done", got
    return plan, got


def test_two_raw_datasets_are_joined_in_time_by_a_real_job(tmp_path):
    one, two = _raw(tmp_path / "day0"), _raw(tmp_path / "day1", wells=("A01", "D03"), timepoints=("0h", "2h"))
    before = _bytes(one), _bytes(two)
    plan, got = _through_the_worker(tmp_path, "plan_concatenate", dataset1=str(one), dataset2=str(two),
                                    destination=str(tmp_path / "all"), gap="18h")
    assert (_bytes(one), _bytes(two)) == before
    assert plan["would_write"]["wells"]["names"] == ["A01", "C02", "D03"]
    assert plan["would_write"]["timepoints"]["names"] == ["0h", "6h", "24h", "26h"]
    assert plan["settings"]["dataset2_timepoints_become"] == {"0h": "24h", "2h": "26h"}
    made = _members(tmp_path / "all" / "in" / "A01.zip")
    assert len(made) == 16 and made["E_GFP_A01_f1_26h.tif"] == b"day1|E_GFP_A01_f1_2h.tif"
    assert made["E_GFP_A01_f1_6h.tif"] == b"day0|E_GFP_A01_f1_6h.tif"
    assert set(_members(tmp_path / "all" / "in" / "D03.zip")) == {
        f"E_{c}_D03_{f}_{t}.tif" for c in ("DAPI", "GFP") for f in ("f0", "f1") for t in ("24h", "26h")}
    result = got["result"]
    assert (result["dataset"], result["wells"]["names"], result["images"], result["shortfall"]) == (
        str(tmp_path / "all"), ["A01", "C02", "D03"], 32, None) and result["images"] == plan["would_write"]["images"]
    assert "plan_run" in result["next"] and got["progress"]["done"] == 3


def test_part_of_an_analysed_dataset_is_copied_by_a_real_job(tmp_path):
    source = _analysed(tmp_path / "plate", wells=["A01", "B02", "C03"], timepoints=["0h", "24h", "48h"])
    before = _bytes(source)
    plan, got = _through_the_worker(tmp_path, "plan_subset", source=str(source), destination=str(tmp_path / "part"),
                                    wells=["c3", "A01"], timepoints=["48h", "0h"], fovs=["F002"])
    assert _bytes(source) == before
    assert plan["left_out"] == [{"what": "wells", "count": 1, "names": ["B02"]},
                                {"what": "timepoints", "count": 1, "names": ["24h"]}]
    part = tmp_path / "part"
    assert sorted(p.name for p in (part / "in").iterdir()) == ["A01.zip", "C03.zip"]
    assert _members(part / "in" / "C03.zip") == {
        name: f"plate|{name}".encode() for name in ("exp_GFP_C03_F002_0h.tif", "exp_GFP_C03_F002_48h.tif")}
    whole = _areas(source, "C03")
    assert _areas(part, "C03") == {key: whole[key] for key in (("F002", "0h"), ("F002", "48h"))}
    assert got["result"]["images"] == plan["would_write"]["images"] == 4 and got["result"]["shortfall"] is None
    assert "open_dataset" in got["result"]["next"]


def test_two_plates_are_put_on_one_by_a_real_job(tmp_path):
    one, two = _analysed(tmp_path / "p1"), _analysed(tmp_path / "p2", first_area=500)
    before = _bytes(one), _bytes(two)
    plan, got = _through_the_worker(tmp_path, "plan_merge_plates", dataset1=str(one), dataset2=str(two),
                                    destination=str(tmp_path / "both"), dataset2_first_well="E05")
    assert (_bytes(one), _bytes(two)) == before
    assert plan["settings"]["dataset2_wells_become"] == {"A01": "E05", "B02": "F06"}
    assert got["result"]["wells"]["names"] == ["A01", "B02", "E05", "F06"]
    assert _members(tmp_path / "both" / "in" / "F06.zip")["exp_GFP_F06_F002_24h.tif"] == b"p2|exp_GFP_B02_F002_24h.tif"
    assert _areas(tmp_path / "both", "F06") == _areas(two, "B02") and _areas(tmp_path / "both", "B02") == _areas(one, "B02")


def _to_be_repaired(root):
    """A plate whose record lists a timepoint it has no image of and misses one, with one exclusion of an older segmentation."""
    _analysed(root, real_images=True)
    info = json.loads((root / "out" / "pipeline_info.json").read_text())
    info["available_timepoints"], info["notes"] = ["0h", "72h"], "mine"
    (root / "out" / "pipeline_info.json").write_text(json.dumps(info))
    now = str((root / "out" / "A01_out.zip").stat().st_mtime_ns)
    (root / "out" / "cell_overrides.json").write_text(json.dumps({"version": 2, "overrides": [
        {"well": "A01", "fov": "F001", "tp": "0", "nucleus_id": "1", "included": "0", "seg_fp": now},
        {"well": "A01", "fov": "F001", "tp": "0", "nucleus_id": "7", "included": "0", "seg_fp": "older"}]}))
    (root / "in" / "__aw_tmp_A01.zip.pid1").write_bytes(b"half")
    (root / "out" / "__aw_tmp_A01_out.zip.pid1").write_bytes(b"half")
    return root


def test_what_validate_flags_is_repaired_by_a_real_job_and_no_raw_file_is_touched(tmp_path):
    root = _to_be_repaired(tmp_path / "plate")
    raw, before = _bytes(root / "in"), _bytes(root)
    plan, got = _through_the_worker(tmp_path, "plan_repair", path=str(root))
    assert [r["repair"] for r in plan["repairs"]] == ["list_of_timepoints", "stale_exclusions", "leftover_files"]
    assert "takes out 72h and adds 24h" in plan["repairs"][0]["does"] and "Drops 1 " in plan["repairs"][1]["does"]
    assert any("__aw_tmp_A01.zip.pid1" in text for text in plan["not_offered"])
    assert plan["found"]["dataset"] == str(root) and {"sidecar_timepoints_drift", "stale_overrides"} <= {
        f["kind"] for f in plan["found"]["findings"]}
    assert _bytes(root / "in") == raw and "__aw_tmp_A01.zip.pid1" in raw
    after = _bytes(root)
    info = json.loads(after["out/pipeline_info.json"])
    assert (info["available_timepoints"], info["notes"], info["run_check"]["source"]) == (["0h", "24h"], "mine", "validate")
    assert [o["nucleus_id"] for o in json.loads(after["out/cell_overrides.json"])["overrides"]] == ["1"]
    assert {name for name in before if after.get(name) != before[name]} == {
        "out/pipeline_info.json", "out/cell_overrides.json", "out/__aw_tmp_A01_out.zip.pid1"}
    result = got["result"]
    assert result["changed_files"] == ["cell_overrides.json was changed", "pipeline_info.json was changed"]
    assert not {"sidecar_timepoints_drift", "stale_overrides"} & {f["kind"] for f in result["found_now"]["findings"]}
    assert result["shortfall"] is None and A.plan(P.PlanRepair(str(root)))["plan_id"] is None


# ── what is asked, and what is refused ──────────────────────────────────────

def test_the_gap_is_asked_for_unless_the_records_say_it(tmp_path):
    one, two = _raw(tmp_path / "d1"), _raw(tmp_path / "d2")
    plan = _join(one, two, tmp_path / "new")
    assert plan["plan_id"] is None and plan["would_write"] is None and plan["settings"] is None
    (question,) = plan["needs_an_answer"]
    assert question["settings"] == ["gap"] and "usually 6h apart" in question["question"]
    assert _join(one, two, tmp_path / "new", gap="1d 6h")["settings"]["gap_source"] == "entered"

    at = {"0h": "2026-05-01T08:00:00+00:00", "6h": "2026-05-01T14:00:00+00:00"}
    later = {"0h": "2026-05-02T13:00:00+00:00", "6h": "2026-05-02T19:00:00+00:00"}
    one, two = _raw(tmp_path / "r1", started=at), _raw(tmp_path / "r2", started=later)
    plan = _join(one, two, tmp_path / "new")
    assert (plan["settings"]["gap"], plan["settings"]["gap_source"], plan["needs_an_answer"]) == ("23h", "recorded", [])
    assert plan["settings"]["dataset2_timepoints_become"] == {"0h": "29h", "6h": "35h"}
    assert "Dataset 2 begins 23h after dataset 1's last timepoint (6h), as the two acquisition records say" in plan["told"]
    assert any("You entered 5h" in text for text in _join(one, two, tmp_path / "new", gap="5h")["warnings"])
    # The record that answered the question goes, and with it the plan.
    (two / "in" / "acquisition.json").unlink()
    (one / "in" / "acquisition.json").unlink()
    with pytest.raises(P.Refused, match="it now needs an answer from the person"):
        A.start(P.StartDatasetChange(plan["plan_id"], True))


def test_where_a_second_plate_goes_is_asked_only_when_the_wells_meet(tmp_path):
    one = _analysed(tmp_path / "p1", wells=["A01", "B02"])
    two = _analysed(tmp_path / "p2", wells=["B02", "G12"], timepoints=["0h", "48h"])
    plan = _merge(one, two, tmp_path / "new")
    (question,) = plan["needs_an_answer"]
    assert plan["plan_id"] is None and question["settings"] == ["dataset2_first_well"] and "(B02)" in question["question"]
    # The block is rows B to G by columns 2 to 12, so its corner fits in A to C by 1 to 2. B02 keeps it on dataset 1's B02,
    # A01 lands its corner on dataset 1's A01, and every other place is free.
    assert question["options"] == ["A02", "B01", "C01", "C02"]
    for place in question["options"]:
        assert _merge(one, two, tmp_path / "new", dataset2_first_well=place)["plan_id"]
    with pytest.raises(P.Refused, match="schema|naming"):       # refused outright, and not after a question
        _merge(one, _analysed(tmp_path / "other", info_extra={"schema": "experiment:channel:well:timepoint:fov"}), tmp_path / "new")
    apart = _merge(one, _analysed(tmp_path / "p3", wells=["D04"]), tmp_path / "new")
    assert apart["plan_id"] and apart["told"] == ["Every well keeps its place"]


def test_a_plate_that_fits_nowhere_is_refused_with_the_wells(tmp_path):
    full = [f"{r}{c:02d}" for r in "ABCDEFGH" for c in range(1, 13)]
    one, two = _analysed(tmp_path / "p1", wells=full[:95], fovs=("F1",)), _analysed(tmp_path / "p2", wells=["A01", "H12"])
    with pytest.raises(P.Refused, match="would collide.*A01"):
        _merge(one, two, tmp_path / "new")


def test_differences_between_the_sources_are_named(tmp_path):
    one = _analysed(tmp_path / "p1")
    two = _analysed(tmp_path / "p2", wells=["D04"], timepoints=["0h", "48h"], info_extra={"fluor_tokens": ["nir", "rfp"]})
    plan = _merge(one, two, tmp_path / "new")
    assert plan["differences"][:4] == ["Timepoints only in dataset 1: 24h.", "Timepoints only in dataset 2: 48h.",
                                       "Channels only in dataset 1: gfp.", "Channels only in dataset 2: rfp."]
    assert "not recorded" in plan["differences"][4] and any("ragged" in text for text in plan["warnings"])
    at = {"0h": "2026-05-01T08:00:00+00:00", "6h": "2026-05-01T14:00:00+00:00"}
    plan = _join(_raw(tmp_path / "r1", pixel=0.5, started=at), _raw(tmp_path / "r2", pixel=0.25, wells=("A01",), started=at),
                 tmp_path / "new", gap="2h")
    assert plan["differences"] == [
        "Wells only in dataset 1: C02.", "Pixel size: 0.5 µm in dataset 1 and 0.25 µm in dataset 2. Areas, distances and "
        "intensities of the two may not be comparable."]
    assert any("different pixel sizes" in text for text in plan["warnings"])


@pytest.mark.parametrize("asked, named", [
    ({"wells": ["A01", "H12"]}, "wells H12"), ({"timepoints": ["6h", "7h"]}, "timepoints 7h"),
    ({"fovs": ["f0", "f9"]}, "FOVs f9"), ({"channels": ["GFP", "RFP"]}, "channels RFP"),
    ({"z_plane_indices": [0]}, "plane"), ({"wells": []}, "wells is empty"), ({"channels": []}, "channels is empty")])
def test_what_the_source_does_not_hold_is_refused_and_not_left_out(tmp_path, asked, named):
    source = _raw(tmp_path / "plate")
    with pytest.raises(P.Refused, match=named):
        _cut(source, tmp_path / "new", **asked)


def test_a_raw_dataset_is_cut_by_channel_and_a_name_schema_is_used(tmp_path):
    source = _raw(tmp_path / "plate")
    plan = _cut(source, tmp_path / "new", channels=["gfp"], wells=["C02"], timepoints=["6h"])
    result = _run(tmp_path, plan)
    assert _members(tmp_path / "new" / "in" / "C02.zip") == {
        f"E_GFP_C02_{f}_6h.tif": f"plate|E_GFP_C02_{f}_6h.tif".encode() for f in ("f0", "f1")}
    assert result["images"] == 2 and "Channels kept (1): gfp" in plan["told"]
    named = _raw(tmp_path / "named")
    plan = _cut(named, tmp_path / "x", timepoints=["f1"], filename_schema="experiment:channel:well:timepoint:fov")
    assert plan["settings"]["filename_schema"] == "experiment:channel:well:timepoint:fov"
    assert plan["would_write"]["images"] == 8 and "the schema you typed" in " ".join(plan["told"])
    with pytest.raises(P.Refused, match="only for a dataset that is not analysed"):
        _cut(_analysed(tmp_path / "done"), tmp_path / "y", filename_schema="well:fov")
    with pytest.raises(P.Refused, match="Choosing channels is only for"):
        _cut(tmp_path / "done", tmp_path / "y", channels=["gfp"])


def test_the_planes_kept_are_the_ones_named(tmp_path):
    import tifffile

    from pipeline import zstack
    from tests.test_zstack_subset_raw import _raw as stacks

    plan = _cut(stacks(tmp_path / "plate"), tmp_path / "new", z_plane_indices=[4, 1])
    assert "Z planes, counted from 0 kept (2): 1, 4" in plan["told"]
    _run(tmp_path, plan)
    data = _members(tmp_path / "new" / "in" / "A02.zip")["E_GFP_A02_f0_0h.tif"]
    assert [int(page[0, 0]) for page in tifffile.imread(io.BytesIO(data))] == [11, 41]
    with zstack.open_stack(data) as stack:
        assert stack.plane_indices == [1, 4]


def test_a_well_left_without_an_image_is_said_before_and_after(tmp_path):
    source = _raw(tmp_path / "plate", timepoints=("0h",))
    with zipfile.ZipFile(source / "in" / "D04.zip", "w") as archive:
        archive.writestr("E_GFP_D04_f0_6h.tif", b"later")
    plan = _cut(source, tmp_path / "new", timepoints=["6h"])
    assert "A01, C02: none of the well's images is among what is kept." in plan["warnings"]
    assert "2 well(s) hold nothing of what was kept: A01, C02" in _run(tmp_path, plan)["shortfall"]
    assert "a copy of the whole dataset" in _cut(source, tmp_path / "x")["warnings"][0]


@pytest.mark.parametrize("ask", [
    lambda one, two: P.PlanConcatenate(one, two, gap="2h", in_place=True),
    lambda one, two: P.PlanConcatenate(one, two, one + "/new", gap="2h", in_place=True),
    lambda one, two: P.PlanSubset(one, wells=["A01"], in_place=True)])
def test_the_modes_that_change_raw_archives_are_refused_by_name(tmp_path, ask):
    one, two = _raw(tmp_path / "d1"), _raw(tmp_path / "d2")
    before = _bytes(tmp_path / "d1")
    with pytest.raises(P.Refused, match="in place is for the person, in All-Well itself.*own raw archives"):
        A.plan(ask(str(one), str(two)))
    assert _bytes(tmp_path / "d1") == before
    for plan in (_join(one, two, tmp_path / "new", gap="2h"), _cut(one, tmp_path / "new")):
        assert "for the person" in plan["not_offered"][0]


def test_a_destination_must_be_given(tmp_path):
    with pytest.raises(P.Refused, match="Give a destination"):
        A.plan(P.PlanSubset(str(_raw(tmp_path / "d"))))


def test_an_unfinished_addition_is_not_undone_for_an_agent(tmp_path):
    """The page's worker undoes it before it plans, which rewrites raw archives."""
    one, two = _raw(tmp_path / "d1"), _raw(tmp_path / "d2")
    crash_append(one / "in" / "A01.zip", "mid")
    assert zip_append.pending_journals(one / "in")
    before = _bytes(one)
    for first, second in ((one, two), (two, one)):
        with pytest.raises(P.Refused, match="unfinished in-place addition"):
            _join(first, second, tmp_path / "new", gap="2h")
    with pytest.raises(P.Refused, match="unfinished in-place addition"):
        _cut(one, tmp_path / "new")
    assert _bytes(one) == before


def test_what_concatenate_does_not_carry_is_said(tmp_path, monkeypatch):
    from datasets.concatenate import agent_concatenate
    from datasets.concatenate.nanowell_link import NanowellLink

    one = _analysed(tmp_path / "d1", info_extra={"cell_gating": {"0h": {"x": 1}}})
    two = _analysed(tmp_path / "d2", info_extra={"notes": {"A01": "mine"}})
    (two / "out" / "tracks").mkdir()
    (two / "out" / "tracks" / "B02_record.json").write_text("{}")
    said = _join(one, two, tmp_path / "new", gap="6h")["warnings"]
    assert "Dataset 2's notes are not carried over: dataset 1's are used for the whole new dataset." in said
    assert "Dataset 1's gates and sample definitions apply to dataset 2's cells too." in said
    assert "B02: tracks not carried, concatenation makes a new movie. Run the result with Track cells to track it." in said
    plan = _cut(two, tmp_path / "part", wells=["B02"], timepoints=["0h"])
    assert "The cell tracks of B02 are not carried, because the cut changes what they were made from." in plan["warnings"]
    assert _cut(two, tmp_path / "part", wells=["B02"])["warnings"] == []

    plain = _join(one, two, tmp_path / "new", gap="6h")["next"]
    link, real = NanowellLink(set_aside={"A01": {"30h": "its rows sit a step off"}}), agent_concatenate.build_merge_plan
    monkeypatch.setattr(agent_concatenate, "build_merge_plan",
                        lambda *a, **k: dataclasses.replace(real(*a, **k), nanowell_link=link))
    plan = _join(one, two, tmp_path / "new", gap="6h")
    assert any("A01: dataset 2's 30h left for an incremental Analyze" in text for text in plan["warnings"])
    assert "open_dataset" in plain and "Fill in what's missing" in plan["next"]
    raw = _join(one, _raw(tmp_path / "d3"), tmp_path / "new", gap="6h")
    assert raw["next"].startswith("Dataset 1's results are there and dataset 2's images are not measured yet")


def test_merged_plates_say_whose_groups_are_kept(tmp_path):
    one = _analysed(tmp_path / "p1", info_extra={"cell_gating": {"0h": {"x": 1}}})
    two = _analysed(tmp_path / "p2", wells=["D04"], info_extra={"cell_gating": {"0h": {"x": 2}}})
    assert any("differ from p1's; the merged plate keeps p1's" in text for text in _merge(one, two, tmp_path / "new")["warnings"])


def test_the_size_counts_what_is_kept_and_is_held_against_the_disk(tmp_path, monkeypatch):
    from tests.test_zstack_subset_raw import _raw as stacks

    source = stacks(tmp_path / "plate")
    whole = _cut(source, tmp_path / "new", channels=["gfp"])["would_write"]["about_bytes"]
    assert _cut(source, tmp_path / "new", channels=["gfp"], z_plane_indices=[0, 3])["would_write"]["about_bytes"] in (
        whole // 3, whole // 3 - 1)
    odd = _analysed(tmp_path / "odd")
    with zipfile.ZipFile(odd / "in" / "A01.zip", "a") as archive:
        archive.writestr("overview.tif", b"x")
    assert "1 image(s) whose names cannot be read are kept, whatever timepoint or field they are of." in _cut(
        odd, tmp_path / "new", fovs=["F001"])["warnings"]
    short = "There is not enough free space at the destination for this."
    assert short not in _cut(source, tmp_path / "new")["warnings"]
    monkeypatch.setattr("shutil.disk_usage", lambda _p: type("Disk", (), {"free": whole - 1})())
    assert short in _cut(source, tmp_path / "new")["warnings"]


def test_a_folder_that_is_no_dataset_is_refused(tmp_path):
    (tmp_path / "empty" / "in").mkdir(parents=True)
    with pytest.raises(P.Refused, match="holds no well: there is no well archive"):
        _cut(tmp_path / "empty", tmp_path / "new")
    unfinished = _analysed(tmp_path / "unfinished")
    (unfinished / "out" / "pipeline_info.json").unlink()
    with pytest.raises(P.Refused, match="the analysis didn't finish"):
        _cut(unfinished, tmp_path / "new")
    with pytest.raises(P.Refused, match="is not a folder"):
        _cut(tmp_path / "nothing", tmp_path / "new")


# ── where the new dataset may go ────────────────────────────────────────────

def test_a_destination_inside_a_source_or_around_one_is_refused(tmp_path):
    one, two = _raw(tmp_path / "group" / "d1"), _raw(tmp_path / "d2")
    (tmp_path / "link").symlink_to(two / "in")
    (one / "in" / "deep").mkdir()
    (tmp_path / "deep_link").mkdir()
    (tmp_path / "deep_link" / "in").symlink_to(one / "in" / "deep")
    (tmp_path / "with_link").mkdir()
    (tmp_path / "with_link" / "in").symlink_to(one / "in")
    (tmp_path / "elsewhere").mkdir()
    (two / "in" / "C02.zip").rename(tmp_path / "elsewhere" / "C02.zip")
    (two / "in" / "C02.zip").symlink_to(tmp_path / "elsewhere" / "C02.zip")
    before = _bytes(tmp_path)
    for dest, says in ((one, "is the dataset"), (one / "new", "lies inside"), (two / "in" / "x", "lies inside"),
                       (tmp_path / "group", "holds the dataset"), (tmp_path / "link" / "new", "lies inside"),
                       (tmp_path / "deep_link", "lies inside"),
                       (tmp_path / "with_link", "lies inside"), (tmp_path / "elsewhere", "holds the dataset")):
        with pytest.raises(P.Refused, match=says):
            _join(one, two, dest, gap="2h")
    with pytest.raises(P.Refused, match="in/in/"):
        _join(one, two, tmp_path / "in", gap="2h")
    assert {k: v for k, v in _bytes(tmp_path).items() if not k.startswith("state")} == before
    assert _join(one, two, tmp_path / "group" / "new", gap="2h")["plan_id"]


def test_a_destination_that_holds_something_is_refused(tmp_path):
    one, two = _raw(tmp_path / "d1"), _raw(tmp_path / "d2")
    with pytest.raises(P.Refused, match="already has files"):
        _join(one, two, _raw(tmp_path / "other"), gap="2h")
    with pytest.raises(P.Refused, match="finished dataset"):
        _cut(one, _analysed(tmp_path / "done"))
    (tmp_path / "file").write_text("x")
    with pytest.raises(P.Refused, match="is a file"):
        _cut(one, tmp_path / "file")


@pytest.mark.parametrize("marker", [*COPIES, ".aw_czi_in_progress"])
def test_a_folder_that_was_not_finished_is_no_source(tmp_path, marker):
    source = _raw(tmp_path / "d1")
    (source / marker).write_text("")
    for ask in (lambda: _cut(source, tmp_path / "new"), lambda: _join(_raw(tmp_path / "d2"), source, tmp_path / "new", gap="1h")):
        with pytest.raises(P.Refused, match="not a whole dataset.*" + ("The person finishes that" if "place" in marker else "")):
            ask()


def test_the_markers_are_the_tools_own():
    assert set(COPIES) == {concatenate_compute.IN_PROGRESS_MARKER, subset_compute.IN_PROGRESS_MARKER,
                           merge_plates_compute.IN_PROGRESS_MARKER, subset_compute.IN_PLACE_MARKER}
    assert {c.MARKER for t, c in A.CHANGES.items() if t != "repair"} <= set(COPIES)


# ── starting ────────────────────────────────────────────────────────────────

def test_a_plan_is_refused_once_anything_it_stands_for_changed(tmp_path):
    one, two, new = _raw(tmp_path / "d1"), _raw(tmp_path / "d2"), tmp_path / "new"
    plan = _join(one, two, new, gap="2h")
    assert _join(one, two, new, gap="120m")["settings"] == plan["settings"]
    with zipfile.ZipFile(two / "in" / "A01.zip", "a") as archive:
        archive.writestr("E_GFP_A01_f2_0h.tif", b"one more")
    for do in (lambda: A.start(P.StartDatasetChange(plan["plan_id"], True)),
               lambda: A.start(P.StartDatasetChange(plan["plan_id"])), lambda: _run(tmp_path, plan)):
        with pytest.raises(P.Refused, match="A01.zip was changed.*Call plan_concatenate again"):
            do()
    assert not new.exists() and not jobs._all()
    plan = _join(one, two, new, gap="2h")
    _raw(new)
    with pytest.raises(P.Refused, match="already has files"):
        A.start(P.StartDatasetChange(plan["plan_id"], True))
    with pytest.raises(P.Refused, match="There is no plan"):
        A.start(P.StartDatasetChange("0" * 16, True))


def test_a_conversions_plan_is_not_one_of_these(tmp_path):
    record = {"work": "conversion", "settings": {}}
    plans.remember(record)
    with pytest.raises(P.Refused, match="There is no plan"):
        A.start(P.StartDatasetChange(plans.plan_id(record), True))


def test_a_source_that_a_job_is_writing_is_refused(tmp_path, monkeypatch):
    source = _raw(tmp_path / "d1")
    plan = _cut(source, tmp_path / "new")
    monkeypatch.setattr(jobs, "writing_in", lambda folder: "run-1" if folder == source else None)
    for do in (lambda: _cut(source, tmp_path / "new"), lambda: A.start(P.StartDatasetChange(plan["plan_id"], True))):
        with pytest.raises(P.Refused, match="Job run-1 is writing"):
            do()


def test_a_window_that_has_the_dataset_open_is_said_and_stops_a_repair(tmp_path):
    from core.open_datasets import WindowRecord

    root, window = _to_be_repaired(tmp_path / "plate"), WindowRecord()
    (tmp_path / "new").mkdir()
    window.holds(root, tmp_path / "new")
    try:
        plan = A.plan(P.PlanRepair(str(root)))
        assert plan["warnings"][0].startswith("An All-Well window on this computer has this dataset open")
        before = _bytes(root)
        for do in (lambda: A.start(P.StartDatasetChange(plan["plan_id"], True)), lambda: _run(tmp_path, plan)):
            with pytest.raises(P.Refused, match="close that window"):
                do()
        assert _bytes(root) == before
        cut = _cut(root, tmp_path / "new")
        assert any(text.startswith("An All-Well window") for text in cut["warnings"])
    finally:
        window.close()
    assert _cut(root, tmp_path / "new")["plan_id"] == cut["plan_id"]
    assert _run(tmp_path, plan)["summary"].startswith("rebuilt available_timepoints")


# ── a job that does not get to its end ──────────────────────────────────────

@pytest.mark.parametrize("raw", [True, False])
@pytest.mark.parametrize("there", [True, False])
def test_a_stopped_copy_leaves_nothing_that_looks_like_a_dataset(tmp_path, monkeypatch, raw, there):
    monkeypatch.setattr("datasets.concatenate.apply.pick_workers", lambda *a: 1)
    make = _raw if raw else _analysed
    wells = ["A01", "B02", "C03"]
    one, two, new = make(tmp_path / "d1", wells=wells), make(tmp_path / "d2", wells=wells), tmp_path / "new"
    if there:
        new.mkdir()
        (new / "readme.txt").write_text("mine")
    before = _bytes(one), _bytes(two)
    plan = _join(one, two, new, gap="2h")
    with pytest.raises(Stopped, match="stopped before it had finished") as stopped:
        _run(tmp_path, plan, StopsAfter(tmp_path / "job", 2))
    assert stopped.value.state == "stopped" and (_bytes(one), _bytes(two)) == before
    left = stopped.value.result
    if there:
        assert _bytes(new) == {"readme.txt": b"mine"} and left["left_behind"] == {"count": 1, "names": ["readme.txt"]}
        assert not (new / "in").exists()
    else:
        assert not new.exists() and left["left_behind"]["count"] == 0
    assert _run(tmp_path, _join(one, two, new, gap="2h"))["wells"]["names"] == wells


def test_a_copy_that_is_killed_is_known_for_what_it_is(tmp_path):
    """The process ends at once after its first well, as a kill or a power cut ends it."""
    source, new = _raw(tmp_path / "d1", wells=("A01", "B02", "C03")), tmp_path / "new"
    before, plan = _bytes(source), _cut(source, new, fovs=["f1"])
    killed = subprocess.run([sys.executable, "-c", f"""
import os, signal
from pathlib import Path
from agent.job_process import Job
from datasets import agent_change
from datasets.subset import apply_raw
apply_raw.pick_workers = lambda *a: 1       # one well at a time, so that the first to be done is A01
class Dies(Job):
    def progress(self, **what):
        if what.get("done"):
            os.kill(os.getpid(), signal.SIGKILL)
agent_change.run({{"plan_id": {plan["plan_id"]!r}}}, Dies(Path({str(tmp_path)!r})))"""],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    assert killed.returncode == -signal.SIGKILL, killed.stderr
    assert (new / "in" / "A01.zip").is_file() and _bytes(source) == before
    for refused in (lambda: plan_run(P.PlanRun(path=str(new))), lambda: _cut(new, tmp_path / "x"),
                    lambda: A.start(P.StartDatasetChange(plan["plan_id"], True))):
        with pytest.raises(P.Refused, match="not a whole dataset|in the destination, A01.zip"):
            refused()
    again = _cut(source, new, fovs=["f1"])
    assert "in/A01.zip" in again["would_write"]["clears_leftovers"]["names"]
    assert _run(tmp_path, again)["images"] == 12 and _bytes(source) == before


def test_a_copy_that_fails_is_cleared_and_says_why(tmp_path, monkeypatch):
    source, new = _raw(tmp_path / "d1"), tmp_path / "new"
    plan = _cut(source, new, wells=["A01"])

    def fails(plan, **_how):
        (plan.dest.root / "in").mkdir(parents=True)
        (plan.dest.root / subset_compute.IN_PROGRESS_MARKER).write_text("")
        (plan.dest.in_dir / "A01.zip").write_bytes(b"part")
        raise error

    monkeypatch.setattr("datasets.subset.agent_subset.execute_plan", fails)
    for error in (subset_compute.SubsetError("The disk is full."), OSError(28, "No space left on device")):
        with pytest.raises(Failed, match="(disk is full|No space left).*Nothing of the copy is left"):
            _run(tmp_path, plan)
        assert not new.exists()
    # ... and where it cannot be cleared, that is what is said, and nothing takes the folder for a dataset.
    monkeypatch.setattr("datasets.core.agent_change.clear_destination", lambda *a, **k: (_ for _ in ()).throw(OSError("busy")))
    with pytest.raises(Failed, match="NOT a whole dataset") as failed:
        _run(tmp_path, plan)
    assert failed.value.result["left_behind"]["names"] == [".aw_subset_in_progress", "in/A01.zip"]
    monkeypatch.undo()
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    with pytest.raises(P.Refused, match="not a whole dataset: Subset / Split was writing it"):
        plan_run(P.PlanRun(path=str(new)))
    again = _cut(source, new, wells=["A01"])
    assert again["would_write"]["clears_leftovers"] == {"count": 1, "names": ["in/A01.zip"]}
    assert again["plan_id"] != plan["plan_id"] and _run(tmp_path, again)["images"] == 8
    assert not (new / subset_compute.IN_PROGRESS_MARKER).exists()
    refuse_unfinished_copy(new)


def test_an_unfinished_copy_is_not_opened(tmp_path):
    new = _analysed(tmp_path / "new")
    (new / ".aw_merge_in_progress").write_text("")
    with AgentProcess(tmp_path) as worker:
        for path in (new, new / "out"):
            assert "not a whole dataset" in worker.ask("open_dataset", path=str(path))["error"]["message"]


def test_a_source_that_changes_while_it_is_copied_is_said(tmp_path, monkeypatch):
    source = _raw(tmp_path / "d1")
    plan = _cut(source, tmp_path / "new")
    real = subset_compute and A.CHANGES["subset"].execute

    def copies(self, **how):
        summary = real(self, **how)
        with zipfile.ZipFile(source / "in" / "C02.zip", "a") as archive:
            archive.writestr("late.txt", b"x")
        return summary

    monkeypatch.setattr(A.CHANGES["subset"], "execute", copies)
    assert "A source changed while it was copied" in _run(tmp_path, plan)["shortfall"]


# ── repairs ─────────────────────────────────────────────────────────────────

def test_a_dataset_with_nothing_to_repair_gives_no_plan_to_start(tmp_path):
    root = _analysed(tmp_path / "plate")
    for name in ("in", "out"):
        (root / name / "__aw_tmp_A01.zip.pid1").write_bytes(b"half")
    before = _bytes(root)
    plan = A.plan(P.PlanRepair(str(root)))
    assert (plan["plan_id"], plan["repairs"], plan["summary"]) == (None, [], "nothing to repair") and _bytes(root) == before
    (root / ".aw_merge_in_progress").write_text("")
    with pytest.raises(P.Refused, match="Merge plates was writing it"):
        A.plan(P.PlanRepair(str(root)))


def test_what_a_repair_did_not_put_right_is_a_shortfall(tmp_path, monkeypatch):
    from datasets.validate.apply import RepairResult

    root = _to_be_repaired(tmp_path / "plate")
    plan = A.plan(P.PlanRepair(str(root)))
    monkeypatch.setattr("datasets.validate.agent_repair.apply_repairs", lambda *_a, **_k: RepairResult(False, 0, 0, ""))
    short = _run(tmp_path, plan)["shortfall"]
    assert short.startswith("Still to be repaired: Sets the dataset's list of timepoints") and "Drops 1 saved" in short


def test_the_persons_own_repair_still_clears_both_folders(tmp_path):
    root = _to_be_repaired(tmp_path / "plate")
    apply_repairs(root, build_report(root))
    assert not list(root.rglob("__aw_tmp_*"))


def test_a_repair_is_planned_again_when_the_dataset_changed(tmp_path):
    root = _to_be_repaired(tmp_path / "plate")
    plan = A.plan(P.PlanRepair(str(root)))
    info = json.loads((root / "out" / "pipeline_info.json").read_text())
    (root / "out" / "pipeline_info.json").write_text(json.dumps({**info, "available_timepoints": ["0h"]}))
    with pytest.raises(P.Refused, match="list_of_timepoints was.*pipeline_info.json was changed.*Call plan_repair again"):
        A.start(P.StartDatasetChange(plan["plan_id"], True))


def test_a_repair_that_breaks_off_says_what_it_changed(tmp_path, monkeypatch):
    root = _to_be_repaired(tmp_path / "plate")
    plan = A.plan(P.PlanRepair(str(root)))

    def breaks(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr("datasets.validate.apply._prune_stale_overrides", breaks)
    with pytest.raises(Failed, match="disk full") as failed:
        _run(tmp_path, plan)
    assert failed.value.result["changed_files"] == ["pipeline_info.json was changed"]
    with pytest.raises(Stopped, match="before it changed anything"):
        monkeypatch.undo()
        monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
        _run(tmp_path, A.plan(P.PlanRepair(str(root))), StopsAfter(tmp_path / "job", 0))


def test_misaddressed_nanowells_are_renamed_with_their_originals_kept(tmp_path):
    from tests.test_nanowell_relabel_judgement import _dataset, _rows

    root = _analysed(tmp_path / "plate", wells=["A01"], timepoints=["0h", "48h"])
    (root / "out" / "measurements_A01.csv").unlink()
    _dataset(root, {"0h": ("fiducial", "consistent", _rows("0h")),
                    "48h": ("array_centre", "roster_mismatch", _rows("48h", step=(1, 0), consistency="roster_mismatch"))})
    (root / "out" / "m_A01.csv").rename(root / "out" / "measurements_A01.csv")
    raw, tables = _bytes(root / "in"), _bytes(root / "out" / "nanowells")
    plan = A.plan(P.PlanRepair(str(root)))
    (repair,) = plan["repairs"]
    assert repair["repair"] == "nanowell_addresses" and "1 well(s): A01" in repair["does"] and "relabel_backup" in repair["does"]
    assert repair["writes"] == ["out/nanowells/", "the measurement tables of A01"]      # what the approval form names
    _run(tmp_path, plan)
    assert _bytes(root / "in") == raw
    kept = _bytes(root / "out" / "nanowells" / "relabel_backup")
    assert tables["A01.csv"] in kept.values() and (root / "out" / "nanowells" / "A01.csv").read_bytes() != tables["A01.csv"]
    assert not A.plan(P.PlanRepair(str(root)))["repairs"]
