"""smFISH counts in a whole-volume run: two columns, each saying what it counts.

``<channel>_smfish_count`` is the number of **voxels** above the threshold inside each 3-D cell (a spot is counted once per
plane it appears on); ``<channel>_smfish_spots3d`` is the number of **connected spots** (each counted once). The counting
is Review's (``review.features.smfish.worker``); the tests drive the worker through a real well archive and the real
classifier, the way *Apply global threshold* runs it. No Qt widget and no ``ReviewApp`` is built.

The fixtures make the right answer and the wrong ones differ: a one-pixel spot on three planes is 3 voxels and 1 spot; a spot
whose pixel steps one column per plane is one spot only under full (26-neighbour) connectivity; a spot across a cell's
boundary counts once in each cell, not once in the cell holding its first voxel.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import tifffile

from domain.image_identity import normalize_tp
from review.data import smfish_frames
from review.data.smfish_frames import SPOT_CONNECTIVITY, spot_counts, spot_counts_3d
from review.features.smfish import worker
from tests._real_state import app_state, real, viewer_ctx
from review.core.dataset_state import DatasetState

H = W = 12
THRESHOLD = 5.0
TP = normalize_tp("24h")


def _tif(array) -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, np.asarray(array), photometric="minisblack")
    return buf.getvalue()


def _two_cells(planes: int = 5) -> np.ndarray:
    """Cell 1 on columns 1-4 and cell 2 on columns 6-9 of every plane, on rows 2-9."""
    labels = np.zeros((planes, H, W), np.uint16)
    labels[:, 2:10, 1:5] = 1
    labels[:, 2:10, 6:10] = 2
    return labels


def _zero(planes: int = 5) -> np.ndarray:
    return np.zeros((planes, H, W), np.float32)


def _well(tmp_path: Path, frames: dict[str, tuple[np.ndarray, np.ndarray]]) -> Path:
    """``A01_out.zip`` holding, per field, ``exp_mcherry_A01_<field>_24h_smfish.tif`` and ``..._labels.tif``."""
    path = tmp_path / "A01_out.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for field, (smfish, labels) in frames.items():
            zf.writestr(f"exp_mcherry_A01_{field}_24h_smfish.tif", _tif(smfish))
            zf.writestr(f"exp_mcherry_A01_{field}_24h_labels.tif", _tif(labels))
    return path


def _count(tmp_path: Path, frames, *, volume: bool = True, threshold: float = THRESHOLD):
    """``(voxels, spots)`` per ``(field, nucleus)`` as ``_process_well`` returns them for the archive, through the real classifier."""
    from review.features.smfish.controller import make_classifier
    from review.data.smfish_frames import fov_tp_extractor

    zip_path = _well(tmp_path, frames)
    spots: dict = {}
    counts = worker._process_well(
        well="A01", zip_path=zip_path, channel="mcherry", threshold=threshold, classifier=make_classifier("_"),
        fov_tp_extractor=fov_tp_extractor({"fov_index": 3, "tp_index": 4}, "_"), volume=volume,
        spots3d=spots if volume else None)
    named = lambda table: {(key[1], int(key[3])): value for key, value in table.items()}   # noqa: E731
    return named(counts), named(spots)


def test_a_spot_on_three_planes_is_three_voxels_and_one_spot(tmp_path):
    img = _zero()
    img[1:4, 5, 2] = 9.0                      # one pixel, planes 2-4 (indices 1-3), inside cell 1
    voxels, spots = _count(tmp_path, {"1": (img, _two_cells())})
    assert voxels == {("1", 1): 3, ("1", 2): 0}
    assert spots == {("1", 1): 1, ("1", 2): 0}


def test_diagonal_planes_join_into_one_spot(tmp_path):
    img = _zero()
    img[1, 5, 2] = 9.0                        # the pixel steps one column per plane: neighbours only by a corner or an edge
    img[2, 5, 3] = 9.0
    voxels, spots = _count(tmp_path, {"1": (img, _two_cells())})
    assert voxels[("1", 1)] == 2
    assert spots[("1", 1)] == 1, "full connectivity joins the two planes; face connectivity would count 2"
    assert SPOT_CONNECTIVITY == 3
    # And the opposite error: two pixels two columns apart on one plane are two spots.
    apart = _zero()
    apart[2, 5, 1] = 9.0
    apart[2, 5, 3] = 9.0
    assert _count(tmp_path, {"1": (apart, _two_cells())})[1][("1", 1)] == 2


def test_a_spot_across_a_cell_boundary_counts_in_each_cell(tmp_path):
    both = _zero()
    touching = _two_cells()
    touching[:, :, 5] = 2                     # the cells now touch: column 4 is cell 1 and column 5 is cell 2
    both[2, 5, 4:6] = 9.0                     # one connected run of two voxels, one in each cell
    voxels, spots = _count(tmp_path, {"1": (both, touching)})
    assert voxels == {("1", 1): 1, ("1", 2): 1}
    assert spots == {("1", 1): 1, ("1", 2): 1}, "one connected run of two voxels is a piece in each cell, not one spot in the first"


def test_a_cell_with_no_spot_is_zero_and_a_mismatched_pair_is_blank(tmp_path, caplog):
    good = _zero()
    good[1:3, 5, 2] = 9.0
    mismatched = (_zero(planes=4), _two_cells(planes=5))          # four smFISH planes against five label planes
    zip_path = _well(tmp_path, {"1": (good, _two_cells()), "2": mismatched})
    csv_path = tmp_path / "A01.csv"
    pd.DataFrame({"well": ["A01"] * 4, "fov": ["1", "1", "2", "2"], "timepoint": ["24h"] * 4,
                  "nucleus_id": ["1", "2", "1", "2"], "mcherry_smfish_count": ["7"] * 4,
                  "mcherry_smfish_spots3d": ["7"] * 4}).to_csv(csv_path, index=False)

    from review.features.smfish.controller import make_classifier
    from review.data.smfish_frames import fov_tp_extractor

    spots: dict = {}
    counts = worker._process_well(
        well="A01", zip_path=zip_path, channel="mcherry", threshold=THRESHOLD, classifier=make_classifier("_"),
        fov_tp_extractor=fov_tp_extractor({"fov_index": 3, "tp_index": 4}, "_"), volume=True, spots3d=spots)
    tally: dict = {}
    worker._write_counts_to_csvs(tmp_path, {"A01": zip_path}, counts, "mcherry_smfish_count", {"A01": csv_path},
                                 tally=tally, also={"mcherry_smfish_spots3d": spots})
    frame = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    assert frame["mcherry_smfish_count"].tolist() == ["2", "0", "", ""], "cell 1 two voxels, cell 2 a measured zero, field 2 never counted"
    assert frame["mcherry_smfish_spots3d"].tolist() == ["1", "0", "", ""]
    assert tally == {"uncounted": 2}, "the cells of the mismatched pair are tallied for the run's closing message"


def test_the_worker_reads_whole_stacks_in_a_volume_dataset(tmp_path, monkeypatch):
    """Through ``apply_global_threshold_async``, the caller's own sequence: the CSV holds the whole cell's counts, not page 0's.

    The spot is on planes 2-4 only, so page 0 (what the one-plane reader returns) sees nothing: a worker that read page 0
    would write 0 and 0.
    """
    from review.features.smfish.controller import make_classifier
    from review.data.smfish_frames import fov_tp_extractor

    img = _zero()
    img[1:4, 5, 2] = 9.0
    zip_path = _well(tmp_path, {"1": (img, _two_cells())})
    csv_path = tmp_path / "A01.csv"
    pd.DataFrame({"well": ["A01", "A01"], "fov": ["1", "1"], "timepoint": ["24h", "24h"], "nucleus_id": ["1", "2"],
                  "mcherry_smfish_count": ["", ""]}).to_csv(csv_path, index=False)
    done: list[str] = []
    thread = worker.apply_global_threshold_async(
        out_dir=tmp_path, well_to_zip={"A01": zip_path}, channel="mcherry", threshold=THRESHOLD,
        classifier=make_classifier("_"), fov_tp_extractor=fov_tp_extractor({"fov_index": 3, "tp_index": 4}, "_"),
        status_cb=lambda _m: None, done_cb=done.append, well_to_csv={"A01": csv_path}, volume=True)
    thread.join(30)
    assert done and done[-1].startswith("Apply global threshold complete"), done
    frame = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    assert frame["mcherry_smfish_count"].tolist() == ["3", "0"]
    assert frame["mcherry_smfish_spots3d"].tolist() == ["1", "0"]


def test_the_closing_message_names_a_shape_mismatch_as_its_own_reason(tmp_path):
    """A pair skipped for stacks of different shapes is not "an image that could not be read": the message says which."""
    from review.features.smfish.controller import make_classifier
    from review.data.smfish_frames import fov_tp_extractor

    good = _zero()
    good[1:3, 5, 2] = 9.0
    zip_path = _well(tmp_path, {"1": (good, _two_cells()), "2": (_zero(planes=4), _two_cells(planes=5))})
    csv_path = tmp_path / "A01.csv"
    pd.DataFrame({"well": ["A01"] * 4, "fov": ["1", "1", "2", "2"], "timepoint": ["24h"] * 4,
                  "nucleus_id": ["1", "2", "1", "2"], "mcherry_smfish_count": [""] * 4}).to_csv(csv_path, index=False)

    def run(volume_frames: bool) -> str:
        done: list[str] = []
        thread = worker.apply_global_threshold_async(
            out_dir=tmp_path, well_to_zip={"A01": zip_path}, channel="mcherry", threshold=THRESHOLD,
            classifier=make_classifier("_"), fov_tp_extractor=fov_tp_extractor({"fov_index": 3, "tp_index": 4}, "_"),
            status_cb=lambda _m: None, done_cb=done.append, well_to_csv={"A01": csv_path}, volume=volume_frames)
        thread.join(30)
        return done[-1]

    message = run(True)
    assert "2 cell(s) were never counted" in message
    assert "1 field(s) had an smFISH stack and a mask stack of different shapes" in message
    assert worker._uncounted_sentence(0, 0) == "", "a run that counted every cell says nothing about uncounted ones"
    assert "different shapes" not in worker._uncounted_sentence(3, 0), "a reason that did not happen is not named"


def test_a_2d_dataset_writes_only_the_count_column_unchanged(tmp_path):
    from review.features.smfish.controller import make_classifier
    from review.data.smfish_frames import fov_tp_extractor

    img = np.zeros((H, W), np.float32)
    img[5, 2] = 9.0
    img[5, 7] = 9.0
    img[6, 7] = 9.0
    labels = np.zeros((H, W), np.uint16)
    labels[2:10, 1:5] = 1
    labels[2:10, 6:10] = 2
    zip_path = _well(tmp_path, {"1": (img, labels)})
    csv_path = tmp_path / "A01.csv"
    before = pd.DataFrame({"well": ["A01", "A01"], "fov": ["1", "1"], "timepoint": ["24h", "24h"],
                           "nucleus_id": ["1", "2"], "mcherry_smfish_count": ["", ""]})
    before.to_csv(csv_path, index=False)
    thread = worker.apply_global_threshold_async(
        out_dir=tmp_path, well_to_zip={"A01": zip_path}, channel="mcherry", threshold=THRESHOLD,
        classifier=make_classifier("_"), fov_tp_extractor=fov_tp_extractor({"fov_index": 3, "tp_index": 4}, "_"),
        status_cb=lambda _m: None, done_cb=lambda _m: None, well_to_csv={"A01": csv_path})
    thread.join(30)
    want = before.assign(mcherry_smfish_count=["1", "2"]).to_csv(index=False)
    assert csv_path.read_text() == want, "a 2-D dataset's file is the one column, as it always was"


def test_the_pure_counts_agree_with_the_worker_and_the_plane_rule():
    img = _zero()
    img[1:4, 5, 2] = 9.0
    labels = _two_cells()
    assert spot_counts(img, labels, THRESHOLD) == {1: 3, 2: 0}
    assert spot_counts_3d(img, labels, THRESHOLD) == {1: 1, 2: 0}
    assert smfish_frames.whole_cell_totals(img, labels, THRESHOLD) == (3, 1)
    with pytest.raises(ValueError, match="need them to match|must match|a count needs them to match"):
        spot_counts_3d(_zero(planes=4), labels, THRESHOLD)
    assert spot_counts_3d(img, np.zeros_like(labels), THRESHOLD) == {}


def test_a_one_plane_member_of_a_volume_dataset_counts_its_spots_in_2d():
    flat = np.zeros((H, W), np.float32)
    flat[5, 2] = 9.0
    flat[6, 3] = 9.0                          # diagonal neighbours: one spot at 8-connectivity
    flat[5, 7] = 9.0
    assert spot_counts_3d(flat, _two_cells()[0], THRESHOLD) == {1: 1, 2: 1}


# ── the metric ───────────────────────────────────────────────────────────────────────────────────────────────────────


def _ctx(*, smfish=("mcherry",), spots3d=(), handling="volume"):
    from review.core.channel_state import ChannelState

    channel = ChannelState(smfish_channels=set(smfish), smfish_spots3d_channels=set(spots3d),
                           fluor_channels=["mcherry", "gfp"])
    dataset = real(DatasetState, pipeline_info={"z": {"handling": handling}} if handling else {})
    return viewer_ctx(state=app_state(channel=channel, dataset=dataset))


def _offered(ctx, channel):
    from review.core.channel_state_controller import metric_options

    return {o.value: o for o in metric_options(ctx, channel_entry=channel, smfish_channel=channel)}


def test_the_spots3d_metric_is_offered_only_where_its_column_exists():
    from review.data.data_loading import detect_smfish_channels, detect_smfish_spots3d_channels

    frame = pd.DataFrame({"mcherry_smfish_count": [1], "mcherry_smfish_spots3d": [1], "gfp_smfish_count": [2]})
    assert detect_smfish_channels(frame) == ["gfp", "mcherry"]
    assert detect_smfish_spots3d_channels(frame) == ["mcherry"]
    assert detect_smfish_spots3d_channels(pd.DataFrame({"mcherry_smfish_count": [1]})) == []
    both = _offered(_ctx(smfish=("mcherry", "gfp"), spots3d=("mcherry",)), "mcherry")
    assert both["smFISH Spots (3-D)"].enabled and both["smFISH Count"].enabled
    only_count = _offered(_ctx(smfish=("mcherry", "gfp"), spots3d=("mcherry",)), "gfp")
    assert only_count["smFISH Count"].enabled and not only_count["smFISH Spots (3-D)"].enabled
    two_d = _offered(_ctx(spots3d=(), handling=None), "mcherry")
    assert two_d["smFISH Count"].enabled and "smFISH Spots (3-D)" not in two_d, "a 2-D dataset's list does not carry it at all"


def test_the_count_label_says_voxels_in_a_volume_dataset():
    volume = _offered(_ctx(spots3d=("mcherry",)), "mcherry")
    assert volume["smFISH Count"].label == "smFISH Count (voxels)", "the shown words say what is counted"
    assert volume["smFISH Count"].value == "smFISH Count", "the stored label is unchanged, so saved selections still resolve"
    assert volume["smFISH Spots (3-D)"].label == "smFISH Spots (3-D)"
    flat = _offered(_ctx(handling="max"), "mcherry")
    assert flat["smFISH Count"].label == "smFISH Count"


def test_the_spots3d_metric_reads_its_own_column_and_is_dropped_off_its_channel():
    from review.core.channel_state_controller import col_for_scatter_axis

    ctx = _ctx(smfish=("mcherry", "gfp"), spots3d=("mcherry",))
    assert col_for_scatter_axis(ctx, "MCHERRY", "smfish_spots3d") == "mcherry_smfish_spots3d"
    assert col_for_scatter_axis(ctx, "MCHERRY", "smfish_count") == "mcherry_smfish_count"
    state = ctx.state.channel
    state.active_channel, state.active_metric = "gfp", "smfish_spots3d"
    state.normalize_metric()
    assert state.active_metric == "mean_intensity", "gfp carries no spots3d column"
    state.active_channel, state.active_metric = "mcherry", "smfish_spots3d"
    state.normalize_metric()
    assert state.active_metric == "smfish_spots3d"


def test_the_details_line_says_what_each_count_is_in_a_volume_dataset():
    from review.core.z_note import measured_on_line
    from review.data.metric_labels import SMFISH_COUNT_VOLUME_NOTE, SMFISH_SPOTS3D_NOTE

    block = {"handling": "volume", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "z_step_um": 0.5}

    def line(metric, handling="volume"):
        ctx = _ctx(spots3d=("mcherry",), handling=handling)
        ctx.state.dataset.pipeline_info["z"] = {**block, "handling": handling}
        ctx.state.dataset.well_paths = {}
        ctx.state.channel.active_metric = metric
        return measured_on_line(ctx)

    assert line("smfish_count").endswith(SMFISH_COUNT_VOLUME_NOTE)
    assert line("smfish_spots3d").endswith(SMFISH_SPOTS3D_NOTE)
    assert SMFISH_COUNT_VOLUME_NOTE == ("Counted in 3-D cells: voxels above the threshold, "
                                        "not comparable with a 2-D run's pixel count.")
    assert SMFISH_SPOTS3D_NOTE not in line("mean_intensity") and SMFISH_COUNT_VOLUME_NOTE not in line("mean_intensity")
    assert SMFISH_COUNT_VOLUME_NOTE not in line("smfish_count", handling="max"), "a projection run's count is its pixel count"
