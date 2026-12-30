"""The tracking step (``pipeline/tracking.py``): reading a well's frames, timepoints and gaps, drift.

Trackastra cannot be imported in any lane here, so nothing in this file links. Archives are built by the test
with ``tifffile`` and ``zipfile`` and carry the mess a real plate carries (a ``.DS_Store``, an AppleDouble
sidecar with an image suffix, a ``__MACOSX/`` member, a directory entry, a second channel, an overlay output).
"""

from __future__ import annotations

import io
import json
import socket
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import tifffile

from pipeline import track_tables as tt
from pipeline import tracking as trk
from tests import _track_real as real_linker

SCHEMA = "experiment:channel:well:fov:timepoint"
SEP = "_"
TOKEN = "DAPI"
SHAPE = (4, 5)


def tif(array: np.ndarray, **kwargs) -> bytes:
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, array, **kwargs)
    return buffer.getvalue()


def zip_of(path, members: list[tuple[str, bytes]]):
    """An archive whose members are written in the order given; a name ending in ``/`` is a directory entry."""
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members:
            archive.writestr(name, data)
    return path


def frame(code: int, dtype=np.uint16, shape=SHAPE) -> np.ndarray:
    """A frame whose top-left pixel says which frame it is; every other pixel is the code plus its offset."""
    return (np.arange(shape[0] * shape[1], dtype=np.int64).reshape(shape) + code).astype(dtype)


def raw_name(fov: str, timepoint: str, channel: str = TOKEN, prefix: str = "") -> str:
    return f"{prefix}exp_{channel}_A01_{fov}_{timepoint}.tif"


def label_name(fov: str, timepoint: str) -> str:
    return f"exp_{TOKEN}_A01_{fov}_{timepoint}_labels.tif"


def junk_inputs() -> list[tuple[str, bytes]]:
    """What a real input archive holds beside the nuclear images, each with an image suffix where it can."""
    return [
        (".DS_Store", b"\x00\x01"),
        (f"._{raw_name('1', 'T2')}", b"not a tiff"),
        (f"__MACOSX/{raw_name('1', 'T2')}", b"not a tiff"),
        ("A01/", b""),
        (raw_name("1", "T2", channel="GFP"), tif(frame(5000))),
        (raw_name("1", "T10", channel="GFP"), tif(frame(5100))),
        (raw_name("2", "T2", channel="GFP"), tif(frame(5200))),
        (raw_name("2", "T10", channel="GFP"), tif(frame(5300))),
    ]


def build_well(tmp_path, *, subfolder: str = "", image_dtypes: dict | None = None):
    """Two fields over the timepoints ``T2`` and ``T10``, members written in the reverse of their order."""
    image_dtypes = image_dtypes or {}
    codes = {("1", "T2"): 100, ("1", "T10"): 200, ("2", "T2"): 300, ("2", "T10"): 400}
    raw_members = junk_inputs()
    label_members: list[tuple[str, bytes]] = [(f"exp_{TOKEN}_A01_1_T2_overlay.tif", tif(frame(9)))]
    for (fov, tp), code in reversed(list(codes.items())):
        dtype = image_dtypes.get((fov, tp), np.uint16)
        raw_members.append((raw_name(fov, tp, prefix=subfolder), tif(frame(code + 1000, dtype))))
        label_members.append((label_name(fov, tp), tif(frame(code, np.uint16))))
    in_zip = zip_of(tmp_path / "A01.zip", raw_members)
    out_zip = zip_of(tmp_path / "A01_out.zip", label_members)
    return in_zip, out_zip


def frames_of(in_zip, out_zip) -> trk.WellFrames:
    return trk.list_well_frames(in_zip, out_zip, schema=SCHEMA, sep=SEP, nuclear_token=TOKEN)


# ---------------------------------------------------------------------------------------------------------------
# B1: reading
# ---------------------------------------------------------------------------------------------------------------


def test_two_fields_interleaved_read_in_timepoint_order(tmp_path):
    in_zip, out_zip = build_well(tmp_path)
    frames = frames_of(in_zip, out_zip)
    assert frames.timepoints == ("T2", "T10")
    assert sorted(frames.labels) == ["1", "2"]
    assert sorted(frames.raw) == [raw_name(f, t) for f in ("1", "2") for t in ("T10", "T2")]

    one = trk.read_field_stacks(in_zip, out_zip, frames, "1")
    two = trk.read_field_stacks(in_zip, out_zip, frames, "2")
    assert one.timepoints == ("T2", "T10") and two.timepoints == ("T2", "T10")
    assert one.shape_px == SHAPE
    assert one.labels.dtype == np.int32 and one.labels.shape == (2, *SHAPE)
    assert one.images.dtype == np.uint16
    # The first pixel of frame ``code`` is ``code``, and the image's is ``code + 1000``: field 1 is 100 then 200.
    assert one.labels[:, 0, 0].tolist() == [100, 200]
    assert one.images[:, 0, 0].tolist() == [1100, 1200]
    assert two.labels[:, 0, 0].tolist() == [300, 400]
    assert two.images[:, 0, 0].tolist() == [1300, 1400]
    # A whole frame, not only its corner.
    assert np.array_equal(one.labels[1], frame(200).astype(np.int32))
    assert np.array_equal(two.images[0], frame(1300))


def test_the_raw_frame_is_found_by_the_label_s_own_name(tmp_path):
    in_zip, out_zip = build_well(tmp_path, subfolder="A01/plate/")
    frames = frames_of(in_zip, out_zip)
    assert frames.raw[raw_name("1", "T2")] == "A01/plate/" + raw_name("1", "T2")
    stacks = trk.read_field_stacks(in_zip, out_zip, frames, "1")
    assert stacks.images[:, 0, 0].tolist() == [1100, 1200]


def test_a_missing_raw_frame_skips_the_field_and_names_the_file(tmp_path):
    in_zip, out_zip = build_well(tmp_path)
    # The same input archive without field 2's second timepoint.
    with zipfile.ZipFile(in_zip) as src:
        kept = [(i.filename, src.read(i.filename)) for i in src.infolist() if i.filename != raw_name("2", "T10")]
    short = zip_of(tmp_path / "short.zip", kept)
    frames = frames_of(short, out_zip)
    with pytest.raises(trk.FieldSkipped) as err:
        trk.read_field_stacks(short, out_zip, frames, "2")
    assert str(err.value) == (
        f"no raw image {raw_name('2', 'T10')} in short.zip for {label_name('2', 'T10')}"
    )
    # The other field is untouched by it.
    assert trk.read_field_stacks(short, out_zip, frames, "1").labels[:, 0, 0].tolist() == [100, 200]


def test_frames_of_two_shapes_skip_the_field(tmp_path):
    in_zip, out_zip = build_well(tmp_path)
    with zipfile.ZipFile(out_zip) as src:
        members = [(i.filename, src.read(i.filename)) for i in src.infolist()]
    members = [(n, tif(frame(1, shape=(6, 5))) if n == label_name("1", "T10") else d) for n, d in members]
    odd = zip_of(tmp_path / "odd_out.zip", members)
    frames = frames_of(in_zip, odd)
    with pytest.raises(trk.FieldSkipped) as err:
        trk.read_field_stacks(in_zip, odd, frames, "1")
    assert str(err.value) == f"{label_name('1', 'T10')} is (6, 5), the field's other frames are (4, 5)"

    # A raw frame of another shape than its labels is refused the same way, naming the raw member.
    with zipfile.ZipFile(in_zip) as src:
        members = [(i.filename, src.read(i.filename)) for i in src.infolist()]
    members = [(n, tif(frame(1, shape=(4, 6))) if n == raw_name("2", "T10") else d) for n, d in members]
    odd_in = zip_of(tmp_path / "odd_in.zip", members)
    with pytest.raises(trk.FieldSkipped) as err:
        trk.read_field_stacks(odd_in, out_zip, frames_of(odd_in, out_zip), "2")
    assert str(err.value) == f"{raw_name('2', 'T10')} is (4, 6), the field's other frames are (4, 5)"


def test_a_frame_that_is_not_two_dimensional_skips_the_field(tmp_path):
    in_zip, out_zip = build_well(tmp_path)
    with zipfile.ZipFile(out_zip) as src:
        members = [(i.filename, src.read(i.filename)) for i in src.infolist()]
    stack = np.stack([frame(1), frame(2)])
    members = [(n, tif(stack) if n == label_name("2", "T2") else d) for n, d in members]
    cube = zip_of(tmp_path / "cube_out.zip", members)
    with pytest.raises(trk.FieldSkipped) as err:
        trk.read_field_stacks(in_zip, cube, frames_of(in_zip, cube), "2")
    assert str(err.value) == f"{label_name('2', 'T2')} is not a 2-D image"


def test_a_field_with_no_label_images_is_named_in_the_refusal(tmp_path):
    in_zip, out_zip = build_well(tmp_path)
    with pytest.raises(trk.FieldSkipped) as err:
        trk.read_field_stacks(in_zip, out_zip, frames_of(in_zip, out_zip), "7")
    assert str(err.value) == "no label images for field '7' in A01_out.zip"


def test_images_of_one_dtype_keep_it_and_of_two_become_float32(tmp_path):
    mixed = {("1", "T10"): np.uint8}
    in_zip, out_zip = build_well(tmp_path, image_dtypes=mixed)
    frames = frames_of(in_zip, out_zip)
    same = trk.read_field_stacks(in_zip, out_zip, frames, "2")
    assert same.images.dtype == np.uint16
    different = trk.read_field_stacks(in_zip, out_zip, frames, "1")
    assert different.images.dtype == np.float32
    # frame(1200) as uint8 wraps; the float stack holds the wrapped value, not the original one.
    assert different.images[0, 0, 0] == 1100.0
    assert different.images[1, 0, 0] == float(frame(1200, np.uint8)[0, 0])


def test_a_stack_over_the_limit_is_refused_with_both_sizes(tmp_path, monkeypatch):
    shape = (3000, 3000)
    members_in = [(raw_name("1", t), tif(frame(1, shape=shape), compression="zlib")) for t in ("T1", "T2")]
    members_out = [(label_name("1", t), tif(frame(1, shape=shape), compression="zlib")) for t in ("T1", "T2")]
    in_zip = zip_of(tmp_path / "big.zip", members_in)
    out_zip = zip_of(tmp_path / "big_out.zip", members_out)
    frames = frames_of(in_zip, out_zip)
    assert trk.field_memory_bytes(2, shape, 2) == 360_000_000
    # Nothing is decoded before the refusal.
    monkeypatch.setattr(tifffile, "imread", lambda *a, **k: pytest.fail("a pixel was read before the refusal"))
    with pytest.raises(trk.FieldSkipped) as err:
        trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=100_000_000)
    assert str(err.value) == (
        "the field's stacks need 343 MB and the limit here is 95 MB (ALLWELL_TRACK_MAX_STACK_GB)"
    )
    # One byte over and the limit itself both decide: a limit equal to the need reads the field.
    monkeypatch.undo()
    stacks = trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=360_000_000)
    assert stacks.labels.shape == (2, 3000, 3000)


def test_the_memory_a_field_needs_counts_both_stacks_and_what_track_adds():
    # raw and corrected label (4 B) and image stacks, plus Trackastra's zeros_like(masks) (4 B) and float32 copy
    # of the images (4 B), per pixel per frame
    assert trk.field_memory_bytes(2, SHAPE, 2) == 2 * 20 * (2 * (4 + 2) + 4 + 4) == 800
    assert trk.field_memory_bytes(3, (10, 10), 4) == 3 * 100 * (2 * (4 + 4) + 8) == 7200
    assert trk.field_memory_bytes(1, (1, 1), 1) == 2 * 5 + 8


def test_the_limit_is_the_smaller_of_the_setting_and_half_the_memory(monkeypatch):
    from pipeline import nanowell_parallel

    monkeypatch.delenv("ALLWELL_TRACK_MAX_STACK_GB", raising=False)
    monkeypatch.setattr(nanowell_parallel, "memory_available", lambda: 4 * 2**30)
    assert trk.stack_limit_bytes() == 2 * 2**30
    monkeypatch.setattr(nanowell_parallel, "memory_available", lambda: None)
    monkeypatch.setitem(sys.modules, "psutil", None)  # a machine may have psutil, which would answer instead
    assert trk.stack_limit_bytes() == 8 * 2**30
    monkeypatch.setenv("ALLWELL_TRACK_MAX_STACK_GB", "1.5")
    assert trk.stack_limit_bytes() == int(1.5 * 2**30)
    monkeypatch.setattr(nanowell_parallel, "memory_available", lambda: 2**40)
    assert trk.stack_limit_bytes() == int(1.5 * 2**30)
    monkeypatch.setenv("ALLWELL_TRACK_MAX_STACK_GB", "lots")
    with pytest.raises(ValueError, match="ALLWELL_TRACK_MAX_STACK_GB.*'lots'"):
        trk.stack_limit_bytes()


def test_the_moved_helpers_answer_as_before():
    import process_microscopy as pm
    from util import schema as sch

    assert pm._is_nuclear_filename is sch.is_nuclear_filename
    assert pm._grouping_channel_idx is sch.channel_slot
    fields = sch.parse_schema(SCHEMA)
    slot = sch.channel_slot(fields)
    assert slot == 1
    assert sch.channel_slot(sch.parse_schema("well:fov:timepoint")) is None
    # Called positionally, as find_image_groups_in_zip calls it.
    assert pm._is_nuclear_filename("exp_DAPI_A01_1_T1.tif", "exp_DAPI_A01_1_T1", "DAPI", slot, "_") is True
    assert pm._is_nuclear_filename("exp_GFP_A01_1_T1.tif", "exp_GFP_A01_1_T1", "DAPI", slot, "_") is False
    # The token appears in the name but not in the channel slot: the schema decides, not the substring.
    assert pm._is_nuclear_filename("DAPI_GFP_A01_1_T1.tif", "DAPI_GFP_A01_1_T1", "DAPI", slot, "_") is False
    # No channel slot: the substring fallback.
    assert pm._is_nuclear_filename("x_DAPI_1.tif", "x_DAPI_1", "DAPI", None, "_") is True
    assert pm._is_nuclear_filename("x_GFP_1.tif", "x_GFP_1", "DAPI", None, "_") is False


def gap_well(tmp_path):
    """Field 1 has labels for T1 to T3, field 2 for T2 to T4; raw images exist for those and for T5 in both."""
    labelled = {"1": ("T1", "T2", "T3"), "2": ("T2", "T3", "T4")}
    raw = [(raw_name(f, t), tif(frame(1))) for f, tps in labelled.items() for t in (*tps, "T5")]
    in_zip = zip_of(tmp_path / "A01.zip", raw + junk_inputs())
    out_zip = zip_of(
        tmp_path / "A01_out.zip", [(label_name(f, t), tif(frame(1))) for f, tps in labelled.items() for t in tps]
    )
    return in_zip, out_zip


def test_the_well_s_timepoints_are_the_union_of_raw_and_labels(tmp_path):
    in_zip, out_zip = gap_well(tmp_path)
    # T10 appears only on the second channel's images and is no timepoint of this well; T5 only on raw images.
    assert trk.well_timepoints(in_zip, out_zip, schema=SCHEMA, sep=SEP, nuclear_token=TOKEN) == [
        "T1", "T2", "T3", "T4", "T5",
    ]
    assert frames_of(in_zip, out_zip).timepoints == ("T1", "T2", "T3", "T4", "T5")
    # The schema may arrive already parsed, as the pipeline threads it.
    assert trk.well_timepoints(
        in_zip, out_zip, schema=SCHEMA.split(":"), sep=SEP, nuclear_token=TOKEN
    ) == ["T1", "T2", "T3", "T4", "T5"]


# ---------------------------------------------------------------------------------------------------------------
# B4: gaps
# ---------------------------------------------------------------------------------------------------------------


def test_a_timepoint_that_failed_in_every_field_is_still_a_gap(tmp_path):
    in_zip, out_zip = gap_well(tmp_path)
    frames = frames_of(in_zip, out_zip)
    one = [f.timepoint for f in frames.labels["1"]]
    two = [f.timepoint for f in frames.labels["2"]]
    assert one == ["T1", "T2", "T3"] and two == ["T2", "T3", "T4"]
    # T5 has raw images in both fields and a label image in neither: it is a gap in each, and T4 in field 1.
    assert trk.field_gaps(one, frames.timepoints) == ["T4", "T5"]
    assert trk.field_gaps(two, frames.timepoints) == ["T1", "T5"]
    # Nothing missing: no gaps.
    assert trk.field_gaps(["T1", "T2"], ["T1", "T2"]) == []


def test_runs_are_cut_at_every_missing_timepoint():
    well = ["T1", "T2", "T3", "T4", "T5", "T6"]
    assert trk.split_at_gaps(["T1", "T2", "T3", "T5", "T6"], well) == [["T1", "T2", "T3"], ["T5", "T6"]]
    # Two holes, a run of one between them, and a field given out of order: the well's order decides.
    assert trk.split_at_gaps(["T6", "T4", "T1", "T2"], well) == [["T1", "T2"], ["T4"], ["T6"]]
    assert trk.split_at_gaps(well, well) == [well]
    assert trk.split_at_gaps([], well) == []
    # Consecutive in the field is not consecutive in the well when the well has a timepoint between them.
    assert trk.split_at_gaps(["T2", "T10"], ["T2", "T3", "T10"]) == [["T2"], ["T10"]]


def test_a_timepoint_the_well_does_not_list_is_named():
    with pytest.raises(ValueError, match="'T9'"):
        trk.split_at_gaps(["T1", "T9"], ["T1", "T2"])


# ---------------------------------------------------------------------------------------------------------------
# B2: drift
# ---------------------------------------------------------------------------------------------------------------

FIELD = (320, 320)
TOLERANCE_PX = 0.5


def paint_discs(centres: np.ndarray, shape=FIELD, radius: int = 7) -> np.ndarray:
    """A label image with one disc per centre (float centres, so a disc moves by a fraction of a pixel)."""
    rr, cc = np.ogrid[: shape[0], : shape[1]]
    out = np.zeros(shape, dtype=np.int32)
    for number, (r, c) in enumerate(centres, start=1):
        out[(rr - r) ** 2 + (cc - c) ** 2 <= radius**2] = number
    return out


def disc_centres(seed: int = 7, n: int = 40) -> np.ndarray:
    """``n`` cell centres on a jittered grid, 44 px apart and at least 24 px from every edge."""
    rng = np.random.default_rng(seed)
    grid = [(60 + 44 * r, 60 + 44 * c) for r in range(6) for c in range(6)]
    picked = rng.choice(len(grid), size=n - 4, replace=False).tolist()
    base = np.array([grid[i] for i in picked] + [(30 + 44 * k, 30) for k in range(4)], dtype=np.float64)
    return base + rng.integers(-6, 7, size=base.shape)


BASE = disc_centres()


def static_cells(moves: np.ndarray, shape=FIELD, centres: np.ndarray = BASE) -> tuple[np.ndarray, np.ndarray]:
    """A stack of cells that do not move, seen by a camera that does, and the drift that registers it.

    ``moves[t]`` is how far the camera moved the whole picture at frame t, so every disc is painted at its
    centre plus ``moves[t]``; the cumulative drift that registers frame t onto frame 0 is ``-moves[t]``. A NaN
    row paints nothing at all (an empty frame, whose true drift is not defined and is returned as 0).
    """
    moves = np.asarray(moves, dtype=np.float64)
    frames = [
        np.zeros(shape, np.int32) if np.isnan(move).any() else paint_discs(centres + move, shape) for move in moves
    ]
    return np.stack(frames), -np.nan_to_num(moves)


def ramp(per_frame: float, frames: int, direction=(1.0, 0.0)) -> np.ndarray:
    return np.array([[per_frame * t * direction[0], per_frame * t * direction[1]] for t in range(frames)])


def worst_error(drift: np.ndarray, truth: np.ndarray, frames=None) -> float:
    frames = range(len(truth)) if frames is None else frames
    return float(max(np.abs(drift[t] - truth[t]).max() for t in frames))


def check_recovered(moves: np.ndarray, *, tolerance: float = TOLERANCE_PX) -> tuple[np.ndarray, list[int]]:
    stack, truth = static_cells(moves)
    drift, missing = trk.estimate_drift(stack)
    assert drift.shape == truth.shape and drift.dtype == np.float64
    worst = worst_error(drift, truth)
    assert worst <= tolerance, f"worst error {worst:.3f} px over {len(truth)} frames, limit {tolerance}"
    return drift, missing


def test_a_drift_of_a_fifth_of_a_pixel_a_frame_is_followed_for_forty_frames():
    # A step of under half a pixel rounds to zero, so a frame-by-frame estimator sees nothing: 0.2 x 39 = 7.8 px.
    drift, missing = check_recovered(ramp(0.2, 40))
    assert missing == []
    assert drift[39, 0] < -7.0 and drift[0].tolist() == [0.0, 0.0]


def test_a_drift_of_six_tenths_of_a_pixel_a_frame_is_followed():
    check_recovered(ramp(0.6, 40))


def test_a_diagonal_drift_is_followed_on_both_axes():
    stack, truth = static_cells(ramp(0.35, 40, direction=(0.6, 0.8)))
    drift, missing = trk.estimate_drift(stack)
    assert missing == []
    # Rows move 0.21 and columns 0.28 px a frame; the sign says which way to move the frame to register it.
    assert drift[39, 0] == pytest.approx(-0.21 * 39, abs=0.5) and drift[39, 1] == pytest.approx(-0.28 * 39, abs=0.5)
    # Sub-pixel accuracy, not only "within half a pixel": at whole-pixel upsampling the same fixture is 0.41 px off
    # and its steps 0.145 px RMS off; at the documented upsampling it is 0.17 and 0.08.
    assert worst_error(drift, truth) <= 0.25
    step_error = np.diff(drift, axis=0) - np.diff(truth, axis=0)
    assert float(np.sqrt((step_error**2).mean())) <= 0.11


def test_a_drift_of_a_few_hundredths_of_a_pixel_a_frame_is_followed_by_the_long_lags():
    # 0.03 px a frame for 80 frames is 2.4 px, which a chain of lags up to 8 loses 0.7 px of; lags to 32 hold 0.2.
    centres = np.array(
        [[30., 30], [30, 80], [30, 130], [80, 30], [80, 80], [80, 130], [130, 30], [130, 80], [130, 130],
         [55, 55], [105, 105], [55, 105]]
    ) + np.random.default_rng(1).integers(-5, 6, (12, 2))
    stack, truth = static_cells(ramp(0.03, 80, direction=(0.6, 0.8)), shape=(160, 160), centres=centres)
    drift, missing = trk.estimate_drift(stack)
    assert missing == []
    assert worst_error(drift, truth) <= TOLERANCE_PX


def test_a_twenty_pixel_jump_does_not_disturb_the_frames_around_it():
    moves = ramp(0.2, 30, direction=(1.0, 0.5))
    moves[15:, 0] += 20.0
    check_recovered(moves)


def test_a_few_frames_of_mostly_other_cells_are_reported_and_do_not_drag_the_frames_around_them():
    # Frames 10 to 12 keep 6 of the 40 cells and hold 30 others at random places, so every lag that touches them
    # is a bad measurement. They are reported, and without the reweighting passes plain least squares is still off
    # by 12 to 26 px on the frames around them on these seeds.
    for seed in (0, 1):
        rng = np.random.default_rng(seed)
        moves = ramp(0.3, 24)
        frames = []
        for t, move in enumerate(moves):
            centres = BASE
            if t in (10, 11, 12):
                centres = np.concatenate([BASE[rng.choice(40, 6, replace=False)], rng.uniform(30, 290, (30, 2))])
            frames.append(paint_discs(centres + move))
        drift, missing = trk.estimate_drift(np.stack(frames))
        others = [t for t in range(24) if t not in (10, 11, 12)]
        worst = worst_error(drift, -moves, others)
        assert worst <= TOLERANCE_PX, f"seed {seed}: worst error {worst:.3f} px"
        assert missing == [10, 11, 12]
        assert drift[10:13].tolist() == [drift[9].tolist()] * 3


def test_a_replaced_frame_is_reported_and_carries_the_previous_drift():
    # One frame is swapped for a field of 40 unrelated cells. Its measurements all agree with one another (its
    # neighbours are copies of one another), so a fit cannot see it: it used to come back 148 px wrong, unlisted.
    stack, truth = static_cells(ramp(0.3, 20))
    stack[10] = paint_discs(np.random.default_rng(100).uniform(25, 295, (40, 2)))
    drift, missing = trk.estimate_drift(stack)
    assert missing == [10]
    assert drift[10].tolist() == drift[9].tolist()
    assert worst_error(drift, truth, [t for t in range(20) if t != 10]) <= TOLERANCE_PX


def test_an_empty_frame_in_the_middle_is_reported_and_the_lags_span_it():
    moves = ramp(0.3, 20)
    moves[8] = np.nan
    stack, truth = static_cells(moves)
    drift, missing = trk.estimate_drift(stack)
    assert missing == [8]
    assert drift[8].tolist() == drift[7].tolist()
    assert worst_error(drift, truth, [t for t in range(20) if t != 8]) <= TOLERANCE_PX


def test_a_field_that_starts_empty_has_its_first_cell_frame_as_the_origin():
    moves = np.concatenate([np.full((3, 2), np.nan), ramp(0.3, 12)])
    stack, truth = static_cells(moves)
    drift, missing = trk.estimate_drift(stack)
    assert missing == [0, 1, 2]
    assert drift[:3].tolist() == [[0.0, 0.0]] * 3
    assert drift[3].tolist() == [0.0, 0.0]
    cell_frames = range(3, 15)
    assert worst_error(drift, truth, cell_frames) <= TOLERANCE_PX


def test_the_documented_sign_and_independent_jitter_are_recovered_within_a_pixel():
    shifts = [(0, 0), (3, -5), (-7, 2), (12, 9)]
    worst_overall = 0.0
    for seed in range(10):
        rng = np.random.default_rng(seed)
        frames = [
            paint_discs(BASE + np.array(shift) + (rng.integers(-2, 3, BASE.shape) if i else 0))
            for i, shift in enumerate(shifts)
        ]
        drift, missing = trk.estimate_drift(np.stack(frames))
        truth = -np.array(shifts, dtype=np.float64)
        worst = worst_error(drift, truth)
        assert missing == []
        assert worst <= 1.0, f"seed {seed}: worst error {worst:.3f} px, drift {drift.tolist()}"
        worst_overall = max(worst_overall, worst)
    assert worst_overall > 0.0  # the jitter is real: the estimate is not exact, and the tolerance is the claim


def test_one_cell_frame_is_the_origin_and_two_are_measured_by_one_lag():
    one = paint_discs(BASE)
    drift, missing = trk.estimate_drift(one[None])
    assert drift.tolist() == [[0.0, 0.0]] and missing == []
    # A single frame that holds a cell among empty ones: the others carry it and are listed.
    drift, missing = trk.estimate_drift(np.stack([np.zeros_like(one), one, np.zeros_like(one)]))
    assert drift.tolist() == [[0.0, 0.0]] * 3 and missing == [0, 2]
    # Two cell frames: only lag 1 exists. The cells moved by (+1.5, -2.0), so the drift is (-1.5, +2.0).
    drift, missing = trk.estimate_drift(np.stack([one, paint_discs(BASE + np.array([1.5, -2.0]))]))
    assert missing == []
    assert drift[0].tolist() == [0.0, 0.0]
    assert drift[1] == pytest.approx([-1.5, 2.0], abs=TOLERANCE_PX)
    # No cell anywhere: nothing is estimated, every frame is listed.
    drift, missing = trk.estimate_drift(np.zeros((3, 8, 8), np.int32))
    assert drift.tolist() == [[0.0, 0.0]] * 3 and missing == [0, 1, 2]


def test_the_drift_is_stored_to_three_decimals_and_not_as_whole_pixels():
    drift, _ = trk.estimate_drift(static_cells(ramp(0.2, 12))[0])
    assert np.array_equal(drift, np.round(drift, 3))
    assert not np.array_equal(drift, np.rint(drift))


def test_no_more_than_thirty_three_frames_transforms_are_held_at_once(monkeypatch):
    import weakref

    live: list[weakref.ref] = []
    peak = [0]
    real = trk._frame_transform

    def spy(mask):
        out = real(mask)
        live.append(weakref.ref(out))
        peak[0] = max(peak[0], sum(1 for ref in live if ref() is not None))
        return out

    monkeypatch.setattr(trk, "_frame_transform", spy)
    small = (96, 96)
    centres = np.array([[20.0, 20.0], [20.0, 70.0], [70.0, 20.0], [70.0, 70.0], [48.0, 48.0]])
    stack, truth = static_cells(ramp(0.2, 60), shape=small, centres=centres)
    drift, _ = trk.estimate_drift(stack)
    assert len(live) == 60  # one transform per frame, never one per lag
    assert peak[0] == 33
    assert worst_error(drift, truth) <= TOLERANCE_PX


def dense_solve(pairs, shifts, n, passes=3, full_weight=1.0):
    """The reweighted least squares as a dense matrix, one lstsq a pass: the oracle for the banded solve."""
    design = np.zeros((len(pairs), n - 1))
    for row, (later, earlier) in enumerate(pairs):
        design[row, later - 1] += 1.0
        if earlier > 0:
            design[row, earlier - 1] -= 1.0
    solution = np.linalg.lstsq(design, shifts, rcond=None)[0]
    for _ in range(passes):
        residual = np.linalg.norm(design @ solution - shifts, axis=1)
        weight = np.where(residual > full_weight, 1.0 / np.maximum(residual, 1e-9), 1.0)
        solution = np.linalg.lstsq(design * weight[:, None], shifts * weight[:, None], rcond=None)[0]
    return solution


def synthetic_measurements(n, seed=0, noise=0.1, outliers=True):
    rng = np.random.default_rng(seed)
    truth = np.cumsum(rng.normal(0, 0.3, (n, 2)), axis=0)
    truth -= truth[0]
    pairs = [(k, k - lag) for k in range(n) for lag in trk.DRIFT_LAGS if k - lag >= 0]
    shifts = np.array([truth[a] - truth[b] for a, b in pairs]) + rng.normal(0, noise, (len(pairs), 2))
    if outliers:
        shifts[::97] += 15.0
    return pairs, shifts, truth


def test_the_banded_solve_matches_the_dense_least_squares_on_noisy_outlier_ridden_measurements():
    pairs, shifts, _ = synthetic_measurements(70)
    banded = trk._solve_drift(pairs, shifts, 70)
    assert banded.shape == (69, 2)
    assert np.abs(banded - dense_solve(pairs, shifts, 70)).max() <= 1e-9


def test_the_banded_solve_matches_the_dense_one_on_the_measurements_of_a_real_stack(monkeypatch):
    seen = []
    real = trk._solve_drift

    def spy(pairs, shifts, n):
        seen.append((list(pairs), np.array(shifts), n))
        return real(pairs, shifts, n)

    monkeypatch.setattr(trk, "_solve_drift", spy)
    trk.estimate_drift(static_cells(ramp(0.2, 14))[0])
    (pairs, shifts, n), = seen
    assert n == 14 and len(pairs) == sum(1 for k in range(14) for lag in trk.DRIFT_LAGS if k - lag >= 0)
    assert np.abs(real(pairs, shifts, n) - dense_solve(pairs, shifts, n)).max() <= 1e-9


def test_two_thousand_frames_are_solved_in_a_bounded_time():
    import time

    pairs, shifts, truth = synthetic_measurements(2000)
    started = time.perf_counter()
    solution = trk._solve_drift(pairs, shifts, 2000)
    elapsed = time.perf_counter() - started
    # The dense solve took 43 to 70 s and 420 MB here; the banded one is a fraction of a second.
    assert elapsed < 10.0, f"{elapsed:.1f} s"
    assert np.abs(solution - truth[1:]).max() <= 1.0


def test_a_measurement_a_few_pixels_off_is_down_weighted_from_one_pixel_on():
    # Lag-1 measurements for frames 10 to 20 are 4.2 px off, and every third measurement elsewhere: with full
    # weight up to 5 px (instead of 1) they pull the solution 0.34 px and 3.2 px off the truth.
    n = 60
    truth = np.cumsum(np.full((n, 2), 0.3), axis=0) - 0.3
    pairs = [(k, k - lag) for k in range(n) for lag in trk.DRIFT_LAGS if k - lag >= 0]
    exact = np.array([truth[a] - truth[b] for a, b in pairs])
    biased = exact.copy()
    for i, (later, earlier) in enumerate(pairs):
        if later - earlier == 1 and 10 <= later <= 20:
            biased[i] += (3.0, -3.0)
    assert np.abs(trk._solve_drift(pairs, biased, n) - truth[1:]).max() <= 0.1
    every_third = exact.copy()
    every_third[::3] += (3.0, -3.0)
    assert np.abs(trk._solve_drift(pairs, every_third, n) - truth[1:]).max() <= 0.5


def test_the_stacks_are_shifted_by_the_drift_rounded_not_truncated():
    labels = np.zeros((4, 12, 12), dtype=np.int32)
    labels[:, 5, 5] = 7
    stacks = trk.FieldStacks(
        fov="1", timepoints=("a", "b", "c", "d"), labels=labels,
        images=np.zeros((4, 12, 12), np.uint8), shape_px=(12, 12),
    )
    drift = np.array([[0.0, 0.0], [0.6, -0.6], [1.5, -1.5], [-0.4, 0.4]])
    shifted, _, out = trk.correct_stacks(stacks, drift)
    where = [tuple(int(v) for v in np.argwhere(frame == 7)[0]) for frame in shifted]
    # 0.6 rounds to 1 (truncated, 0); 1.5 to 2 (truncated, 1); -0.4 to 0.
    assert where == [(5, 5), (6, 4), (7, 3), (5, 5)] and out == 0


def test_the_transforms_held_in_the_window_are_single_precision():
    # 33 of them at 1024 x 1024 are 264 MB as complex64 and 528 MB as complex128.
    transform = trk._frame_transform(paint_discs(BASE) > 0)
    assert transform.dtype == np.complex64 and transform.shape == FIELD


def test_the_image_is_never_read():
    import inspect

    assert list(inspect.signature(trk.estimate_drift).parameters) == ["labels"]
    stacks = trk.FieldStacks(
        fov="1",
        timepoints=("T1", "T2"),
        labels=np.zeros((2, 6, 7), dtype=np.int32),
        images=np.full((2, 6, 7), 30_000, dtype=np.uint16),
        shape_px=(6, 7),
    )
    stacks.images[1, 2, 3] = 41_000
    labels, images, out = trk.correct_stacks(stacks, np.array([[0, 0], [1, 2]]))
    expected = np.zeros((6, 7), dtype=np.uint16)
    expected[1:, 2:] = 30_000
    expected[3, 5] = 41_000
    assert images.dtype == np.uint16
    assert np.array_equal(images[1], expected)
    assert np.array_equal(images[0], np.full((6, 7), 30_000, dtype=np.uint16))
    assert out == 0 and not labels.any()


def test_a_shift_keeps_every_label_value():
    labels = np.zeros((8, 9), dtype=np.int32)
    labels[1:4, 2:5] = 7
    labels[5:7, 6:9] = 11
    moved = trk.apply_shift(labels, 2, -1)
    assert moved.dtype == labels.dtype and moved.shape == labels.shape
    assert set(np.unique(moved).tolist()) <= set(np.unique(labels).tolist())
    assert np.count_nonzero(moved == 7) == np.count_nonzero(labels == 7) == 9
    expected = np.zeros((8, 9), dtype=np.int32)
    expected[3:6, 1:4] = 7
    expected[7:8, 5:8] = 11
    assert np.array_equal(moved, expected)
    assert not np.shares_memory(trk.apply_shift(labels, 0, 0), labels)
    assert np.array_equal(trk.apply_shift(labels, 0, 0), labels)
    assert not trk.apply_shift(labels, 8, 0).any() and not trk.apply_shift(labels, 0, -9).any()


def test_a_cell_pushed_off_the_frame_is_counted():
    labels = np.zeros((3, 10, 10), dtype=np.int32)
    labels[0, 1:3, 1:3] = 1  # 2 x 2 cell near the top-left corner, and a cell far from every edge
    labels[0, 6:8, 6:8] = 2
    labels[1] = labels[0]
    labels[2, 4:6, 0:2] = 3  # leaves by the left edge
    stacks = trk.FieldStacks(
        fov="1", timepoints=("T1", "T2", "T3"), labels=labels,
        images=np.ones((3, 10, 10), dtype=np.uint8), shape_px=(10, 10),
    )
    drift = np.array([[0, 0], [-2, -2], [0, -2]])
    shifted, images, out = trk.correct_stacks(stacks, drift)
    # Frame 1: cell 1 sits at rows/cols 1..2 and moves by -2, so one row and one column remain only for the part
    # that is still inside: rows -1..0, cols -1..0 keep one pixel. It is clipped, not pushed out.
    assert shifted[1, 0, 0] == 1 and np.count_nonzero(shifted[1] == 1) == 1
    # Frame 2: cell 3 spans cols 0..1 and moves by -2: none of it is left.
    assert not (shifted[2] == 3).any()
    assert out == 1
    # Pushing cell 2 out of frame 1 as well (its rows 6..7 move to -2..-1) counts it, once per frame it is lost in.
    _, _, out_two = trk.correct_stacks(stacks, np.array([[0, 0], [-8, -8], [0, -2]]))
    assert out_two == 3  # frame 1 loses cells 1 and 2, frame 2 loses cell 3


def test_correct_stacks_refuses_a_drift_of_the_wrong_length():
    stacks = trk.FieldStacks(
        fov="1", timepoints=("T1",), labels=np.zeros((1, 4, 4), np.int32),
        images=np.zeros((1, 4, 4), np.uint8), shape_px=(4, 4),
    )
    with pytest.raises(ValueError, match=r"drift must be \(1, 2\) for 1 frames, not \(2, 2\)"):
        trk.correct_stacks(stacks, np.zeros((2, 2)))


# ---------------------------------------------------------------------------------------------------------------
# Review of B1 and B4: what is and is not an image of the plate
# ---------------------------------------------------------------------------------------------------------------


def well_of(tmp_path, raw, labels, extra_in=(), extra_out=()):
    in_zip = zip_of(tmp_path / "A01.zip", [(n, tif(a)) for n, a in raw] + list(extra_in))
    out_zip = zip_of(tmp_path / "A01_out.zip", [(n, tif(a)) for n, a in labels] + list(extra_out))
    return in_zip, out_zip


def test_a_messy_archive_contributes_only_the_plate_s_own_images(tmp_path):
    messy_in = [
        (".DS_Store", b"\x00"),
        ("__MACOSX/._" + raw_name("1", "T1"), b"x"),
        ("A01/", b""),
        ("notes_DAPI_thing.tif", tif(frame(1))),
        (raw_name("1", "T1", prefix="._"), b"x"),
    ]
    messy_out = [
        (f"exp_{TOKEN}_A01_1_T1_overlay.tif", tif(frame(9))),
        ("notes_labels.tif", tif(frame(8))),
    ]
    in_zip, out_zip = well_of(
        tmp_path,
        [(raw_name("1", t), frame(1)) for t in ("T1", "T2", "T3")],
        [(label_name("1", t), frame(1)) for t in ("T1", "T2")],
        extra_in=messy_in,
        extra_out=messy_out,
    )
    frames = frames_of(in_zip, out_zip)
    # 'notes_DAPI_thing.tif' has no timepoint slot: no '' timepoint, no '' field, no gap.
    assert frames.timepoints == ("T1", "T2", "T3")
    assert sorted(frames.labels) == ["1"]
    assert sorted(frames.raw) == [raw_name("1", t) for t in ("T1", "T2", "T3")]
    assert trk.field_gaps([f.timepoint for f in frames.labels["1"]], frames.timepoints) == ["T3"]


def test_two_spellings_of_one_timepoint_are_refused_naming_both_members(tmp_path):
    in_zip, out_zip = well_of(
        tmp_path,
        [(raw_name("1", "T5"), frame(1)), (raw_name("2", "T05"), frame(1)), (raw_name("1", "T6"), frame(1))],
        [(label_name("1", "T5"), frame(1))],
    )
    with pytest.raises(trk.tt.TrackFormatError) as err:
        frames_of(in_zip, out_zip)
    text = str(err.value)
    assert "'T05'" in text and "'T5'" in text and raw_name("2", "T05") in text and raw_name("1", "T5") in text
    # A label spelled one way and a raw image the other is the same refusal.
    in_zip, out_zip = well_of(tmp_path, [(raw_name("1", "T5"), frame(1))], [(label_name("1", "T05"), frame(1))])
    with pytest.raises(trk.tt.TrackFormatError, match="same time spelled two ways"):
        trk.well_timepoints(in_zip, out_zip, schema=SCHEMA, sep=SEP, nuclear_token=TOKEN)


def test_the_first_of_two_members_with_one_base_name_wins(tmp_path):
    first, second = "A01/" + raw_name("1", "T1"), "B02/" + raw_name("1", "T1")
    in_zip = zip_of(tmp_path / "A01.zip", [(first, tif(frame(100))), (second, tif(frame(900)))])
    out_zip = zip_of(tmp_path / "A01_out.zip", [(label_name("1", "T1"), tif(frame(5)))])
    frames = frames_of(in_zip, out_zip)
    assert frames.raw == {raw_name("1", "T1"): first}
    assert trk.read_field_stacks(in_zip, out_zip, frames, "1").images[0, 0, 0] == 100


def test_a_field_s_gaps_come_in_the_well_s_order_not_the_alphabet(tmp_path):
    in_zip, out_zip = well_of(
        tmp_path,
        [(raw_name("1", t), frame(1)) for t in ("T2", "T3", "T10")],
        [(label_name("1", "T3"), frame(1))],
    )
    frames = frames_of(in_zip, out_zip)
    assert frames.timepoints == ("T2", "T3", "T10")
    assert trk.field_gaps([f.timepoint for f in frames.labels["1"]], frames.timepoints) == ["T2", "T10"]


def test_the_well_s_timepoints_hold_a_label_only_and_a_raw_only_timepoint(tmp_path):
    in_zip, out_zip = well_of(
        tmp_path,
        [(raw_name("1", "T1"), frame(1)), (raw_name("1", "T9"), frame(1))],
        [(label_name("1", "T1"), frame(1)), (label_name("1", "T7"), frame(1))],
    )
    # T7 has a label image and no raw image, T9 a raw image and no label image; each is in the list.
    assert trk.well_timepoints(in_zip, out_zip, schema=SCHEMA, sep=SEP, nuclear_token=TOKEN) == ["T1", "T7", "T9"]


def test_labels_that_do_not_fit_int32_are_refused_naming_the_member(tmp_path):
    big = frame(0, np.uint32)
    big[1, 1] = 2**31
    ok = frame(0, np.uint32)
    ok[1, 1] = 2**31 - 1
    in_zip, out_zip = well_of(
        tmp_path,
        [(raw_name(f, "T1"), frame(1)) for f in ("1", "2")],
        [(label_name("1", "T1"), big), (label_name("2", "T1"), ok)],
    )
    frames = frames_of(in_zip, out_zip)
    with pytest.raises(trk.tt.TrackFormatError) as err:
        trk.read_field_stacks(in_zip, out_zip, frames, "1")
    assert label_name("1", "T1") in str(err.value) and str(2**31) in str(err.value)
    # The largest value that fits survives exactly, and is not what the refusal was about.
    assert trk.read_field_stacks(in_zip, out_zip, frames, "2").labels[0, 1, 1] == 2**31 - 1


def test_the_memory_a_field_needs_uses_the_widest_raw_frame(tmp_path):
    in_zip, out_zip = well_of(
        tmp_path,
        [(raw_name("1", "T1"), frame(1, np.uint8)), (raw_name("1", "T2"), frame(1, np.uint16))],
        [(label_name("1", t), frame(1)) for t in ("T1", "T2")],
    )
    frames = frames_of(in_zip, out_zip)
    need = trk.field_memory_bytes(2, SHAPE, 2)
    assert need == 800
    with pytest.raises(trk.FieldSkipped):
        trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=need - 1)
    assert trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=need).labels.shape == (2, *SHAPE)


# ── the weights (A4) ─────────────────────────────────────────────────────────


@pytest.fixture
def weights(tmp_path, monkeypatch):
    """A weights root in a temp folder, named by the environment variable."""
    root = tmp_path / "weights-root"
    monkeypatch.setenv(trk.WEIGHTS_ENV, str(root))
    return root


def put(root, relative: str, data: bytes = b"w"):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


#: The three files Trackastra's ``from_pretrained`` / ``from_folder`` read from a model's folder.
REQUIRED_FILES = ("config.yaml", "model.pt", "train_config.yaml")


def model_files(name: str, model: bytes | None = None) -> list[tuple[str, bytes]]:
    """The three files of a complete model folder, as ``(relative path, bytes)``."""
    return [
        ("config.yaml", b"config"),
        ("model.pt", f"weights of {name}".encode() if model is None else model),
        ("train_config.yaml", b"train"),
    ]


def put_model(root, name: str, model: bytes | None = None):
    """A complete model folder under *root*; returns it."""
    for relative, data in model_files(name, model):
        put(root, f"{name}/{relative}", data)
    return root / name


def test_weights_path_refuses_an_empty_folder(weights):
    (weights / "general_2d").mkdir(parents=True)
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.weights_path("general_2d")
    # The refusal names the folder, which is the one thing to delete by hand.
    assert str(err.value) == (f"weights for general_2d are not on this host: run Bootstrap "
                              f"(the folder {weights / 'general_2d'} holds no weights; delete it)")
    # A folder holding only sub-folders is as empty as one holding nothing.
    (weights / "general_2d" / "deep" / "deeper").mkdir(parents=True)
    with pytest.raises(trk.TrackingUnavailable):
        trk.weights_path("general_2d")


def test_weights_path_refuses_a_missing_folder_and_creates_nothing(weights):
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.weights_path("ctc")
    assert str(err.value) == "weights for ctc are not on this host: run Bootstrap"
    assert not weights.exists()


def test_weights_path_returns_the_model_s_folder(weights):
    put_model(weights, "general_2d")
    assert trk.weights_path("general_2d") == weights / "general_2d"
    # Files beyond the three are allowed at any depth, and the other model's folder is its own question.
    put_model(weights, "ctc")
    put(weights, "ctc/a/b/c.bin")
    assert trk.weights_path("ctc") == weights / "ctc"


@pytest.mark.parametrize("missing", REQUIRED_FILES)
def test_weights_path_refuses_a_folder_that_lacks_one_of_the_three_files(weights, missing):
    """``from_pretrained`` skips its download for an existing folder and then reads all three files, so a folder
    with only some of them (an interrupted download) would fail at the first tracked well with a
    ``FileNotFoundError``."""
    folder = put_model(weights, "general_2d")
    (folder / missing).unlink()
    put(weights, "general_2d/extra.bin")  # a file is there, so the folder is not "empty"
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.weights_path("general_2d")
    assert str(err.value) == (
        f"weights for general_2d are not on this host: run Bootstrap "
        f"(the folder {folder} lacks {missing}; delete it)"
    )


def test_a_required_file_must_be_a_file_in_the_model_s_own_folder(weights):
    folder = put_model(weights, "general_2d")
    (folder / "model.pt").unlink()
    put(weights, "general_2d/sub/model.pt")  # a file of that name deeper down is not the one Trackastra reads
    with pytest.raises(trk.TrackingUnavailable, match="lacks model.pt"):
        trk.weights_path("general_2d")
    (folder / "sub" / "model.pt").unlink()
    (folder / "model.pt").mkdir()  # nor is a folder
    with pytest.raises(trk.TrackingUnavailable, match="lacks model.pt"):
        trk.weights_path("general_2d")


def test_weights_path_refuses_an_unknown_model_with_a_value_error(weights):
    put(weights, "other/x.bin")
    with pytest.raises(ValueError):
        trk.weights_path("other")


def test_weights_path_imports_nothing_heavy(weights, monkeypatch):
    import sys

    put_model(weights, "general_2d")
    for name in ("trackastra", "torch"):
        monkeypatch.setitem(sys.modules, name, None)  # an import of either now raises ImportError
    assert trk.weights_path("general_2d") == weights / "general_2d"


def test_the_environment_variable_wins_over_the_home_folder(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv(trk.WEIGHTS_ENV, "~/x")
    assert trk.weights_root() == home / "x"
    for blank in ("", "   "):
        monkeypatch.setenv(trk.WEIGHTS_ENV, blank)
        assert trk.weights_root() == home / ".allwell-models" / "trackastra"
    monkeypatch.delenv(trk.WEIGHTS_ENV)
    assert trk.weights_root() == home / ".allwell-models" / "trackastra"
    assert not (home / "x").exists() and not (home / ".allwell-models").exists()


def _expected_hash(files: list[tuple[str, bytes]]) -> str:
    import hashlib

    h = hashlib.sha256()
    for relative, data in sorted(files):  # the rule: ascending order of the POSIX relative path string
        name = relative.encode()
        h.update(f"{len(name)}\n".encode() + name + f"\n{len(data)}\n".encode() + data)
    return h.hexdigest()[:20]


def test_the_weights_hash_reads_names_sizes_and_bytes(weights, tmp_path, monkeypatch):
    # "a.txt" sorts before "a/b" as a POSIX path string but after it as a tuple of parts: the rule is the string.
    files = [("a.txt", b"first"), ("a/b", b"nested!"), ("z.bin", b"")] + model_files("general_2d")
    for relative, data in files:
        put(weights, f"general_2d/{relative}", data)
    expected = _expected_hash(files)
    assert len(expected) == 20 and trk.weights_hash("general_2d") == expected

    put(weights, "general_2d/a/b", b"nested?")
    assert trk.weights_hash("general_2d") != expected
    put(weights, "general_2d/a/b", b"nested!")
    assert trk.weights_hash("general_2d") == expected

    (weights / "general_2d" / "z.bin").rename(weights / "general_2d" / "y.bin")
    assert trk.weights_hash("general_2d") != expected
    (weights / "general_2d" / "y.bin").rename(weights / "general_2d" / "z.bin")

    # The same folder copied to another root hashes alike: the root is not part of it.
    import shutil

    other = tmp_path / "elsewhere"
    shutil.copytree(weights, other)
    monkeypatch.setenv(trk.WEIGHTS_ENV, str(other))
    assert trk.weights_hash("general_2d") == expected


@pytest.fixture
def stand_in(monkeypatch):
    """A ``trackastra.model`` whose ``Trackastra.from_pretrained`` records its call and, like the real one, writes a
    model only when ``<download_dir>/<name>`` is absent, then loads it: a ``model.pt`` holding ``truncated`` raises.
    ``state["write"] = False`` writes nothing; ``state["fail"]`` raises after writing one file of a download."""
    import sys
    import types
    from pathlib import Path

    calls: list[tuple[str, str, str]] = []
    state = {"write": True, "existed": [], "fail": None, "tempdirs": []}

    class Trackastra:
        @staticmethod
        def from_pretrained(name, device="cuda", download_dir=None):
            calls.append((name, device, download_dir))
            folder = Path(download_dir) / name
            state["existed"].append(folder.exists())
            if not folder.exists():
                state["tempdirs"].append(tempfile.tempdir)
                if state["fail"]:
                    put(Path(download_dir), f"{name}/model.pt", b"ha")
                    raise state["fail"]
                if state["write"]:
                    put_model(Path(download_dir), name)
            model_file = folder / "model.pt"
            if model_file.is_file() and model_file.read_bytes() == b"truncated":
                raise RuntimeError("PytorchStreamReader failed reading zip archive")

    package = types.ModuleType("trackastra")
    model = types.ModuleType("trackastra.model")
    model.Trackastra = Trackastra
    package.model = model
    monkeypatch.setitem(sys.modules, "trackastra", package)
    monkeypatch.setitem(sys.modules, "trackastra.model", model)
    return calls, state


def test_fetch_weights_downloads_into_the_root_and_returns_each_hash(weights, stand_in):
    calls, state = stand_in
    before = tempfile.tempdir
    result = trk.fetch_weights()
    staging = str(staging_of(weights))
    assert calls == [("general_2d", "cpu", staging), ("ctc", "cpu", staging)]
    assert state["tempdirs"] == [staging, staging] and tempfile.tempdir == before
    assert (weights / "general_2d" / "model.pt").read_bytes() == b"weights of general_2d"
    assert sorted(p.name for p in weights.iterdir()) == [".fetch.lock", "ctc", "general_2d"]
    assert result == {"general_2d": _expected_hash(model_files("general_2d")),
                      "ctc": _expected_hash(model_files("ctc"))}
    assert list(result) == list(trk.MODELS)


def test_fetch_weights_takes_the_models_it_is_given(weights, stand_in):
    calls, _state = stand_in
    assert list(trk.fetch_weights(["ctc"])) == ["ctc"]
    assert [c[0] for c in calls] == ["ctc"] and not (weights / "general_2d").exists()


def test_fetch_weights_says_so_when_a_model_is_still_missing(weights, stand_in):
    _calls, state = stand_in
    state["write"] = False
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.fetch_weights()
    assert str(err.value) == "weights for general_2d are not on this host: run Bootstrap"
    assert weights.is_dir()  # the root is made before the download, the models' folders are not


def test_only_fetch_weights_may_download():
    """``from_pretrained`` is the call that can open a socket; this module has it in one function (B3 adds the
    second, ``link_stack``, which asks :func:`weights_path` first)."""
    import ast

    from tests._repo_scan import parse_source

    tree = parse_source(trk.__file__)
    owners = set()
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for node in ast.walk(fn):
                if isinstance(node, ast.Attribute) and node.attr == "from_pretrained":
                    owners.add(fn.name)
    assert owners <= {"fetch_weights", "link_stack"} and "fetch_weights" in owners


def test_the_hash_cannot_be_forged_by_a_file_name(weights, monkeypatch, tmp_path):
    """Two folders whose naive ``name\\nsize\\ndata`` streams are the same bytes: one file ``p`` holding
    ``q\\n0\\n`` and one file named ``p\\n4\\nq`` holding nothing."""
    put_model(weights, "general_2d")
    put(weights, "general_2d/p", b"q\n0\n")
    first = trk.weights_hash("general_2d")
    other = tmp_path / "other"
    put_model(other, "general_2d")
    put(other, "general_2d/p\n4\nq", b"")
    monkeypatch.setenv(trk.WEIGHTS_ENV, str(other))
    assert trk.weights_hash("general_2d") != first


def test_a_dot_file_is_not_a_weight(weights):
    for hidden in (".DS_Store", ".tmp", ".partial/model.pt", "sub/.hidden"):
        put(weights, f"general_2d/{hidden}")
    with pytest.raises(trk.TrackingUnavailable):
        trk.weights_path("general_2d")
    put_model(weights, "general_2d", b"real")
    before = trk.weights_hash("general_2d")
    assert before == _expected_hash(model_files("general_2d", b"real"))
    put(weights, "general_2d/.DS_Store", b"changed")
    put(weights, ".partial2/x", b"y")
    assert trk.weights_hash("general_2d") == before


def test_a_linked_sub_folder_s_files_are_included(weights, tmp_path):
    target = tmp_path / "shared"
    put(target, "w.bin", b"linked")
    put_model(weights, "general_2d")
    try:
        (weights / "general_2d" / "link").symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available here")
    assert trk.weights_path("general_2d") == weights / "general_2d"
    linked = [("link/w.bin", b"linked")] + model_files("general_2d")
    assert trk.weights_hash("general_2d") == _expected_hash(linked)
    # A link back up the tree ends the walk instead of repeating for ever.
    (target / "back").symlink_to(weights / "general_2d", target_is_directory=True)
    assert trk.weights_hash("general_2d") == _expected_hash(linked)


def test_a_complete_model_is_not_downloaded_again(weights, stand_in):
    calls, _state = stand_in
    put_model(weights, "general_2d", b"already here")
    before = trk.weights_hash("general_2d")
    result = trk.fetch_weights()
    # A complete model is loaded once where it is; only the missing one is fetched, into the staging folder.
    assert calls == [("general_2d", "cpu", str(weights)), ("ctc", "cpu", str(staging_of(weights)))]
    assert (weights / "general_2d" / "model.pt").read_bytes() == b"already here"
    assert result["general_2d"] == before


def test_an_empty_model_folder_is_removed_before_the_download(weights, stand_in):
    calls, state = stand_in
    (weights / "general_2d" / "stale").mkdir(parents=True)
    put(weights, "general_2d/.DS_Store")
    result = trk.fetch_weights(["general_2d"])
    assert state["existed"] == [False]  # the downloader was given somewhere with no folder of that name
    assert calls == [("general_2d", "cpu", str(staging_of(weights)))]
    assert result == {"general_2d": _expected_hash(model_files("general_2d"))}
    assert not (weights / "general_2d" / "stale").exists()


def test_a_partly_downloaded_model_folder_is_removed_and_fetched_again(weights, stand_in):
    calls, state = stand_in
    put(weights, "general_2d/model.pt", b"half a download")  # one file of three: not "empty", not complete
    result = trk.fetch_weights(["general_2d"])
    assert state["existed"] == [False] and [c[0] for c in calls] == ["general_2d"]
    assert result == {"general_2d": _expected_hash(model_files("general_2d"))}


def staging_of(root):
    return root / f".incoming-{socket.gethostname()}"


def test_a_truncated_model_is_fetched_again(weights, stand_in):
    calls, _state = stand_in
    put_model(weights, "general_2d", b"truncated")  # all three files are there, so weights_path accepts it
    assert trk.weights_path("general_2d") == weights / "general_2d"
    result = trk.fetch_weights(["general_2d"])
    # looked at, looked at again under the lock, then fetched
    assert calls == [("general_2d", "cpu", str(weights))] * 2 + [("general_2d", "cpu", str(staging_of(weights)))]
    assert (weights / "general_2d" / "model.pt").read_bytes() == b"weights of general_2d"
    assert result == {"general_2d": _expected_hash(model_files("general_2d"))}


def test_a_killed_fetch_leaves_no_model_folder(weights, stand_in):
    _calls, state = stand_in
    state["fail"] = KeyboardInterrupt()
    before = tempfile.tempdir
    with pytest.raises(KeyboardInterrupt):
        trk.fetch_weights()
    assert not (weights / "general_2d").exists() and not staging_of(weights).exists()
    assert tempfile.tempdir == before


def test_a_failed_download_keeps_the_old_folder(weights, stand_in):
    """The old folder goes only once its replacement has loaded."""
    _calls, state = stand_in
    put_model(weights, "general_2d", b"truncated")
    state["fail"] = OSError("no network")
    with pytest.raises(OSError, match="no network"):
        trk.fetch_weights(["general_2d"])
    assert (weights / "general_2d" / "model.pt").read_bytes() == b"truncated"
    assert not staging_of(weights).exists()


def test_a_download_that_is_incomplete_is_not_moved_into_place(weights, stand_in, monkeypatch):
    from pathlib import Path

    def short(name, device="cuda", download_dir=None):
        put(Path(download_dir), f"{name}/model.pt")

    monkeypatch.setattr(sys.modules["trackastra.model"].Trackastra, "from_pretrained", short)
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.fetch_weights()
    assert str(err.value) == "weights for general_2d are not on this host: run Bootstrap"
    assert not (weights / "general_2d").exists() and not staging_of(weights).exists()


def test_what_an_earlier_fetch_left_in_staging_is_cleared_first(weights, stand_in):
    """A process killed outright runs no ``finally``: its half-written folder would make the downloader skip."""
    _calls, state = stand_in
    put(staging_of(weights), "general_2d/model.pt", b"half")
    put(staging_of(weights), "stray.zip", b"half")
    trk.fetch_weights(["general_2d"])
    assert state["existed"] == [False]
    assert (weights / "general_2d" / "model.pt").read_bytes() == b"weights of general_2d"
    assert not staging_of(weights).exists()


def test_a_weights_root_that_is_the_home_folder_still_fetches(tmp_path, monkeypatch, stand_in):
    home = tmp_path / "my home"  # and a path with a space
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv(trk.WEIGHTS_ENV, str(home))
    put(staging_of(home), "general_2d/model.pt", b"half")  # a killed fetch left a folder to remove
    trk.fetch_weights()
    trk.fetch_weights()
    assert sorted(p.name for p in home.iterdir()) == [".fetch.lock", "ctc", "general_2d"]


def test_one_fetch_at_a_time_holds_the_root_s_lock(weights, stand_in, monkeypatch):
    from pipeline import file_lock

    calls, _state = stand_in
    seen = []

    class Lock:
        def __init__(self, path, *, on_wait=None):
            seen.append(("path", path))

        def __enter__(self):
            seen.append(("enter", len(calls)))

        def __exit__(self, *exc):
            seen.append(("exit", len(calls)))

    monkeypatch.setattr(file_lock, "exclusive_file_lock", Lock)
    trk.fetch_weights()
    assert seen == [("path", weights / ".fetch.lock"), ("enter", 0), ("exit", 2)]


@pytest.mark.parametrize("flag", ["--fetch_weights", "--self_test"])
def test_the_app_s_download_and_test_end_with_their_launcher(monkeypatch, flag):
    order = []
    monkeypatch.setattr(trk, "exit_with_launcher", lambda: order.append("watch"))
    monkeypatch.setattr(trk, "fetch_weights", lambda: order.append("fetch") or {})
    monkeypatch.setattr(trk, "_run_self_test", lambda: order.append("test") or 0)
    assert trk.main([flag]) == 0
    assert order == ["watch", "fetch" if flag == "--fetch_weights" else "test"]


def test_the_hint_names_bootstrap_on_a_host_and_the_form_in_the_app(weights, monkeypatch):
    from pipeline import suspend
    from util import track_models

    assert track_models._APP_RUN_ENV == suspend.PARENT_ENV
    monkeypatch.delenv(suspend.PARENT_ENV, raising=False)
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.weights_path("general_2d")
    assert str(err.value) == "weights for general_2d are not on this host: run Bootstrap"
    monkeypatch.setenv(suspend.PARENT_ENV, "123")
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.weights_path("general_2d")
    assert str(err.value) == ("weights for general_2d are not on this computer: set it up under Track cells "
                              "on the Analyze form")


@pytest.mark.parametrize(("name", "said"), [
    ("torch", "torch"), ("trackastra", "trackastra"), ("motile", "motile (needed for mode ilp)")])
def test_an_app_run_s_missing_package_names_the_form(weights, monkeypatch, linker, name, said):
    monkeypatch.setenv("ALLWELL_PARENT_PID", "123")
    put_model(weights, "general_2d")
    monkeypatch.setitem(sys.modules, name, None)  # an import now raises ImportError
    if name == "trackastra":
        monkeypatch.setitem(sys.modules, "trackastra.model", None)
    images, labels, _ = trk.selftest_frames()
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.link_stack(images, labels, mode="ilp", model="general_2d", device="cpu")
    assert str(err.value) == (f"the tracking environment cannot import {said}: set it up under Track cells "
                              "on the Analyze form")


def test_memory_comes_from_psutil_where_proc_is_absent(monkeypatch):
    import types

    from pipeline import nanowell_parallel

    psutil = types.ModuleType("psutil")
    psutil.virtual_memory = lambda: types.SimpleNamespace(available=4 * 2**30, total=64 * 2**30)
    monkeypatch.setitem(sys.modules, "psutil", psutil)
    monkeypatch.delenv("ALLWELL_TRACK_MAX_STACK_GB", raising=False)
    monkeypatch.setattr(nanowell_parallel, "memory_available", lambda: None)
    assert trk.stack_limit_bytes() == 2 * 2**30

    def broken():
        raise RuntimeError("no memory counters")

    psutil.virtual_memory = broken
    assert trk.stack_limit_bytes() == 8 * 2**30


# ── the command line (A4) ────────────────────────────────────────────────────


def test_every_flag_the_prepare_script_passes_is_an_option_of_the_parser():
    import re

    from services import remote_bootstrap as rb

    flags = set(re.findall(r"python -m pipeline\.tracking (--\w+)", rb.tracking_prepare_script()))
    assert flags == {"--fetch_weights", "--self_test"}
    assert flags <= set(trk.build_parser()._option_string_actions)


def test_the_module_imports_no_heavy_package_at_module_scope():
    import ast

    from tests._repo_scan import parse_source

    top = set()
    for node in parse_source(trk.__file__).body:
        if isinstance(node, ast.Import):
            top |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            top.add(node.module.split(".")[0])
    assert not top & {"trackastra", "torch", "networkx", "geff", "skimage", "tifffile"}


def test_fetch_weights_command_prints_the_root_and_each_hash(weights, stand_in, capsys):
    assert trk.main(["--fetch_weights"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [f"weights folder: {weights}",
                   f"general_2d: {_expected_hash(model_files('general_2d'))}",
                   f"ctc: {_expected_hash(model_files('ctc'))}"]


def test_fetch_weights_command_exits_1_with_the_reason_when_a_model_is_missing(weights, stand_in, capsys):
    _calls, state = stand_in
    state["write"] = False
    assert trk.main(["--fetch_weights"]) == 1
    captured = capsys.readouterr()
    assert "weights for general_2d are not on this host: run Bootstrap" in captured.err
    assert captured.out == ""


def test_fetch_weights_command_exits_1_on_any_failure(weights, stand_in, capsys, monkeypatch):
    def boom(models=trk.MODELS):
        raise OSError("no network")

    monkeypatch.setattr(trk, "fetch_weights", boom)
    assert trk.main(["--fetch_weights"]) == 1
    assert "OSError: no network" in capsys.readouterr().err


def test_the_self_test_flag_runs_the_self_test_and_no_longer_says_it_is_not_built(monkeypatch, tmp_path, capsys):
    """A4's stub failed with "not built yet"; B8's command links, prints a line per mode and writes the marker."""
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(trk, "link_stack", _nearest_centroid_linker)
    monkeypatch.setattr(trk, "linker_versions", lambda: {"trackastra": "0.5.3", "motile": "0.4.0", "torch": "2.4.1"})
    assert trk.main(["--self_test"]) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines() == ["self-test greedy: ok", "self-test ilp: ok", "self-test volume: ok"]
    assert "not built yet" not in captured.err
    import json

    marker = json.loads((tmp_path / trk.SELFTEST_MARKER_NAME).read_text())
    assert marker["result"] == "ok" and marker["device"] == "cpu"
    assert marker["versions"] == {"trackastra": "0.5.3", "motile": "0.4.0", "torch": "2.4.1"}


def test_an_unknown_flag_is_argparse_s_exit_2():
    with pytest.raises(SystemExit) as err:
        trk.main(["--bogus"])
    assert err.value.code == 2


def test_no_flag_prints_usage_and_exits_2(capsys):
    assert trk.main([]) == 2
    assert "usage:" in capsys.readouterr().err


# --------------------------------------------------------------------------------------------------------------
# Tiling (B5): centroids, the grid, a window's labels, and the stitching of the tiles' edge tables
# --------------------------------------------------------------------------------------------------------------

GRIDS = [(1, 2), (2, 2), (2, 3), (3, 3), (3, 4), (4, 4), (4, 5)]


def centroid_table(rows_cols, *, t=0, area: int = 100, first_id: int = 1) -> pd.DataFrame:
    """A centroid table with one cell per ``(row, col)`` given, all in frame *t*, ids counting up from *first_id*."""
    points = np.asarray(rows_cols, dtype=np.float64).reshape(-1, 2)
    n = len(points)
    return pd.DataFrame(
        {
            "t": np.full(n, t, dtype=np.int64),
            "nucleus_id": np.arange(first_id, first_id + n, dtype=np.int64),
            "row": points[:, 0],
            "col": points[:, 1],
            "area": np.full(n, area, dtype=np.int64),
        }
    )


def busiest_by_hand(cells: pd.DataFrame, shape, rows: int, cols: int, overlap: int, *, by_core: bool = False) -> int:
    """The most cells one frame has in one tile, counted with plain loops from the documented formulas."""
    height, width = shape
    pad = 0 if by_core else overlap
    worst = 0
    for t in sorted(set(cells["t"])):
        frame = cells[cells["t"] == t]
        for i in range(rows):
            for j in range(cols):
                row0, row1 = max(0, (i * height) // rows - pad), min(height, ((i + 1) * height) // rows + pad)
                col0, col1 = max(0, (j * width) // cols - pad), min(width, ((j + 1) * width) // cols + pad)
                inside = frame[(frame["row"] >= row0) & (frame["row"] < row1)]
                inside = inside[(inside["col"] >= col0) & (inside["col"] < col1)]
                worst = max(worst, len(inside))
    return worst


def test_tile_cores_partition_the_field():
    plan = trk._make_plan(3, 4, 64, (1000, 1300))
    assert plan.row_edges == (0, 333, 666, 1000)
    assert plan.col_edges == (0, 325, 650, 975, 1300)
    assert (plan.rows, plan.cols, plan.overlap_px, plan.shape_px) == (3, 4, 64, (1000, 1300))
    assert plan.core(0) == (0, 333, 0, 325)
    assert plan.core(5) == (333, 666, 325, 650)  # index = i * cols + j: tile (1, 1)
    assert plan.core(11) == (666, 1000, 975, 1300)
    rows = np.concatenate([np.arange(0, 1000, 7), [332, 333, 665, 666, 999]])
    cols = np.concatenate([np.arange(0, 1300, 7), [324, 325, 649, 650, 974, 975, 1299]])
    rr, cc = np.meshgrid(rows, cols, indexing="ij")
    owners = np.full(rr.shape, -1)
    in_cores = np.zeros(rr.shape, dtype=int)
    for index in range(12):
        row0, row1, col0, col1 = plan.core(index)
        inside = (rr >= row0) & (rr < row1) & (cc >= col0) & (cc < col1)
        in_cores += inside
        owners[inside] = index
    assert (in_cores == 1).all()  # every point is in exactly one core
    assert (np.vectorize(plan.owner)(rr, cc) == owners).all()
    assert plan.owner(332.9, 324.9) == 0 and plan.owner(333.0, 325.0) == 5  # a shared edge belongs to the later tile
    assert plan.owner(999.5, 1299.5) == 11


def test_a_window_is_the_core_widened_and_clipped_to_the_image():
    plan = trk._make_plan(3, 4, 64, (1000, 1300))
    assert plan.window(0) == (0, 397, 0, 389)
    assert plan.window(5) == (269, 730, 261, 714)
    assert plan.window(11) == (602, 1000, 911, 1300)


def grid_of_cells(n: int) -> list[tuple[float, float]]:
    return [(r * 100 + 50.0, c * 100 + 50.0) for r in range(20) for c in range(20)][:n]


def test_a_field_under_the_threshold_is_not_tiled():
    at_limit = centroid_table(grid_of_cells(400))
    assert len(at_limit) == 400
    assert trk.plan_tiles(at_limit, (2048, 2048), max_cells=400) is None
    # the busiest frame decides, not the total over frames
    many_frames = pd.concat([centroid_table([(r + 5, 5) for r in range(300)], t=t) for t in range(3)])
    assert trk.plan_tiles(many_frames, (2048, 2048), max_cells=400) is None
    one_more = centroid_table(grid_of_cells(400) + [(1000.0, 1000.0)])
    plan = trk.plan_tiles(one_more, (2048, 2048), max_cells=400)
    assert (plan.rows, plan.cols) == (1, 2)
    assert trk.plan_tiles(centroid_table([]), (2048, 2048)) is None


def clustered_field(seed: int = 7) -> pd.DataFrame:
    """1,000 cells on 2048 x 2048: 500 in a 1000-px corner, the rest anywhere, so the first grids do not fit."""
    rng = np.random.default_rng(seed)
    corner = rng.uniform(0, 1000, size=(500, 2))
    spread = rng.uniform(0, 2048, size=(500, 2))
    return centroid_table(np.vstack([corner, spread]))


@pytest.mark.parametrize("max_cells", [700, 500, 400, 300, 220, 200])
def test_the_grid_grows_in_the_documented_order_until_every_window_fits(max_cells):
    cells = clustered_field()
    shape = (2048, 2048)
    overlap = 64  # area 100: a diameter of 11.3 px, so the 64 px floor
    fits = [busiest_by_hand(cells, shape, a, b, overlap) <= max_cells for a, b in GRIDS]
    first = fits.index(True)
    plan = trk.plan_tiles(cells, shape, max_cells=max_cells)
    assert (plan.rows, plan.cols) == GRIDS[first]
    assert first == 0 or not fits[first - 1]  # the grid before it, by the test's own count, does not fit
    assert plan.overlap_px == overlap and plan.shape_px == shape


def test_the_grids_the_limits_pick_are_every_one_of_the_sequence():
    cells = clustered_field()
    picked = [trk.plan_tiles(cells, (2048, 2048), max_cells=m) for m in (700, 500, 400, 300, 220, 200)]
    assert [(p.rows, p.cols) for p in picked] == [(2, 2), (2, 3), (3, 3), (3, 4), (4, 4), (4, 5)]


def test_the_longer_side_of_the_image_gets_the_larger_count():
    cells = clustered_field()
    wide = trk.plan_tiles(cells, (1500, 2048), max_cells=400)
    tall = trk.plan_tiles(cells, (2048, 1500), max_cells=400)
    assert (wide.rows, wide.cols) == (2, 3) and (tall.rows, tall.cols) == (3, 2)


def test_counts_use_the_window_not_the_core():
    # 280 cells in a band across the boundary of a 1 x 2 grid on 1000 x 2000, 140 in each core
    band = [(5 + 990 * i / 279, 980 + (i % 40)) for i in range(280)]
    cells = centroid_table(band)
    shape = (1000, 2000)
    assert busiest_by_hand(cells, shape, 1, 2, 64, by_core=True) == 140  # by core, 200 allows a 1 x 2 grid
    assert busiest_by_hand(cells, shape, 1, 2, 64) == 280  # by window every cell is in both
    plan = trk.plan_tiles(cells, shape, max_cells=200)
    assert (plan.rows, plan.cols) == (2, 2)


def test_a_field_too_dense_to_tile_is_skipped_with_the_numbers():
    rng = np.random.default_rng(3)
    cells = centroid_table(rng.uniform(0, 300, size=(1000, 2)))
    with pytest.raises(trk.FieldSkipped) as err:
        trk.plan_tiles(cells, (300, 300), max_cells=400)
    n = busiest_by_hand(cells, (300, 300), 2, 2, 64)
    assert n > 400
    assert str(err.value) == (
        f"too dense to tile: a 2 × 2 grid still has {n} cells in one tile, "
        "and smaller tiles would be narrower than twice the 64 px overlap"
    )
    # a field too narrow even for the first grid reports the whole field as the grid last tried
    with pytest.raises(trk.FieldSkipped) as err:
        trk.plan_tiles(centroid_table(rng.uniform(0, 100, size=(500, 2))), (100, 100), max_cells=400)
    assert str(err.value).startswith("too dense to tile: a 1 × 1 grid still has 500 cells in one tile, ")


def test_a_core_too_narrow_on_either_side_stops_the_search():
    # 150 px high: a 1 x 2 grid has cores 150 and 1000 wide, but the next grid cuts the rows to 75 < 2 * 64
    cells = centroid_table([(5 + 140 * (i % 7) / 6, 5 + 1990 * i / 999) for i in range(1000)])
    with pytest.raises(trk.FieldSkipped) as err:
        trk.plan_tiles(cells, (150, 2000), max_cells=300)
    n = busiest_by_hand(cells, (150, 2000), 1, 2, 64)
    assert n > 300
    assert str(err.value).startswith(f"too dense to tile: a 1 × 2 grid still has {n} cells in one tile, ")


def test_the_overlap_is_three_diameters_or_64():
    assert trk.overlap_px(centroid_table([(5, 5), (9, 9)], area=1256)) == 120
    assert trk.overlap_px(centroid_table([(5, 5), (9, 9)], area=79)) == 64
    # the median, not the mean: one huge cell among three of 1,256 px leaves it at 120
    mixed = pd.concat(
        [centroid_table([(5, 5), (9, 9), (7, 7)], area=1256), centroid_table([(1, 1)], area=90000, first_id=9)]
    )
    assert trk.overlap_px(mixed) == 120
    assert trk.overlap_px(centroid_table([])) == 64


def test_cell_centroids_counts_each_frame_with_its_own_pixels():
    labels = np.zeros((3, 6, 8), dtype=np.int32)
    labels[0, 1:3, 1:3] = 7  # a 2 x 2 block: centre (1.5, 1.5)
    labels[0, 4, 5:8] = 3  # a row of three: centre (4, 6), and a lower id further right
    labels[2, 0, 0] = 5  # frame 1 is empty
    labels[2, 5, 7] = 5  # the same label in two places: one cell, the mean of both
    got = trk.cell_centroids(labels)
    want = pd.DataFrame(
        {
            "t": np.array([0, 0, 2], dtype=np.int64),
            "nucleus_id": np.array([3, 7, 5], dtype=np.int64),
            "row": np.array([4.0, 1.5, 2.5]),
            "col": np.array([6.0, 1.5, 3.5]),
            "area": np.array([3, 4, 2], dtype=np.int64),
        }
    )
    pd.testing.assert_frame_equal(got, want)
    empty = trk.cell_centroids(np.zeros((2, 3, 3), dtype=np.int32))
    assert list(empty.columns) == list(want.columns) and len(empty) == 0


def test_a_tile_s_labels_drop_cells_centred_outside_its_window():
    labels = np.zeros((2, 20, 40), dtype=np.int32)
    labels[0, 8:12, 18:27] = 1  # centre col 22: inside both windows, and cut by tile 0's edge at col 25
    labels[0, 2:6, 8:12] = 2  # only tile 0
    labels[0, 14:18, 30:34] = 3  # only tile 1
    labels[1, 8:12, 23:32] = 4  # centre col 27: outside tile 0's window, though cols 23 and 24 are inside it
    plan = trk._make_plan(1, 2, 5, (20, 40))
    assert plan.window(0) == (0, 20, 0, 25) and plan.window(1) == (0, 20, 15, 40)
    cells = trk.cell_centroids(labels)
    before = labels.copy()
    left = trk.tile_labels(labels, cells, plan, 0)
    right = trk.tile_labels(labels, cells, plan, 1)
    want_left = before[:, :, 0:25].copy()
    want_left[0][want_left[0] == 3] = 0
    want_left[1][want_left[1] == 4] = 0  # its sliver at cols 23, 24 is not offered
    assert np.array_equal(left, want_left)
    want_right = before[:, :, 15:40].copy()
    want_right[0][want_right[0] == 2] = 0
    assert np.array_equal(right, want_right)
    assert left.shape == (2, 20, 25) and left.dtype == np.int32
    assert np.array_equal(labels, before)  # the stack handed in is not touched
    assert (left[0] == 1).sum() == 4 * 7  # cell 1 keeps cols 18..24 only


def edges(rows) -> pd.DataFrame:
    """An edge table from ``(t_prev, id_prev, t_next, id_next, weight)`` tuples."""
    return pd.DataFrame(rows, columns=list(trk.EDGE_COLUMNS)).astype(
        {"t_prev": np.int64, "id_prev": np.int64, "t_next": np.int64, "id_next": np.int64, "weight": np.float64}
    )


def centroids_at(cells: dict[tuple[int, int], float]) -> pd.DataFrame:
    """A centroid table from ``{(t, id): col}``, every cell at row 50."""
    return pd.DataFrame(
        [(t, i, 50.0, col, 100) for (t, i), col in cells.items()], columns=["t", "nucleus_id", "row", "col", "area"]
    ).astype({"t": np.int64, "nucleus_id": np.int64, "area": np.int64})


def two_tiles():
    """A field 100 x 200 cut at col 100, with a 20 px overlap."""
    return trk._make_plan(1, 2, 20, (100, 200))


def rows_of(table: pd.DataFrame) -> list[tuple]:
    return [(int(a), int(b), int(c), int(d), round(float(w), 6)) for a, b, c, d, w in table.itertuples(index=False)]


def test_a_cell_walking_across_a_boundary_is_one_chain():
    cells = centroids_at({(0, 1): 95.0, (1, 1): 105.0, (2, 1): 115.0})
    # each link is offered by both tiles; each tile gives it a different weight
    tile0 = edges([(0, 1, 1, 1, 0.9), (1, 1, 2, 1, 0.7)])
    tile1 = edges([(0, 1, 1, 1, 0.5), (1, 1, 2, 1, 0.3)])
    table, conflicts = trk.stitch([tile0, tile1], cells, two_tiles())
    # the first link's earlier cell (col 95) belongs to tile 0, the second's (col 105) to tile 1
    assert rows_of(table) == [(0, 1, 1, 1, 0.9), (1, 1, 2, 1, 0.3)]
    assert conflicts == 0
    assert list(table.columns) == list(trk.EDGE_COLUMNS)
    assert [str(d) for d in table.dtypes] == ["int64", "int64", "int64", "int64", "float64"]


def test_a_link_from_a_tile_that_does_not_own_the_earlier_cell_is_dropped():
    cells = centroids_at({(0, 1): 150.0, (1, 1): 152.0, (0, 2): 40.0, (1, 2): 41.0})
    # tile 0 offers a link whose earlier cell sits in tile 1's core; it also offers a link of its own
    tile0 = edges([(0, 1, 1, 1, 0.99), (0, 2, 1, 2, 0.6)])
    table, conflicts = trk.stitch([tile0, edges([])], cells, two_tiles())
    assert rows_of(table) == [(0, 2, 1, 2, 0.6)]
    assert conflicts == 0
    nothing, zero = trk.stitch([edges([(0, 1, 1, 1, 0.9)]), edges([])], cells, two_tiles())
    assert len(nothing) == 0 and zero == 0 and list(nothing.columns) == list(trk.EDGE_COLUMNS)


@pytest.mark.parametrize(
    ("weight_in_first_tile", "weight_in_second_tile", "kept_parent"),
    [(0.2, 0.8, 2), (0.9, 0.1, 1), (float("nan"), 0.1, 2), (0.1, float("nan"), 1)],
)
def test_two_parents_keep_the_heavier_link_and_are_counted(weight_in_first_tile, weight_in_second_tile, kept_parent):
    # cell (1, 5) is offered a parent by each tile, each parent owned by the tile that offers it; the cases are
    # chosen so that 'the first tile wins' and 'the last tile wins' are each wrong in two of the four
    cells = centroids_at({(0, 1): 90.0, (0, 2): 110.0, (1, 5): 100.0})
    tile0 = edges([(0, 1, 1, 5, weight_in_first_tile)])
    tile1 = edges([(0, 2, 1, 5, weight_in_second_tile)])
    table, conflicts = trk.stitch([tile0, tile1], cells, two_tiles())
    assert conflicts == 1
    assert len(table) == 1
    row = table.iloc[0]
    assert (int(row["t_prev"]), int(row["id_prev"]), int(row["t_next"]), int(row["id_next"])) == (0, kept_parent, 1, 5)
    kept_weight = weight_in_first_tile if kept_parent == 1 else weight_in_second_tile
    assert float(row["weight"]) == kept_weight


def test_equal_weights_go_to_the_later_cell_s_owner():
    # the later cell sits at col 150, tile 1's core; both parents' links weigh the same, so 'the lowest tile
    # index' would keep the link from tile 0
    cells = centroids_at({(0, 1): 90.0, (0, 2): 110.0, (1, 5): 150.0})
    tile0 = edges([(0, 1, 1, 5, 0.5)])
    tile1 = edges([(0, 2, 1, 5, 0.5)])
    table, conflicts = trk.stitch([tile0, tile1], cells, two_tiles())
    assert conflicts == 1 and rows_of(table) == [(0, 2, 1, 5, 0.5)]
    # and with the later cell in tile 0's core it is tile 0's link that stays
    cells = centroids_at({(0, 1): 90.0, (0, 2): 110.0, (1, 5): 50.0})
    table, _ = trk.stitch([tile0, tile1], cells, two_tiles())
    assert rows_of(table) == [(0, 1, 1, 5, 0.5)]


def test_with_no_other_reason_the_lowest_tile_wins():
    plan = trk._make_plan(1, 3, 20, (100, 300))  # cores [0, 100), [100, 200), [200, 300)
    cells = centroids_at({(0, 1): 150.0, (0, 2): 250.0, (1, 5): 50.0})  # the later cell is in tile 0
    tile1 = edges([(0, 1, 1, 5, 0.5)])
    tile2 = edges([(0, 2, 1, 5, 0.5)])
    table, conflicts = trk.stitch([edges([]), tile1, tile2], cells, plan)
    assert conflicts == 1 and rows_of(table) == [(0, 1, 1, 5, 0.5)]


def test_a_division_is_not_a_conflict():
    cells = centroids_at({(0, 1): 95.0, (1, 1): 96.0, (1, 2): 99.0, (0, 2): 30.0, (1, 3): 31.0})
    tile0 = edges([(0, 2, 1, 3, 0.8), (0, 1, 1, 2, 0.6), (0, 1, 1, 1, 0.7)])  # offered out of order
    table, conflicts = trk.stitch([tile0, edges([])], cells, two_tiles())
    assert conflicts == 0
    assert rows_of(table) == [(0, 1, 1, 1, 0.7), (0, 1, 1, 2, 0.6), (0, 2, 1, 3, 0.8)]  # sorted by t_next, id_next


def test_an_edge_naming_a_cell_with_no_centroid_is_refused_with_the_cell():
    cells = centroids_at({(0, 1): 95.0})
    with pytest.raises(ValueError, match=r"\(t=1, id=9\).*no centroid"):
        trk.stitch([edges([(0, 1, 1, 9, 0.5)]), edges([])], cells, two_tiles())


def spread_cells(n: int, shape=(2048, 2048)) -> pd.DataFrame:
    """*n* cells in frame 0, spread over the field with no two alike."""
    i = np.arange(n)
    return centroid_table(np.column_stack([(i * 37 + 11) % shape[0], (i * 53 + 7) % shape[1]]).astype(float))


def test_the_default_threshold_is_the_tracking_constant():
    n = tt.TILE_MAX_CELLS
    assert trk.plan_tiles(spread_cells(n), (2048, 2048)) is None
    plan = trk.plan_tiles(spread_cells(n + 1), (2048, 2048))
    assert plan is not None and (plan.rows, plan.cols) == (1, 2)


@pytest.mark.parametrize("tall", [False, True])
def test_a_cell_on_a_window_s_upper_edge_is_not_in_it(tall):
    # tile 0's window ends at 264 along the long side (core 200 plus the 64 px overlap): a cell at 264.0 is outside
    points = [(50, 10), (50, 20), (50, 30), (50, 264.0)]
    shape = (200, 400)
    if tall:
        points = [(c, r) for r, c in points]
        shape = (400, 200)
    plan = trk.plan_tiles(centroid_table(points), shape, max_cells=3)
    assert (plan.rows, plan.cols) == ((2, 1) if tall else (1, 2))
    assert plan.window(0) == ((0, 264, 0, 200) if tall else (0, 200, 0, 264))


def test_a_core_of_exactly_twice_the_overlap_is_accepted():
    # 128 px high, overlap 64: the single row of a 1 x 2 grid is a core of exactly 2 * 64
    cells = centroid_table([(5 + 118 * (i % 5) / 4, 2000 * i / 500) for i in range(500)])
    assert trk.overlap_px(cells) == 64
    plan = trk.plan_tiles(cells, (128, 2000), max_cells=400)
    assert (plan.rows, plan.cols) == (1, 2)
    # one pixel less and the same field is refused
    with pytest.raises(trk.FieldSkipped, match="too dense to tile: a 1 × 1 grid"):
        trk.plan_tiles(cells, (127, 2000), max_cells=400)


def test_stitch_refuses_a_tile_list_that_does_not_match_the_plan():
    cells = centroids_at({(0, 1): 95.0, (1, 1): 96.0})
    plan = trk._make_plan(1, 3, 20, (100, 300))
    one = edges([(0, 1, 1, 1, 0.5)])
    with pytest.raises(ValueError, match=r"1 edge tables for a 1 × 3 plan of 3 tiles"):
        trk.stitch([one], cells, plan)
    with pytest.raises(ValueError, match=r"4 edge tables for a 1 × 3 plan of 3 tiles"):
        trk.stitch([one, one, one, one], cells, plan)
    table, _ = trk.stitch([one, edges([]), edges([])], cells, plan)
    assert rows_of(table) == [(0, 1, 1, 1, 0.5)]


def test_a_link_one_tile_lists_twice_is_one_link_and_no_conflict():
    cells = centroids_at({(0, 1): 95.0, (1, 1): 96.0})
    twice = edges([(0, 1, 1, 1, 0.5), (0, 1, 1, 1, 0.5)])
    table, conflicts = trk.stitch([twice, edges([])], cells, two_tiles())
    assert conflicts == 0 and rows_of(table) == [(0, 1, 1, 1, 0.5)]


# ── linking and mapping (B3, B7) ─────────────────────────────────────────────


class FakeGraph:
    """The two things :func:`graph_to_edges` asks of a ``networkx.DiGraph``: ``nodes[n]`` and ``edges(data=True)``."""

    def __init__(self, nodes: dict, edge_list: list):
        self.nodes = nodes
        self._edges = edge_list

    def edges(self, data=False):
        return [(u, v, dict(d)) for u, v, d in self._edges]


def _shuffled_nodes_and_edges():
    # node ids are not in frame or label order, and the labels are not in node-id order: a mapper that reads a
    # node id as a cell, or the node order as time, yields other pairs than the node attributes say
    nodes = {
        10: {"time": 0, "label": 5, "weight": 1.0},
        3: {"time": 1, "label": 2, "weight": 1.0},
        7: {"time": 1, "label": 9, "weight": 1.0},
        1: {"time": 2, "label": 4, "weight": 1.0},
    }
    return nodes, [(3, 1, {}), (10, 7, {}), (10, 3, {})]


def test_a_graph_is_read_by_time_and_label_never_by_node_order():
    nx = pytest.importorskip("networkx")
    nodes, edge_list = _shuffled_nodes_and_edges()
    graph = nx.DiGraph()
    for node, attrs in nodes.items():
        graph.add_node(node, **attrs)
    for u, v, attrs in edge_list:
        graph.add_edge(u, v, **attrs)
    table = trk.graph_to_edges(graph)
    assert list(table.columns) == list(trk.EDGE_COLUMNS)
    assert [str(d) for d in table.dtypes] == ["int64", "int64", "int64", "int64", "float64"]
    assert sorted((a, b, c, d) for a, b, c, d, _ in rows_of(table)) == [(0, 5, 1, 2), (0, 5, 1, 9), (1, 2, 2, 4)]
    # and the same through the stand-in the other tests use
    again = trk.graph_to_edges(FakeGraph(*_shuffled_nodes_and_edges()))
    assert sorted((a, b, c, d) for a, b, c, d, _ in rows_of(again)) == [(0, 5, 1, 2), (0, 5, 1, 9), (1, 2, 2, 4)]


def _constant_weight_nodes():
    # Trackastra 0.5.3 gives every node weight 1 (tracking/tracking.py): it is not a score
    return {
        1: {"time": 0, "label": 1, "weight": 1},
        2: {"time": 1, "label": 1, "weight": 1},
        3: {"time": 1, "label": 2, "weight": 1},
    }


def test_an_edge_s_weight_is_its_own_and_a_missing_one_is_nan_never_the_node_s():
    graph = FakeGraph(_constant_weight_nodes(), [(1, 2, {"weight": 0.9}), (1, 3, {})])
    weights = trk.graph_to_edges(graph)["weight"].tolist()
    assert weights[0] == 0.9 and np.isnan(weights[1])  # a node-weight fallback would give 1.0
    # the same through a real networkx graph, which stores an edge's attributes the way the stand-in does
    nx = pytest.importorskip("networkx")
    real = nx.DiGraph()
    for node, attrs in _constant_weight_nodes().items():
        real.add_node(node, **attrs)
    real.add_edge(1, 2, weight=0.9)
    real.add_edge(1, 3)
    again = trk.graph_to_edges(real)["weight"].tolist()
    assert again[0] == 0.9 and np.isnan(again[1])


def test_a_graph_with_no_edges_is_an_empty_edge_table():
    table = trk.graph_to_edges(FakeGraph({1: {"time": 0, "label": 1}}, []))
    assert len(table) == 0 and list(table.columns) == list(trk.EDGE_COLUMNS)
    assert [str(d) for d in table.dtypes] == ["int64", "int64", "int64", "int64", "float64"]


def test_an_edge_that_does_not_run_forward_in_time_is_refused():
    nodes = {1: {"time": 2, "label": 1}, 2: {"time": 2, "label": 2}}
    with pytest.raises(tt.TrackFormatError, match=r"from frame 2 \(label 1\) to frame 2 \(label 2\)"):
        trk.graph_to_edges(FakeGraph(nodes, [(1, 2, {})]))
    nodes = {1: {"time": 3, "label": 1}, 2: {"time": 1, "label": 2}}
    with pytest.raises(tt.TrackFormatError, match="does not run forward"):
        trk.graph_to_edges(FakeGraph(nodes, [(1, 2, {})]))


TPS = ["T1", "T2", "T3"]


def _with_positions(links: pd.DataFrame) -> pd.DataFrame:
    return links.assign(corrected_row_px=0.0, corrected_col_px=0.0)


def test_a_cell_walking_across_a_tile_boundary_has_one_track_id():
    """B5's walking cell, through ``stitch``, :func:`edges_to_links` and C7's ``derive_track_columns``. Cell 2
    stays inside tile 0 beside it, so a track number that is merely the same for everything fails."""
    cells = centroids_at({(0, 1): 95.0, (1, 1): 105.0, (2, 1): 115.0, (0, 2): 20.0, (1, 2): 21.0, (2, 2): 22.0})
    tile0 = edges([(0, 1, 1, 1, 0.9), (1, 1, 2, 1, 0.7), (0, 2, 1, 2, 0.8), (1, 2, 2, 2, 0.8)])
    tile1 = edges([(0, 1, 1, 1, 0.5), (1, 1, 2, 1, 0.3)])
    table, conflicts = trk.stitch([tile0, tile1], cells, two_tiles())
    assert conflicts == 0 and len(table) == 4
    ids = [np.array([1, 2])] * 3
    links = trk.edges_to_links(table, ids, TPS, "001")
    derived = tt.derive_track_columns(_with_positions(links), TPS)
    by_cell = {(int(r.timepoint[1:]), int(r.nucleus_id)): int(r.track_id) for r in derived.itertuples()}
    assert by_cell == {(1, 1): 1, (2, 1): 1, (3, 1): 1, (1, 2): 2, (2, 2): 2, (3, 2): 2}
    assert set(derived["track_n_cells"]) == {3}


def test_every_cell_gets_a_row():
    # the masks hold cells 1, 2 and 3 in both frames; the linker's graph leaves cell 3 out altogether
    table = edges([(0, 1, 1, 1, 0.9), (0, 2, 1, 2, 0.8)])
    ids = [np.array([1, 2, 3]), np.array([1, 2, 3])]
    links = trk.edges_to_links(table, ids, ["T1", "T2"], "A")
    assert list(links.columns) == ["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id"]
    assert [str(d) for d in links.dtypes] == ["string", "string", "Int64", "string", "Int64"]
    rows = [
        (
            r.fov,
            r.timepoint,
            int(r.nucleus_id),
            None if pd.isna(r.prev_timepoint) else r.prev_timepoint,
            None if pd.isna(r.prev_nucleus_id) else int(r.prev_nucleus_id),
        )
        for r in links.itertuples()
    ]
    assert rows == [
        ("A", "T1", 1, None, None),
        ("A", "T1", 2, None, None),
        ("A", "T1", 3, None, None),
        ("A", "T2", 1, "T1", 1),
        ("A", "T2", 2, "T1", 2),
        ("A", "T2", 3, None, None),
    ]
    derived = tt.derive_track_columns(_with_positions(links), ["T1", "T2"])
    three = derived[derived["nucleus_id"] == 3]
    assert len(three) == 2  # the unlinked cell has both its rows, in two tracks of one cell each
    assert three["track_n_cells"].tolist() == [1, 1] and three["track_id"].nunique() == 2
    assert set(three["track_id"]).isdisjoint(set(derived[derived["nucleus_id"] != 3]["track_id"]))


def test_a_division_gives_two_rows_one_predecessor():
    table = edges([(0, 1, 1, 4, 0.9), (0, 1, 1, 5, 0.9)])
    links = trk.edges_to_links(table, [np.array([1]), np.array([4, 5])], ["T1", "T2"], "A")
    daughters = links[links["timepoint"] == "T2"]
    assert daughters["nucleus_id"].tolist() == [4, 5]
    assert daughters["prev_timepoint"].tolist() == ["T1", "T1"]
    assert daughters["prev_nucleus_id"].tolist() == [1, 1]
    assert links["prev_nucleus_id"].isna().tolist() == [True, False, False]


def test_an_edge_to_a_cell_that_is_not_in_the_masks_is_refused():
    ids = [np.array([1, 2]), np.array([1, 2])]
    with pytest.raises(tt.TrackFormatError, match=r"named the cell \('A', 'T2', 7\)"):
        trk.edges_to_links(edges([(0, 1, 1, 7, 0.5)]), ids, ["T1", "T2"], "A")
    with pytest.raises(tt.TrackFormatError, match=r"named the cell \('A', 'T1', 9\)"):
        trk.edges_to_links(edges([(0, 9, 1, 1, 0.5)]), ids, ["T1", "T2"], "A")


def test_a_cell_that_is_the_later_cell_of_two_edges_is_refused():
    ids = [np.array([1, 2]), np.array([1, 2])]
    with pytest.raises(tt.TrackFormatError, match=r"\('A', 'T2', 1\) is the later cell of two links"):
        trk.edges_to_links(edges([(0, 1, 1, 1, 0.5), (0, 2, 1, 1, 0.4)]), ids, ["T1", "T2"], "A")


def test_no_edges_still_gives_every_cell_a_row():
    links = trk.edges_to_links(edges([]), [np.array([1]), np.array([1, 2])], ["T1", "T2"], "A")
    assert len(links) == 3 and links["prev_nucleus_id"].isna().all() and links["prev_timepoint"].isna().all()


# the stand-in Trackastra and Torch ------------------------------------------


@pytest.fixture
def linker(weights, monkeypatch):
    """Weights on disk for ``general_2d``, and stand-in ``torch`` and ``trackastra.model`` modules in
    ``sys.modules``. Returns ``(constructions, tracks, cuda)``: each ``from_pretrained`` call, each ``track`` call,
    and a one-item list that sets what ``torch.cuda.is_available()`` says."""
    import sys
    import types

    put_model(weights, "general_2d")
    monkeypatch.setattr(trk, "_LOADED_MODELS", {})
    constructions: list[tuple] = []
    tracks: list[tuple] = []
    cuda = [False]

    class Model:
        def track(self, images, labels, mode="greedy", progbar_class=None):
            tracks.append((images, labels, mode, progbar_class))
            graph = FakeGraph(
                {1: {"time": 0, "label": 3, "weight": 1}, 2: {"time": 1, "label": 8, "weight": 1}},
                [(1, 2, {"weight": 0.75})],
            )
            return graph, labels

    class Trackastra:
        @staticmethod
        def from_pretrained(name, device="cuda", download_dir=None):
            constructions.append((name, device, download_dir))
            return Model()

    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(is_available=lambda: cuda[0])
    package = types.ModuleType("trackastra")
    model = types.ModuleType("trackastra.model")
    model.Trackastra = Trackastra
    package.model = model
    monkeypatch.setitem(sys.modules, "motile", types.ModuleType("motile"))
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "trackastra", package)
    monkeypatch.setitem(sys.modules, "trackastra.model", model)
    return constructions, tracks, cuda


def test_link_stack_passes_the_root_as_download_dir(weights, linker):
    constructions, tracks, _cuda = linker
    images, labels = np.zeros((2, 4, 4), np.float32), np.zeros((2, 4, 4), np.int32)
    first = trk.link_stack(images, labels, mode="ilp", model="general_2d", device="cpu")
    second = trk.link_stack(images, labels, mode="greedy", model="general_2d", device="cpu")
    assert constructions == [("general_2d", "cpu", str(weights))]  # the root, not <root>/general_2d; built once
    assert [t[2] for t in tracks] == ["ilp", "greedy"] and tracks[0][0] is images and tracks[0][1] is labels
    assert rows_of(first) == [(0, 3, 1, 8, 0.75)] and rows_of(second) == rows_of(first)


def test_link_stack_resolves_auto_to_the_device_torch_reports(linker):
    constructions, _tracks, cuda = linker
    arrays = (np.zeros((2, 4, 4)), np.zeros((2, 4, 4), np.int32))
    trk.link_stack(*arrays, mode="greedy", model="general_2d")
    cuda[0] = True
    trk.link_stack(*arrays, mode="greedy", model="general_2d")
    assert [c[1] for c in constructions] == ["cpu", "cuda"]  # one model per (name, device)


def test_link_stack_asks_for_weights_before_importing_trackastra(weights, monkeypatch):
    import sys

    (weights / "general_2d").mkdir(parents=True)  # an empty folder holds no weights
    imported: list[str] = []

    class Recorder:
        """A ``sys.meta_path`` finder that records an import of torch or trackastra and finds nothing."""

        @staticmethod
        def find_spec(name, path=None, target=None):
            if name.split(".")[0] in ("torch", "trackastra", "motile"):
                imported.append(name)
            return None

    for name in [n for n in sys.modules if n.split(".")[0] in ("torch", "trackastra", "motile")]:
        monkeypatch.delitem(sys.modules, name)  # so that an import has to go through the finders
    monkeypatch.setattr(sys, "meta_path", [Recorder, *sys.meta_path])
    arrays = (np.zeros((1, 2, 2)), np.zeros((1, 2, 2), np.int32))
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.link_stack(*arrays, mode="ilp", model="general_2d")
    assert str(err.value).startswith("weights for general_2d are not on this host: run Bootstrap")
    assert imported == []


@pytest.mark.parametrize("name", ["torch", "trackastra"])
def test_a_package_that_cannot_be_imported_is_tracking_unavailable(linker, monkeypatch, name):
    import sys

    monkeypatch.setitem(sys.modules, name, None)  # an import now raises ImportError
    if name == "trackastra":
        monkeypatch.setitem(sys.modules, "trackastra.model", None)
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.link_stack(np.zeros((1, 2, 2)), np.zeros((1, 2, 2), np.int32), mode="greedy", model="general_2d")
    assert str(err.value) == f"the tracking environment cannot import {name}: run Bootstrap"


def test_ilp_without_motile_is_tracking_unavailable_and_greedy_does_not_need_it(linker, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "motile", None)  # an import now raises ImportError
    arrays = (np.zeros((1, 2, 2)), np.zeros((1, 2, 2), np.int32))
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.link_stack(*arrays, mode="ilp", model="general_2d", device="cpu")
    assert str(err.value) == "the tracking environment cannot import motile (needed for mode ilp): run Bootstrap"
    assert linker[0] == []  # nothing was loaded
    assert len(trk.link_stack(*arrays, mode="greedy", model="general_2d", device="cpu")) == 1


@pytest.mark.parametrize("has_gpu", [False, True])
def test_cuda_is_refused_on_a_host_without_a_gpu(linker, has_gpu):
    constructions, _tracks, cuda = linker
    cuda[0] = has_gpu
    arrays = (np.zeros((1, 2, 2)), np.zeros((1, 2, 2), np.int32))
    if has_gpu:
        trk.link_stack(*arrays, mode="greedy", model="general_2d", device="cuda")
        assert [c[1] for c in constructions] == ["cuda"]
        return
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.link_stack(*arrays, mode="greedy", model="general_2d", device="cuda")
    assert str(err.value) == "cuda was asked for but this host has no usable GPU"
    assert constructions == []  # no model was loaded under a device it would not run on


def test_an_unknown_mode_is_refused_before_anything_is_imported(monkeypatch):
    import sys

    for name in ("torch", "trackastra", "trackastra.model"):
        monkeypatch.setitem(sys.modules, name, None)
    arrays = (np.zeros((1, 2, 2)), np.zeros((1, 2, 2), np.int32))
    with pytest.raises(ValueError, match=r"unknown tracking mode 'fast'; the modes are greedy, greedy_nodiv, ilp"):
        trk.link_stack(*arrays, mode="fast", model="general_2d")
    with pytest.raises(ValueError, match=r"unknown tracking device 'tpu'; the devices are auto, cpu, cuda"):
        trk.link_stack(*arrays, mode="greedy", model="general_2d", device="tpu")


@pytest.mark.real_linker
@pytest.mark.parametrize("mode", ["greedy", "ilp"])
def test_link_stack_links_synthetic_discs_with_the_real_trackastra(mode):
    """Needs Trackastra, Torch and weights on this host (a bootstrapped one), and motile for ``ilp``: skips
    everywhere else, with the reason. The frames are this test's own; A5's self-test frames are not built yet."""
    real_linker.require_real_linker("general_2d", motile=mode == "ilp")
    yy, xx = np.mgrid[:128, :128]
    centres = {1: (30, 30), 2: (30, 90), 3: (90, 60)}
    frames = []
    for shift in (0, 3):
        labels = np.zeros((128, 128), np.int32)
        for label, (r, c) in centres.items():
            labels[(yy - r - shift) ** 2 + (xx - c - shift) ** 2 <= 36] = label
        frames.append(labels)
    labels = np.stack(frames)
    images = (labels > 0).astype(np.float32) * 100
    try:
        got = trk.link_stack(images, labels, mode=mode, model="general_2d", device="cpu")
    except (FileNotFoundError, trk.TrackingUnavailable) as err:  # a malformed weights folder, or a broken solver
        real_linker.unavailable(f"this host's tracking install is not usable: {err}")
    pairs = sorted(tuple(int(v) for v in row) for row in got[["t_prev", "id_prev", "t_next", "id_next"]].to_numpy())
    assert pairs == [(0, 1, 1, 1), (0, 2, 1, 2), (0, 3, 1, 3)]


def test_unsorted_cell_ids_are_read_as_the_sorted_set_they_are():
    # a caller that passes ids in label-image order would otherwise get rows (and a lookup) in the wrong order
    table = edges([(0, 2, 1, 3, 0.5)])
    links = trk.edges_to_links(table, [np.array([5, 2, 9]), np.array([3, 1])], ["T1", "T2"], "A")
    assert links["nucleus_id"].tolist() == [2, 5, 9, 1, 3]
    assert links["prev_nucleus_id"].isna().tolist() == [True, True, True, True, False]
    assert int(links["prev_nucleus_id"].iloc[4]) == 2
    assert links["timepoint"].tolist() == ["T1", "T1", "T1", "T2", "T2"]


def test_a_cell_id_listed_twice_in_a_frame_is_one_cell():
    links = trk.edges_to_links(edges([]), [np.array([4, 4, 1])], ["T1"], "A")
    assert links["nucleus_id"].tolist() == [1, 4]


@pytest.mark.parametrize("bad", [0, -4])
def test_a_cell_id_that_is_not_positive_is_refused(bad):
    with pytest.raises(tt.TrackFormatError, match=rf"frame T2 of field 'A' lists the cell id {bad}"):
        trk.edges_to_links(edges([]), [np.array([1]), np.array([bad, 2])], ["T1", "T2"], "A")


# ---- A5: the self-test (the --self_test command's own test lands with B8) -------------------------------------------


def _nearest_centroid_linker(images, labels, *, mode, model, device="auto"):
    """A stand-in for ``link_stack`` that is right by construction: each frame-1 disc to the nearest frame-0 centre."""
    cells = trk.cell_centroids(labels)
    first, second = cells[cells["t"] == 0], cells[cells["t"] == 1]
    rows = []
    for _, cell in second.iterrows():
        dist = (first["row"] - cell["row"]) ** 2 + (first["col"] - cell["col"]) ** 2
        rows.append((0, int(first["nucleus_id"].iloc[int(np.argmin(dist.to_numpy()))]), 1, int(cell["nucleus_id"]), 1.0))
    return edges(rows)


def test_the_self_test_frames_are_what_the_spec_says():
    images, labels, expected = trk.selftest_frames()
    assert (images.shape, images.dtype, labels.shape, labels.dtype) == ((2, 128, 128), np.float32, (2, 128, 128), np.int32)
    assert expected == {4: 1, 6: 2, 1: 3, 5: 4, 2: 5, 3: 6}
    assert sorted(np.unique(labels[0]).tolist()) == [0, 1, 2, 3, 4, 5, 6]
    assert sorted(np.unique(labels[1]).tolist()) == [0, 1, 2, 3, 4, 5, 6]
    assert set(np.unique(images).tolist()) == {100.0, 1000.0}
    assert bool(((images == 1000.0) == (labels > 0)).all())
    cells = trk.cell_centroids(labels)
    first = cells[cells["t"] == 0].set_index("nucleus_id")
    second = cells[cells["t"] == 1].set_index("nucleus_id")
    assert (first.loc[1, "row"], first.loc[1, "col"]) == (20.0, 20.0)
    assert (second.loc[4, "row"], second.loc[4, "col"]) == (23.0, 20.0)   # frame-0 disc 1 moved by (+3, 0)
    assert (second.loc[2, "row"], second.loc[2, "col"]) == (64.0, 93.0)   # frame-0 disc 5 moved by (0, -5)
    assert set(first["area"]) == set(second["area"]) and len(set(first["area"])) == 1 and first["area"].iloc[0] > 100


def test_the_self_test_frames_cannot_be_paired_by_label():
    _, labels, expected = trk.selftest_frames()
    assert [k for k, v in expected.items() if k == v] == []     # pairing label k with label k is right for none
    cells = trk.cell_centroids(labels)
    first, second = cells[cells["t"] == 0], cells[cells["t"] == 1]
    nearest = {}
    for _, cell in second.iterrows():
        dist = (first["row"] - cell["row"]) ** 2 + (first["col"] - cell["col"]) ** 2
        nearest[int(cell["nucleus_id"])] = int(first["nucleus_id"].iloc[int(np.argmin(dist.to_numpy()))])
    assert nearest == expected


def test_self_test_passes_a_linker_that_pairs_by_position(monkeypatch):
    monkeypatch.setattr(trk, "link_stack", _nearest_centroid_linker)
    assert trk.self_test() == {"greedy": "ok", "ilp": "ok"}


def test_self_test_names_the_pairs_of_a_linker_that_pairs_by_label(monkeypatch):
    def by_label(images, labels, *, mode, model, device="auto"):
        return edges([(0, k, 1, k, 1.0) for k in range(1, 7)])

    monkeypatch.setattr(trk, "link_stack", by_label)
    got = trk.self_test(("greedy",))
    assert list(got) == ["greedy"]
    assert got["greedy"].startswith("wrong pairing: [(0, 1, 1, 1), (0, 2, 1, 2), (0, 3, 1, 3), (0, 4, 1, 4), (0, 5, 1, 5), (0, 6, 1, 6)]")


def test_self_test_reports_a_failing_mode_without_raising(monkeypatch):
    def only_greedy(images, labels, *, mode, model, device="auto"):
        if mode == "ilp":
            raise RuntimeError("boom")
        return _nearest_centroid_linker(images, labels, mode=mode, model=model, device=device)

    monkeypatch.setattr(trk, "link_stack", only_greedy)
    assert trk.self_test() == {"greedy": "ok", "ilp": "RuntimeError: boom"}


def test_self_test_asks_for_each_mode_with_the_general_model_on_the_given_device(monkeypatch):
    asked = []

    def spy(images, labels, *, mode, model, device="auto"):
        asked.append((mode, model, device))
        return _nearest_centroid_linker(images, labels, mode=mode, model=model, device=device)

    monkeypatch.setattr(trk, "link_stack", spy)
    trk.self_test()
    assert asked == [("greedy", "general_2d", "cpu"), ("ilp", "general_2d", "cpu")]
    asked.clear()
    trk.self_test(("greedy",), device="cuda")
    assert asked == [("greedy", "general_2d", "cuda")]


def test_self_test_refuses_a_linker_that_adds_an_edge_beyond_the_right_six(monkeypatch):
    def with_extra(images, labels, *, mode, model, device="auto"):
        right = _nearest_centroid_linker(images, labels, mode=mode, model=model, device=device)
        return pd.concat([right, edges([(0, 1, 1, 2, 0.1)])], ignore_index=True)

    monkeypatch.setattr(trk, "link_stack", with_extra)
    got = trk.self_test(("greedy",))
    assert got["greedy"].startswith("wrong pairing: ")
    assert "(0, 1, 1, 2)" in got["greedy"]


def test_self_test_refuses_a_right_pairing_in_the_wrong_frames(monkeypatch):
    def shifted(images, labels, *, mode, model, device="auto"):
        right = _nearest_centroid_linker(images, labels, mode=mode, model=model, device=device)
        return right.assign(t_prev=1, t_next=2)

    monkeypatch.setattr(trk, "link_stack", shifted)
    assert trk.self_test(("greedy",))["greedy"].startswith("wrong pairing: [(1, 1, 2, 4), (1, 2, 2, 6)")


def test_the_marker_records_the_device_it_was_given(tmp_path):
    import json

    marker = tmp_path / "m"
    assert trk.write_selftest_marker(marker, {"greedy": "ok"}, {}, device="cuda") is True
    assert json.loads(marker.read_text())["device"] == "cuda"


def test_the_marker_is_not_written_when_a_mode_fails(tmp_path):
    marker = tmp_path / ".allwell_track_selftest"
    marker.write_text("{}")                       # a marker from an earlier, passing run
    versions = {"trackastra": "0.5.3", "motile": "0.4.0", "torch": "2.4.1"}
    assert trk.write_selftest_marker(marker, {"greedy": "ok", "ilp": "AttributeError: x"}, versions) is False
    assert not marker.exists()
    assert trk.write_selftest_marker(tmp_path / "fresh", {"greedy": "ok", "ilp": "wrong pairing: []"}, versions) is False
    assert not (tmp_path / "fresh").exists()


def test_the_marker_is_not_written_for_no_results_at_all(tmp_path):
    assert trk.write_selftest_marker(tmp_path / "m", {}, {}) is False      # nothing tested is not a pass
    assert not (tmp_path / "m").exists()


def test_the_marker_holds_the_versions_the_readiness_helper_reads(tmp_path):
    import json
    from datetime import datetime

    marker = tmp_path / ".allwell_track_selftest"
    versions = {"trackastra": "0.5.3", "motile": "", "torch": "2.4.1"}
    assert trk.write_selftest_marker(marker, {"greedy": "ok", "ilp": "ok"}, versions) is True
    data = json.loads(marker.read_text())
    assert data["versions"] == versions
    assert data["result"] == "ok"
    assert data["format_version"] == 1
    assert data["modes"] == {"greedy": "ok", "ilp": "ok"}
    assert data["device"] == "cpu"
    assert set(data) == {"format_version", "result", "modes", "versions", "device", "written_at"}
    assert datetime.fromisoformat(data["written_at"]).utcoffset().total_seconds() == 0


def test_linker_versions_are_empty_for_what_is_not_installed(monkeypatch):
    import importlib.metadata as md

    def version(name):
        if name == "motile":
            raise md.PackageNotFoundError(name)
        return {"trackastra": "0.5.3", "torch": "2.4.1"}[name]

    monkeypatch.setattr(md, "version", version)
    assert trk.linker_versions() == {"trackastra": "0.5.3", "motile": "", "torch": "2.4.1"}


@pytest.mark.real_linker
def test_the_real_linker_passes_the_self_test():
    real_linker.require_real_linker("general_2d", motile=True)
    assert trk.self_test() == {"greedy": "ok", "ilp": "ok"}


# ---- B8: the command for one well, its exit codes, its progress lines, and the self-test and fetch commands ----------

from tests import _track_well_fixture as wf  # noqa: E402


TOO_BIG_ID_SENTENCE = "field 1 has a nucleus id of 1000000, above the 999999 an exported id can hold"


def _stub_run(monkeypatch):
    return wf.install_stubs(monkeypatch)


def _run(tmp_path, *extra, well_dir="well", tracks="tracks", **build):
    """Build the well under *well_dir* and run ``main`` on it; returns ``(exit code, tracks dir)``."""
    in_zip, out_zip = wf.build_well(tmp_path / well_dir, **build)
    tracks_dir = tmp_path / tracks
    return trk.main(wf.argv(in_zip, out_zip, tracks_dir, *extra)), tracks_dir


def _links_of(tracks_dir) -> pd.DataFrame:
    return tt.read_links(tt.links_path(tracks_dir, wf.WELL))


def _record_of(tracks_dir) -> dict:
    return tt.read_record(tt.record_path(tracks_dir, wf.WELL))


def _bytes_of(tracks_dir) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(tracks_dir.iterdir())}


def test_the_three_files_are_written_and_read_back(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)
    code, tracks_dir = _run(tmp_path)
    assert code == 0
    assert sorted(p.name for p in tracks_dir.iterdir()) == [
        "A01_exchange.zip", "A01_links.csv.gz", "A01_record.json", "A01_tracks.csv.gz",
    ]
    links = _links_of(tracks_dir)
    assert len(links) == 3 * 6 + 3 * 5  # one row per mask of both fields
    by_cell = {(r.fov, r.timepoint, int(r.nucleus_id)): int(r.track_id) for r in links.itertuples()}
    assert by_cell[("1", "T1", 2)] == 2 and by_cell[("1", "T6", 3)] == 3
    assert by_cell[("2", "T1", 1)] == 4 and by_cell[("2", "T3", 1)] == 4
    assert by_cell[("2", "T5", 1)] == 7 and by_cell[("2", "T6", 3)] == 9  # after the gap, a new track each
    record = _record_of(tracks_dir)
    assert record["fields"]["2"]["status"] == "tracked"
    assert record["fields"]["2"]["tiling"] is None
    assert record["fields"]["2"]["gaps"] == ["T4"]
    assert record["fields"]["2"]["timepoints"] == ["T1", "T2", "T3", "T5", "T6"]
    assert record["timepoints"] == list(wf.WELL_TIMEPOINTS)
    assert linker.fields_linked() == [10, 12, 12]  # field 1 in one run; field 2 in two, never across T4


def test_the_record_holds_what_the_step_was_asked_and_what_it_found(tmp_path, monkeypatch):
    _stub_run(monkeypatch)
    code, tracks_dir = _run(tmp_path, "--mode", "ilp", "--model", "ctc", "--interval_min", "7.5",
                            "--no_division_filter")
    assert code == 0
    record = _record_of(tracks_dir)
    assert record["provenance"] == {
        "mode": "ilp", "model": "ctc", "drift_correction": False, "division_filter": False,
        "weights_hash": "0123456789abcdef0123",
        "trackastra_version": "0.5.3", "frame_interval_min": 7.5, "nuclear_token": "DAPI",
        "z": {"handling": None, "plane_index": None, "range_index": None, "step_every": 1, "phase_plane": False},
    }
    assert record["parameters"] == {
        "edge_margin_px": 15, "tile_max_cells": 400, "node_id_base": 1_000_000,
        "drift_sign": "corrected = raw + drift", "drift_axes": ["y", "x"], "filename_schema": wf.SCHEMA,
        "filename_sep": "_", "um_per_px": None, "um_per_plane_index": None, "distances_3d_reason": None,
    }
    entry = record["fields"]["1"]
    assert entry["shape_px"] == [48, 48] and entry["n_cells"] == 18 and entry["n_unlinked"] == 0
    assert entry["drift"]["T3"] == [0.0, 0.0] and entry["drift_not_estimated"] == []
    assert entry["n_two_parent_conflicts"] == 0 and entry["n_cells_shifted_out"] == 0 and entry["reason"] is None
    assert entry["n_divisions_dropped"] is None               # the cleanup was off: nothing was counted, not zero
    digests = tt.field_digests(tmp_path / "well" / "A01_out.zip", schema=wf.SCHEMA, sep="_")
    assert entry["labels_digest"] == digests["1"]


def test_the_printed_lines_are_the_two_formats(tmp_path, monkeypatch, capsys):
    _stub_run(monkeypatch)
    code, _ = _run(tmp_path)
    assert code == 0
    assert capsys.readouterr().out.splitlines() == [
        trk.PROGRESS_FIELD.format(well="A01", i=1, n=2),
        trk.PROGRESS_FIELD.format(well="A01", i=2, n=2),
        trk.PROGRESS_DONE.format(well="A01", k=2, n=2),
    ]
    assert trk.PROGRESS_FIELD == "Well {well}: tracking field {i} of {n}"
    assert trk.PROGRESS_DONE == "Well {well}: tracked {k} of {n} fields"


def test_what_the_linker_prints_does_not_reach_standard_output(tmp_path, monkeypatch, capsys):
    import logging

    linker = _stub_run(monkeypatch)
    root = logging.getLogger()
    handler = logging.StreamHandler(sys.stdout)  # what a library's basicConfig can leave behind, aimed at stdout
    before_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    def noisy(images, labels, **kwargs):
        print("already downloaded, skipping.")
        logging.getLogger("trackastra").info("INFO from the linker")
        return linker(images, labels, **kwargs)

    monkeypatch.setattr(trk, "link_stack", noisy)
    real_stdout = sys.stdout
    try:
        code, _ = _run(tmp_path)
        assert sys.stdout is real_stdout and handler.stream is real_stdout  # both put back
    finally:
        root.removeHandler(handler)
        root.setLevel(before_level)
    assert code == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "Well A01: tracking field 1 of 2", "Well A01: tracking field 2 of 2", "Well A01: tracked 2 of 2 fields",
    ]
    assert captured.err.count("already downloaded, skipping.") == 3  # one per call, all on stderr
    assert "INFO from the linker" in captured.err


def test_standard_output_is_restored_when_the_linker_raises(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)
    linker.raises[10] = RuntimeError("boom")
    real_stdout = sys.stdout
    code, _ = _run(tmp_path)
    assert code == 0 and sys.stdout is real_stdout


def test_link_stack_gives_trackastra_a_progress_bar_that_draws_nothing(weights, linker):
    _constructions, tracks, _cuda = linker
    trk.link_stack(np.zeros((2, 4, 4), np.float32), np.zeros((2, 4, 4), np.int32), mode="greedy",
                   model="general_2d", device="cpu")
    bar = tracks[0][3]
    assert bar is trk.NoProgress
    assert list(bar([1, 2, 3], desc="x", total=3)) == [1, 2, 3]
    with bar(total=2) as shown:
        assert shown.update(1) is None and shown.set_postfix(loss=0.5) is None and shown.close() is None


def test_a_second_run_with_nothing_changed_links_nothing(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)
    _, tracks_dir = _run(tmp_path)
    first = _bytes_of(tracks_dir)
    assert len(linker.calls) == 3
    code, _ = _run(tmp_path)
    assert code == 0
    assert len(linker.calls) == 3  # unchanged: the second run linked nothing
    assert _bytes_of(tracks_dir) == first


def _changed_field_one() -> dict:
    return {("1", "T3"): wf.discs("1", "T3", extra=((4, 44, 40),))}  # a fourth disc that exists at T3 only


def test_changing_one_field_s_labels_relinks_that_field_only(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)
    _, tracks_dir = _run(tmp_path)
    before = _links_of(tracks_dir)
    stored = ["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id", "corrected_row_px",
              "corrected_col_px"]
    linker.calls.clear()
    code, _ = _run(tmp_path, changed=_changed_field_one())
    assert code == 0
    assert linker.fields_linked() == [10]  # field 1's run only
    after = _links_of(tracks_dir)
    assert len(after) == len(before) + 1
    field_two_before = before[before["fov"] == "2"][stored].reset_index(drop=True)
    field_two_after = after[after["fov"] == "2"][stored].reset_index(drop=True)
    pd.testing.assert_frame_equal(field_two_after, field_two_before)


def test_changing_the_mode_relinks_everything(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)
    _run(tmp_path)
    linker.calls.clear()
    _, tracks_dir = _run(tmp_path, "--mode", "greedy_nodiv")
    assert linker.fields_linked() == [10, 12, 12]
    assert {call[2] for call in linker.calls} == {"greedy_nodiv"}
    assert _record_of(tracks_dir)["provenance"]["mode"] == "greedy_nodiv"


def test_carried_and_new_fields_are_numbered_as_one_well(tmp_path, monkeypatch):
    _stub_run(monkeypatch)
    _run(tmp_path)
    _, tracks_dir = _run(tmp_path, changed=_changed_field_one())  # field 1 gains a track, field 2 is carried
    links = _links_of(tracks_dir)
    ids = {fov: sorted(set(g["track_id"])) for fov, g in links.groupby("fov")}
    assert ids == {"1": [1, 2, 3, 4], "2": [5, 6, 7, 8, 9, 10]}  # field 2's ids moved up by one, none shared
    _, fresh_dir = _run(tmp_path, tracks="fresh", changed=_changed_field_one())
    pd.testing.assert_frame_equal(links, _links_of(fresh_dir))
    assert _bytes_of(tracks_dir) == _bytes_of(fresh_dir)


def test_a_field_that_raises_is_failed_and_the_well_goes_on(tmp_path, monkeypatch, capsys):
    linker = _stub_run(monkeypatch)
    linker.raises[10] = ValueError("boom")
    code, tracks_dir = _run(tmp_path)
    assert code == 0
    record = _record_of(tracks_dir)
    assert record["fields"]["1"]["status"] == "failed"
    assert record["fields"]["1"]["reason"] == "ValueError: boom"
    assert record["fields"]["1"]["n_cells"] == 0 and record["fields"]["1"]["labels_digest"] is not None
    assert record["fields"]["2"]["status"] == "tracked"
    assert set(_links_of(tracks_dir)["fov"]) == {"2"}
    captured = capsys.readouterr()
    assert "Traceback" in captured.err and "ValueError: boom" in captured.err  # the traceback is in the log
    assert captured.out.splitlines()[-1] == "Well A01: tracked 1 of 2 fields"


def _skipped_entry(fov: str, reason: str, digest: str) -> dict:
    return {
        "status": "skipped", "reason": reason, "timepoints": list(wf.FIELD_TIMEPOINTS[fov]), "gaps": [],
        "shape_px": None, "drift": {}, "drift_not_estimated": [], "tiling": None, "n_cells": 0, "n_unlinked": 0,
        "n_two_parent_conflicts": 0, "n_divisions_dropped": None, "n_cells_shifted_out": 0, "labels_digest": digest,
        "z_planes": None,
        "plane_index_by_timepoint": None, "shape_vox": None,
    }


def test_missing_weights_write_a_skipped_record_and_exit_3(tmp_path, monkeypatch, capsys):
    _stub_run(monkeypatch)
    _run(tmp_path)  # tables from an earlier run are removed by the skipped record
    message = "weights for general_2d are not on this host: run Bootstrap"

    def unavailable(model):
        raise trk.TrackingUnavailable(message)

    monkeypatch.setattr(trk, "weights_hash", unavailable)
    capsys.readouterr()
    code, tracks_dir = _run(tmp_path)
    assert code == 3
    record = _record_of(tracks_dir)
    digests = tt.field_digests(tmp_path / "well" / "A01_out.zip", schema=wf.SCHEMA, sep="_")
    assert record["fields"] == {fov: _skipped_entry(fov, message, digests[fov]) for fov in ("1", "2")}
    assert record["provenance"]["weights_hash"] is None
    assert not tt.links_path(tracks_dir, wf.WELL).exists() and not tt.tracks_path(tracks_dir, wf.WELL).exists()
    assert capsys.readouterr().out.splitlines() == ["Well A01: tracked 0 of 2 fields"]


def test_a_linker_that_is_unavailable_ends_the_well_with_every_field_skipped(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)
    message = "the tracking environment cannot import torch: run Bootstrap"
    linker.raises[12] = trk.TrackingUnavailable(message)  # field 1 links first, field 2 finds no torch
    code, tracks_dir = _run(tmp_path)
    assert code == 3
    record = _record_of(tracks_dir)
    assert {fov: (e["status"], e["reason"]) for fov, e in record["fields"].items()} == {
        "1": ("skipped", message), "2": ("skipped", message)}  # field 1, already linked, is skipped too
    assert record["provenance"]["weights_hash"] == "0123456789abcdef0123"
    assert not tt.links_path(tracks_dir, wf.WELL).exists()


def test_tile_max_cells_reaches_the_key_and_the_record(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)
    seen: list[int] = []
    real = trk.track_field

    def spy(stacks, well_timepoints, **kwargs):
        seen.append(kwargs["max_cells"])
        return real(stacks, well_timepoints, **kwargs)

    monkeypatch.setattr(trk, "track_field", spy)
    _, tracks_dir = _run(tmp_path, "--tile_max_cells", "5000")
    assert _record_of(tracks_dir)["parameters"]["tile_max_cells"] == 5000 and seen == [5000, 5000]
    linker.calls.clear()
    seen.clear()
    _, tracks_dir = _run(tmp_path, "--tile_max_cells", "4000")
    assert linker.fields_linked() == [10, 12, 12]  # every field again
    assert _record_of(tracks_dir)["parameters"]["tile_max_cells"] == 4000 and seen == [4000, 4000]
    linker.calls.clear()
    _run(tmp_path, "--tile_max_cells", "4000")
    assert linker.calls == []  # the same value, nothing to do


def test_a_field_with_an_id_over_the_base_is_failed_with_the_sentence(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)
    big = wf.discs("1", "T2", extra=((1_000_000, 44, 40),), dtype=np.uint32)
    code, tracks_dir = _run(tmp_path, changed={("1", "T2"): big})
    assert code == 0
    record = _record_of(tracks_dir)
    assert record["fields"]["1"]["status"] == "failed"
    assert record["fields"]["1"]["reason"] == TOO_BIG_ID_SENTENCE
    assert 10 not in linker.fields_linked()  # the linker never saw field 1
    assert record["fields"]["2"]["status"] == "tracked" and set(_links_of(tracks_dir)["fov"]) == {"2"}


def test_every_field_skipped_for_memory_exits_3(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)

    def too_big(*args, **kwargs):
        raise trk.FieldSkipped("the field's stacks need 9.0 GB and the limit here is 4.0 GB (ALLWELL_TRACK_MAX_STACK_GB)")

    monkeypatch.setattr(trk, "read_field_stacks", too_big)
    code, tracks_dir = _run(tmp_path)
    assert code == 3 and linker.calls == []
    record = _record_of(tracks_dir)
    assert [e["status"] for e in record["fields"].values()] == ["skipped", "skipped"]
    assert record["fields"]["1"]["reason"].startswith("the field's stacks need 9.0 GB")
    assert record["fields"]["1"]["labels_digest"] is not None and record["fields"]["1"]["timepoints"][0] == "T1"
    assert not tt.links_path(tracks_dir, wf.WELL).exists()


def test_a_skipped_field_beside_a_tracked_one_still_exits_0(tmp_path, monkeypatch):
    _stub_run(monkeypatch)
    real = trk.read_field_stacks

    def skip_field_one(in_zip, out_zip, frames, fov, **kwargs):
        if fov == "1":
            raise trk.FieldSkipped("too dense to tile")
        return real(in_zip, out_zip, frames, fov, **kwargs)

    monkeypatch.setattr(trk, "read_field_stacks", skip_field_one)
    code, tracks_dir = _run(tmp_path)
    assert code == 0
    assert [e["status"] for e in _record_of(tracks_dir)["fields"].values()] == ["skipped", "tracked"]


def test_an_unreadable_old_record_is_replaced(tmp_path, monkeypatch, capsys):
    linker = _stub_run(monkeypatch)
    _, tracks_dir = _run(tmp_path)
    tt.record_path(tracks_dir, wf.WELL).write_text("{ not json")
    linker.calls.clear()
    code, _ = _run(tmp_path)
    assert code == 0
    assert linker.fields_linked() == [10, 12, 12]  # the well is tracked whole
    assert _record_of(tracks_dir)["fields"]["1"]["status"] == "tracked"
    assert "the earlier record A01_record.json is not used and will be replaced" in capsys.readouterr().err


def test_a_record_whose_links_file_is_gone_is_tracked_whole(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)
    _, tracks_dir = _run(tmp_path)
    tt.links_path(tracks_dir, wf.WELL).unlink()
    linker.calls.clear()
    code, _ = _run(tmp_path)
    assert code == 0 and linker.fields_linked() == [10, 12, 12]
    assert len(_links_of(tracks_dir)) == 33


def test_the_edits_file_is_never_touched(tmp_path, monkeypatch):
    _stub_run(monkeypatch)
    tracks_dir = tmp_path / "tracks"
    tracks_dir.mkdir()
    edits = tt.edits_path(tracks_dir, wf.WELL)
    edits.write_bytes(b'{"format_version": 1, "ops": []}')
    code, _ = _run(tmp_path)
    assert code == 0 and edits.read_bytes() == b'{"format_version": 1, "ops": []}'


def test_the_exchange_callable_is_given_its_path_the_links_and_the_record(tmp_path, monkeypatch):
    _stub_run(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well")
    seen = {}

    def exchange(path, *, well, links, record):
        seen.update(path=path, well=well, rows=len(links), status=record["fields"]["1"]["status"])
        path.write_bytes(b"zip")

    record = trk.track_well(
        in_zip=in_zip, out_zip=out_zip, tracks_dir=tmp_path / "tracks", well=wf.WELL, schema=wf.SCHEMA, sep="_",
        nuclear_token=wf.TOKEN, mode="greedy", model="general_2d", drift_correction=False, interval_min=None,
        exchange=exchange,
    )
    assert seen == {"path": tt.exchange_path(tmp_path / "tracks", wf.WELL), "well": "A01", "rows": 33,
                    "status": "tracked"}
    assert record["fields"]["1"]["status"] == "tracked"


def test_an_archive_that_cannot_be_opened_exits_1_before_anything_is_written(tmp_path, monkeypatch, capsys):
    _stub_run(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well")
    out_zip.write_bytes(b"not a zip")
    assert trk.main(wf.argv(in_zip, out_zip, tmp_path / "tracks")) == 1
    assert "TrackFormatError" in capsys.readouterr().err
    assert not (tmp_path / "tracks").exists()


def test_a_missing_required_flag_is_argparse_s_error(capsys):
    with pytest.raises(SystemExit) as err:
        trk.main(["--in_zip", "x.zip", "--well", "A01"])
    assert err.value.code == 2
    assert "the following arguments are required: --out_zip, --tracks_dir" in capsys.readouterr().err


def test_a_tile_limit_below_one_is_argparse_s_error():
    with pytest.raises(SystemExit) as err:
        trk.build_parser().parse_args(["--tile_max_cells", "0"])
    assert err.value.code == 2


def test_the_flags_have_the_documented_defaults_and_choices():
    parser = trk.build_parser()
    args = parser.parse_args([])
    assert (args.mode, args.model, args.device, args.tile_max_cells, args.no_drift, args.no_division_filter,
            args.interval_min) == ("greedy", "general_2d", "auto", tt.TILE_MAX_CELLS, False, False, None)
    actions = {a.dest: a for a in parser._actions}
    assert tuple(actions["mode"].choices) == trk.MODES == ("greedy", "greedy_nodiv", "ilp")
    assert tuple(actions["model"].choices) == trk.MODELS and tuple(actions["device"].choices) == trk.DEVICES


def test_no_link_crosses_a_gap(monkeypatch):
    """Through ``track_field``: cells at T5 sit exactly where the cells of T3 were, so a linker that was handed
    T3 and T5 side by side would join them; it is handed each run on its own."""
    well = list(wf.WELL_TIMEPOINTS)
    timepoints = ("T1", "T2", "T3", "T5", "T6")
    labels = np.zeros((5, 48, 48), np.int32)
    for k, row in enumerate((10, 24, 38)):
        for t, col in enumerate((10, 12, 14, 14, 16)):  # T5 repeats T3's place
            labels[t, row - 3 : row + 4, col - 3 : col + 4] = k + 1
    stacks = trk.FieldStacks(fov="1", timepoints=timepoints, labels=labels, images=labels.astype(np.uint16),
                             shape_px=(48, 48))
    linker = wf.Linker()
    monkeypatch.setattr(trk, "link_stack", linker)
    links, entry = trk.track_field(stacks, well, mode="greedy", model="general_2d", drift_correction=False)
    assert [call[1] for call in linker.calls] == [3, 2]  # a run of three frames and a run of two
    t5 = links[links["timepoint"] == "T5"]
    assert len(t5) == 3 and t5["prev_timepoint"].isna().all() and t5["prev_nucleus_id"].isna().all()
    t6 = links[links["timepoint"] == "T6"]
    assert sorted(t6["prev_timepoint"]) == ["T5", "T5", "T5"]
    assert entry["gaps"] == ["T4"] and entry["n_unlinked"] == 0
    assert tt.node_id(well.index("T5"), 1) == 4_000_001 and tt.node_id(well.index("T6"), 1) == 5_000_001


def test_a_dense_field_is_tiled_and_the_grid_is_recorded(monkeypatch):
    """Ten discs a frame on a 128 x 300 field with a limit of 6: a 1 x 2 grid whose windows hold five each."""
    shape = (128, 300)
    labels = np.zeros((3, *shape), np.int32)
    for t in range(3):
        for k in range(5):
            for side, base in ((0, 30), (1, 240)):  # two clusters, far apart
                row, col = 15 + 22 * k, base + t
                labels[t, row - 3 : row + 4, col - 3 : col + 4] = 1 + k + 5 * side
    stacks = trk.FieldStacks(fov="1", timepoints=("T1", "T2", "T3"), labels=labels, images=labels.astype(np.uint16),
                             shape_px=shape)
    seen: list[tuple] = []

    def nearest(images, labs, *, mode, model, device="auto"):
        seen.append((tuple(images.shape), tuple(labs.shape)))
        return wf.Linker()(images, labs, mode=mode, model=model, device=device)

    monkeypatch.setattr(trk, "link_stack", nearest)
    links, entry = trk.track_field(stacks, ["T1", "T2", "T3"], mode="greedy", model="general_2d",
                                   drift_correction=False, max_cells=6)
    assert entry["tiling"] == {"rows": 1, "cols": 2, "overlap_px": 64}
    assert seen == [((3, 128, 214), (3, 128, 214)), ((3, 128, 214), (3, 128, 214))]  # two windows of 214 columns
    assert len(links) == 30 and entry["n_cells"] == 30 and entry["n_unlinked"] == 0
    assert entry["n_two_parent_conflicts"] == 0
    assert links["prev_nucleus_id"].notna().sum() == 20  # every cell but the first frame's, once


def test_a_field_with_no_cell_is_skipped_not_tracked_empty():
    labels = np.zeros((2, 8, 8), np.int32)
    stacks = trk.FieldStacks(fov="1", timepoints=("T1", "T2"), labels=labels, images=labels.astype(np.uint16),
                             shape_px=(8, 8))
    with pytest.raises(trk.FieldSkipped, match="field '1' has no cell in any of its frames"):
        trk.track_field(stacks, ["T1", "T2"], mode="greedy", model="general_2d", drift_correction=False)


def test_drift_is_removed_before_linking_and_added_back_to_the_recorded_position(tmp_path, monkeypatch):
    """Cells that do not move, seen by a camera that does: the linker sees them still, the recorded position is the
    raw centroid plus the drift (so equal across frames), and the record holds the drift itself."""
    seen: list[np.ndarray] = []

    def spy(images, labels, *, mode, model, device="auto"):
        seen.append(labels.copy())
        return wf.Linker()(images, labels, mode=mode, model=model, device=device)

    wf.install_stubs(monkeypatch)
    monkeypatch.setattr(trk, "link_stack", spy)
    drifting = {}
    for fov, timepoints in wf.FIELD_TIMEPOINTS.items():
        for tp in timepoints:
            step = wf.WELL_TIMEPOINTS.index(tp)
            drifting[(fov, tp)] = np.roll(wf.discs(fov, "T1"), (0, 3 * step), axis=(0, 1))
    in_zip, out_zip = wf.build_well(tmp_path / "well", changed=drifting)
    tracks_dir = tmp_path / "tracks"
    argv = [a for a in wf.argv(in_zip, out_zip, tracks_dir) if a != "--no_drift"]
    assert trk.main(argv) == 0
    drift = _record_of(tracks_dir)["fields"]["1"]["drift"]
    assert [round(drift[tp][1]) for tp in wf.WELL_TIMEPOINTS] == [0, -3, -6, -9, -12, -15]
    assert all(abs(drift[tp][0]) < 0.5 for tp in wf.WELL_TIMEPOINTS)
    first = seen[0]
    assert all(np.array_equal(first[0], first[t]) for t in range(1, first.shape[0]))  # the linker saw them still
    links = _links_of(tracks_dir)
    cell = links[(links["fov"] == "1") & (links["nucleus_id"] == 1)].set_index("timepoint")
    assert [round(cell.loc[tp, "corrected_col_px"]) for tp in wf.WELL_TIMEPOINTS] == [10] * 6  # raw + drift
    assert cell["prev_timepoint"].notna().sum() == 5


def test_the_self_test_command_exits_1_and_leaves_no_marker(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    marker = tmp_path / trk.SELFTEST_MARKER_NAME
    marker.write_text('{"result": "ok"}')  # a marker from an earlier, passing run

    def broken(images, labels, *, mode, model, device="auto"):
        raise RuntimeError("boom")

    monkeypatch.setattr(trk, "link_stack", broken)
    assert trk.main(["--self_test"]) == 1
    assert not marker.exists()
    assert capsys.readouterr().out.splitlines() == ["self-test greedy: RuntimeError: boom",
                                                    "self-test ilp: RuntimeError: boom",
                                                    "self-test volume: RuntimeError: boom"]


def test_the_self_test_command_removes_the_marker_before_linking(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    marker = tmp_path / trk.SELFTEST_MARKER_NAME
    marker.write_text('{"result": "ok"}')
    gone_at_link = []

    def killed_here(images, labels, *, mode, model, device="auto"):
        gone_at_link.append(not marker.exists())  # a process killed now would leave no marker behind
        return _nearest_centroid_linker(images, labels, mode=mode, model=model, device=device)

    monkeypatch.setattr(trk, "link_stack", killed_here)
    monkeypatch.setattr(trk, "linker_versions", lambda: {"trackastra": "", "motile": "", "torch": ""})
    assert trk.main(["--self_test"]) == 0
    assert gone_at_link == [True, True, True]      # greedy, ilp and the 3-D case
    assert marker.exists()  # and the passing run wrote a new one


def test_the_self_test_command_exits_1_when_a_mode_pairs_wrongly(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "prefix", str(tmp_path))

    def by_label(images, labels, *, mode, model, device="auto"):
        return edges([(0, k, 1, k, 1.0) for k in range(1, 7)])

    monkeypatch.setattr(trk, "link_stack", by_label)
    assert trk.main(["--self_test"]) == 1
    assert "self-test greedy: wrong pairing:" in capsys.readouterr().out
    assert not (tmp_path / trk.SELFTEST_MARKER_NAME).exists()


def test_fetch_weights_command_prints_an_unavailable_host_and_exits_1(monkeypatch, capsys):
    def unavailable(models=trk.MODELS):
        raise trk.TrackingUnavailable("the tracking environment cannot import trackastra: run Bootstrap")

    monkeypatch.setattr(trk, "fetch_weights", unavailable)
    assert trk.main(["--fetch_weights"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "TrackingUnavailable: the tracking environment cannot import trackastra: run Bootstrap\n"
    assert captured.out == ""


# ---- B8, review round --------------------------------------------------------------------------------------------


def test_stray_members_of_the_output_archive_are_no_field(tmp_path, monkeypatch, capsys):
    """The fixture's output archive also holds ``overview_labels.tif``, an AppleDouble twin, a directory entry and
    a ``.DS_Store``. The first of those gives ``label_frames`` a field named ``""``; it is no field of the plate."""
    _stub_run(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well")
    names = zipfile.ZipFile(out_zip).namelist()
    assert {"overview_labels.tif", "A01/", ".DS_Store"} <= set(names)
    assert "" in tt.field_digests(out_zip, schema=wf.SCHEMA, sep="_")  # the trap: the digests do name it
    code, tracks_dir = _run(tmp_path)
    assert code == 0
    assert list(_record_of(tracks_dir)["fields"]) == ["1", "2"]
    assert capsys.readouterr().out.splitlines() == [
        "Well A01: tracking field 1 of 2", "Well A01: tracking field 2 of 2", "Well A01: tracked 2 of 2 fields",
    ]


def test_a_size_in_a_message_is_megabytes_below_a_gigabyte_and_gigabytes_above():
    assert trk._size_text(12 * 2**20) == "12 MB"
    assert trk._size_text(2**30 - 1) == "1024 MB"
    assert trk._size_text(2**30) == "1.0 GB"
    assert trk._size_text(int(2.5 * 2**30)) == "2.5 GB"


@pytest.mark.parametrize(
    "need, limit, sentence",
    [
        (12 * 2**20, 7 * 2**20, "the field's stacks need 12 MB and the limit here is 7 MB (ALLWELL_TRACK_MAX_STACK_GB)"),
        (3 * 2**30, 7 * 2**20, "the field's stacks need 3.0 GB and the limit here is 7 MB (ALLWELL_TRACK_MAX_STACK_GB)"),
        (3 * 2**30, 2 * 2**30, "the field's stacks need 3.0 GB and the limit here is 2.0 GB (ALLWELL_TRACK_MAX_STACK_GB)"),
    ],
)
def test_the_refusal_names_each_figure_in_the_unit_that_does_not_round_it_to_zero(tmp_path, monkeypatch, need, limit, sentence):
    in_zip, out_zip = wf.build_well(tmp_path / "well")
    frames = trk.list_well_frames(in_zip, out_zip, schema=wf.SCHEMA, sep="_", nuclear_token=wf.TOKEN)
    monkeypatch.setattr(trk, "field_memory_bytes", lambda *a, **kw: need)
    with pytest.raises(trk.FieldSkipped) as err:
        trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=limit)
    assert str(err.value) == sentence


def test_every_field_failed_still_exits_0(tmp_path, monkeypatch):
    linker = _stub_run(monkeypatch)
    linker.raises[10] = ValueError("boom")
    linker.raises[12] = ValueError("bang")
    code, tracks_dir = _run(tmp_path)
    assert code == 0  # a `failed` field is not a `skipped` one: only an all-skipped record says "no tracks, by design"
    record = _record_of(tracks_dir)
    assert [(e["status"], e["reason"]) for e in record["fields"].values()] == [
        ("failed", "ValueError: boom"), ("failed", "ValueError: bang")]
    assert not tt.links_path(tracks_dir, wf.WELL).exists()


def test_an_output_archive_with_no_label_image_writes_an_empty_record_and_exits_0(tmp_path, monkeypatch, capsys):
    _stub_run(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well")
    with zipfile.ZipFile(out_zip, "w") as archive:
        archive.writestr(".DS_Store", b"\x00")
    code = trk.main(wf.argv(in_zip, out_zip, tmp_path / "tracks"))
    assert code == 0  # "at least one field and every field skipped" is exit 3; no field is not that
    record = _record_of(tmp_path / "tracks")
    assert record["fields"] == {} and record["timepoints"] == list(wf.WELL_TIMEPOINTS)
    assert capsys.readouterr().out.splitlines() == ["Well A01: tracked 0 of 0 fields"]


def test_a_well_whose_every_field_is_empty_exits_3(tmp_path, monkeypatch):
    """A choice, not a measurement: a field with no cell in any frame is ``skipped``, so such a well has no tracks."""
    linker = _stub_run(monkeypatch)
    blank = {(fov, tp): np.zeros(wf.SHAPE, np.uint16) for fov, tps in wf.FIELD_TIMEPOINTS.items() for tp in tps}
    code, tracks_dir = _run(tmp_path, changed=blank)
    assert code == 3 and linker.calls == []
    record = _record_of(tracks_dir)
    assert {e["status"] for e in record["fields"].values()} == {"skipped"}
    assert record["fields"]["1"]["reason"] == "field '1' has no cell in any of its frames"


def _checked_linker():
    """The nearest-centroid stand-in, refusing what Trackastra 0.5.3 refuses: a stack of fewer than two frames."""
    inner = wf.Linker()

    def link(images, labels, *, mode, model, device="auto"):
        assert labels.shape[0] >= 2 and images.shape[0] >= 2, "Need at least 2 frames"
        return inner(images, labels, mode=mode, model=model, device=device)

    link.inner = inner
    return link


def _stack_of(timepoints, frames_by_t, shape=(48, 48)):
    labels = np.stack([frames_by_t[t] for t in timepoints]).astype(np.int32)
    return trk.FieldStacks(fov="1", timepoints=tuple(timepoints), labels=labels, images=labels.astype(np.uint16),
                           shape_px=shape)


def _disc_frame(shape, discs_at, radius=3):
    frame = np.zeros(shape, np.int32)
    for label, row, col in discs_at:
        frame[max(0, row - radius) : row + radius + 1, max(0, col - radius) : col + radius + 1] = label
    return frame


def test_a_run_of_one_frame_is_never_handed_to_the_linker(monkeypatch):
    """T3 and T5 are missing, so T4 and T6 are runs of one frame; the real linker raises on a single frame."""
    link = _checked_linker()
    monkeypatch.setattr(trk, "link_stack", link)
    cells = {t: _disc_frame((48, 48), [(k + 1, 10 + 14 * k, 10 + 2 * i) for k in range(3)])
             for i, t in enumerate(("T1", "T2", "T4", "T6"))}
    stacks = _stack_of(("T1", "T2", "T4", "T6"), cells)
    links, entry = trk.track_field(stacks, list(wf.WELL_TIMEPOINTS), mode="greedy", model="general_2d",
                                   drift_correction=False)
    assert [c[1] for c in link.inner.calls] == [2]  # only the run T1, T2
    assert len(links) == 12 and entry["gaps"] == ["T3", "T5"]
    for tp in ("T4", "T6"):
        rows = links[links["timepoint"] == tp]
        assert len(rows) == 3 and rows["prev_nucleus_id"].isna().all()
    assert entry["n_unlinked"] == 6  # the two lone frames' cells: no link in either direction


def _two_cluster_stack(timepoints, *, shape=(128, 300)):
    """Five discs on the left and five on the right of a wide field, each cluster walking a column a frame."""
    frames = {}
    for i, t in enumerate(timepoints):
        spots = [(1 + k, 15 + 22 * k, 30 + i) for k in range(5)] + [(6 + k, 15 + 22 * k, 240 + i) for k in range(5)]
        frames[t] = _disc_frame(shape, spots)
    return _stack_of(timepoints, frames, shape)


def test_a_tiled_field_with_a_gap_offsets_the_second_run_s_edges(monkeypatch):
    """T2 is missing: the run T3, T4 starts at stack position 1, and its edges must say so."""
    monkeypatch.setattr(trk, "link_stack", _checked_linker())
    stacks = _two_cluster_stack(("T1", "T3", "T4"))
    links, entry = trk.track_field(stacks, ["T1", "T2", "T3", "T4"], mode="greedy", model="general_2d",
                                   drift_correction=False, max_cells=6)
    assert entry["tiling"] == {"rows": 1, "cols": 2, "overlap_px": 64} and entry["gaps"] == ["T2"]
    by_tp = {tp: links[links["timepoint"] == tp] for tp in ("T1", "T3", "T4")}
    assert by_tp["T3"]["prev_nucleus_id"].isna().all()  # no link across the gap
    assert by_tp["T4"]["prev_timepoint"].tolist() == ["T3"] * 10
    assert by_tp["T4"]["prev_nucleus_id"].tolist() == list(range(1, 11))


def test_a_tiled_field_counts_the_cells_two_tiles_gave_two_parents(monkeypatch):
    """Cell 3, at column 150 in frame 2, sits in both windows. Tile 0 links it from cell 1 (column 143) and tile 1
    from cell 2 (column 160); each tile owns its own earlier cell, so both edges are kept and one must go."""
    shape = (128, 300)
    frames = {}
    for i, t in enumerate(("T1", "T2")):
        spots = [(10 + k, 15 + 30 * k, 30 + i) for k in range(3)] + [(20 + k, 15 + 30 * k, 250 + i) for k in range(3)]
        spots += [(1, 60, 143), (2, 60, 160)] if i == 0 else [(3, 60, 150)]
        frames[t] = _disc_frame(shape, spots)
    stacks = _stack_of(("T1", "T2"), frames, shape)
    calls = []

    def by_tile(images, labels, *, mode, model, device="auto"):
        tile = len(calls)
        calls.append(tile)
        cells = trk.cell_centroids(labels)
        rows = []
        before, now = cells[cells["t"] == 0], cells[cells["t"] == 1]
        for _, cell in now.iterrows():
            if int(cell["nucleus_id"]) == 3:
                rows.append((0, 1 if tile == 0 else 2, 1, 3, 1.0))
                continue
            near = before[(before["nucleus_id"] >= 10) & ((before["row"] - cell["row"]).abs() < 3)
                          & ((before["col"] - cell["col"]).abs() < 6)]
            if len(near):
                rows.append((0, int(near["nucleus_id"].iloc[0]), 1, int(cell["nucleus_id"]), 1.0))
        return edges(rows)

    monkeypatch.setattr(trk, "link_stack", by_tile)
    links, entry = trk.track_field(stacks, ["T1", "T2"], mode="greedy", model="general_2d",
                                   drift_correction=False, max_cells=6)
    assert calls == [0, 1] and entry["tiling"] == {"rows": 1, "cols": 2, "overlap_px": 64}
    assert entry["n_two_parent_conflicts"] == 1
    third = links[(links["timepoint"] == "T2") & (links["nucleus_id"] == 3)]
    assert third["prev_nucleus_id"].tolist() == [2]  # the edge from the tile that owns the later cell wins the tie


def test_a_cell_the_drift_pushes_out_of_the_frame_keeps_its_row_and_the_plan_follows_the_corrected_cells(monkeypatch):
    """Static cells seen by a camera that moves three columns a frame; in the last frame one more cell stands at
    column 2, which the correction (six columns left) pushes wholly outside. Raw, that frame holds four cells;
    corrected, three, which a limit of three tolerates: no tiling. A plan made from the raw centroids would tile (the
    cells are spread so that a 1 x 2 grid would fit them, and the plan would be made)."""
    shape = (128, 300)
    frames = {}
    for i, t in enumerate(("T1", "T2", "T3")):
        spots = [(1, 15, 40 + 3 * i), (2, 45, 40 + 3 * i), (3, 75, 250 + 3 * i)] + ([(4, 100, 2)] if i == 2 else [])
        frames[t] = _disc_frame(shape, spots)
    stacks = _stack_of(("T1", "T2", "T3"), frames, shape)
    monkeypatch.setattr(trk, "link_stack", _checked_linker())
    links, entry = trk.track_field(stacks, ["T1", "T2", "T3"], mode="greedy", model="general_2d",
                                   drift_correction=True, max_cells=3)
    assert entry["n_cells_shifted_out"] == 1
    lost = links[(links["timepoint"] == "T3") & (links["nucleus_id"] == 4)]
    assert len(lost) == 1 and lost["prev_nucleus_id"].isna().all()  # a row, from the uncorrected masks, with no link
    assert len(links) == 10 and entry["n_cells"] == 10 and entry["n_unlinked"] == 1
    assert entry["tiling"] is None


def test_carried_rows_are_declined_when_the_stored_links_disagree_with_the_entry():
    stored = pd.DataFrame({
        "fov": ["1", "1", "1", "2"], "timepoint": ["T1", "T1", "T2", "T1"], "nucleus_id": [1, 2, 1, 1],
        "prev_timepoint": [None, None, "T1", None], "prev_nucleus_id": [pd.NA, pd.NA, 1, pd.NA],
        "corrected_row_px": [1.0, 2.0, 1.5, 9.0], "corrected_col_px": [1.0, 2.0, 1.5, 9.0],
    })
    record = {"fields": {"1": {"n_cells": 3}, "2": {"n_cells": 5}, "3": {"n_cells": 1}}}
    taken = trk._carried_rows(stored, record, "1")
    assert taken is not None and taken["nucleus_id"].tolist() == [1, 2, 1] and set(taken["fov"]) == {"1"}
    assert trk._carried_rows(stored, record, "2") is None  # one stored row, five in the entry
    assert trk._carried_rows(stored, record, "3") is None  # none stored for it
    assert trk._carried_rows(None, record, "1") is None


# ---- a weights folder that is complete needs no writing, and a truncated file is not a model --------------------------

def _refuse_writes(monkeypatch, root):
    """Make *root* read as a read-only mount: every write under it raises ``EROFS`` (the tests run as root, so a
    ``chmod`` would refuse nothing)."""
    import builtins
    import errno

    from pipeline import file_lock

    def raising(path):
        raise OSError(errno.EROFS, "Read-only file system", str(path))

    def guarded_open(path, mode="r", *args, **kwargs):
        if str(path).startswith(str(root)) and any(c in mode for c in "wax+"):
            raising(path)
        return builtins.open(path, mode, *args, **kwargs)

    real_mkdir = Path.mkdir

    def mkdir(self, *args, **kwargs):
        if str(self).startswith(str(root)) and not self.is_dir():
            raising(self)
        return real_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(file_lock, "open", guarded_open, raising=False)
    monkeypatch.setattr(trk, "write_json_atomic", lambda path, data: raising(path))
    monkeypatch.setattr(Path, "mkdir", mkdir)


def test_a_complete_weights_folder_that_cannot_be_written_is_fetched_from(weights, stand_in, monkeypatch, capsys):
    put_model(weights, "general_2d")
    put_model(weights, "ctc")
    before = sorted(str(p) for p in weights.rglob("*"))
    _refuse_writes(monkeypatch, weights)
    assert trk.main(["--fetch_weights"]) == 0
    assert capsys.readouterr().out == (
        f"weights folder: {weights}\n"
        f"general_2d: {_expected_hash(model_files('general_2d'))}\n"
        f"ctc: {_expected_hash(model_files('ctc'))}\n")
    assert sorted(str(p) for p in weights.rglob("*")) == before


@pytest.mark.parametrize("present", [(), ("general_2d",)])
def test_an_incomplete_folder_that_cannot_be_written_says_so_with_its_name(weights, stand_in, monkeypatch, capsys,
                                                                           present):
    for name in present:
        put_model(weights, name)
    weights.mkdir(parents=True, exist_ok=True)
    _refuse_writes(monkeypatch, weights)
    assert trk.main(["--fetch_weights"]) == 1
    assert capsys.readouterr().err == (f"TrackingUnavailable: the models cannot be downloaded into {weights}, which "
                                       "cannot be written (Read-only file system)\n")


def test_a_weights_folder_that_cannot_be_made_under_an_unwritable_parent_says_so_with_its_name(weights, stand_in):
    """The weights root does not exist yet and its parent cannot be written, so creating it fails on the parent. That is
    the root that cannot be written, said in the step's words. Wrong implementation: a test of whether the failing path
    starts with the root's, which a parent never does (the raw ``PermissionError`` escaped: WEEKLY_REVIEW_DEC26_TRACKER.md
    I3)."""
    _calls, state = stand_in
    state["fail"] = PermissionError(13, "Permission denied", str(weights.parent))
    with pytest.raises(trk.TrackingUnavailable, match="cannot be written"):
        trk.fetch_weights()
    state["fail"] = PermissionError(13, "Permission denied", str(weights / "general_2d" / "model.pt"))
    with pytest.raises(trk.TrackingUnavailable, match="cannot be written"):
        trk.fetch_weights()
    state["fail"] = PermissionError(13, "Permission denied", str(weights.parent / f"{weights.name}-sibling"))
    with pytest.raises(PermissionError, match="sibling"):                  # beside the root, not above or in it
        trk.fetch_weights()


def test_an_error_that_is_not_about_the_weights_folder_keeps_its_own_words(weights, stand_in):
    _calls, state = stand_in
    state["fail"] = PermissionError(13, "Permission denied", "/elsewhere/cache")
    with pytest.raises(PermissionError, match="elsewhere"):
        trk.fetch_weights()


def test_a_second_fetch_says_that_it_waits_and_then_fetches(weights, stand_in, capsys):
    fcntl = pytest.importorskip("fcntl")
    weights.mkdir(parents=True, exist_ok=True)
    held = open(weights / ".fetch.lock", "a")
    fcntl.flock(held, fcntl.LOCK_EX)
    done: list = []
    waiter = threading.Thread(target=lambda: done.append(trk.fetch_weights(["general_2d"])))
    waiter.start()
    try:
        deadline = time.monotonic() + 10.0
        said = ""
        while "waiting" not in said and time.monotonic() < deadline:
            time.sleep(0.05)
            said += capsys.readouterr().out
        assert said == "Another download is going: waiting for it to finish.\n"
        assert waiter.is_alive() and not (weights / "general_2d").exists()
    finally:
        fcntl.flock(held, fcntl.LOCK_UN)
        held.close()
        waiter.join(10.0)
    assert done and (weights / "general_2d" / "model.pt").is_file()


def test_a_fetch_that_waits_looks_again_before_it_downloads(weights, stand_in, monkeypatch):
    from pipeline import file_lock

    calls, _state = stand_in
    real = file_lock.exclusive_file_lock

    class AnotherDownloadedIt(real):
        def __enter__(self):
            put_model(weights, "general_2d", b"theirs")
            return super().__enter__()

    monkeypatch.setattr(file_lock, "exclusive_file_lock", AnotherDownloadedIt)
    trk.fetch_weights(["general_2d"])
    assert calls == [("general_2d", "cpu", str(weights))]
    assert (weights / "general_2d" / "model.pt").read_bytes() == b"theirs"


def test_a_free_lock_says_nothing(weights, stand_in, capsys):
    trk.fetch_weights()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("cut", ["model.pt", "config.yaml"])
def test_a_file_cut_short_after_the_fetch_makes_the_model_missing_until_it_is_fetched_again(weights, stand_in, cut):
    calls, _state = stand_in
    trk.fetch_weights(["general_2d"])
    whole = trk.weights_hash("general_2d")
    record = json.loads((weights / "general_2d" / trk.SIZES_NAME).read_text())
    assert record == {name: len(data) for name, data in model_files("general_2d")}
    path = weights / "general_2d" / cut
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(trk.TrackingUnavailable) as err:
        trk.weights_path("general_2d")
    assert str(err.value) == ("weights for general_2d are not on this host: run Bootstrap (the folder "
                              f"{weights / 'general_2d'} holds a {cut} that is not whole; delete it)")
    calls.clear()
    trk.fetch_weights(["general_2d"])
    assert calls == [("general_2d", "cpu", str(staging_of(weights)))]
    assert trk.weights_hash("general_2d") == whole


def test_a_folder_with_no_record_is_taken_as_it_is_and_gets_one_when_it_loads(weights, stand_in):
    put_model(weights, "general_2d", b"w")
    put(weights, "general_2d/model.pt", b"")          # short, but nothing says how long it should be
    assert trk.weights_path("general_2d") == weights / "general_2d"
    trk.fetch_weights(["general_2d"])
    assert json.loads((weights / "general_2d" / trk.SIZES_NAME).read_text())["model.pt"] == 0


@pytest.mark.parametrize("text", ["not json", "[1, 2]", ""])
def test_a_record_that_cannot_be_read_leaves_the_folder_as_it_was(weights, text):
    put_model(weights, "general_2d")
    put(weights, f"general_2d/{trk.SIZES_NAME}", text.encode())
    assert trk.weights_path("general_2d") == weights / "general_2d"


def test_the_record_is_no_part_of_the_hash(weights, stand_in):
    put_model(weights, "general_2d")
    before = trk.weights_hash("general_2d")
    trk.fetch_weights(["general_2d"])
    assert (weights / "general_2d" / trk.SIZES_NAME).is_file()
    assert trk.weights_hash("general_2d") == before


def test_a_model_fetched_before_another_failed_has_its_record(weights, stand_in):
    _calls, state = stand_in
    real = sys.modules["trackastra.model"].Trackastra.from_pretrained

    def second_fails(name, device="cuda", download_dir=None):
        if name == "ctc":
            raise OSError("no network")
        real(name, device=device, download_dir=download_dir)

    sys.modules["trackastra.model"].Trackastra.from_pretrained = second_fails
    with pytest.raises(OSError, match="no network"):
        trk.fetch_weights()
    assert (weights / "general_2d" / trk.SIZES_NAME).is_file()


def test_a_self_test_whose_result_cannot_be_saved_says_so_and_is_not_a_failed_case(monkeypatch, tmp_path, capsys):
    """Every case passes, and the environment's folder cannot be written (a root-owned or shared environment; here
    ``sys.prefix`` is a file, so writing beneath it fails as a read-only folder does). The self-test exits 1 with its own
    last line, and the setup reads that as "could not be saved", not as a failed test whose cause was the test itself.
    Wrong implementations: the raw ``OSError`` escaping (what ``_run_self_test`` did: "The test did not pass (the test
    itself: PermissionError …)"), or a line the setup reads as a case that failed (WEEKLY_REVIEW_DEC26_TRACKER.md I2)."""
    import sys

    from pipeline.tracking_launch import SELFTEST_UNSAVED
    from services import tracking_env

    prefix = tmp_path / "env"
    prefix.mkdir()
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(trk, "self_test", lambda modes, device="cpu": dict.fromkeys(modes, "ok"))
    monkeypatch.setattr(trk, "linker_versions", lambda: {})

    def refused(path, _data, **_kw):          # what a folder this user cannot write gives (root writes anywhere)
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(trk, "write_json_atomic", refused)
    assert trk._run_self_test() == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == f"{SELFTEST_UNSAVED}: {prefix} cannot be written (Permission denied)"
    assert len(lines) > 1 and all(line.endswith(": ok") for line in lines[:-1])
    problem = tracking_env._selftest_failure(lines, 1)
    assert problem.code == "selftest_unsaved" and str(prefix) in problem.values["reason"]
    # a marker left by an earlier test that cannot even be removed (``sys.prefix`` a file here) says the same, at once
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "file"))
    (tmp_path / "file").write_text("")
    assert trk._run_self_test() == 1
    assert capsys.readouterr().out.startswith(f"{SELFTEST_UNSAVED}: {tmp_path / 'file'} cannot be written")
