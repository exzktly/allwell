"""A dataset a converter cut keeps the acquisition's plane numbers all the way through a run (tracker rows P13 and P17).

A Subset cut or an import stride leaves each member holding only some of the acquired planes, and writes which
(``plane_indices`` in the member, ``z_plane_indices_kept`` in the acquisition record). Every flag, every setting the run keys
on and everything it records (the ``z`` block, the field record's focus plane) speaks in the acquisition's 0-based
indices; the member's pages are found through its own plane list, else the acquisition record's, and Review finds the page
the same way when it reads. The fixtures here keep
acquisition planes 3 to 9 of 11 (indices 2 to 8, seven pages), with plane ``k`` holding ``1000 * (k + 1)`` so every wrong
page gives a different number: page 4 is acquisition plane 7, and page 2 is acquisition plane 5.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

import process_microscopy as pm
from pipeline.io import PlaneRequestError, load_2d_reduced
from pipeline.zstack import ZSpec, write_stack
from pipeline.zstack_record import z_block_for_run
from tests._pipeline_plate import run_main, stubbed_segmenter  # noqa: F401 (fixture)
from tests.test_zstack_input_probe import _z_record
from util.acquisition_record import write_record

KEPT = list(range(2, 9))          # acquisition indices 2..8: planes 3 to 9 of 11


def _focus_score(plane) -> float:
    from scipy import ndimage

    p = plane.astype(np.float32)
    return float(ndimage.gaussian_laplace(p, sigma=3.0).var()) / float(p.var()) if p.var() else 0.0


def _cut_member(base: int = 1000, *, kept=KEPT, size: int = 48, says_which: bool = True) -> bytes:
    stack = np.stack([np.full((size, size), base * (k + 1), dtype=np.uint16) for k in kept])
    buf = io.BytesIO()
    write_stack(buf, stack, z_step_um=None, plane_indices=kept if says_which else None)
    return buf.getvalue()


def _cut_plate(tmp_path: Path, *, record: bool = True, members_say_which: bool = True,
               timepoints=("0h",)) -> Path:
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    with zipfile.ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for fov in ("F001", "F002"):
            for channel, base in (("DAPI", 100), ("GFP", 1000)):
                for tp in timepoints:
                    zf.writestr(f"exp_{channel}_C01_{fov}_{tp}.tif", _cut_member(base, says_which=members_say_which))
    if record:
        rec = _z_record(z_planes=11, z_import="kept", z_plane_indices_kept=KEPT)
        rec["tiles"] = [{**rec["tiles"][0], "well": "C01", "field": fov} for fov in ("F001", "F002")]
        write_record(plate, rec)
    return plate


def _measured(monkeypatch) -> list[float]:
    """Patch the quantifier to record the mean of the readout channel it was handed, and return that list."""
    seen: list[float] = []

    def _quantify(**k):
        mask = k["labels"] > 0
        seen.append(float(k["fluor_tophat"][-1][mask].mean()))
        return [{"well": "C01", "fov": Path(k["nuclear_path"]).name.split("_")[3], "timepoint": "0h",
                 "nucleus_id": 1, "area": 100.0, "gfp_mean": seen[-1]}]

    monkeypatch.setattr(pm, "_quantify_image_group", _quantify)
    return seen


def _info(plate: Path) -> dict:
    return json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())


# ── ZSpec ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_plane_is_found_through_the_kept_list_not_by_its_page():
    spec = ZSpec("plane", plane_index=4).with_kept(KEPT)
    assert spec.planes(7) == [4]
    assert spec.pages(7) == [2]                  # acquisition plane 5 sits on page 2; page 4 is plane 7


def test_a_plane_that_was_not_kept_is_refused_with_the_planes_that_were():
    with pytest.raises(ValueError) as err:
        ZSpec("plane", plane_index=0).with_kept(KEPT).planes(7)
    assert str(err.value) == "Plane 1 was not kept in this dataset. It holds planes 3 to 9."
    with pytest.raises(ValueError) as err:
        ZSpec("plane", plane_index=3).with_kept([0, 2, 4, 6, 8]).planes(5)
    assert str(err.value) == "Plane 4 was not kept in this dataset. It holds planes 1, 3, 5, 7, 9."


def test_a_range_counts_its_stride_over_the_kept_planes():
    # Planes 1, 3, 5, 7, 9, 11 are kept; "every 2nd" of the range 1 to 11 is the 1st, 3rd and 5th kept plane.
    spec = ZSpec("max", range_index=(0, 10), step_every=2).with_kept([0, 2, 4, 6, 8, 10])
    assert spec.planes(6) == [0, 4, 8]
    assert spec.pages(6) == [0, 2, 4]


def test_a_range_end_that_was_not_kept_is_refused_not_clipped():
    with pytest.raises(ValueError, match="Plane 2 was not kept in this dataset. It holds planes 3 to 9."):
        ZSpec("max", range_index=(1, 5)).with_kept(KEPT).planes(7)


def test_a_spec_without_a_kept_list_is_unchanged():
    assert ZSpec("max", range_index=(2, 8), step_every=3).planes(11) == [2, 5, 8]
    with pytest.raises(ValueError, match=r"Plane 12 is not in this stack \(11 planes\)\."):
        ZSpec("plane", plane_index=11).planes(11)


def test_a_kept_list_that_does_not_fit_the_member_is_not_guessed_at():
    assert ZSpec("plane", plane_index=1).with_kept(KEPT).planes(11) == [1]      # 11 pages, a 7-plane list: identity


def test_the_run_record_names_acquisition_planes():
    block = z_block_for_run({"z_handling": "mean", "z_range_index": "3:7", "z_step_every": 2},
                            planes_total=7, z_step_um=None, plane_kept=KEPT)
    # Acquisition planes 4, 6, 8 (indices 3, 5, 7), which sit on pages 1, 3, 5 of the seven the member holds.
    assert (block["plane_indices"], block["range_index"], block["planes_total"]) == ([3, 5, 7], [3, 7], 7)
    one = z_block_for_run({"z_handling": "plane", "z_plane_index": 4}, planes_total=7, z_step_um=None, plane_kept=KEPT)
    assert (one["plane_index"], one["plane_indices"]) == (4, [4])
    assert z_block_for_run({}, planes_total=7, z_step_um=None, plane_kept=KEPT)["plane_indices"] == [2]
    uncut = z_block_for_run({"z_handling": "plane", "z_plane_index": 4}, planes_total=7, z_step_um=None)
    assert (uncut["plane_index"], uncut["plane_indices"]) == (4, [4])


# ── the reader ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_best_focus_on_a_cut_member_reports_the_acquisition_plane_of_the_sharp_page():
    from tests.test_zstack_reduce_run import _stack
    stack = _stack(sharp=4, depth=7)                            # page 4 is the sharp one
    buf = io.BytesIO()
    write_stack(buf, stack, z_step_um=None, plane_indices=KEPT)
    frame = load_2d_reduced(io.BytesIO(buf.getvalue()), ZSpec("best_focus"))
    assert frame.plane_index == 6                               # page 4 is acquisition plane 7, index 6
    assert np.array_equal(frame.image, stack[4].astype(np.float32))
    # Acquisition planes 3 to 5 (indices 2 to 4) are pages 0 to 2, and the sharp page 4 is outside them: the best of those.
    ranged = load_2d_reduced(io.BytesIO(buf.getvalue()), ZSpec("best_focus", range_index=(2, 4)))
    expected = max(range(3), key=lambda page: (_focus_score(stack[page]), -page))
    assert ranged.plane_index == KEPT[expected]


def test_a_member_that_records_its_planes_decides_over_the_run_record():
    member = _cut_member()
    frame = load_2d_reduced(io.BytesIO(member), ZSpec("plane", plane_index=4).with_kept(list(range(7))))
    assert (frame.plane_index, float(frame.image[0, 0])) == (4, 5000.0)          # the member says it holds 3 to 9


def test_a_plane_not_held_fails_the_group_naming_the_member_and_the_kept_planes():
    with pytest.raises(PlaneRequestError, match=r"exp_GFP_C01_F001_0h.tif: Plane 1 was not kept in this dataset\. "
                                                r"It holds planes 3 to 9\."):
        load_2d_reduced(io.BytesIO(_cut_member()), ZSpec("plane", plane_index=0), name="exp_GFP_C01_F001_0h.tif")


# ── through main ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_plane_5_of_a_cut_dataset_reads_the_page_holding_original_plane_5(tmp_path, monkeypatch, stubbed_segmenter):
    seen = _measured(monkeypatch)
    plate = _cut_plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=("--z_handling", "plane", "--z_plane_index", "4",
                                               "--no_tophat_fluor")) == 0
    assert seen == [5000.0, 5000.0]          # 1000 x (index 4 + 1): page 2. Page 4 would read 7000, page 0 3000
    z = _info(plate)["z"]
    assert (z["handling"], z["plane_index"], z["plane_indices"], z["planes_total"]) == ("plane", 4, [4], 7)
    # Review's reading of that record: plane 5 of the 11 acquired, on the member's page 2.
    from review.domain.z_view import ZView, chip_text
    numbers = tuple(range(3, 10))
    assert chip_text(ZView.MEASURED, z_block=z, field_record=None, numbers=numbers,
                     source_total=11) == "As measured · plane 5 of 11"


def test_a_range_and_stride_of_a_cut_dataset_are_acquisition_indices(tmp_path, monkeypatch, stubbed_segmenter):
    seen = _measured(monkeypatch)
    plate = _cut_plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=("--z_handling", "mean", "--z_range_index", "3:7",
                                               "--z_step_every", "2", "--no_tophat_fluor")) == 0
    assert seen == [6000.0, 6000.0]          # planes 4, 6, 8 (indices 3, 5, 7): (4000 + 6000 + 8000) / 3
    z = _info(plate)["z"]
    assert (z["range_index"], z["plane_indices"]) == ([3, 7], [3, 5, 7])


def test_asking_for_a_plane_that_was_cut_leaves_an_error_naming_what_was_kept(tmp_path, monkeypatch, stubbed_segmenter):
    plate = _cut_plate(tmp_path)
    run_main(monkeypatch, plate, extra=("--z_handling", "plane", "--z_plane_index", "0"))
    errors = sorted((plate / "out" / "errors").glob("*.txt"))
    assert errors and "Plane 1 was not kept in this dataset. It holds planes 3 to 9." in errors[0].read_text()


def test_the_member_alone_decides_when_the_run_has_no_record(tmp_path, monkeypatch, stubbed_segmenter):
    seen = _measured(monkeypatch)
    plate = _cut_plate(tmp_path, record=False)
    assert run_main(monkeypatch, plate, extra=("--z_handling", "plane", "--z_plane_index", "4",
                                               "--no_tophat_fluor")) == 0
    assert seen == [5000.0, 5000.0]
    assert _info(plate)["z"]["plane_indices"] == [4]       # the members said which planes they hold; there is no record


def test_the_acquisition_record_maps_members_that_do_not_say_which_planes_they_hold(tmp_path, monkeypatch,
                                                                                    stubbed_segmenter):
    seen = _measured(monkeypatch)
    plate = _cut_plate(tmp_path, members_say_which=False)
    assert run_main(monkeypatch, plate, extra=("--z_handling", "plane", "--z_plane_index", "4",
                                               "--no_tophat_fluor")) == 0
    assert seen == [5000.0, 5000.0]


def _differing_plate(tmp_path: Path) -> Path:
    plate = _cut_plate(tmp_path, record=False, timepoints=("0h", "1h"))
    rec = _z_record(z_planes=11, z_import="kept", z_plane_indices_kept=KEPT)
    rec["tiles"] = [{**rec["tiles"][0], "well": "C01", "field": fov} for fov in ("F001", "F002")]
    from util.acquisition_record import new_timepoint

    second = new_timepoint()
    second.update(z_planes=11, z_import="kept", z_plane_indices_kept=[0, 2, 4])
    rec["timepoints"]["1h"] = second
    rec["tiles"] += [{**t, "timepoint": "1h"} for t in rec["tiles"]]
    write_record(plate, rec)
    return plate


@pytest.mark.parametrize("flags", [("--z_handling", "plane", "--z_plane_index", "4"),
                                   ("--z_handling", "max", "--z_range_index", "3:7"),
                                   ("--z_handling", "max", "--z_step_every", "2")])
def test_timepoints_that_keep_different_planes_refuse_a_plane_a_range_and_a_stride(tmp_path, monkeypatch,
                                                                                  stubbed_segmenter, capsys, flags):
    from pipeline.zstack_record import PLANES_DIFFER

    plate = _differing_plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=flags) == 2          # argparse's exit code for a refused option
    assert PLANES_DIFFER in capsys.readouterr().err
    assert not list((plate / "out").glob("*.zip")) and not (plate / "out" / "errors").exists()   # no well was run


def test_timepoints_that_keep_different_planes_still_allow_a_projection_over_every_plane(tmp_path, monkeypatch,
                                                                                         stubbed_segmenter):
    seen = _measured(monkeypatch)
    assert run_main(monkeypatch, _differing_plate(tmp_path), extra=("--z_handling", "max", "--no_tophat_fluor")) == 0
    assert seen == [9000.0] * 4


# ── what Review says of a cut dataset's record ───────────────────────────────────────────────────────────────────────

def _cut_run(tmp_path, monkeypatch, *flags) -> tuple[Path, dict]:
    _measured(monkeypatch)
    plate = _cut_plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=(*flags, "--no_tophat_fluor")) == 0
    return plate, _info(plate)


def test_pipeline_info_and_the_receipt_name_original_planes(tmp_path, monkeypatch, stubbed_segmenter):
    from review.domain.z_view import measured_on_sentence, pipeline_info_z_rows

    plate, info = _cut_run(tmp_path, monkeypatch, "--z_handling", "max", "--z_range_index", "3:7", "--z_step_every", "2")
    rows = dict(pipeline_info_z_rows(info["z"], _record_of(plate)))
    assert "Planes used" not in rows
    assert rows["Measured on"] == "Max projection · planes 4 to 8, every 2nd"
    assert measured_on_sentence(info["z"], _record_of(plate)).endswith("(planes 4, 6, 8 of 11)")
    plate2, info2 = _cut_run(tmp_path / "b", monkeypatch, "--z_handling", "plane", "--z_plane_index", "4")
    rows2 = dict(pipeline_info_z_rows(info2["z"], _record_of(plate2)))
    assert rows2["Measured on"] == "One plane (plane 5)"
    assert measured_on_sentence(info2["z"], _record_of(plate2)) == "Measured on: plane 5 of 11"
    from review.features.home.collect import _measured_on_row

    assert _measured_on_row(info2, {})["value"].endswith("(plane 5)")


def _record_of(plate: Path) -> dict:
    from util.acquisition_record import read_record

    return read_record(plate)


def test_triage_end_plane_wording_uses_original_numbers():
    from review.features.home.triage.collect import _focus_edge_detail

    z = {"handling": "best_focus", "range_index": [3, 7], "step_every": 1}
    rec = {"best_focus_plane_index": 7, "z_planes": 7}            # acquisition plane 8: the range's last
    text = _focus_edge_detail(rec, z, tuple(KEPT), 11)
    assert text.startswith("Best focus on the last plane measured (8 of 11).")
    assert "outside planes 4 to 8" in text


def test_review_finds_the_page_of_a_recorded_acquisition_plane():
    from pipeline.zstack import open_stack
    from review.data.zip_members import ZReadError, _read_requested
    from review.domain.z_view import ZRead

    for member in (_cut_member(), _cut_member(says_which=False)):
        with open_stack(io.BytesIO(member)) as stack:
            recorded = ZRead("plane", 4, acquisition=True, kept=tuple(KEPT))
            assert float(_read_requested(stack, recorded)[0, 0]) == 5000.0         # plane 5 is page 2
            assert float(_read_requested(stack, ZRead("plane", 4))[0, 0]) == 7000.0    # a page the user picked stays a page
            mean = _read_requested(stack, ZRead("mean", planes=(3, 5, 7), acquisition=True, kept=tuple(KEPT)))
            assert float(mean[0, 0]) == 6000.0
            with pytest.raises(ZReadError, match=r"^Plane 1 is not held by this file \(it holds planes 3 to 9\)\."):
                _read_requested(stack, ZRead("plane", 0, acquisition=True, kept=tuple(KEPT)))


# ── the words Review wraps round a cut dataset's record ─────────────────────────────────────────────────────────────

def _cut_block(**kw) -> dict:
    return z_block_for_run(kw, planes_total=7, z_step_um=None, plane_kept=KEPT)


def test_the_tiles_note_of_a_cut_dataset_counts_against_the_planes_acquired():
    from review.domain.z_view import tiles_note

    kept = tuple(KEPT)
    assert tiles_note(_cut_block(z_handling="max"), kept, 11, wells=[]) == "Tiles show the measured image (max of planes 3 to 9 of 11)."
    assert tiles_note(_cut_block(z_handling="plane", z_plane_index=4), kept, 11, wells=[]) == \
        "Tiles show the measured image (plane 5 of 11)."
    assert tiles_note(_cut_block(z_handling="max"), wells=[]) == "Tiles show the measured image (max of planes 3 to 9 of 7)."   # no record: as before


def test_the_gallery_reads_the_tiles_note_through_the_datasets_kept_planes(tmp_path):
    from types import SimpleNamespace

    from review.domain.acquisition_time import read_acquisition_record
    from review.features.image_browser.cell_browser.controller import _tiles_note_line

    write_record(tmp_path, _z_record(z_planes=11, z_import="kept", z_plane_indices_kept=KEPT))
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(
        data_dir=tmp_path, acquisition_record=read_acquisition_record(tmp_path)[0],
        pipeline_info={"z": _cut_block(z_handling="plane", z_plane_index=4)}), review_image=None))
    assert _tiles_note_line(ctx) == "\nTiles show the measured image (plane 5 of 11)."


def test_pipeline_infos_z_planes_row_of_a_cut_dataset_is_pages_of_planes_acquired(tmp_path):
    from review.domain.z_view import measured_on_sentence, pipeline_info_z_rows

    record = _z_record(z_planes=11, z_import="kept", z_plane_indices_kept=KEPT)
    block = _cut_block(z_handling="plane", z_plane_index=4)
    assert dict(pipeline_info_z_rows(block, record))["Z planes"] == "7 of 11"
    assert dict(pipeline_info_z_rows(_cut_block(z_handling="max"), None))["Z planes"] == 7      # no record: the pages
    assert measured_on_sentence(block, record) == "Measured on: plane 5 of 11"


def test_qc_triage_end_plane_rows_read_the_datasets_kept_planes(tmp_path):
    from types import SimpleNamespace

    from review.domain.acquisition_time import read_acquisition_record
    from review.features.home.triage import collect

    write_record(tmp_path, _z_record(z_planes=11, z_import="kept", z_plane_indices_kept=KEPT))
    rec = {"well": "C01", "fov": "F001", "timepoint": "0h", "best_focus_plane_index": 7, "z_planes": 7,
           "best_focus_edge": True}
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(
        data_dir=tmp_path, acquisition_record=read_acquisition_record(tmp_path)[0],
        pipeline_info={"z": _cut_block(z_handling="best_focus", z_range_index="3:7")}), review_image=None))
    import review.data.field_quality_cache as fq

    fq_block = {"wells": {"C01": {"fields": [rec]}}}
    orig = (fq.field_quality_block, fq.untrusted_wells)
    fq.field_quality_block, fq.untrusted_wells = (lambda c: fq_block), (lambda c: [])
    try:
        rows = collect._focus_edge_rows(ctx)
    finally:
        fq.field_quality_block, fq.untrusted_wells = orig
    assert [r.detail for r in rows][0].startswith("Best focus on the last plane measured (8 of 11).")


def test_the_gallery_counts_only_the_wells_with_results_in_the_plane_1_clause(tmp_path):
    from types import SimpleNamespace

    from review.features.image_browser.cell_browser.controller import _tiles_note_line

    block = {**_cut_block(z_handling="max"), "page0_wells": ["A01", "H12"]}
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(
        data_dir=tmp_path, pipeline_info={"z": block}, well_paths={"A01": "x", "B01": "y"}), review_image=None))
    assert _tiles_note_line(ctx).endswith("; 1 well on plane 1 (earlier version).")


def test_source_planes_reads_the_loaded_copy_of_the_record_and_opens_no_file(tmp_path, monkeypatch):
    """The gallery's note and the QC triage rows ask on the GUI thread: the answer is the copy ``begin_load`` holds. The folder
    here holds a record that says something else, and ``open`` is blocked, so a re-read of the folder fails either way."""
    import builtins
    from pathlib import Path
    from types import SimpleNamespace

    from review.data.dataset_dims import source_planes

    write_record(tmp_path, _z_record(z_planes=5, z_import="kept", z_plane_indices_kept=[0, 1]))
    loaded = _z_record(z_planes=11, z_import="kept", z_plane_indices_kept=KEPT)

    def _no(*a, **kw):
        raise AssertionError("source_planes must not read the dataset folder")

    monkeypatch.setattr(builtins, "open", _no)
    monkeypatch.setattr(Path, "open", _no)
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(data_dir=tmp_path, acquisition_record=loaded)))
    assert source_planes(ctx) == (tuple(KEPT), 11)
    ctx.state.dataset.acquisition_record = None
    assert source_planes(ctx) == (None, None)
