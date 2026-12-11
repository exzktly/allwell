"""A dataset a converter cut keeps the acquisition's plane numbers all the way through a run (tracker rows P13 and P17).

A Subset cut or an import stride leaves each member holding only some of the acquired planes, and writes which
(``plane_indices`` in the member, ``z_plane_indices_kept`` in the acquisition record). Every flag and every setting the run
keys on speaks in the acquisition's 0-based indices, and the member's pages are found through that list; what the run
records for Review (the ``z`` block, the field record's focus plane) is the member's page, which Review turns back into the
acquisition's number through the same list. The fixtures here keep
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


def _cut_member(base: int = 1000, *, kept=KEPT, size: int = 48, says_which: bool = True) -> bytes:
    stack = np.stack([np.full((size, size), base * (k + 1), dtype=np.uint16) for k in kept])
    buf = io.BytesIO()
    write_stack(buf, stack, z_step_um=None, plane_indices=kept if says_which else None)
    return buf.getvalue()


def _cut_plate(tmp_path: Path, *, record: bool = True, members_say_which: bool = True) -> Path:
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    with zipfile.ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for fov in ("F001", "F002"):
            for channel, base in (("DAPI", 100), ("GFP", 1000)):
                zf.writestr(f"exp_{channel}_C01_{fov}_0h.tif", _cut_member(base, says_which=members_say_which))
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


def test_the_run_record_names_the_pages_that_hold_the_planes_asked_for():
    block = z_block_for_run({"z_handling": "mean", "z_range_index": "3:7", "z_step_every": 2},
                            planes_total=7, z_step_um=None, plane_kept=KEPT)
    # Acquisition planes 4, 6, 8 (indices 3, 5, 7) sit on pages 1, 3, 5 of the seven the member holds.
    assert (block["plane_indices"], block["range_index"], block["planes_total"]) == ([1, 3, 5], [1, 5], 7)
    one = z_block_for_run({"z_handling": "plane", "z_plane_index": 4}, planes_total=7, z_step_um=None, plane_kept=KEPT)
    assert (one["plane_index"], one["plane_indices"]) == (2, [2])
    assert z_block_for_run({}, planes_total=7, z_step_um=None, plane_kept=KEPT)["plane_indices"] == [0]
    uncut = z_block_for_run({"z_handling": "plane", "z_plane_index": 4}, planes_total=7, z_step_um=None)
    assert (uncut["plane_index"], uncut["plane_indices"]) == (4, [4])


# ── the reader ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_best_focus_on_a_cut_member_records_the_acquisition_plane(tmp_path):
    from tests.test_zstack_reduce_run import _stack
    stack = _stack(sharp=4, depth=7)                            # page 4 is the sharp one
    buf = io.BytesIO()
    write_stack(buf, stack, z_step_um=None, plane_indices=KEPT)
    frame = load_2d_reduced(io.BytesIO(buf.getvalue()), ZSpec("best_focus"))
    assert frame.plane_index == 4                               # the page; acquisition plane 7 is index 6
    assert np.array_equal(frame.image, stack[4].astype(np.float32))
    ranged = load_2d_reduced(io.BytesIO(buf.getvalue()), ZSpec("best_focus", range_index=(2, 5)))
    assert ranged.plane_index in (0, 1, 2, 3)                   # pages of acquisition planes 3 to 6: the range


def test_a_member_that_records_its_planes_decides_over_the_run_record():
    member = _cut_member()
    frame = load_2d_reduced(io.BytesIO(member), ZSpec("plane", plane_index=4).with_kept(list(range(7))))
    assert (frame.plane_index, float(frame.image[0, 0])) == (2, 5000.0)          # the member says it holds 3 to 9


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
    assert (z["handling"], z["plane_index"], z["plane_indices"], z["planes_total"]) == ("plane", 2, [2], 7)
    # Review's reading of that record, through the numbers of the planes the member holds: plane 5 of the 11 acquired.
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
    assert (z["range_index"], z["plane_indices"]) == ([1, 5], [1, 3, 5])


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


def test_the_acquisition_record_maps_members_that_do_not_say_which_planes_they_hold(tmp_path, monkeypatch,
                                                                                    stubbed_segmenter):
    seen = _measured(monkeypatch)
    plate = _cut_plate(tmp_path, members_say_which=False)
    assert run_main(monkeypatch, plate, extra=("--z_handling", "plane", "--z_plane_index", "4",
                                               "--no_tophat_fluor")) == 0
    assert seen == [5000.0, 5000.0]
