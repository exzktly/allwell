"""CHO and tubhiswt become datasets (``datasets/demo_data/demo_data_compute.py``): small fake archives, real converters.

The fake CHO holds 12 timepoints of each sequence, so "the first ten" differs from "all", with a distinct pixel value
per sequence, timepoint and plane, so a swapped field, timepoint or plane order shows.  The fake OME is one CTZYX file
with 12 timepoints; the other 85 names hold junk the converter never needs to read.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

from datasets.demo_data import demo_data_compute as dd
from core.process import OWNER_FILE
from datasets.core.convert_marker import read_done_marker
from datasets.demo_data.catalogue import CATALOGUE, CHO_TERMS, TUBHISWT_TERMS, entry
from datasets.demo_data.check_compute import NOT_RUN, check_result
from datasets.import_loose import apply as il_apply
from datasets.ome_import import apply as ome_apply
from datasets.ome_import.ome_import_compute import ConversionParams
from services.input_resolution_service import probe_z_stacks
from util import acquisition_record as ar
from util.public_archives import ARCHIVES
from tests._public_data import scratch_dir

FRAMES, DEPTH, ROWS, COLS = 12, 5, 12, 16

#: The hosts' own words, as the tracker's D0 findings record them (fetched 2026-12-22).
CHO_TERMS_TEXT = (
    "The Cell Tracking Challenge's conditions of use, quoted:\n"
    '"All 2D+t and 3D+t datasets are available for download to anyone."\n'
    '"Please include a reference to this Nature Methods paper and optionally to its predecessor"\n'
    '"acknowledge the data source (the Cell Tracking Challenge) in any publication"\n'
    '"Any CTC-related use of our datasets ... does not require explicit consent"\n'
    '"Any public non-CTC-related, scientific use of our datasets requires explicit permission from the challenge '
    'organizers."\n'
    '"Any commercial use of our datasets requires explicit permission from the challenge organizers and the data '
    'providers"\n'
    '"Cloning of our datasets or their parts, including reference annotations, is strictly forbidden."'
)
CHO_ATTRIBUTION_TEXT = (
    "Cite https://doi.org/10.1038/s41592-023-01879-y (and optionally https://doi.org/10.1038/nmeth.4473) and "
    "acknowledge the Cell Tracking Challenge. Data provider: Dr. J. Essers. Dept. of Cell Biology, Erasmus Medical "
    "Center, Rotterdam, The Netherlands."
)
TUBHISWT_TERMS_TEXT = (
    "The Open Microscopy Environment's terms for its OME-TIFF sample data, quoted:\n"
    '"All the OME-TIFF sample data discussed below are available from our OME-TIFF sample images resource and '
    'licensed under Creative Commons Attribution 4.0 International License unless specified otherwise."\n'
    '"The following OME-TIFF datasets consist of tubulin histone GFP coexpressing C. elegans embryos."'
)
TUBHISWT_ATTRIBUTION_TEXT = (
    '"Many thanks to Josh Bembenek for preparing and imaging this sample data." '
    "Licence: Creative Commons Attribution 4.0 International (https://creativecommons.org/licenses/by/4.0/)."
)
SOURCE_BLOCKS = {
    "cho": {
        "archive_sha256": ARCHIVES["cho"].sha256,
        "url": "https://data.celltrackingchallenge.net/training-datasets/Fluo-N3DH-CHO.zip",
        "terms": CHO_TERMS_TEXT, "attribution": CHO_ATTRIBUTION_TEXT,
        "links": ["https://celltrackingchallenge.net/datasets/", "https://doi.org/10.1038/s41592-023-01879-y",
                  "https://doi.org/10.1038/nmeth.4473"]},
    "tubhiswt": {
        "archive_sha256": ARCHIVES["tubhiswt"].sha256,
        "url": "https://downloads.openmicroscopy.org/images/OME-TIFF/2016-06/tubhiswt-4D.zip",
        "terms": TUBHISWT_TERMS_TEXT, "attribution": TUBHISWT_ATTRIBUTION_TEXT,
        "links": ["https://docs.openmicroscopy.org/ome-model/latest/ome-tiff/data.html",
                  "https://creativecommons.org/licenses/by/4.0/",
                  "https://github.com/ome/ome-model-documentation/blob/master/ome-tiff/data.rst"]},
}


def _value(seq: int, t: int, k: int) -> int:
    return 1000 * seq + 20 * t + k


def _cho_zip(folder: Path, *, frames: int = FRAMES, depth: int = DEPTH) -> Path:
    path = folder / "Fluo-N3DH-CHO.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for seq in (1, 2):
            for t in range(frames):
                stack = np.stack([np.full((ROWS, COLS), _value(seq, t, k), np.uint16) for k in range(depth)])
                buffer = io.BytesIO()
                tifffile.imwrite(buffer, stack, photometric="minisblack")
                zf.writestr(f"Fluo-N3DH-CHO/0{seq}/t{t:03d}.tif", buffer.getvalue())
        zf.writestr("Fluo-N3DH-CHO/01_GT/man_track.txt", "not an image")
    return path


def _ome_zip(folder: Path, *, frames: int = FRAMES) -> Path:
    data = np.zeros((2, frames, 3, ROWS, COLS), np.uint8)      # C T Z Y X
    for c in range(2):
        for t in range(frames):
            for z in range(3):
                data[c, t, z] = 100 * c + 5 * t + z
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, data.transpose(1, 0, 2, 3, 4), ome=True, photometric="minisblack",
                     metadata={"axes": "TCZYX"})
    path = folder / "tubhiswt-4D.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name in dd.TUBHISWT_MEMBERS:
            first = name.endswith(dd.TUBHISWT_FIRST)
            zf.writestr(name, buffer.getvalue() if first else b"not read")
    return path


@pytest.fixture
def work() -> Path:
    return scratch_dir("demo-prepare")


def _pages(archive: Path, name: str) -> np.ndarray:
    with zipfile.ZipFile(archive) as zf, tifffile.TiffFile(io.BytesIO(zf.read(name))) as tf:
        return np.stack([page.asarray() for page in tf.pages])


def _leftovers(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if p.name.startswith(".sample-source-"))


def test_cho_becomes_two_fields_of_ten_timepoints_with_the_source_planes(work):
    dest = dd.prepare_cho(_cho_zip(work), work / "cho", il_apply.convert_to_new_destination)
    with zipfile.ZipFile(dest / "in" / "A01.zip") as zf:
        names = sorted(zf.namelist())
    assert names == sorted(f"ctc_nuc_A01_{f}_t{t:03d}.tif" for f in ("f0", "f1") for t in range(10))
    for seq, field in ((1, "f0"), (2, "f1")):
        for t in (0, 9):
            pages = _pages(dest / "in" / "A01.zip", f"ctc_nuc_A01_{field}_t{t:03d}.tif")
            assert [int(p[0, 0]) for p in pages] == [_value(seq, t, k) for k in range(DEPTH)]
    assert _leftovers(work) == []


def test_cho_record_states_the_scale_as_the_app_reads_it(work):
    dest = dd.prepare_cho(_cho_zip(work), work / "cho", il_apply.convert_to_new_destination)
    record = ar.read_record(dest)
    assert ar.validate_against_archives(dest, record).issues == ()
    assert record["source_files"] == ["Fluo-N3DH-CHO.zip"]
    assert ar.recorded_pixel_size_um(record) == 0.202
    assert ar.um_per_plane_index(record) == 1.0
    assert ar.dataset_z(record)["z_step_um"] == 1.0 and ar.dataset_z(record)["z_planes"] == DEPTH
    assert record["timepoints"]["t003"]["tile_size_px"] == {"x": COLS, "y": ROWS}
    probe = probe_z_stacks(dest / "in")             # what the Analyze form reads
    assert (probe.planes, probe.z_step_um, probe.z_import, probe.record_unreadable) == (DEPTH, 1.0, "kept", False)


def test_a_flat_stack_gets_a_pixel_size_and_no_z_step(work):
    dest = dd.prepare_cho(_cho_zip(work, depth=1), work / "cho", il_apply.convert_to_new_destination)
    meta = ar.read_record(dest)["timepoints"]["t000"]
    assert (meta["z_planes"], meta["z_import"], meta["z_step_um"]) == (1, None, None)
    assert meta["pixel_size_um"] == {"x": 0.202, "y": 0.202}


def test_fields_that_differ_in_size_or_depth_record_neither_and_sidecars_are_ignored(work):
    (work / "in").mkdir()
    with zipfile.ZipFile(work / "in" / "A01.zip", "w") as zf:
        for field, depth, cols in (("f0", 3, 16), ("f1", 5, 20)):
            buffer = io.BytesIO()
            tifffile.imwrite(buffer, np.zeros((depth, ROWS, cols), np.uint16), photometric="minisblack")
            zf.writestr(f"x_nuc_A01_{field}_t0.tif", buffer.getvalue())
        zf.writestr("__MACOSX/._x_nuc_A01_f0_t0.tif", b"junk")
        zf.writestr(".DS_Store", b"junk")
    dd.stamp_scale(work, 0.2, 1.0)
    record = ar.read_record(work)
    meta = record["timepoints"]["t0"]
    assert meta["z_planes"] is None and meta["tile_size_px"] == {"x": None, "y": ROWS}
    assert meta["z_step_um"] is None
    assert [tile["field"] for tile in record["tiles"]] == ["f0", "f1"]


def test_stamp_scale_keeps_an_existing_record_and_its_cut(work):
    (work / "in").mkdir()
    record = ar.new_record(source_files=["s.ome.tif"])
    meta = ar.new_timepoint()
    meta.update(start_reason="none", z_planes=5, z_import="kept", z_plane_indices_kept=[0, 2, 4],
                z_step_reason=ar.NO_Z_STEP)
    record["timepoints"]["t0"] = meta
    record["tiles"] = [{"well": "A01", "field": "f0", "timepoint": "t0", "mosaic_xy_px": None,
                        "stage_xy_um": [1.0, 2.0], "source_file": "s.ome.tif"}]
    ar.write_record(work, record)
    dd.stamp_scale(work, 0.5, 1.5)
    got = ar.read_record(work)
    meta = got["timepoints"]["t0"]
    assert got["tiles"][0]["stage_xy_um"] == [1.0, 2.0] and got["source_files"] == ["s.ome.tif"]
    assert (meta["z_step_acquired_um"], meta["z_step_um"], meta["z_step_reason"]) == (1.5, 3.0, None)
    assert meta["pixel_size_um"] == {"x": 0.5, "y": 0.5}


def test_stamp_scale_refuses_a_folder_with_no_images(work):
    (work / "in").mkdir()
    with pytest.raises(dd.PrepareError):
        dd.stamp_scale(work, 0.202, 1.0)
    assert not (work / "in" / "acquisition.json").exists()


@pytest.mark.parametrize("sample, build", [("cho", _cho_zip), ("tubhiswt", _ome_zip)])
def test_the_answer_key_records_the_source_and_claims_no_answers(work, sample, build):
    archive = build(work)
    if sample == "cho":
        dest = dd.prepare_cho(archive, work / "d", il_apply.convert_to_new_destination)
    else:
        dest = dd.prepare_tubhiswt(archive, work / "d", ome_apply.convert, ConversionParams)
    key = json.loads((dest / "demo.json").read_text())
    assert (key["sample"], key["expected"]) == (sample, None)
    assert key["source"] == SOURCE_BLOCKS[sample]
    assert check_result(dest).state == NOT_RUN


def test_tubhiswt_converts_ten_timepoints_with_all_86_files_beside_the_first(work):
    seen = {}

    def spy(src, dest, params, **kwargs):
        seen["files"] = sorted(p.name for p in Path(src).parent.iterdir())
        seen["src"] = Path(src).name
        seen["cancelled"] = kwargs["is_cancelled"]
        return ome_apply.convert(src, dest, params, **kwargs)

    log: list[str] = []
    dest = dd.prepare_tubhiswt(_ome_zip(work), work / "worm", spy, ConversionParams, log=log.append)
    assert seen["src"] == "tubhiswt_C0_TP0.ome.tif" and len(seen["files"]) == 86 and log
    assert seen["cancelled"]() is False
    with zipfile.ZipFile(dest / "in" / "A01.zip") as zf:
        names = sorted(zf.namelist())
    assert names == sorted(f"E_c{c}_A01_f0_t{t}.tif" for c in (0, 1) for t in range(10))
    pages = _pages(dest / "in" / "A01.zip", "E_c1_A01_f0_t9.tif")
    assert [int(p[0, 0]) for p in pages] == [145, 146, 147]
    assert _leftovers(work) == []


@pytest.mark.parametrize("existing", [False, True], ids=["new folder", "empty folder"])
def test_a_failed_conversion_leaves_no_dataset(work, existing):
    dest = work / "d"
    if existing:
        dest.mkdir()

    def broken(source, dest_root, **_kw):
        (Path(dest_root) / "in").mkdir(parents=True)
        (Path(dest_root) / "in" / "A01.zip").write_bytes(b"half")
        (Path(dest_root) / "note.txt").write_bytes(b"x")
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        dd.prepare_cho(_cho_zip(work), dest, broken)
    assert dest.exists() is existing and (not existing or list(dest.iterdir()) == [])
    assert _leftovers(work) == []


def test_a_failure_cleans_up_when_the_dataset_sits_directly_in_the_home_folder(work, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: work))   # the delete layer refuses children of home
    archive = _cho_zip(work)

    def broken(source, dest_root, **_kw):
        (Path(dest_root) / "in").mkdir(parents=True)
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        dd.prepare_cho(archive, work / "d", broken)
    assert not (work / "d").exists() and _leftovers(work) == []


@pytest.mark.parametrize("where", ["extract", "convert", "after"])
def test_a_cancel_raises_cancelled_and_leaves_nothing(work, where):
    state = {"cancel": where == "extract"}
    told: list = []      # read after the call: an assert inside the converter would be reworded as a cancel

    def converter(source, dest_root, **kw):
        if where == "convert":
            state["cancel"] = True
            told.append(bool(kw["is_cancelled"] and kw["is_cancelled"]()))
            return il_apply.convert_to_new_destination(source, dest_root, **kw)   # raises its own ValueError
        told.append(where)
        il_apply.convert_to_new_destination(source, dest_root, **{**kw, "is_cancelled": None})
        state["cancel"] = True
        return ""

    with pytest.raises(dd.PrepareCancelled):
        dd.prepare_cho(_cho_zip(work), work / "d", converter, cancelled=lambda: state["cancel"])
    assert told == {"extract": [], "convert": [True], "after": ["after"]}[where]
    assert not (work / "d").exists() and _leftovers(work) == []


@pytest.mark.parametrize("kind", ["folder", "file"])
def test_a_destination_that_holds_something_is_refused_and_untouched(work, kind):
    dest = work / "d"
    if kind == "folder":
        dest.mkdir()
        mine = dest / "old.txt"
    else:
        mine = dest
    mine.write_text("mine")
    with pytest.raises(FileExistsError):
        dd.prepare_cho(_cho_zip(work), dest, il_apply.convert_to_new_destination)
    assert mine.read_text() == "mine"


def test_an_archive_short_of_a_timepoint_is_refused_before_converting(work):
    calls = []
    with pytest.raises(dd.PrepareError, match="t008"):
        dd.prepare_cho(_cho_zip(work, frames=8), work / "d", lambda *a, **k: calls.append(a))
    assert calls == [] and not (work / "d").exists()


def test_the_catalogue_names_each_sample_once_with_its_terms():
    assert [s.id for s in CATALOGUE] == ["synthetic", "cho", "tubhiswt"]
    synthetic, cho, worm = CATALOGUE
    assert (synthetic.archive, synthetic.terms) == (None, "")
    assert (cho.archive, worm.archive) == ("cho", "tubhiswt")
    assert cho.size_text == "108.6 MB · Cell Tracking Challenge"
    assert worm.size_text == "108.5 MB · Open Microscopy Environment"
    assert (cho.terms, cho.attribution) == (CHO_TERMS_TEXT, CHO_ATTRIBUTION_TEXT) and CHO_TERMS is cho.terms
    assert (worm.terms, worm.attribution) == (TUBHISWT_TERMS_TEXT, TUBHISWT_ATTRIBUTION_TEXT)
    assert TUBHISWT_TERMS is worm.terms and worm.title == "Worm embryo (4-D, two channels)"
    assert [label for label, _url in worm.links] == ["Terms", "Licence", "Terms source"]
    assert [s.expected_objects for s in CATALOGUE] == [(), (("f0", 10), ("f1", 9)), (("f0", 1),)]
    assert entry("cho") is cho
    with pytest.raises(KeyError):
        entry("nope")


def test_every_tile_names_the_archive_it_came_from(work):
    dest = dd.prepare_cho(_cho_zip(work), work / "cho", il_apply.convert_to_new_destination)
    tiles = ar.read_record(dest)["tiles"]
    assert len(tiles) == 20 and {tile["source_file"] for tile in tiles} == {"Fluo-N3DH-CHO.zip"}


def test_the_ome_marker_names_the_archive_not_the_removed_copy(work):
    archive = _ome_zip(work)
    dest = dd.prepare_tubhiswt(archive, work / "worm", ome_apply.convert, ConversionParams)
    marker = read_done_marker(dest)
    assert (marker["source"], marker["source_size"], marker["source_mtime_ns"]) == ("tubhiswt-4D.zip", None, None)
    assert list(marker["timepoint_subset"]) == [f"t{t}" for t in range(10)]


def test_a_cancel_during_the_ome_conversion_leaves_nothing(work):
    dest = work / "worm"
    state = {"converting": False, "asked": 0, "wrote": False}

    def converter(src, dest_root, params, **kwargs):
        state["converting"] = True
        return ome_apply.convert(src, dest_root, params, **kwargs)

    def cancelled():
        if not state["converting"]:
            return False
        state["asked"] += 1
        if state["asked"] > 5:                       # some planes are written by now
            state["wrote"] = state["wrote"] or any((dest / "in").glob("*"))
            return True
        return False

    with pytest.raises(dd.PrepareCancelled):
        dd.prepare_tubhiswt(_ome_zip(work), dest, converter, ConversionParams, cancelled=cancelled)
    assert state["asked"] > 5 and state["wrote"]
    assert not dest.exists() and _leftovers(work) == []


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_failure_removes_a_link_the_converter_made_without_following_it(work):
    outside = work / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("mine")

    def broken(source, dest_root, **_kw):
        Path(dest_root).mkdir(parents=True, exist_ok=True)
        (Path(dest_root) / "linked").symlink_to(outside, target_is_directory=True)
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        dd.prepare_cho(_cho_zip(work), work / "d", broken)
    assert not (work / "d").exists() and (outside / "keep.txt").read_text() == "mine"


def test_a_member_not_named_by_the_schema_is_refused(work):
    (work / "in").mkdir()
    with zipfile.ZipFile(work / "in" / "A01.zip", "w") as zf:
        buffer = io.BytesIO()
        tifffile.imwrite(buffer, np.zeros((ROWS, COLS), np.uint16), photometric="minisblack")
        zf.writestr("nuc_A01_f0_t0.tif", buffer.getvalue())
    with pytest.raises(dd.PrepareError, match="nuc_A01_f0_t0.tif"):
        dd.stamp_scale(work, 0.2, 1.0)


def _ended_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _holder(parent: Path, suffix: str, owner: str | None) -> Path:
    holder = parent / f"{dd.SOURCE_PREFIX}{suffix}"
    (holder / "source").mkdir(parents=True)
    (holder / "source" / "t000.tif").write_bytes(b"x" * 10)
    if owner is not None:
        (holder / OWNER_FILE).write_text(owner)
    return holder


def test_a_prepare_removes_only_the_source_folders_of_prepares_that_ended(work):
    import socket
    host = socket.gethostname()
    dead = _holder(work, "dead0001", f"{_ended_pid()}@{host}")
    live = _holder(work, "live0001", f"{os.getpid()}@{host}")
    foreign = _holder(work, "away0001", f"{_ended_pid()}@not-{host}")
    unowned = _holder(work, "none0001", None)
    other = _holder(work, "x", f"{_ended_pid()}@{host}")              # not a name this module makes
    dd.prepare_cho(_cho_zip(work), work / "cho", il_apply.convert_to_new_destination)
    assert not dead.exists()
    assert all(p.exists() for p in (live, foreign, unowned, other))
    assert _leftovers(work) == sorted(p.name for p in (live, foreign, unowned, other))


def test_a_running_prepare_names_itself_and_a_sweep_beside_it_keeps_its_files(work):
    seen = {}

    def converter(source, dest_root, **kwargs):
        holder = Path(source).parent
        seen["owner"] = (holder / OWNER_FILE).read_text().split("@")[0]
        seen["swept"] = dd.sweep_stale_sources(holder.parent)
        seen["kept"] = sorted(p.name for p in Path(source).iterdir())
        return il_apply.convert_to_new_destination(source, dest_root, **kwargs)

    dd.prepare_cho(_cho_zip(work), work / "cho", converter)
    assert (seen["owner"], seen["swept"], len(seen["kept"])) == (str(os.getpid()), [], 20)
    assert _leftovers(work) == []


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_sweep_never_follows_a_link_named_like_a_source_folder(work):
    import socket
    target = _holder(work / "elsewhere", "", f"{_ended_pid()}@{socket.gethostname()}")
    link = work / f"{dd.SOURCE_PREFIX}link0001"
    link.symlink_to(target, target_is_directory=True)
    assert dd.sweep_stale_sources(work) == []
    assert (target / "source" / "t000.tif").exists() and link.is_symlink()
