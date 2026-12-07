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
