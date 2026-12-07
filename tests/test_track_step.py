"""The tracking step (``pipeline/tracking.py``): reading a well's frames, timepoints and gaps, drift.

Trackastra cannot be imported in any lane here, so nothing in this file links. Archives are built by the test
with ``tifffile`` and ``zipfile`` and carry the mess a real plate carries (a ``.DS_Store``, an AppleDouble
sidecar with an image suffix, a ``__MACOSX/`` member, a directory entry, a second channel, an overlay output).
"""

from __future__ import annotations

import io
import zipfile

import numpy as np
import pytest
import tifffile

from pipeline import tracking as trk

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
    assert trk.field_memory_bytes(2, shape, 2) == 216_000_000
    # Nothing is decoded before the refusal.
    monkeypatch.setattr(tifffile, "imread", lambda *a, **k: pytest.fail("a pixel was read before the refusal"))
    with pytest.raises(trk.FieldSkipped) as err:
        trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=100_000_000)
    assert str(err.value) == (
        "the field's stacks need 0.2 GB and the limit here is 0.1 GB (ALLWELL_TRACK_MAX_STACK_GB)"
    )
    # One byte over and the limit itself both decide: a limit equal to the need reads the field.
    monkeypatch.undo()
    stacks = trk.read_field_stacks(in_zip, out_zip, frames, "1", max_bytes=216_000_000)
    assert stacks.labels.shape == (2, 3000, 3000)


def test_the_memory_a_field_needs_counts_both_stacks_raw_and_corrected():
    assert trk.field_memory_bytes(2, SHAPE, 2) == 2 * 2 * 20 * (4 + 2) == 480
    assert trk.field_memory_bytes(3, (10, 10), 4) == 2 * 3 * 100 * 8 == 4800


def test_the_limit_is_the_smaller_of_the_setting_and_half_the_memory(monkeypatch):
    from pipeline import nanowell_parallel

    monkeypatch.delenv("ALLWELL_TRACK_MAX_STACK_GB", raising=False)
    monkeypatch.setattr(nanowell_parallel, "memory_available", lambda: 4 * 2**30)
    assert trk.stack_limit_bytes() == 2 * 2**30
    monkeypatch.setattr(nanowell_parallel, "memory_available", lambda: None)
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
    assert need == 480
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
    put(weights, "general_2d/model.pt")
    assert trk.weights_path("general_2d") == weights / "general_2d"
    # A file at any depth counts, and the other model's folder is its own question.
    put(weights, "ctc/a/b/c.bin")
    assert trk.weights_path("ctc") == weights / "ctc"


def test_weights_path_refuses_an_unknown_model_with_a_value_error(weights):
    put(weights, "other/x.bin")
    with pytest.raises(ValueError):
        trk.weights_path("other")


def test_weights_path_imports_nothing_heavy(weights, monkeypatch):
    import sys

    put(weights, "general_2d/model.pt")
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
    for relative, data in files:
        name = relative.encode()
        h.update(f"{len(name)}\n".encode() + name + f"\n{len(data)}\n".encode() + data)
    return h.hexdigest()[:20]


def test_the_weights_hash_reads_names_sizes_and_bytes(weights, tmp_path, monkeypatch):
    # "a.txt" sorts before "a/b" as a POSIX path string but after it as a tuple of parts: the rule is the string.
    files = [("a.txt", b"first"), ("a/b", b"nested!"), ("z.bin", b"")]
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
    """A ``trackastra.model`` whose ``Trackastra.from_pretrained`` records its call and writes a file where the real
    one would (``<download_dir>/<name>/model.pt``), unless told not to."""
    import sys
    import types
    from pathlib import Path

    calls: list[tuple[str, str, str]] = []
    state = {"write": True, "existed": []}

    class Trackastra:
        @staticmethod
        def from_pretrained(name, device="cuda", download_dir=None):
            calls.append((name, device, download_dir))
            state["existed"].append((Path(download_dir) / name).exists())
            if state["write"]:
                put(Path(download_dir), f"{name}/model.pt", f"weights of {name}".encode())

    package = types.ModuleType("trackastra")
    model = types.ModuleType("trackastra.model")
    model.Trackastra = Trackastra
    package.model = model
    monkeypatch.setitem(sys.modules, "trackastra", package)
    monkeypatch.setitem(sys.modules, "trackastra.model", model)
    return calls, state


def test_fetch_weights_downloads_into_the_root_and_returns_each_hash(weights, stand_in):
    calls, _state = stand_in
    result = trk.fetch_weights()
    assert calls == [("general_2d", "cpu", str(weights)), ("ctc", "cpu", str(weights))]
    assert result == {"general_2d": _expected_hash([("model.pt", b"weights of general_2d")]),
                      "ctc": _expected_hash([("model.pt", b"weights of ctc")])}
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
    put(weights, "general_2d/p", b"q\n0\n")
    first = trk.weights_hash("general_2d")
    other = tmp_path / "other"
    put(other, "general_2d/p\n4\nq", b"")
    monkeypatch.setenv(trk.WEIGHTS_ENV, str(other))
    assert trk.weights_hash("general_2d") != first


def test_a_dot_file_is_not_a_weight(weights):
    for hidden in (".DS_Store", ".tmp", ".partial/model.pt", "sub/.hidden"):
        put(weights, f"general_2d/{hidden}")
    with pytest.raises(trk.TrackingUnavailable):
        trk.weights_path("general_2d")
    put(weights, "general_2d/model.pt", b"real")
    before = trk.weights_hash("general_2d")
    assert before == _expected_hash([("model.pt", b"real")])
    put(weights, "general_2d/.DS_Store", b"changed")
    put(weights, ".partial2/x", b"y")
    assert trk.weights_hash("general_2d") == before


def test_a_linked_sub_folder_s_files_are_included(weights, tmp_path):
    target = tmp_path / "shared"
    put(target, "w.bin", b"linked")
    (weights / "general_2d").mkdir(parents=True)
    try:
        (weights / "general_2d" / "link").symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available here")
    assert trk.weights_path("general_2d") == weights / "general_2d"
    assert trk.weights_hash("general_2d") == _expected_hash([("link/w.bin", b"linked")])
    # A link back up the tree ends the walk instead of repeating for ever.
    (target / "back").symlink_to(weights / "general_2d", target_is_directory=True)
    assert trk.weights_hash("general_2d") == _expected_hash([("link/w.bin", b"linked")])


def test_a_complete_model_is_not_downloaded_again(weights, stand_in):
    calls, _state = stand_in
    put(weights, "general_2d/model.pt", b"already here")
    before = trk.weights_hash("general_2d")
    result = trk.fetch_weights()
    assert [c[0] for c in calls] == ["ctc"]
    assert (weights / "general_2d" / "model.pt").read_bytes() == b"already here"
    assert result["general_2d"] == before


def test_an_empty_model_folder_is_removed_before_the_download(weights, stand_in):
    calls, state = stand_in
    (weights / "general_2d" / "stale").mkdir(parents=True)
    put(weights, "general_2d/.DS_Store")
    result = trk.fetch_weights(["general_2d"])
    assert state["existed"] == [False]  # the folder was gone when the downloader was asked
    assert [c[0] for c in calls] == ["general_2d"]
    assert result == {"general_2d": _expected_hash([("model.pt", b"weights of general_2d")])}
    assert not (weights / "general_2d" / "stale").exists()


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
                   f"general_2d: {_expected_hash([('model.pt', b'weights of general_2d')])}",
                   f"ctc: {_expected_hash([('model.pt', b'weights of ctc')])}"]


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


def test_the_self_test_flag_fails_loudly_until_it_is_built(capsys):
    assert trk.main(["--self_test"]) == 1
    assert "the tracking self-test is not built yet" in capsys.readouterr().err


def test_an_unknown_flag_is_argparse_s_exit_2():
    with pytest.raises(SystemExit) as err:
        trk.main(["--bogus"])
    assert err.value.code == 2


def test_no_flag_prints_usage_and_exits_2(capsys):
    assert trk.main([]) == 2
    assert "usage:" in capsys.readouterr().err
