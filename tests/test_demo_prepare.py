"""The Cell Tracking Challenge samples (CHO, HeLa, GOWT1) and the BBBC050 mouse embryos become datasets
(``datasets/demo_data/demo_data_compute.py``): small fake archives, the real converter.

A fake challenge archive holds 94 timepoints of each sequence, two more than the 92 the challenge publishes, so "every
timepoint the sample has" differs from "every file in the folder", with a distinct pixel value per sequence, timepoint
and plane, so a swapped field, timepoint or plane order shows.  The fake BBBC050 holds the four
test embryos at the source's eleven frame numbers, each embryo with its own image size, beside a fifth test embryo and
a train embryo that must stay out, and a distinct value per embryo, frame and plane.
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
from datasets.demo_data.catalogue import BBBC050_TERMS, CATALOGUE, CHO_TERMS, entry
from datasets.demo_data.check_compute import NOT_RUN, check_result
from datasets.import_loose import apply as il_apply
from services.input_resolution_service import probe_z_stacks
from util import acquisition_record as ar
from util.public_archives import ARCHIVES
from tests._public_data import scratch_dir

FRAMES, DEPTH, ROWS, COLS = 94, 5, 12, 16
#: The timepoints each challenge sample converts.
KEPT = 92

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
BBBC050_TERMS_TEXT = (
    "The licence of the Broad Bioimage Benchmark Collection's image set BBBC050, quoted:\n"
    '"The images and ground truth are licensed under a Creative Commons Attribution 3.0 Unported License '
    '(Commercial use allowed) by Akira Funahashi."'
)
BBBC050_ATTRIBUTION_TEXT = (
    "Credit: Akira Funahashi. Cite https://doi.org/10.1038/s41540-020-00152-8. The page's recommended citation, "
    'quoted: "We used image set BBBC050 [Tokuoka, Yuta, et al. npj Syst Biol Appl 6, 32 (2020)], available from the '
    'Broad Bioimage Benchmark Collection [Ljosa et al., Nature Methods, 2012]." '
    "Licence: Creative Commons Attribution 3.0 Unported (https://creativecommons.org/licenses/by/3.0/)."
)
CTC_CITE = ("Cite https://doi.org/10.1038/s41592-023-01879-y (and optionally https://doi.org/10.1038/nmeth.4473) and "
            "acknowledge the Cell Tracking Challenge. ")
HELA_ATTRIBUTION_TEXT = CTC_CITE + "Data provider: Mitocheck Consortium (https://doi.org/10.1038/nature08869)."
GOWT1_ATTRIBUTION_TEXT = CTC_CITE + ("Data provider: Dr. E. Bártová. Institute of Biophysics, Academy of Sciences of the "
                                     "Czech Republic, Brno, Czech Republic (https://doi.org/10.1371/journal.pone.0027310).")
CTC_LINKS = ["https://celltrackingchallenge.net/datasets/", "https://doi.org/10.1038/s41592-023-01879-y",
             "https://doi.org/10.1038/nmeth.4473"]
SOURCE_BLOCKS = {
    "hela": {
        "archive_sha256": ARCHIVES["hela"].sha256,
        "url": "https://data.celltrackingchallenge.net/training-datasets/Fluo-N2DL-HeLa.zip",
        "terms": CHO_TERMS_TEXT, "attribution": HELA_ATTRIBUTION_TEXT,
        "links": [*CTC_LINKS, "https://doi.org/10.1038/nature08869"]},
    "gowt1": {
        "archive_sha256": ARCHIVES["gowt1"].sha256,
        "url": "https://data.celltrackingchallenge.net/training-datasets/Fluo-N2DH-GOWT1.zip",
        "terms": CHO_TERMS_TEXT, "attribution": GOWT1_ATTRIBUTION_TEXT,
        "links": [*CTC_LINKS, "https://doi.org/10.1371/journal.pone.0027310"]},
    "cho": {
        "archive_sha256": ARCHIVES["cho"].sha256,
        "url": "https://data.celltrackingchallenge.net/training-datasets/Fluo-N3DH-CHO.zip",
        "terms": CHO_TERMS_TEXT, "attribution": CHO_ATTRIBUTION_TEXT,
        "links": ["https://celltrackingchallenge.net/datasets/", "https://doi.org/10.1038/s41592-023-01879-y",
                  "https://doi.org/10.1038/nmeth.4473"]},
    "bbbc050": {
        "archive_sha256": ARCHIVES["bbbc050"].sha256,
        "url": "https://data.broadinstitute.org/bbbc/BBBC050/Images.zip",
        "terms": BBBC050_TERMS_TEXT, "attribution": BBBC050_ATTRIBUTION_TEXT,
        "links": ["https://bbbc.broadinstitute.org/BBBC050", "https://creativecommons.org/licenses/by/3.0/",
                  "https://doi.org/10.1038/s41540-020-00152-8"]},
}

def _value(seq: int, t: int, k: int) -> int:
    return 10_000 * seq + 10 * t + k


def _ctc_zip(folder: Path, sample: str = "cho", *, frames: int = FRAMES, depth: int = DEPTH) -> Path:
    """A fake of the challenge sample *sample*'s archive: *depth* planes a frame (a 2-D frame when it is 1)."""
    source = dd.CTC_SEQUENCES[sample].folder
    path = folder / ARCHIVES[sample].filename
    with zipfile.ZipFile(path, "w") as zf:
        for seq in (1, 2):
            for t in range(frames):
                planes = [np.full((ROWS, COLS), _value(seq, t, k), np.uint16) for k in range(depth)]
                buffer = io.BytesIO()
                tifffile.imwrite(buffer, np.stack(planes) if depth > 1 else planes[0], photometric="minisblack")
                zf.writestr(f"{source}/0{seq}/t{t:03d}.tif", buffer.getvalue())
        zf.writestr(f"{source}/01_GT/TRA/man_track.txt", "not an image")
    return path


def _cho_zip(folder: Path, *, frames: int = FRAMES, depth: int = DEPTH) -> Path:
    return _ctc_zip(folder, "cho", frames=frames, depth=depth)


def _hela_zip(folder: Path) -> Path:
    return _ctc_zip(folder, "hela", depth=1)


def _gowt1_zip(folder: Path) -> Path:
    return _ctc_zip(folder, "gowt1", depth=1)


#: The test set's frame numbers, spelled out: every 50th frame of a 10-minute series.
BBBC_FRAMES = (1, 51, 101, 151, 201, 251, 301, 351, 401, 451, 501)
BBBC_DEPTH = 3


def _embryo_value(n: int, t: int, k: int) -> int:
    return 10_000 * n + 10 * t + k


def _bbbc_zip(folder: Path, *, frames: tuple = BBBC_FRAMES) -> Path:
    path = folder / "BBBC050-Images.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for part, embryos in (("test", (1, 2, 3, 4, 5)), ("train", (1,))):
            for n in embryos:
                for t in frames:
                    stack = np.stack([np.full((ROWS, COLS + n), _embryo_value(n, t, k) if part == "test" else 7,
                                              np.uint16) for k in range(BBBC_DEPTH)])
                    buffer = io.BytesIO()
                    tifffile.imwrite(buffer, stack, photometric="minisblack")
                    zf.writestr(f"Images/{part}/Images/Emb{n}_t{t:03d}.tif", buffer.getvalue())
    return path


@pytest.fixture
def work() -> Path:
    return scratch_dir("demo-prepare")


def _pages(archive: Path, name: str) -> np.ndarray:
    with zipfile.ZipFile(archive) as zf, tifffile.TiffFile(io.BytesIO(zf.read(name))) as tf:
        return np.stack([page.asarray() for page in tf.pages])


def _leftovers(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if p.name.startswith(".sample-source-"))


def test_cho_becomes_two_fields_of_every_timepoint_with_the_source_planes(work):
    dest = dd.prepare_ctc("cho", _cho_zip(work), work / "cho", il_apply.convert_to_new_destination)
    with zipfile.ZipFile(dest / "in" / "A01.zip") as zf:
        names = sorted(zf.namelist())
    assert names == sorted(f"ctc_nuc_A01_{f}_t{t:03d}.tif" for f in ("f0", "f1") for t in range(KEPT))
    for seq, field in ((1, "f0"), (2, "f1")):
        for t in (0, 9, 10, KEPT - 1):
            pages = _pages(dest / "in" / "A01.zip", f"ctc_nuc_A01_{field}_t{t:03d}.tif")
            assert [int(p[0, 0]) for p in pages] == [_value(seq, t, k) for k in range(DEPTH)]
    assert _leftovers(work) == []


@pytest.mark.parametrize(("sample", "experiment", "um_per_px"), [("hela", "hela", 0.645), ("gowt1", "gowt1", 0.240)])
def test_a_2d_challenge_sample_becomes_two_fields_of_every_frame_with_its_pixel_size(work, sample, experiment, um_per_px):
    build, prepare = SAMPLES[sample]
    dest = prepare(build(work), work / sample, il_apply.convert_to_new_destination)
    with zipfile.ZipFile(dest / "in" / "A01.zip") as zf:
        assert sorted(zf.namelist()) == sorted(f"{experiment}_nuc_A01_{f}_t{t:03d}.tif"
                                               for f in ("f0", "f1") for t in range(KEPT))
    for seq, field in ((1, "f0"), (2, "f1")):
        for t in (0, 10, KEPT - 1):
            pages = _pages(dest / "in" / "A01.zip", f"{experiment}_nuc_A01_{field}_t{t:03d}.tif")
            assert pages.shape == (1, ROWS, COLS) and int(pages[0, 0, 0]) == _value(seq, t, 0)
    record = ar.read_record(dest)
    assert ar.validate_against_archives(dest, record).issues == ()
    assert record["source_files"] == [ARCHIVES[sample].filename]
    assert len(record["tiles"]) == 2 * KEPT and {t["source_file"] for t in record["tiles"]} == {ARCHIVES[sample].filename}
    assert ar.recorded_pixel_size_um(record) == um_per_px
    meta = record["timepoints"][f"t{KEPT - 1:03d}"]
    assert (meta["z_planes"], meta["z_import"], meta["z_step_um"]) == (1, None, None)
    assert _leftovers(work) == []


def test_cho_record_states_the_scale_as_the_app_reads_it(work):
    dest = dd.prepare_ctc("cho", _cho_zip(work), work / "cho", il_apply.convert_to_new_destination)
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
    dest = dd.prepare_ctc("cho", _cho_zip(work, depth=1), work / "cho", il_apply.convert_to_new_destination)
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


#: sample id -> (the fake archive, the prepare step)
SAMPLES = {"cho": (_cho_zip, lambda *a, **k: dd.prepare_ctc("cho", *a, **k)),
           "hela": (_hela_zip, lambda *a, **k: dd.prepare_ctc("hela", *a, **k)),
           "gowt1": (_gowt1_zip, lambda *a, **k: dd.prepare_ctc("gowt1", *a, **k)),
           "bbbc050": (_bbbc_zip, dd.prepare_bbbc050)}


@pytest.mark.parametrize("sample", SAMPLES)
def test_the_answer_key_records_the_source_and_claims_no_answers(work, sample):
    build, prepare = SAMPLES[sample]
    dest = prepare(build(work), work / "d", il_apply.convert_to_new_destination)
    key = json.loads((dest / "demo.json").read_text())
    assert (key["sample"], key["expected"]) == (sample, None)
    assert key["source"] == SOURCE_BLOCKS[sample]
    assert check_result(dest).state == NOT_RUN


def test_the_embryos_become_four_wells_of_every_frame_and_nothing_else(work):
    log: list[str] = []
    dest = dd.prepare_bbbc050(_bbbc_zip(work), work / "mouse", il_apply.convert_to_new_destination, log=log.append)
    assert sorted(p.name for p in (dest / "in").glob("*.zip")) == [f"A0{n}.zip" for n in (1, 2, 3, 4)]
    for n in (1, 2, 3, 4):
        with zipfile.ZipFile(dest / "in" / f"A0{n}.zip") as zf:
            assert sorted(zf.namelist()) == [f"bbbc_nuc_A0{n}_f0_t{t:03d}.tif" for t in BBBC_FRAMES]
        for t in (1, 501):
            pages = _pages(dest / "in" / f"A0{n}.zip", f"bbbc_nuc_A0{n}_f0_t{t:03d}.tif")
            assert [int(p[0, 0]) for p in pages] == [_embryo_value(n, t, k) for k in range(BBBC_DEPTH)]
            assert pages.shape == (BBBC_DEPTH, ROWS, COLS + n)
    assert log and _leftovers(work) == []


def test_the_embryos_record_states_the_test_sets_scale(work):
    dest = dd.prepare_bbbc050(_bbbc_zip(work), work / "mouse", il_apply.convert_to_new_destination)
    record = ar.read_record(dest)
    assert ar.validate_against_archives(dest, record).issues == ()
    assert record["source_files"] == ["BBBC050-Images.zip"]
    assert {tile["source_file"] for tile in record["tiles"]} == {"BBBC050-Images.zip"} and len(record["tiles"]) == 44
    assert ar.recorded_pixel_size_um(record) == 0.8
    assert ar.um_per_plane_index(record) == 2.0            # the train set's 1.75 would be the wrong set's figure
    assert ar.dataset_z(record)["z_step_um"] == 2.0 and ar.dataset_z(record)["z_planes"] == BBBC_DEPTH
    assert sorted(record["timepoints"]) == [f"t{t:03d}" for t in BBBC_FRAMES]
    assert record["timepoints"]["t001"]["tile_size_px"] == {"x": None, "y": ROWS}   # the embryos differ in width
    probe = probe_z_stacks(dest / "in")
    assert (probe.planes, probe.z_step_um, probe.z_import, probe.record_unreadable) == (BBBC_DEPTH, 2.0, "kept", False)


def test_an_archive_short_of_the_last_frame_is_refused_before_converting(work):
    calls = []
    with pytest.raises(dd.PrepareError, match="Emb1_t501"):
        dd.prepare_bbbc050(_bbbc_zip(work, frames=BBBC_FRAMES[:-1]), work / "d", lambda *a, **k: calls.append(a))
    assert calls == [] and not (work / "d").exists()


@pytest.mark.parametrize("where", ["extract", "convert", "after"])
def test_a_cancelled_embryo_preparation_leaves_nothing(work, where):
    state = {"cancel": where == "extract"}
    reached: list = []
    told: list = []      # read after the call: an assert inside the converter would be reworded as a cancel

    def converter(source, dest_root, **kw):
        reached.append(where)
        if where == "convert":
            state["cancel"] = True
            told.append(bool(kw["is_cancelled"] and kw["is_cancelled"]()))
            return il_apply.convert_to_new_destination(source, dest_root, **kw)
        il_apply.convert_to_new_destination(source, dest_root, **{**kw, "is_cancelled": None})
        state["cancel"] = True
        return ""

    with pytest.raises(dd.PrepareCancelled):
        dd.prepare_bbbc050(_bbbc_zip(work), work / "d", converter, cancelled=lambda: state["cancel"])
    assert reached == ([] if where == "extract" else [where])
    assert told == ([True] if where == "convert" else [])
    assert not (work / "d").exists() and _leftovers(work) == []


def test_a_failed_embryo_conversion_leaves_no_dataset_and_a_used_folder_is_refused(work):
    archive = _bbbc_zip(work)

    def broken(source, dest_root, **_kw):
        (Path(dest_root) / "in").mkdir(parents=True)
        (Path(dest_root) / "in" / "A01.zip").write_bytes(b"half")
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        dd.prepare_bbbc050(archive, work / "d", broken)
    assert not (work / "d").exists() and _leftovers(work) == []
    (work / "d").mkdir()
    (work / "d" / "old.txt").write_text("mine")
    with pytest.raises(FileExistsError):
        dd.prepare_bbbc050(archive, work / "d", il_apply.convert_to_new_destination)
    assert [p.name for p in (work / "d").iterdir()] == ["old.txt"]


def test_an_embryo_preparation_sweeps_a_killed_ones_source_folder(work):
    import socket
    dead = _holder(work, "dead0001", f"{_ended_pid()}@{socket.gethostname()}")
    dd.prepare_bbbc050(_bbbc_zip(work), work / "mouse", il_apply.convert_to_new_destination)
    assert not dead.exists() and _leftovers(work) == []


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
        dd.prepare_ctc("cho", _cho_zip(work), dest, broken)
    assert dest.exists() is existing and (not existing or list(dest.iterdir()) == [])
    assert _leftovers(work) == []


def test_a_failure_cleans_up_when_the_dataset_sits_directly_in_the_home_folder(work, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: work))   # the delete layer refuses children of home
    archive = _cho_zip(work)

    def broken(source, dest_root, **_kw):
        (Path(dest_root) / "in").mkdir(parents=True)
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        dd.prepare_ctc("cho", archive, work / "d", broken)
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
        dd.prepare_ctc("cho", _cho_zip(work), work / "d", converter, cancelled=lambda: state["cancel"])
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
        dd.prepare_ctc("cho", _cho_zip(work), dest, il_apply.convert_to_new_destination)
    assert mine.read_text() == "mine"


def test_an_archive_short_of_a_timepoint_is_refused_before_converting(work):
    calls = []
    with pytest.raises(dd.PrepareError, match="t008"):
        dd.prepare_ctc("cho", _cho_zip(work, frames=8), work / "d", lambda *a, **k: calls.append(a))
    assert calls == [] and not (work / "d").exists()


def test_the_catalogue_names_each_sample_once_with_its_terms():
    assert [s.id for s in CATALOGUE] == ["synthetic", "cho", "hela", "gowt1", "bbbc050"]
    synthetic, cho, hela, gowt1, mouse = CATALOGUE
    assert (synthetic.archive, synthetic.terms) == (None, "")
    assert (cho.archive, hela.archive, gowt1.archive, mouse.archive) == ("cho", "hela", "gowt1", "bbbc050")
    assert cho.size_text == "108.6 MB · Cell Tracking Challenge"
    assert hela.size_text == "199.3 MB · Cell Tracking Challenge"
    assert gowt1.size_text == "59.3 MB · Cell Tracking Challenge"
    for ctc_sample, attribution, paper in ((hela, HELA_ATTRIBUTION_TEXT, "https://doi.org/10.1038/nature08869"),
                                           (gowt1, GOWT1_ATTRIBUTION_TEXT, "https://doi.org/10.1371/journal.pone.0027310")):
        assert (ctc_sample.terms, ctc_sample.attribution) == (CHO_TERMS_TEXT, attribution)
        assert (ctc_sample.source_name, ctc_sample.source_url) == ("Cell Tracking Challenge",
                                                                   "https://celltrackingchallenge.net/2d-datasets/")
        assert [url for _label, url in ctc_sample.links] == [*CTC_LINKS, paper]
    assert (hela.title, gowt1.title) == ("HeLa nuclei (2-D, 46 hours)", "Mouse stem cell nuclei (2-D, moving)")
    assert {k: hela.preset["execution_options"][k] for k in ("track", "track_model", "track_interval_min")} == {
        "track": "greedy", "track_model": "general_2d", "track_interval_min": "30"}
    assert {k: gowt1.preset["execution_options"][k] for k in ("track", "track_model", "track_interval_min")} == {
        "track": "greedy", "track_model": "general_2d", "track_interval_min": "5"}
    assert mouse.size_text == "134.1 MB · Broad Bioimage Benchmark Collection"
    assert (cho.terms, cho.attribution) == (CHO_TERMS_TEXT, CHO_ATTRIBUTION_TEXT) and CHO_TERMS is cho.terms
    assert (mouse.terms, mouse.attribution) == (BBBC050_TERMS_TEXT, BBBC050_ATTRIBUTION_TEXT)
    assert BBBC050_TERMS is mouse.terms and mouse.title == "Mouse embryo nuclei (3-D, over time)"
    assert mouse.exercises == ("Four mouse embryos in Z stacks, one per well, at eleven timepoints 500 minutes apart: "
                               "exercises Z stacks and counting nuclei as the embryos grow."
                               " The suggested settings find every nucleus at the early timepoints and about two thirds by the last, with extra objects.")
    assert (mouse.source_name, mouse.source_url) == ("Broad Bioimage Benchmark Collection",
                                                     "https://bbbc.broadinstitute.org/BBBC050")
    assert mouse.links == (("Terms", "https://bbbc.broadinstitute.org/BBBC050"),
                           ("Licence", "https://creativecommons.org/licenses/by/3.0/"),
                           ("Paper", "https://doi.org/10.1038/s41540-020-00152-8"))
    assert mouse.preset["execution_options"]["track"] == ""
    assert [s.expected_objects for s in CATALOGUE] == [(), (("f0", 11), ("f1", 9)), (("f0", 35), ("f1", 123)),
                                                       (("f0", 18), ("f1", 22)), (("f0", 2),)]
    assert entry("cho") is cho
    with pytest.raises(KeyError):
        entry("tubhiswt")


def test_every_tile_names_the_archive_it_came_from(work):
    dest = dd.prepare_ctc("cho", _cho_zip(work), work / "cho", il_apply.convert_to_new_destination)
    tiles = ar.read_record(dest)["tiles"]
    assert len(tiles) == 2 * KEPT and {tile["source_file"] for tile in tiles} == {"Fluo-N3DH-CHO.zip"}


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
        dd.prepare_ctc("cho", _cho_zip(work), work / "d", broken)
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
    dd.prepare_ctc("cho", _cho_zip(work), work / "cho", il_apply.convert_to_new_destination)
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

    dd.prepare_ctc("cho", _cho_zip(work), work / "cho", converter)
    assert (seen["owner"], seen["swept"], len(seen["kept"])) == (str(os.getpid()), [], 2 * KEPT)
    assert _leftovers(work) == []


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_sweep_never_follows_a_link_named_like_a_source_folder(work):
    import socket
    target = _holder(work / "elsewhere", "", f"{_ended_pid()}@{socket.gethostname()}")
    link = work / f"{dd.SOURCE_PREFIX}link0001"
    link.symlink_to(target, target_is_directory=True)
    assert dd.sweep_stale_sources(work) == []
    assert (target / "source" / "t000.tif").exists() and link.is_symlink()
