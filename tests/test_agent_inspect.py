"""A folder of raw images told to an agent before any run (``analyze/agent_inspect.py``).

Each plate here has its one oddity beside wells that lack it, and the junk a Mac leaves in archives, so that a reader that
misses the oddity, blames another well for it, or counts the junk gives a different answer.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from agent import protocol as P
from analyze import agent_inspect as I
from analyze import agent_run as R
from tests._agent_worker import AgentProcess
from tests._czi_fixture import plate_tiles, write_czi
from tests._standin_remote import _blobs_tif

WELLS = ("A01", "A02", "A03", "B01")
FIELDS, TIMES, CHANNELS = ("f1", "f2"), ("0h", "24h"), ("PHASE", "GFP")
FRAME = _blobs_tif(1)


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))


def _ask(folder) -> dict:
    return I.inspect_input(P.InspectInput(path=str(folder)))


def _names(well, fields=FIELDS, times=TIMES, channels=CHANNELS) -> list[str]:
    return [f"exp_{c}_{well}_{f}_{t}.tif" for f in fields for t in times for c in channels]


def _archive(path: Path, names, frame=FRAME) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name in names:
            zf.writestr(name, frame)
        for junk in ("__MACOSX/._" + names[0], ".DS_Store", "._" + names[0]) if names else (".DS_Store",):
            zf.writestr(junk, b"\0\5\26\7")


@pytest.fixture
def plate(tmp_path) -> Path:
    for well in WELLS:
        _archive(tmp_path / "plate" / "in" / f"{well}.zip", _names(well))
    (tmp_path / "plate" / "in" / ".DS_Store").write_bytes(b"\0")
    (tmp_path / "plate" / "in" / "._A01.zip").write_bytes(b"\0\5\26\7")
    return tmp_path / "plate"


def _record(plate, **timepoint):
    from util.acquisition_record import new_record, new_timepoint, write_record_file

    record = new_record()
    for t in TIMES:
        record["timepoints"][t] = {**new_timepoint(), "pixel_size_um": {"x": 0.65, "y": 0.65}, **timepoint}
    record["tiles"] = [{"well": w, "timepoint": t, "field": f, "mosaic_xy_px": None, "stage_xy_um": None}
                       for w in WELLS for t in TIMES for f in FIELDS]
    write_record_file(plate / "in" / "acquisition.json", record)


def _odd(got) -> dict:
    return {each["what"]: each for each in got["irregular"]}


# ── a whole plate ───────────────────────────────────────────────────────────

def test_an_even_plate_is_told_by_its_names_as_a_run_is_planned_from_them(plate):
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in plate.rglob("*")}
    got = _ask(plate)
    assert {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in plate.rglob("*")} == before
    assert (got["can_be_analysed"], got["problem"], got["images"], got["archives"]) == (True, None, 32, 4)
    assert got["names"] == {"layout": "experiment:channel:well:fov:timepoint", "separator": "_"}
    assert (got["wells"]["names"], got["fields_per_well"], got["timepoints"]["names"], sorted(got["channels"])) == (
        list(WELLS), 2, ["0h", "24h"], ["GFP", "PHASE"])
    assert got["irregular"] == [] and got["nothing_irregular"] is True
    assert got["planes"]["z_planes"] == 1 and "3 of 4 well archives" in got["planes"]["says"]
    assert got["pixel_size"]["pixel_size_um"] is None and "no acquisition record" in got["pixel_size"]["says"]
    assert got["results"]["exist"] is False
    assert (got["way_on"]["tool"], got["way_on"]["path"]) == ("plan_run", str(plate))
    inside = _ask(plate / "in")
    where = {"path": "", "way_on": "", "holds": ""}
    assert inside | where == got | where
    found = R.plan(P.PlanRun(path=str(plate), settings=P.RunSettings(plate="ordinary")))["found"]
    assert found == {"wells": got["wells"]["names"], "fields_per_well": dict.fromkeys(WELLS, 2),
                     "timepoints": got["timepoints"]["names"], "channels": got["channels"],
                     "z_planes": got["planes"]["z_planes"], "pixel_size_um": None}


def test_the_real_worker_answers_without_a_dataset_open(plate, tmp_path):
    with AgentProcess(tmp_path) as worker:
        got = worker.ask("inspect_input", path=str(plate / "in"))["result"]
        assert got["dataset"] == {"input": str(plate / "in"), "output": str(plate / "out")}
        assert "There is no folder" in worker.ask("inspect_input", path=str(plate / "gone"))["error"]["message"]


# ── what is uneven ──────────────────────────────────────────────────────────

def test_each_oddity_is_named_with_its_own_wells(plate):
    raw = plate / "in"
    _archive(raw / "A02.zip", _names("A02", channels=("PHASE",)))
    _archive(raw / "A03.zip", _names("A03", times=("0h",)))
    _archive(raw / "B01.zip", _names("B01", fields=("f1", "f2", "f3"))[:-1])
    _archive(raw / "B02.zip", [*_names("B02"), "holiday.tif", "exp_RFP_Z99_f1_0h.tif", "exp_GFP_B02_f1_0h_copy.tif", "exp_GFP_A01_f1_0h.tif"])
    (raw / "B03.zip").write_bytes(b"half a file")
    _archive(raw / "B04.zip", [])
    got = _ask(plate)
    odd = got["irregular"]
    assert got["can_be_analysed"] and not got["nothing_irregular"] and got["fields_per_well"] == 2
    assert got["wells"]["names"] == ["A01", "A02", "A03", "B01", "B02"]
    assert odd == [
        {"what": "archives that cannot be opened: damaged, or still being copied", "files": {"count": 1, "names": ["B03.zip"]}},
        {"what": "archives without an image", "files": {"count": 1, "names": ["B04.zip"]}},
        {"what": "channels missing from some wells", "channels": {"count": 1, "names": ["GFP"]},
         "wells": {"count": 1, "names": ["A02"]}},
        {"what": "timepoints missing from some wells", "timepoints": {"count": 1, "names": ["24h"]},
         "wells": {"count": 1, "names": ["A03"]}},
        {"what": "another number of fields than most wells", "fields": 3, "most_wells_have": 2,
         "wells": {"count": 1, "names": ["B01"]}},
        {"what": "single images missing: the well has the field, the timepoint and the channel, and not together",
         "images": 1, "wells": {"count": 1, "names": ["B01"]}, "examples": ["B01: f3 24h GFP"]},
        {"what": "names that do not fit the layout, or whose well is not one of a plate", "images": 3,
         "examples": ["B02.zip/holiday", "B02.zip/exp_RFP_Z99_f1_0h", "B02.zip/exp_GFP_B02_f1_0h_copy"]},
        {"what": "images named for another well than the archive they are in", "images": 1,
         "examples": ["B02.zip/exp_GFP_A01_f1_0h"]}]


def test_wells_that_lack_different_things_are_told_apart_and_bounded(plate):
    times = tuple(f"{n}h" for n in range(30))
    for n, well in enumerate(f"C{col:02d}" for col in range(1, 13)):
        for row, skip in (("C", n), ("D", n), ("E", n + 12)):
            name = row + well[1:]
            _archive(plate / "in" / f"{name}.zip", _names(name, times=[t for t in times if t != f"{skip}h"]))
    got = [each for each in _ask(plate)["irregular"] if each["what"].startswith("timepoints")]
    assert len(got) == I.MOST_GROUPS + 1
    assert {"what": "timepoints missing from some wells", "timepoints": {"count": 1, "names": ["5h"]},
            "wells": {"count": 2, "names": ["C06", "D06"]}} in got
    # 25 combinations: twelve pairs, twelve single wells, and the four wells with two timepoints.
    assert got[-1]["what"].startswith("timepoints missing from more wells") and got[-1]["wells"]["count"] == 5


# ── planes, pixel size and the record ───────────────────────────────────────

def _stack(planes) -> bytes:
    import numpy as np
    import tifffile

    held = io.BytesIO()
    tifffile.imwrite(held, np.zeros((planes, 16, 16), np.uint16), photometric="minisblack")
    return held.getvalue()


def test_stacks_are_counted_and_an_uneven_depth_is_said(plate):
    for well, depth in (("A01", 5), ("A02", 5), ("A03", 3)):
        _archive(plate / "in" / f"{well}.zip", _names(well), _stack(depth))
    got = _ask(plate)
    assert got["planes"]["z_planes"] == 5 and "5 planes" in got["planes"]["says"]
    assert _odd(got)["wells whose stacks differ in depth"]["deepest"] == 5


def test_a_stack_flattened_at_import_is_one_plane(plate):
    _record(plate, z_planes=7, z_import="max_projection")
    got = _ask(plate)["planes"]
    assert got["z_planes"] == 1 and "7 planes" in got["says"]


def test_planes_that_no_image_could_be_read_for_are_not_called_one(plate):
    for well in WELLS:
        _archive(plate / "in" / f"{well}.zip", _names(well), b"II*\0 no image")
    got = _ask(plate)["planes"]
    assert got["z_planes"] is None and "could not read a sample image" in got["says"] and "No image was read" in got["says"]


def test_the_pixel_size_is_the_records(plate):
    _record(plate)
    got = _ask(plate)
    assert got["pixel_size"]["pixel_size_um"] == 0.65 and got["irregular"] == []


def test_a_record_that_disagrees_with_the_archives_is_said(plate):
    _record(plate)
    (plate / "in" / "B01.zip").unlink()
    assert _ask(plate)["can_be_analysed"] is True
    got = _odd(_ask(plate))["the acquisition record and the archives disagree"]
    assert got["count"] == 5 and "absent well archive B01" in got["examples"][0]


def test_a_record_that_cannot_be_read_stops_a_run_and_is_said(plate):
    (plate / "in" / "acquisition.json").write_text("{")
    got = _ask(plate)
    assert not got["can_be_analysed"] and "acquisition record cannot be read" in got["problem"]
    assert got["pixel_size"]["pixel_size_um"] is None and got["wells"]["count"] == 4 and got["way_on"]["tool"] is None


# ── nanowells and results ───────────────────────────────────────────────────

def test_whether_it_is_a_nanowell_plate_is_told_as_far_as_it_is_known(plate, tmp_path, monkeypatch):
    got = _ask(plate)["nanowell_plate"]
    assert (got["answer"], got["phase_channels"], got["tile_positions_recorded"]) == ("possible", ["PHASE"], False)
    assert "Ask the person" in got["says"]
    (plate / "out" / "nanowells").mkdir(parents=True)
    assert _ask(plate)["nanowell_plate"]["answer"] == "yes"
    for well in WELLS:
        _archive(tmp_path / "stain" / "in" / f"{well}.zip", _names(well, channels=("DAPI", "GFP")))
    assert _ask(tmp_path / "stain")["nanowell_plate"]["answer"] == "unlikely"
    monkeypatch.setattr("analyze.nanowell_hook.nanowells_in_build", lambda: False)
    assert _ask(plate)["nanowell_plate"]["tile_positions_recorded"] is None and not I.tiles_need_describing(plate)


def test_results_beside_the_images_are_named_by_well(plate):
    out = plate / "out"
    out.mkdir()
    (out / "pipeline_info.json").write_text(json.dumps({"execution_options": {"csv_prefix": "mine"}}))
    assert _ask(plate)["results"] | {"says": ""} == {"exist": True, "wells": {"count": 0, "names": []}, "says": ""}
    (out / "mine_A02.csv").write_text("")
    (out / "measurements_A03.csv").write_text("")
    assert _ask(plate)["results"]["wells"]["names"] == ["A02"]
    (out / "pipeline_info.json").unlink()
    assert _ask(plate / "in")["results"]["wells"]["names"] == ["A03"]
    (out / "pipeline_info.json").write_text("{")
    got = _ask(plate)["results"]
    assert got["exist"] is None and "cannot be read" in got["says"]


# ── folders that cannot be analysed ─────────────────────────────────────────

def test_a_folder_of_czi_files_is_pointed_to_the_conversion(tmp_path):
    (tmp_path / "czi").mkdir()
    for name in ("one.czi", "two.czi"):
        write_czi(tmp_path / "czi" / name, plate_tiles())
    got = _ask(tmp_path / "czi")
    assert got["is"] == "Zeiss CZI files" and got["can_be_analysed"] is False and got["holds"]["files"] == {".czi": 2}
    assert (got["way_on"]["tool"], got["way_on"]["source"]) == ("plan_conversion", str(tmp_path / "czi"))
    assert got["problem"] == ("All-Well does not analyse Zeiss CZI files directly: plan_conversion makes a dataset from what is "
                              "here first.")
    assert "wells" not in got and "results" not in got, "none are known, which is not none"
    one = _ask(tmp_path / "czi" / "one.czi")
    assert one["way_on"]["source"].endswith("one.czi") and one["holds"]["files"] == {".czi": 1}


@pytest.mark.parametrize("name, kind", [("p.nd2", "a Nikon ND2 file"), ("p.ome.tif", "a packed OME-TIFF file")])
def test_other_packed_files_are_pointed_to_the_conversion_too(tmp_path, name, kind):
    (tmp_path / name).write_bytes(b"x")
    got = _ask(tmp_path)
    assert got["is"] == kind and got["problem"].startswith(f"All-Well does not analyse {kind} directly: plan_conversion")
    assert (got["way_on"]["tool"], got["way_on"]["source"]) == ("plan_conversion", str(tmp_path))


def test_loose_images_are_converted_from_the_folder_they_are_in(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "exp_GFP_A01_f0_0h.tif").write_bytes(FRAME)
    assert _ask(tmp_path)["way_on"]["source"] == str(tmp_path / "in")
    wells = tmp_path / "wells"
    (wells / "A01").mkdir(parents=True)
    (wells / "A01" / "exp_GFP_A01_f0_0h.tif").write_bytes(FRAME)
    got = _ask(wells)["way_on"]
    assert got["tool"] is None and "does not look into" in got["says"]


def test_loose_images_are_read_by_their_names_all_the_same(tmp_path):
    for well in WELLS:
        for name in _names(well, channels=CHANNELS if well != "A02" else ("GFP",)):
            (tmp_path / name).write_bytes(FRAME)
    (tmp_path / ".DS_Store").write_bytes(b"\0")
    got = _ask(tmp_path)
    assert not got["can_be_analysed"] and "Zip loose folder" in got["problem"]
    assert (got["way_on"]["tool"], got["way_on"]["source"]) == ("plan_conversion", str(tmp_path))
    assert (got["images"], got["wells"]["names"], got["archives"]) == (28, list(WELLS), 0)
    assert _odd(got)["channels missing from some wells"]["wells"]["names"] == ["A02"]
    assert got["planes"]["z_planes"] is None and "Not looked at" in got["planes"]["says"]
    assert got["holds"]["files"] == {".tif": 28}


def test_planes_kept_as_files_are_told_as_that(tmp_path):
    for well in WELLS:
        _archive(tmp_path / "in" / f"{well}.zip",
                 [f"exp_{c}_{well}_f1_0h_z{z:02d}.tif" for c in CHANNELS for z in range(4)])
    got = _ask(tmp_path)
    assert got["is"].endswith("with every Z plane as a file of its own") and not got["can_be_analysed"]
    assert got["wells"]["names"] == list(WELLS) and got["way_on"]["tool"] is None
    assert _ask(tmp_path / "in")["dataset"] == got["dataset"] == {"input": str(tmp_path / "in"), "output": str(tmp_path / "out")}


def test_names_no_layout_can_be_read_from_still_give_the_wells(tmp_path):
    for well in ("A01", "A02"):
        _archive(tmp_path / "in" / f"{well}.zip", ["one.tif", "two.tif"])
    got = _ask(tmp_path)
    assert got["names"] is None and not got["can_be_analysed"] and "layout" in got["problem"]
    assert (got["wells"]["names"], got["images"]) == (["A01", "A02"], 4)
    assert got["nanowell_plate"] is None and got["nothing_irregular"] is False and got["irregular"] == []


def test_an_unfinished_addition_stops_a_run_and_is_said(plate):
    from util.zip_append import JOURNAL_SUFFIX

    (plate / "in" / f".A01.zip{JOURNAL_SUFFIX}").write_text("{}")
    got = _ask(plate)
    assert "unfinished in-place addition" in got["problem"] and got["wells"]["count"] == 4 and not got["can_be_analysed"]


@pytest.mark.parametrize("make, kind", [
    (lambda f: (f / "in").mkdir(), "an empty input folder"),
    (lambda f: ((f / "in").mkdir(), (f / "in" / "notes.txt").write_text("")), "an input folder without well archives"),
    (lambda f: (f / "2024").mkdir(), "a folder with no images All-Well knows")])
def test_a_folder_with_nothing_to_analyse_says_what_it_holds(tmp_path, make, kind):
    make(tmp_path)
    got = _ask(tmp_path)
    assert got["is"] == kind and not got["can_be_analysed"] and got["problem"] and got["wells"]["count"] == 0
    if (tmp_path / "in").is_dir():
        assert _ask(tmp_path / "in")["dataset"] == got["dataset"] == {"input": str(tmp_path / "in"), "output": str(tmp_path / "out")}
    assert got["holds"]["folders"]["count"] == 1 and got["nothing_irregular"] is False


def test_a_folder_that_cannot_be_listed_is_not_called_empty(plate, monkeypatch):
    from services import input_resolution_service as S

    monkeypatch.setattr(S, "files_in", lambda _folder: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    got = _ask(plate)
    assert got["is"] == "a folder that could not be read" and "Permission denied" in got["problem"] and "wells" not in got


def test_a_whole_volume_is_not_walked(tmp_path, monkeypatch):
    from services import input_resolution_service as S

    monkeypatch.setattr(S, "PLANNER_MAX_FOLDERS", 3)
    for n in range(6):
        (tmp_path / f"d{n}").mkdir()
    assert _ask(tmp_path)["is"] == "a folder too large to be one plate"


def test_what_is_no_folder_is_refused(tmp_path):
    (tmp_path / "a.txt").write_text("")
    for path, says in ((tmp_path / "gone", "There is no folder"), (tmp_path / "a.txt", "nothing here says that it is a whole scan"),
                       ("plate", "not an absolute path")):
        with pytest.raises(P.Refused, match=says):
            _ask(path)
