"""Converting ND2 files, OME-TIFF files and folders of loose images for an agent (``datasets/agent_conversion.py``).

What holds for every format through the shared half is tested with CZI files in ``tests/test_agent_conversion.py``. The
folders here are as real ones are: a ``.DS_Store``, the hidden twins macOS writes beside every file, notes, a folder, and
wells that are out of order or hold different numbers of fields.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import os
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

from agent import jobs
from agent import protocol as P
from agent.job_process import Failed, Job, Stopped
from analyze import agent_inspect, agent_run
from datasets import agent_conversion as C
from datasets.import_loose import agent_conversion as loose
from datasets.import_loose import apply as loose_apply
from datasets.nd2_import import agent_conversion as nd2
from datasets.ome_import import agent_conversion as ome
from pipeline.czi_set import natural_key
from pipeline.ome_explode import read_end_image
from tests._agent_worker import AgentProcess
from tests._nd2_fixture import plate_value, write_nd2

SCHEMA = {"filename_schema": "experiment:channel:well:fov:timepoint", "filename_separator": "-"}
GRID = {"grid_rows": 1, "grid_cols": 3, "origin": "B02", "direction": "row", "serpentine": False}


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_DESKTOP", "1")


def _mess(folder: Path) -> None:
    for path in list(folder.iterdir()):
        (folder / f"._{path.name}").write_bytes(b"\0\5\26\7")
    (folder / ".DS_Store").write_bytes(b"\0")
    (folder / "notes.txt").write_text("plate 7")
    (folder / "old").mkdir()


def _nikon(tmp_path, name="run.nd2", mess=True, **shape) -> Path:
    """Two wells out of name order, two fields, two timepoints, two channels."""
    folder = tmp_path / "nikon"
    folder.mkdir(exist_ok=True)
    write_nd2(folder / name, **{"n_pos": 4, "n_t": 2, "n_c": 2, "well_names": ["C03", "C03", "A10", "A10"],
                                "channel_names": ["DAPI", "GFP"], "calibration_um": 0.65, "times_ms": [0.0, 3_600_000.0],
                                "loop_order": "PTZ", **shape})
    if mess:
        _mess(folder)
    return folder


def _multi(path: Path, positions=6, depth=1) -> Path:
    """Every position an image of its own: two timepoints and two channels, each plane of one value of its own."""
    with tifffile.TiffWriter(path, ome=True) as out:
        for p in range(positions):
            data = np.zeros((2, 2, depth, 6, 8), np.uint16)
            for t, c, z in np.ndindex(2, 2, depth):
                data[t, c, z] = 1000 * p + 100 * t + 10 * c + z
            out.write(data, photometric="minisblack", metadata={
                "axes": "TCZYX", "Channel": {"Name": ["DAPI", "GFP"]}, "PhysicalSizeX": 0.5, "PhysicalSizeXUnit": "µm",
                "PhysicalSizeY": 0.5, "PhysicalSizeYUnit": "µm"})
    return path


def _packed(path: Path, rows=2, cols=3, fovs=2, at=None) -> Path:
    """One sequence of frames that name their stage positions, the second row scanned backwards."""
    at = at or [(9000.0 * c + 600.0 * f, 9000.0 * r) for r in range(rows)
          for c in (range(cols) if r % 2 == 0 else reversed(range(cols))) for f in range(fovs)]
    planes = "".join(f'<Plane TheT="{i}" TheC="0" TheZ="0" PositionX="{x}" PositionY="{y}"/>' for i, (x, y) in enumerate(at))
    data = "".join(f'<TiffData FirstT="{i}" FirstC="0" FirstZ="0" IFD="{i}" PlaneCount="1"/>' for i in range(len(at)))
    xml = ('<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Image ID="Image:0" Name="scan">'
           '<Pixels ID="Pixels:0" DimensionOrder="XYZCT" Type="uint16" SizeX="8" SizeY="6" SizeC="1" SizeZ="1" '
           f'SizeT="{len(at)}"><Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>{planes}{data}</Pixels></Image></OME>')
    tifffile.imwrite(path, np.arange(len(at), dtype=np.uint16)[:, None, None] * np.ones((6, 8), np.uint16),
                     description=xml, metadata=None, photometric="minisblack")
    return path


def _olympus(tmp_path, mess=True, **shape) -> Path:
    folder = tmp_path / "olympus"
    folder.mkdir(exist_ok=True)
    _multi(folder / "scan.ome.tif", **shape)
    if mess:
        _mess(folder)
    return folder


def _image(value=1, shape=(6, 8), dtype=np.uint16) -> bytes:
    out = io.BytesIO()
    tifffile.imwrite(out, np.full(shape, value, dtype), photometric="minisblack")
    return out.getvalue()


LOOSE = [f"exp1-{c}-{w}-f{f}-{t}.tif" for w, fields in (("B2", 1), ("A10", 2)) for c in ("DAPI", "GFP")
         for f in range(fields) for t in ("0h", "12h")]


def _loose(tmp_path, names=LOOSE, mess=True) -> Path:
    folder = tmp_path / "loose"
    folder.mkdir(exist_ok=True)
    for i, name in enumerate(names):
        (folder / name).write_bytes(_image(i + 1))
    if mess:
        _mess(folder)
    return folder


def _hashes(folder: Path) -> dict:
    """Every file below *folder*, by path: its bytes, and when it was last written."""
    return {str(p.relative_to(folder)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(folder.rglob("*")) if p.is_file()}


def _plan(source, dest, **settings) -> dict:
    return C.plan(P.PlanConversion(str(source), str(dest), P.ConversionSettings(**settings)))


def _refusal(source, dest, **settings) -> str:
    with pytest.raises(P.Refused) as refused:
        _plan(source, dest, **settings)
    return str(refused.value)


def _start(source, dest, plan_id, approved=True, **settings):
    return P.StartConversion(str(source), str(dest), plan_id, P.ConversionSettings(**settings), approved)


def _run(tmp_path, source, dest, job=None, **settings) -> dict:
    plan = _plan(source, dest, **settings)
    assert plan["needs_an_answer"] == []
    (tmp_path / "job").mkdir(exist_ok=True)
    return C.run(dataclasses.asdict(_start(source, dest, plan["plan_id"], **settings)), job or Job(tmp_path / "job"))


def _asked(plan: dict) -> list[list[str]]:
    assert plan["plan_id"] is None and plan["would_write"] is None and plan["settings"] is None
    return [q["settings"] for q in plan["needs_an_answer"]]


def _made(dest: Path) -> dict[str, dict[str, np.ndarray]]:
    found = {}
    for archive in sorted((dest / "in").glob("*.zip")):
        with zipfile.ZipFile(archive) as zf:
            found[archive.stem] = {n: tifffile.imread(io.BytesIO(zf.read(n))) for n in sorted(zf.namelist())
                                   if n.endswith((".tif", ".tiff"))}
    return found


#: Each format's folder, the settings that answer everything, and the wells it makes with the fields of each.
FORMATS = {"nd2": (_nikon, {}, {"C03": 2, "A10": 2}),
           "ome_tiff": (_olympus, GRID, {"B02": 2, "B03": 2, "B04": 2}),
           "loose_images": (_loose, SCHEMA, {"A10": 2, "B02": 1})}
each_format = pytest.mark.parametrize("kind", FORMATS)


# ── through the worker, from the first question to the dataset ──────────────

@each_format
def test_a_folder_is_planned_converted_and_inspected_by_the_real_worker(tmp_path, kind):
    make, settings, fields = FORMATS[kind]
    source, dest = make(tmp_path), tmp_path / "new" / "plate"
    before = _hashes(source)
    where = {"source": str(source), "destination": str(dest), "settings": settings}
    with AgentProcess(tmp_path) as worker:
        plan = worker.ask("plan_conversion", **where)["result"]
        assert plan["needs_an_answer"] == [] and plan["source"]["format"] == kind and not dest.parent.exists()
        assert plan["found"]["fields_per_well"] == fields and plan["found"]["channels"] == ["DAPI", "GFP"]
        assert {"notes.txt"} == {n for left in plan["left_out"] if "files" in left["what"] for n in left["names"]}
        assert any(left["names"] == ["old"] for left in plan["left_out"])
        shown = worker.ask("start_conversion", **where, plan_id=plan["plan_id"], approved=False)["result"]
        assert shown["plan_id"] == plan["plan_id"] and not dest.parent.exists()
        begun = worker.ask("start_conversion", **where, plan_id=plan["plan_id"], approved=True)["result"]
        deadline = time.monotonic() + 60
        while (got := worker.ask("job_status", job_id=begun["job_id"])["result"])["state"] == "running":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        seen = worker.ask("inspect_input", path=str(dest))["result"]
    assert got["state"] == "done", got
    result = got["result"]
    images = sum(fields.values()) * 2 * 2
    assert (result["images_written"], result["shortfall"], result["channel_tokens"]) == (images, None, ["DAPI", "GFP"])
    assert plan["would_write"]["images"] == images and sorted(result["wells"]) == sorted(fields)
    assert got["progress"]["done"] == got["progress"]["total"] == len(fields)
    assert {well: len(held) for well, held in _made(dest).items()} == {well: n * 4 for well, n in fields.items()}
    assert _hashes(source) == before
    assert seen["can_be_analysed"] and seen["images"] == images and sorted(seen["wells"]["names"]) == sorted(fields)
    assert seen["timepoints"]["count"] == 2 and seen["way_on"]["tool"] == "plan_run"


def test_each_image_goes_where_the_plan_said(tmp_path):
    """Read back from the archives, against the values the source files hold for that well, field, time and channel."""
    _run(tmp_path, _nikon(tmp_path), tmp_path / "n")
    made = _made(tmp_path / "n")
    for at, (well, field) in enumerate((("C03", 0), ("C03", 1), ("A10", 0), ("A10", 1))):
        for t, c in np.ndindex(2, 2):
            name = f"run_{('DAPI', 'GFP')[c]}_{well}_f{field}_{('0h', '1h')[t]}.tif"
            assert (made[well][name] == plate_value(at, t, c)).all()

    _run(tmp_path, _olympus(tmp_path), tmp_path / "o", **GRID)
    made = _made(tmp_path / "o")
    assert made["B03"]["scan_GFP_B03_f1_t1.tif"][0, 0] == 1000 * 3 + 100 + 10
    assert made["B04"]["scan_DAPI_B04_f0_t0.tif"][0, 0] == 4000

    source = _loose(tmp_path)
    _run(tmp_path, source, tmp_path / "l", **SCHEMA)
    with zipfile.ZipFile(tmp_path / "l" / "in" / "A10.zip") as zf:
        assert sorted(zf.namelist()) == sorted(n for n in LOOSE if "-A10-" in n)
        assert all(zf.read(n) == (source / n).read_bytes() for n in zf.namelist())


@each_format
def test_the_size_is_about_what_is_written(tmp_path, kind):
    make, settings, _fields = FORMATS[kind]
    source = make(tmp_path)
    would = _plan(source, tmp_path / "d", **settings)["would_write"]
    _run(tmp_path, source, tmp_path / "d", **settings)
    if kind == "loose_images":
        assert would["about_bytes"] == sum((source / n).stat().st_size for n in LOOSE)
    else:
        assert would["about_bytes"] == sum(a.nbytes for held in _made(tmp_path / "d").values() for a in held.values())


# ── what a source is ────────────────────────────────────────────────────────

def test_a_folder_of_two_formats_is_asked_about(tmp_path):
    source = _nikon(tmp_path)
    (source / "a.tif").write_bytes(_image())
    (source / "b.czi").write_bytes(b"x")
    plan = _plan(source, tmp_path / "d")
    assert _asked(plan) == [["format"]] and plan["source"]["format"] is None and plan["found"] is None
    assert set(plan["needs_an_answer"][0]["options"]) == {"nd2", "czi", "loose_images"}
    said = plan["needs_an_answer"][0]["question"]
    assert "1 ND2 file(s)" in said and "1 TIFF file(s)" in said and "1 CZI file(s)" in said
    settled = _plan(source, tmp_path / "d", format="nd2")
    assert settled["found"]["wells"] == ["C03", "A10"]
    assert settled["left_out"][0]["names"] == ["a.tif", "b.czi", "notes.txt"]


def test_a_tiff_that_may_be_a_whole_scan_or_one_image_is_asked_about(tmp_path):
    folder = tmp_path / "one"
    folder.mkdir()
    _multi(folder / "scan.tif")
    assert _asked(_plan(folder, tmp_path / "d")) == [["format"]]
    assert _plan(folder, tmp_path / "d", format="ome_tiff", **GRID)["found"]["wells"] == ["B02", "B03", "B04"]
    assert _plan(folder / "scan.tif", tmp_path / "d", **GRID)["source"]["format"] == "ome_tiff"
    (folder / "b.tif").write_bytes(_image())
    beside = _plan(folder / "scan.tif", tmp_path / "d")
    assert _asked(beside) == [["source", "format"]] and "one of 2 TIFF files" in beside["needs_an_answer"][0]["question"]
    assert _plan(folder, tmp_path / "d")["source"]["format"] == "loose_images", "several plain TIFFs are images of a plate"


def test_several_files_that_are_a_plate_each_are_asked_about(tmp_path):
    source = _nikon(tmp_path, mess=False)
    _nikon(tmp_path, "second.nd2")
    plan = _plan(source, tmp_path / "d")
    assert _asked(plan) == [["source"]]
    assert plan["needs_an_answer"][0]["options"] == [str(source / "run.nd2"), str(source / "second.nd2")]
    one = _plan(source / "run.nd2", tmp_path / "d")
    assert one["plan_id"] and one["left_out"] == [
        {"what": "other ND2 files beside it, each a plate of its own", "count": 1, "names": ["second.nd2"]}]
    scans = _olympus(tmp_path, mess=False)
    _multi(scans / "more.ome.tif")
    assert _asked(_plan(scans, tmp_path / "d")) == [["source", "format"]]
    assert _asked(_plan(scans, tmp_path / "d", format="ome_tiff"))[0] == ["source"]


@pytest.mark.parametrize("name, settings, says", [
    ("nikon/run.nd2", {"format": "czi"}, 'a file of the format "nd2", not "czi"'),
    ("nikon", {"format": "czi"}, "holds no CZI file directly in it"),
    ("nikon", {"format": "loose_images"}, "holds no TIFF file directly in it"),
    ("nikon/notes.txt", {}, "is not a file All-Well converts"),
    ("nikon/old", {}, "is empty"),
    ("nikon/gone", {}, "does not exist"),
    ("loose/" + LOOSE[0], {"format": "loose_images"}, "give the folder that holds them"),
    ("loose/" + LOOSE[0], {"format": "nd2"}, 'its format is "ome_tiff", not "nd2"'),
    ("nikon", {"frame_order": "single", "use_folder": True}, "use_folder, frame_order cannot be used here"),
    ("nikon", {"filename_schema": "well:channel"}, "filename_schema cannot be used here: this source is an ND2 file"),
    ("loose", {**SCHEMA, "well_subset": ["A10"]}, "well_subset cannot be used here: this source is a folder of loose images"),
    ("loose", {**SCHEMA, "workers": -1}, "workers must be 0"),
])
def test_what_does_not_fit_the_source_is_refused(tmp_path, name, settings, says):
    _nikon(tmp_path), _loose(tmp_path)
    assert says in _refusal(tmp_path / name, tmp_path / "d", **settings)


# ── raw files are never written over ────────────────────────────────────────

@each_format
def test_a_destination_at_the_source_is_refused_however_it_is_named(tmp_path, kind):
    make, settings, _fields = FORMATS[kind]
    source = make(tmp_path / "raw" if (tmp_path / "raw").mkdir() is None else tmp_path)
    before = _hashes(tmp_path / "raw")
    (tmp_path / "link").symlink_to(source, target_is_directory=True)
    (tmp_path / "plate").mkdir()
    (tmp_path / "plate" / "in").symlink_to(source, target_is_directory=True)
    a_file = next(p for p in sorted(source.iterdir()) if p.suffix in (".nd2", ".tif") and not p.name.startswith("."))
    for given in (source, tmp_path / "link"):
        for dest in (source, tmp_path / "link", tmp_path / "raw", tmp_path / "plate", a_file, a_file / "d",
                     tmp_path / "link" / a_file.name):
            assert "Raw files are never written over" in _refusal(given, dest, **settings), dest
            with pytest.raises(P.Refused, match="Raw files are never written over"):
                C.start(_start(given, dest, "x", **settings))
    assert _hashes(tmp_path / "raw") == before


def test_a_dataset_is_not_made_among_the_loose_images(tmp_path):
    source = _loose(tmp_path)
    (tmp_path / "link").symlink_to(source, target_is_directory=True)
    for dest in (source / "new", source / "old", source / "old" / "deep" / "er", tmp_path / "link" / "new"):
        assert "lies inside the folder of source images" in _refusal(source, dest, **SCHEMA)
    assert not (source / "new").exists()


@each_format
def test_a_source_reached_through_a_link_is_converted_and_left_as_it_was(tmp_path, kind):
    make, settings, fields = FORMATS[kind]
    source = make(tmp_path)
    before = _hashes(source)
    (tmp_path / "link").symlink_to(source, target_is_directory=True)
    _run(tmp_path, tmp_path / "link", tmp_path / "d", **settings)
    assert sorted(_made(tmp_path / "d")) == sorted(fields) and _hashes(source) == before


# ── a start is of what was planned ──────────────────────────────────────────

@each_format
def test_a_start_is_refused_when_a_file_or_a_setting_changed(tmp_path, kind, monkeypatch):
    make, settings, _fields = FORMATS[kind]
    source, dest = make(tmp_path), tmp_path / "d"
    monkeypatch.setattr(jobs, "start", lambda *_a, **_k: pytest.fail("started"))
    planned = _plan(source, dest, **settings)["plan_id"]
    with pytest.raises(P.Refused, match="workers was 0 and is 2"):
        C.start(_start(source, dest, planned, **settings, workers=2))
    with pytest.raises(P.Refused, match="the destination was"):
        C.start(_start(source, tmp_path / "e", planned, **settings))
    file = next(p for p in sorted(source.iterdir()) if p.suffix in (".nd2", ".tif") and not p.name.startswith("."))
    os.utime(file, ns=(1, 1))
    with pytest.raises(P.Refused, match=f"{file.name} was changed.*Call plan_conversion again"):
        C.start(_start(source, dest, planned, **settings))


def test_a_start_is_refused_when_other_images_would_be_left_out(tmp_path):
    source = _loose(tmp_path, [*LOOSE, "overview.tif"])
    settings = {**SCHEMA, "leave_out_unmatched": True}
    planned = _plan(source, tmp_path / "d", **settings)["plan_id"]
    (source / "extra.tif").write_bytes(_image())
    with pytest.raises(P.Refused, match="extra.tif is new"):
        C.start(_start(source, tmp_path / "d", planned, **settings))


# ── ND2 ─────────────────────────────────────────────────────────────────────

def test_an_nd2_file_that_names_no_wells_is_asked_about(tmp_path):
    source = _nikon(tmp_path, well_names=["Point 1", "Point 2", "Point 3", "Point 4"])
    plan = _plan(source, tmp_path / "d")
    assert _asked(plan) == [["well_source", *list(GRID)]] and "Point 1" in plan["needs_an_answer"][0]["question"]
    assert plan["found"]["wells"] == [] and plan["found"]["wells_named_by"] is None
    half = _plan(source, tmp_path / "d", well_source="grid", grid_rows=2, grid_cols=2)
    assert _asked(half) == [["origin", "direction", "serpentine"]]
    whole = _plan(source, tmp_path / "d", well_source="grid", grid_rows=2, grid_cols=2, origin="C05", direction="row",
                  serpentine=True)
    assert whole["found"]["fields_per_well"] == {"C05": 1, "C06": 1, "D06": 1, "D05": 1}
    assert whole["found"]["wells_named_by"] == "the grid"


def test_an_nd2_stack_is_asked_about_and_kept_as_said(tmp_path):
    source = _nikon(tmp_path, n_z=5)
    plan = _plan(source, tmp_path / "d")
    assert _asked(plan) == [["z_import"]] and plan["found"]["z_planes"] == 5
    settings = {"z_import": "kept", "z_plane_indices": [1, 3], "well_subset": ["A10"], "timepoint_subset": ["1h"]}
    would = _plan(source, tmp_path / "d", **settings)["would_write"]
    assert (would["wells"], would["images"], would["about_bytes"]) == (["A10"], 4, 4 * 2 * 8 * 8 * 2)
    _run(tmp_path, source, tmp_path / "d", **settings)
    stack = _made(tmp_path / "d")["A10"]["run_GFP_A10_f1_1h.tif"]
    assert [int(plane[0, 0]) for plane in stack] == [plate_value(3, 1, 1, z) for z in (1, 3)]
    assert "hold one plane" not in _refusal(_nikon(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path),
                                            tmp_path / "e", z_plane_stride=2)


def test_a_damaged_nd2_file_and_a_missing_reader_are_refused(tmp_path, monkeypatch):
    source = _nikon(tmp_path)
    monkeypatch.setitem(__import__("sys").modules, "nd2", None)
    assert "needs the 'nd2' package" in _refusal(source, tmp_path / "d")
    monkeypatch.undo()
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    (source / "run.nd2").write_bytes(b"not an nd2 file at all" * 40)
    assert _refusal(source, tmp_path / "d").startswith("run.nd2: ")


def test_an_nd2_file_whose_last_image_cannot_be_read_is_told(tmp_path, monkeypatch):
    source = _nikon(tmp_path)
    assert not any("cut short" in text for text in _plan(source, tmp_path / "d")["warnings"])

    def fails(self, position, t, channel, planes=None):
        assert (position, t, planes) == (3, 1, [0])
        raise nd2.Nd2ReadError("no such frame")

    monkeypatch.setattr(nd2.Nd2Reader, "read_projection", fails)
    assert any("cut short" in text and "no such frame" in text for text in _plan(source, tmp_path / "d")["warnings"])


# ── OME-TIFF ────────────────────────────────────────────────────────────────

def test_where_an_ome_files_positions_lie_is_always_asked(tmp_path):
    source = _olympus(tmp_path)
    plan = _plan(source, tmp_path / "d")
    assert _asked(plan) == [[*GRID, "well_order"]] and "6 position(s)" in plan["needs_an_answer"][0]["question"]
    assert "suggested" not in plan["needs_an_answer"][0], "the file records no coordinates to suggest a layout from"
    assert plan["found"]["metadata"].startswith("Pixel size: 0.5 um.")
    assert _asked(_plan(source, tmp_path / "d", **{**GRID, "serpentine": None})) == [["serpentine"]]
    path = {"well_order": ["C07", "A01", "B03"]}
    given = _plan(source, tmp_path / "d", **path, well_subset=["B03", "A01"])
    assert given["found"]["wells"] == ["C07", "A01", "B03"] and given["found"]["wells_named_by"] == "the order given"
    assert given["would_write"]["wells"] == ["A01", "B03"] and given["summary"].startswith("2 of these wells (A01, B03): ")
    assert "grid_rows, grid_cols, origin, direction, serpentine cannot be given" in _refusal(
        source, tmp_path / "d", **path, **GRID)
    assert "Z9" in _refusal(source, tmp_path / "d", **GRID, well_subset=["Z9"])
    assert "one long sequence" in _refusal(source, tmp_path / "d", **GRID, frame_order="single")


def test_what_an_ome_file_says_of_its_layout_is_a_suggestion(tmp_path):
    source = tmp_path / "scan.ome.tif"
    _packed(source)
    plan = _plan(source, tmp_path / "d")
    assert _asked(plan) == [[*GRID, "well_order"], ["frame_order"]]
    suggested = plan["needs_an_answer"][0]["suggested"]
    assert {k: suggested[k] for k in ("grid_rows", "grid_cols", "direction", "serpentine", "fovs_per_well", "frame_order")} == {
        "grid_rows": 2, "grid_cols": 3, "direction": "row", "serpentine": True, "fovs_per_well": 2, "frame_order": "single"}
    taken = {**suggested, "origin": "C04"}
    assert _plan(source, tmp_path / "d", **taken)["found"]["wells"] == ["C04", "C05", "C06", "D06", "D05", "D04"]
    turned = _plan(source, tmp_path / "d", flip_x=True, origin="A01")["needs_an_answer"][0]["suggested"]
    order = _plan(source, tmp_path / "d", **{**turned, "origin": "A01"} if "grid_rows" in turned else turned)["found"]["wells"]
    assert order[:3] == ["A03", "A02", "A01"], "mirrored, the scan began at the other end"
    flipped = _plan(source, tmp_path / "d", flip_x=True, **taken)
    assert flipped["found"]["wells"][0] == "C04" and any("change only the layout" in w for w in flipped["warnings"])


def test_a_scan_of_no_rectangle_is_suggested_well_by_well(tmp_path):
    """Three wells in an L, whose coordinates are whole well spacings from A01, so the file itself places them."""
    source = tmp_path / "scan.ome.tif"
    _packed(source, at=[(9000.0 * c + 600.0 * f, 9000.0 * r) for r, c in ((1, 1), (1, 2), (2, 1)) for f in (0, 1)])
    asked = _plan(source, tmp_path / "d")["needs_an_answer"][0]
    assert asked["suggested"]["well_order"] == ["B02", "B03", "C02"] and "grid_rows" not in asked["suggested"]
    given = {"origin": "D05"}
    assert _plan(source, tmp_path / "d", **given)["needs_an_answer"][0]["suggested"]["well_order"] == ["D05", "D06", "E05"]
    turned = _plan(source, tmp_path / "d", **given, flip_y=True)["needs_an_answer"][0]["suggested"]["well_order"]
    assert turned == ["E05", "E06", "D05"], "upside down, the scan began in the lower row"


def test_how_a_sequence_divides_into_places_and_times_is_asked(tmp_path):
    source = tmp_path / "scan.ome.tif"
    _packed(source)
    assert _asked(_plan(source, tmp_path / "d", **GRID)) == [["frame_order"]]
    assert _asked(_plan(source, tmp_path / "d", **GRID, frame_order="pos_in_time")) == [["fovs_per_well"]]
    settled = {**GRID, "fovs_per_well": 2}
    _run(tmp_path, source, tmp_path / "a", **settled, frame_order="pos_in_time")
    _run(tmp_path, source, tmp_path / "b", **settled, frame_order="time_in_pos")
    first = {k: int(_made(tmp_path / k)["B03"]["scan_DAPI_B03_f0_t1.tif"][0, 0]) for k in "ab"}
    assert first == {"a": 8, "b": 5}, "the third place at the second time"


def test_the_depth_of_an_ome_stack_is_asked_and_sized(tmp_path):
    source = _olympus(tmp_path, depth=4)
    assert _asked(_plan(source, tmp_path / "d", **GRID)) == [["z_import"]]
    kept = _plan(source, tmp_path / "d", **GRID, z_import="kept", z_plane_stride=2)
    assert kept["would_write"]["about_bytes"] == 6 * 4 * 2 * 6 * 8 * 2 and kept["found"]["z_planes"] == 4
    flat = _plan(source, tmp_path / "d", **GRID, z_import="max_projection")
    assert flat["would_write"]["about_bytes"] == 6 * 4 * 6 * 8 * 2


def test_a_damaged_ome_file_is_refused(tmp_path):
    folder = tmp_path / "scans"
    folder.mkdir()
    source = folder / "scan.ome.tif"
    source.write_bytes(b"II*\0" + b"\0" * 40)
    assert "scan.ome.tif" in _refusal(source, tmp_path / "d", **GRID)


def test_an_ome_file_whose_images_cannot_be_decoded_is_refused_and_a_cut_one_told(tmp_path, monkeypatch):
    source = _olympus(tmp_path) / "scan.ome.tif"
    real, calls = tifffile.TiffPage.asarray, []

    def fails(which):
        def asarray(self, *args, **kwargs):
            calls.append(self)
            if len(calls) == which:
                raise ValueError("requires the 'imagecodecs' package")
            return real(self, *args, **kwargs)
        return asarray

    monkeypatch.setattr(tifffile.TiffPage, "asarray", fails(1))
    assert "cannot be read here: requires the 'imagecodecs' package" in _refusal(source, tmp_path / "d", **GRID)
    calls.clear()
    monkeypatch.setattr(tifffile.TiffPage, "asarray", fails(2))
    assert any("cut short" in text for text in _plan(source, tmp_path / "d", **GRID)["warnings"])


@pytest.mark.parametrize("positions", [1, 2])
def test_a_file_is_tried_at_its_first_and_its_very_last_image(tmp_path, positions):
    source = tmp_path / "scan.ome.tif"
    planes = np.zeros((positions, 2, 3, 2, 6, 8), np.uint16) + np.arange(positions * 12, dtype=np.uint16).reshape(
        positions, 2, 3, 2, 1, 1)
    with tifffile.TiffWriter(source, ome=True) as writer:
        for position in planes:
            writer.write(position, metadata={"axes": "TCZYX"})
    assert read_end_image(source, last=False).max() == 0
    assert read_end_image(source, last=True).min() == positions * 12 - 1


def test_an_ome_file_of_color_images_is_refused_before_anything_is_written(tmp_path):
    source = tmp_path / "scan.ome.tif"
    image = np.zeros((2, 6, 8, 3), np.uint8)
    image[..., 0] = 9
    tifffile.imwrite(source, image, photometric="rgb", metadata={"axes": "TYXS"})
    assert "cannot be read here" in _refusal(source, tmp_path / "d", **{**GRID, "grid_cols": 1})


def test_the_other_files_of_an_ome_set_are_read_and_protected(tmp_path, monkeypatch):
    source = _olympus(tmp_path) / "scan.ome.tif"
    part = source.with_name("scan_2.ome.tif")
    part.write_bytes(b"x" * 10)
    monkeypatch.setattr(ome, "companion_files", lambda _p: [part])
    plan = _plan(source, tmp_path / "d", **GRID)
    assert plan["source"]["files"]["names"] == ["scan.ome.tif", "scan_2.ome.tif"] and plan["left_out"] == []
    os.utime(part, ns=(1, 1))
    with pytest.raises(P.Refused, match="scan_2.ome.tif was changed"):
        C.start(_start(source, tmp_path / "d", plan["plan_id"], **GRID))
    monkeypatch.setattr(ome, "companion_files", lambda _p: [tmp_path / "elsewhere" / "b.ome.tif"])
    assert "files of another folder" in _refusal(source, tmp_path / "d", **GRID)


# ── loose images ────────────────────────────────────────────────────────────

def test_what_the_names_mean_is_asked_with_a_suggestion(tmp_path):
    source = _loose(tmp_path)
    plan = _plan(source, tmp_path / "d")
    asked = plan["needs_an_answer"][0]
    assert _asked(plan) == [["filename_schema", "filename_separator"]] and asked["suggested"] == SCHEMA
    assert "exp1-DAPI-A10-f0-0h.tif" in asked["question"] and plan["found"] is None
    assert "deletes the originals" in plan["not_offered"][0]
    assert _asked(_plan(source, tmp_path / "d", filename_schema=SCHEMA["filename_schema"])) == [["filename_separator"]]
    settled = _plan(source, tmp_path / "d", **SCHEMA)
    assert settled["plan_id"] and settled["found"]["timepoints"] == ["0h", "12h"]
    assert settled["source"]["files"]["count"] == len(LOOSE), "the hidden twins are no images"
    odd = _loose(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, ["one.tif", "two.tif"])
    nothing = _plan(odd, tmp_path / "d")["needs_an_answer"][0]
    assert "suggested" not in nothing and "ask the person how the files are named" in nothing["question"]


def test_an_image_of_no_well_is_asked_about(tmp_path):
    source = _loose(tmp_path, [*LOOSE, "overview.tif", "exp1-GFP-blank-f0-0h.tif"])
    plan = _plan(source, tmp_path / "d", **SCHEMA)
    assert _asked(plan) == [["leave_out_unmatched"]] and plan["needs_an_answer"][0]["options"] == [True]
    said = plan["needs_an_answer"][0]["question"]
    assert said.startswith("2 of the 14 images") and "overview.tif" in said and "blank" in said
    assert "cannot be placed" in _refusal(source, tmp_path / "d", **SCHEMA, leave_out_unmatched=False)
    left = _plan(source, tmp_path / "d", **SCHEMA, leave_out_unmatched=True)["left_out"]
    assert {"what": "images whose names give no well", "count": 2,
            "names": ["exp1-GFP-blank-f0-0h.tif", "overview.tif"]} in left
    assert not any("overview.tif" in x["names"] for x in left if x["what"].startswith("other files"))
    result = _run(tmp_path, source, tmp_path / "d", **SCHEMA, leave_out_unmatched=True)
    assert result["images_written"] == len(LOOSE) and not any("overview.tif" in w for w in _made(tmp_path / "d").values())


@pytest.mark.parametrize("extra, settings, says", [
    (["exp1-GFP-a10-f1-0h.tif"], {}, "are the same image by this schema"),
    (["exp1-gfp-A10-f01-0h.tif"], {}, "are the same image by this schema"),
    (["exp2-GFP-A10-f1-0h.tif"], {}, "If another part of the names tells them apart, the schema is wrong"),
    (["exp1-GFP-A10-f1-0h-copy.tif"], {}, "but not the 5 parts it names: exp1-GFP-A10-f1-0h-copy.tif"),
    (["exp1-GFP-A10--0h.tif"], {}, "The fov is empty in the name of exp1-GFP-A10--0h.tif"),
    ([], {"filename_schema": "experiment:chanel:well:fov:timepoint"}, "'chanel', which is none of"),
    ([], {"filename_schema": "experiment:channel:well::timepoint"}, "'', which is none of"),
    ([], {"filename_schema": "experiment:ignore:well:fov:timepoint"}, '"channel" must appear exactly once'),
    ([], {"filename_schema": "fov:channel:well:fov:timepoint"}, '"fov" may appear at most once'),
    ([], {"filename_separator": ""}, "filename_separator is empty"),
    ([], {"filename_separator": "_"}, "None of the 12 image(s) here match the schema"),
])
def test_names_that_cannot_be_placed_are_refused(tmp_path, extra, settings, says):
    assert says in _refusal(_loose(tmp_path, [*LOOSE, *extra]), tmp_path / "d", **{**SCHEMA, **settings})


@pytest.mark.parametrize("spoil, says", [
    (lambda p: p.write_bytes(b""), "it is empty"),
    (lambda p: p.write_bytes(b"no tiff"), "not a TIFF"),
    (lambda p: p.write_bytes(_image(shape=(60, 80))[:-900]), "it was not copied whole"),
])
def test_a_damaged_image_is_refused_by_name(tmp_path, spoil, says):
    source = _loose(tmp_path)
    spoil(source / LOOSE[3])
    said = _refusal(source, tmp_path / "d", **SCHEMA)
    assert said.startswith(f"1 image(s) cannot be read: {LOOSE[3]} (") and says in said


def test_a_link_that_leads_nowhere_is_refused(tmp_path):
    source = _loose(tmp_path)
    (source / LOOSE[0]).unlink()
    (source / LOOSE[0]).symlink_to(tmp_path / "gone.tif")
    assert f"{LOOSE[0]}: a link that leads nowhere" in _refusal(source, tmp_path / "d", **SCHEMA)


def test_what_is_uneven_is_told(tmp_path):
    source = _loose(tmp_path, [n for n in LOOSE if n != "exp1-GFP-A10-f1-12h.tif"])
    (source / LOOSE[0]).write_bytes(_image(shape=(12, 8)))
    (source / LOOSE[2]).write_bytes(_image(shape=(3, 6, 8)))
    tifffile.imwrite(source / LOOSE[1], np.zeros((6, 8, 3), np.uint8), photometric="rgb")
    warned = _plan(source, tmp_path / "d", **SCHEMA)["warnings"]
    assert any("1 image(s) that other fields of the plate have" in w and "A10 f1 12h GFP" in w for w in warned)
    assert any("not all of one size and kind: 8 x 12 uint16, 8 x 6 uint16, 8 x 6 uint8" in w for w in warned)
    assert any("1 file(s) are color images" in w for w in warned)
    assert any("different numbers of planes: 1, 3." in w for w in warned)
    assert _plan(_loose(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path),
                 tmp_path / "d", **SCHEMA)["warnings"] == ["The wells hold different numbers of fields: A10 2, B02 1."]


@pytest.mark.parametrize("kind", ["nd2", "ome_tiff"])
@pytest.mark.parametrize("wrong", [{"well_subset": ["H12"]}, {"timepoint_subset": ["99h"]}, {"fovs_per_well": 3},
                                   {"timepoint_stride": 0}, {"z_plane_indices": [0]}])
def test_a_setting_the_files_cannot_meet_is_refused(tmp_path, kind, wrong):
    make, settings, _fields = FORMATS[kind]
    assert _refusal(make(tmp_path), tmp_path / "d", **settings, **wrong)


def _planes(names=("A1", "B2"), planes=(1, 2, 10)) -> list[str]:
    return [f"{c}-{w}-0h-z{z}.tif" for w in names for c in ("DAPI", "GFP") for z in planes]


PLANES = {"filename_schema": "channel:well:timepoint:z", "filename_separator": "-"}


def test_planes_kept_as_files_are_stacked_in_order_and_a_short_one_is_told(tmp_path):
    names = [n for n in _planes() if n != "GFP-B2-0h-z2.tif"]
    source, dest = _loose(tmp_path, names), tmp_path / "d"
    plan = _plan(source, dest, **PLANES)
    assert plan["found"]["z_planes"] == 3 and plan["would_write"]["images"] == 4
    assert any("1 image(s) have fewer Z planes" in w for w in plan["warnings"])
    result = _run(tmp_path, source, dest, **PLANES)
    made = _made(dest)
    assert [int(p[0, 0]) for p in made["A01"]["GFP-A1-0h.tif"]] == [names.index(f"GFP-A1-0h-z{z}.tif") + 1 for z in (1, 2, 10)]
    assert result["shortfall"]["stacks_short_of_planes"] == 1
    assert result["shortfall"]["details"]["names"] == ["GFP-B2-0h.tif: without plane 2"]


@pytest.mark.parametrize("spoil, says", [
    (lambda s: (s / "GFP-A1-0h-z01.tif").write_bytes(_image()), "are the same image by this schema"),
    (lambda s: (s / "GFP-A1-0h-z2.tif").write_bytes(_image(shape=(3, 6, 8))), "already holds 3 planes"),
    (lambda s: (s / "GFP-A1-0h-z2.tif").write_bytes(_image(shape=(9, 8))), "differ in size or kind"),
    (lambda s: tifffile.imwrite(s / "GFP-A1-0h-z2.tif", np.zeros((6, 8, 3), np.uint8), photometric="rgb"), "is a color image"),
    (lambda s: [(s / n.replace("z", "z0").replace("z010", "z0")).write_bytes(_image())
                for n in _planes(planes=(10,)) if n.startswith("GFP")], "numbers its planes from 0"),
])
def test_planes_that_make_no_stack_are_refused_before_anything_is_written(tmp_path, spoil, says):
    source = _loose(tmp_path, _planes())
    spoil(source)
    assert says in _refusal(source, tmp_path / "d", **PLANES)


def test_a_folder_that_holds_anything_is_no_destination_for_loose_images(tmp_path):
    source, dest = _loose(tmp_path), tmp_path / "d"
    (dest / "in").mkdir(parents=True)
    (dest / "in" / ".DS_Store").write_bytes(b"\0")
    assert _plan(source, dest, **SCHEMA)["destination"]["holds"]["names"] == ["in"]
    (dest / "in" / "H12.zip").write_bytes(b"raw")
    for settings in (SCHEMA, {}):
        assert "adds to nothing that is there" in _refusal(source, dest, **settings)
    (dest / "in" / "H12.zip").unlink()
    (dest / "out").mkdir()
    (dest / "out" / "pipeline_info.json").write_text("{}")
    assert "finished dataset" in _refusal(source, dest, **SCHEMA)
    assert "in/in/" in _refusal(source, tmp_path / "e" / "in", **SCHEMA)


def test_a_stopped_conversion_of_loose_images_is_carried_on(tmp_path, monkeypatch):
    source, dest = _loose(tmp_path), tmp_path / "d"
    before = _hashes(source)
    (tmp_path / "job").mkdir()

    class StopsAfterOne(Job):
        def stop_asked(self) -> bool:
            return bool(list(dest.glob("in/*.zip")))

    with pytest.raises(Stopped):
        _run(tmp_path, source, dest, StopsAfterOne(tmp_path / "job"), **SCHEMA, workers=1)
    assert [p.name for p in dest.glob("in/*.zip")] == ["A10.zip"] and _hashes(source) == before
    kept = (dest / "in" / "A10.zip").stat().st_mtime_ns

    # Until it is finished, whoever reads the folder is told that it is not.
    note = "Zip Loose Folder in Datasets was writing this dataset and has not finished, so some wells may be missing."
    looked = agent_inspect.inspect_input(P.InspectInput(str(dest)))
    assert any(i["what"].startswith(note) for i in looked["irregular"]) and not looked["nothing_irregular"]
    ask = P.PlanRun(str(dest), run_on="this computer", settings=P.RunSettings(
        plate="ordinary", segmentation_channel="DAPI", segmentation_method="stardist_nuclei"))
    assert any(w.startswith(note) for w in agent_run.plan(ask)["warnings"])

    again = _plan(source, dest, **SCHEMA)
    assert again["would_write"]["keeps_wells"] == ["A10"] and "A10" not in again["would_write"]["wells"]
    image = next(source.glob("exp1-*A10*.tif"))
    was = image.stat().st_mtime_ns
    os.utime(image, ns=(1, 1))
    assert "images in the source folder have changed" in _refusal(source, dest, **SCHEMA)
    os.utime(image, ns=(was, was))
    other = {"filename_schema": "ignore:channel:well:fov:timepoint", "filename_separator": "-"}
    assert "interrupted conversion made with different settings" in _refusal(source, dest, **other)

    asked = []
    monkeypatch.setattr(jobs, "start", lambda *_a, **k: asked.append(k) or {})
    C.start(_start(source, dest, again["plan_id"], **SCHEMA))
    assert "start again: it converts the rest" in asked[0]["if_it_stops"]
    assert _run(tmp_path, source, dest, **SCHEMA)["wells_kept"] == ["A10"]
    assert sorted(_made(dest)) == ["A10", "B02"] and (dest / "in" / "A10.zip").stat().st_mtime_ns == kept
    assert _hashes(source) == before
    assert not any(w.startswith(note) for w in agent_run.plan(ask)["warnings"])
    assert "adds to nothing that is there" in _refusal(source, dest, **SCHEMA)


def test_a_failed_conversion_of_loose_images_is_told_apart(tmp_path, monkeypatch):
    source = _loose(tmp_path)

    def refuses(*_a, **_k):
        raise ValueError("the disk is full")

    monkeypatch.setattr(loose, "convert_to_new_destination", refuses)
    with pytest.raises(P.Refused, match="the disk is full"):
        _run(tmp_path, source, tmp_path / "d", **SCHEMA)
    monkeypatch.setattr(loose, "convert_to_new_destination", loose_apply.convert_to_new_destination)

    def loses_one(archive, files, groups=None):
        return loose_apply.archive_falls_short(archive, [*files, tmp_path / "loose" / "gone.tif"], groups=groups)

    monkeypatch.setattr(loose, "archive_falls_short", loses_one)
    with pytest.raises(Failed, match="The archive of well A10 is not what its images are: it does not hold gone.tif"):
        _run(tmp_path, source, tmp_path / "e", **SCHEMA)


@pytest.mark.parametrize("backwards", [False, True])
def test_the_order_a_disk_lists_loose_images_in_changes_nothing(tmp_path, monkeypatch, backwards):
    """Each file system lists a folder in an order of its own. The first image of an archive decides which channel All-Well's
    form names first, so the archives, and the plan of a run on them, came out differently from one computer to the next."""
    from datasets.import_loose import import_loose_compute as compute

    source = _loose(tmp_path)

    class Listing:
        def __init__(self, folder):
            with os.scandir(folder) as found:
                self.entries = sorted(found, key=lambda e: e.name, reverse=backwards)

        def __enter__(self):
            return iter(self.entries)

        def __exit__(self, *_exc):
            return False

        def __iter__(self):
            return iter(self.entries)

    monkeypatch.setattr(compute, "os", type("Os", (), {"scandir": Listing, "path": os.path, "walk": os.walk}))
    by_well = compute.group_files_by_well(source, filename_schema=SCHEMA["filename_schema"], filename_sep="-")
    assert list(by_well) == sorted(by_well, key=natural_key) and len(by_well) > 1
    assert all([p.name for p in files] == sorted((p.name for p in files), key=natural_key) for files in by_well.values())


# ── carried on, and followed by a run ───────────────────────────────────────

@pytest.mark.parametrize("kind", ["nd2", "ome_tiff"])
def test_a_stopped_conversion_of_a_packed_file_is_carried_on(tmp_path, kind):
    make, settings, fields = FORMATS[kind]
    source, dest = make(tmp_path), tmp_path / "d"
    (tmp_path / "job").mkdir()

    class StopsAfterOne(Job):
        def stop_asked(self) -> bool:
            return bool(list(dest.glob("in/*.zip")))

    with pytest.raises(Stopped):
        _run(tmp_path, source, dest, StopsAfterOne(tmp_path / "job"), **settings, workers=1)
    first = next(iter(fields))
    again = _plan(source, dest, **settings, workers=1)
    assert again["would_write"]["keeps_wells"] == [first] and first not in again["would_write"]["wells"]
    file = next(p for p in source.iterdir() if p.suffix in (".nd2", ".tif") and not p.name.startswith("."))
    was = file.stat().st_mtime_ns
    os.utime(file, ns=(1, 1))
    assert "interrupted conversion made with different settings" in _refusal(source, dest, **settings, workers=1)
    os.utime(file, ns=(was, was))
    assert _run(tmp_path, source, dest, **settings, workers=1)["wells_kept"] == [first]
    assert sorted(_made(dest)) == sorted(fields)


@each_format
def test_a_run_is_planned_on_the_conversion_and_again_on_its_dataset(tmp_path, kind, monkeypatch):
    """The names of loose images stay as they are, so the run has to read them as the conversion was told to."""
    make, settings, fields = FORMATS[kind]
    source, dest = make(tmp_path), tmp_path / "d"
    begun = []
    monkeypatch.setattr(jobs, "start", lambda *_a, **k: begun.append(k) or {})
    C.start(_start(source, dest, _plan(source, dest, **settings)["plan_id"], **settings))
    monkeypatch.setattr(jobs, "asked", lambda _id: {
        "title": "t", "writes": str(dest), "makes": json.loads(json.dumps(begun[0]["makes"]))})
    state = {"state": jobs.DONE, "result": {"shortfall": None}}
    monkeypatch.setattr(jobs, "state", lambda _id: state["state"])
    monkeypatch.setattr(jobs, "status", lambda _id: state)
    ask = P.PlanRun(after_job="j", run_on="this computer", settings=P.RunSettings(
        plate="ordinary", segmentation_channel="DAPI", segmentation_method="stardist_nuclei"))
    state["state"] = next(iter(jobs.LIVE))
    promised = agent_run.plan(ask)["found"]
    state["state"] = jobs.DONE
    _run(tmp_path, source, dest, **settings)
    real = agent_run.plan(ask)
    assert real["found"] == promised | {"wells": real["found"]["wells"]} and sorted(promised["wells"]) == sorted(fields)
    assert promised["fields_per_well"] == real["found"]["fields_per_well"] == fields


def test_a_run_reads_the_names_as_the_conversion_was_told_to(tmp_path, monkeypatch):
    """Two bare numbers, the timepoint before the field: from the names alone they are read the other way round."""
    names = [f"{c}-{w}-{t}-{f}-z{z}.tif" for w in ("A1", "B2") for c in ("DAPI", "GFP") for t in (1, 2, 3) for f in (1, 2)
             for z in (1, 2, 3)]
    settings = {"filename_schema": "channel:well:timepoint:fov:z", "filename_separator": "-"}
    source, dest = _loose(tmp_path, names), tmp_path / "d"
    begun = []
    monkeypatch.setattr(jobs, "start", lambda *_a, **k: begun.append(k) or {})
    C.start(_start(source, dest, _plan(source, dest, **settings)["plan_id"], **settings))
    assert (begun[0]["makes"]["schema"], begun[0]["makes"]["separator"]) == ("channel:well:timepoint:fov", "-")
    monkeypatch.setattr(jobs, "asked", lambda _id: {"title": "t", "writes": str(dest), "makes": begun[0]["makes"]})
    state = {"state": next(iter(jobs.LIVE)), "result": {"shortfall": None}}
    monkeypatch.setattr(jobs, "state", lambda _id: state["state"])
    monkeypatch.setattr(jobs, "status", lambda _id: state)
    request = P.PlanRun(after_job="j", run_on="this computer", settings=P.RunSettings(
        plate="ordinary", segmentation_channel="DAPI", segmentation_method="stardist_nuclei", z_handling="max"))
    waiting = agent_run.plan(request)
    state["state"] = jobs.DONE
    _run(tmp_path, source, dest, **settings)
    for planned in (waiting, agent_run.plan(request)):
        assert planned["found"]["fields_per_well"] == {"A01": 2, "B02": 2}
        assert planned["found"]["timepoints"] == ["1", "2", "3"] and planned["found"]["z_planes"] == 3
        assert planned["needs_an_answer"] == [] and '"channel:well:timepoint:fov"' in json.dumps(planned["settings"])


def test_inspecting_points_loose_images_to_a_plan_that_works(tmp_path):
    source = _loose(tmp_path)
    way_on = agent_inspect.inspect_input(P.InspectInput(str(source)))["way_on"]
    assert way_on["tool"] == "plan_conversion"
    assert _asked(_plan(way_on["source"], tmp_path / "d")) == [["filename_schema", "filename_separator"]]


def test_a_folder_zip_loose_folder_was_stopped_in_is_not_copied(tmp_path):
    folder = _loose(tmp_path)
    (folder / ".aw_import_loose_in_progress").write_text('{"zipping": ""}')

    assert "stopped while zipping this folder" in _refusal(folder, tmp_path / "out",
                                                           filename_schema="experiment:channel:well:fov:timepoint",
                                                           filename_separator="-")
