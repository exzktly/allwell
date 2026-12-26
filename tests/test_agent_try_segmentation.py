"""What ``agent.try_segmentation`` finds, draws, states and refuses (``playground/_agent_try.py``).

StarDist is a stand-in that finds bright blobs (``tests/fixtures/stand_in_stardist``), so which cells there are, and how
large, is known from the arrays the fixture wrote. Here the job runs in this process; the real worker, its real job, the
Playground page beside it and a real run are ``tests/test_agent_try_segmentation_app.py``.
"""

from __future__ import annotations

import base64
import io
import json
import math

import numpy as np
import pytest
from PIL import Image

from agent import tries
from agent.protocol import ListSettings, Refused, TrySegmentation, encode_result, read_params
from review.domain.z_view import ZView
from tests._minimal_shell import load_dataset, minimal_shell
from tests._stand_in_stardist import importable
from tests.fixtures.field_image_dataset import SHAPE, build_field_image_dataset, raw_of, tif

WHITE = (255, 255, 255)
#: Field 1's cells as the stand-in sees them: 1 and 2 touch, so they are one blob of 20 x 44; then 20 x 26, and 16 x 20 cut
#: by the image's edge.
AREAS = [880, 520, 320]
AS_IS = {"max_px": SHAPE[1]}
#: The correction the page opens with, as a run's: 60 micrometres at 0.65 a pixel.
MESH = {"analyze_flatfield": "none", "analyze_background": "robust_mesh", "analyze_tophat_radius_nir": 92, "analyze_mesh_ratio": 3.0,
        "analyze_mesh_sigma": 3.0}


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_field_image_dataset(tmp_path_factory.mktemp("try") / "plate")


def opened(qtbot, root):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, root / "out")
    ctx.state.dataset.in_dir = root / "in"
    ctx.state.dataset.data_dir = root / "out"
    for well, table in list(ctx.state.dataset.well_paths.items()):
        ctx.state.repo.open_well(well, table, load_rows=True)
    return ctx


@pytest.fixture
def ctx(qtbot, plate):
    return opened(qtbot, plate)


class _Job:
    def progress(self, **_told): ...
    def flush(self): ...
    def stop_asked(self): return False


@pytest.fixture(autouse=True)
def stardist(tmp_path, monkeypatch):
    """The stand-in, and jobs that are done as soon as they are begun. Yields what each was asked for."""
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    begun = []

    def start(kind, instructions, **how):
        begun.append((kind, instructions, how))
        tries.run(instructions, _Job())
        return {"job_id": f"{kind}-{len(begun)}"}

    monkeypatch.setattr(tries.jobs, "start", start)
    monkeypatch.setattr(tries.jobs, "status", lambda _id: {"state": "done", "progress": None, "error": None})
    with importable(monkeypatch, tmp_path / "keras"):
        weights = tmp_path / "keras" / "models" / "StarDist2D" / "2D_versatile_fluo" / "weights_best.h5"
        weights.parent.mkdir(parents=True)
        weights.write_bytes(b"x")
        yield begun


def answer(ctx, **asked) -> dict:
    params = read_params(TrySegmentation, asked)
    return json.loads(encode_result(1, ctx.features.query("agent.try_segmentation", ctx, params)))["result"]


def ask(ctx, **asked) -> tuple[np.ndarray, dict]:
    got = answer(ctx, **asked)
    if "going" in got:
        got = answer(ctx, **asked, job_id=got["going"]["job_id"])
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(got["png"])))), got["drawn"]


def refusal(ctx, **asked) -> str:
    with pytest.raises(Refused) as caught:
        ask(ctx, **asked)
    return str(caught.value)


def spread(values) -> list[float]:
    """The smallest, the median and the largest, as an answer writes them."""
    return [float(f"{v:.4g}") for v in (min(values), sorted(values)[len(values) // 2], max(values))]


def ends(said: dict) -> list[float]:
    return [said["smallest"], said["median"], said["largest"]]


def across(area: float) -> float:
    return 2 * math.sqrt(area / math.pi)


# ── what is found and drawn ─────────────────────────────────────────────────

def test_the_cells_of_a_field_are_counted_and_measured(ctx, stardist, plate):
    rgb, drawn = ask(ctx, **AS_IS)
    assert drawn["frame"] == {"well": "A01", "channel": "DAPI", "timepoint_h": 24.0, "fov": "1", "shown": "A01 DAPI t24h fov1"}
    cells = drawn["cells"]
    assert {k: cells[k] for k in ("found", "left_out_by_qc", "kept", "touching_the_edge")} == {
        "found": 3, "left_out_by_qc": 0, "kept": 3, "touching_the_edge": 1}
    assert ends(cells["area_px"]) == [320, 520, 880]
    assert ends(cells["area_um2"]) == spread([a * 0.65 ** 2 for a in AREAS])
    assert ends(cells["diameter_px"]) == spread([across(a) for a in AREAS])
    assert ends(cells["diameter_um"]) == spread([0.65 * across(a) for a in AREAS])
    assert drawn["image"] == {"size_px": [144, 96], "pixel_size_um": 0.65}
    assert drawn["the_run_found"] == 4
    assert drawn["stardist"] | {"seconds": 0} == {
        "seconds": 0, "segmented_by_an_earlier_request": False, "model_probability": 0.5, "model_overlap": 0.3}
    assert drawn["as_a_run"] == {"segmentation_method": "stardist_nuclei", "segmentation_channel": "DAPI", "other": {
        "analyze_stardist_prob": "auto", "analyze_stardist_nms": "", **MESH}}
    assert drawn["notes"] == []
    assert "3 labels found." in drawn["read_out"] and "StarDist: 3 nuclei (prob=model, nms=model)" in drawn["read_out"]
    # The one blob of cells 1 and 2 has its outline round both, and none between them.
    for at in ((10, 20), (29, 63), (10, 40)):
        assert tuple(rgb[at]) == WHITE
    assert tuple(rgb[20, 40]) != WHITE and tuple(rgb[20, 39]) != WHITE

    (kind, instructions, how), = stardist
    assert (kind, how["writes"], how["reads"], how["lane"]) == ("segmentation-try", None, [plate / "in"], "try")
    from process_microscopy import correct_single_frame
    want = correct_single_frame(raw_of("A01", "DAPI", "1", 24.0), background_method="robust_mesh", radius=92)
    np.testing.assert_array_equal(np.load(instructions["frames"][0]["frame"]), want)


def test_the_default_request_is_what_the_page_shows_when_segment_is_pressed(ctx, monkeypatch):
    from review.features.image_browser.playground import controller as ctl
    from services.frame_preview import segment_frame

    rgb, drawn = ask(ctx, **AS_IS)
    monkeypatch.setattr(ctl, "request_stardist_labels", lambda arr, *, prob_thresh, nms_thresh, on_done, **_how: on_done(
        segment_frame(arr, prob_thresh=prob_thresh, nms_thresh=nms_thresh)))
    ctl.settle_opening_correction(ctx)      # as the page's builder does
    ctl.playground_activate(ctx)
    ctl.playground_segment_now(ctx)
    page = ctx.state.playground
    np.testing.assert_array_equal(rgb, page.base_rgb)
    assert drawn["read_out"] == page.status_text
    assert drawn["cells"]["kept"] == page.display_facts["labels_kept"] == 3
    assert drawn["frame"]["well"] == page.well


@pytest.mark.parametrize("asked, cells", [
    ({"fov": "2"}, [30 * 20, 20 * 24]), ({"well": "B02"}, AREAS), ({"timepoint_h": 48}, AREAS),
    ({"channel": "dapi"}, AREAS)], ids=str)
def test_each_name_picks_its_own_image(ctx, stardist, asked, cells):
    at = {"well": "A01", "fov": "1", "timepoint_h": 24, "channel": "DAPI", **asked}
    drawn = ask(ctx, **asked, settings={"background": "none"})[1]
    assert drawn["as_a_run"]["other"]["analyze_background"] == "none"
    assert sorted(ends(drawn["cells"]["area_px"])[::2]) == [min(cells), max(cells)]
    frame = np.load(stardist[0][1]["frames"][0]["frame"])
    np.testing.assert_array_equal(frame, raw_of(at["well"], at["channel"].upper(), at["fov"], float(at["timepoint_h"])))


def test_each_threshold_reaches_stardist_as_itself(ctx, stardist):
    split = ask(ctx, settings={"seg_nms": 0.7, "seg_prob": 0.1})[1]
    assert split["cells"]["found"] == 6 and split["settings_in_force"]["seg_nms"] == "0.7"
    assert split["as_a_run"]["other"] == {"analyze_stardist_prob": 0.1, "analyze_stardist_nms": 0.7, **MESH}
    strict = ask(ctx, settings={"seg_prob": 1.0})[1]
    assert strict["cells"] == {"found": 0, "left_out_by_qc": 0, "kept": 0, "touching_the_edge": 0, "diameter_px": None,
                               "diameter_um": None, "area_px": None, "area_um2": None}
    assert [(f["prob"], f["nms"]) for _k, i, _h in stardist for f in i["frames"]] == [(0.1, 0.7), (1.0, None)]


def test_the_correction_is_the_runs_and_comes_back_in_a_runs_names(ctx, stardist):
    from process_microscopy import correct_single_frame

    raw = raw_of("A01", "DAPI", "1", 24.0)
    drawn = ask(ctx, settings={"flatfield": "gaussian", "background": "top_hat", "radius": 40})[1]
    want = correct_single_frame(raw, flatfield_mode="gaussian", background_method="top_hat", radius=40)
    np.testing.assert_array_equal(np.load(stardist[-1][1]["frames"][0]["frame"]), want)
    assert drawn["as_a_run"]["other"] == {
        "analyze_stardist_prob": "auto", "analyze_stardist_nms": "", "analyze_flatfield": "gaussian",
        "analyze_background": "top_hat", "analyze_tophat_radius_nir": 40}
    assert drawn["notes"] == ["A run corrects every channel it measures with this flat-field and background method, not only "
                              "the one cells are found in."]
    mesh = ask(ctx, settings={"background": "robust_mesh", "mesh_ratio": 2.5, "mesh_sigma": 1.5})[1]
    # 60 micrometres at 0.65 a pixel: what a run with a blank radius would use.
    assert mesh["as_a_run"]["other"] == {
        "analyze_stardist_prob": "auto", "analyze_stardist_nms": "", "analyze_flatfield": "none",
        "analyze_background": "robust_mesh", "analyze_tophat_radius_nir": 92, "analyze_mesh_ratio": 2.5, "analyze_mesh_sigma": 1.5}
    want = correct_single_frame(raw, background_method="robust_mesh", radius=92, mesh_ratio=2.5, mesh_sigma=1.5)
    np.testing.assert_array_equal(np.load(stardist[-1][1]["frames"][0]["frame"]), want)
    fft = ask(ctx, settings={"background": "fft_bandpass", "radius": 40, "fft_small": 2})[1]
    assert fft["as_a_run"]["other"]["analyze_fft_small_nir"] == 2 and "analyze_mesh_ratio" not in fft["as_a_run"]["other"]


def test_the_corrected_image_is_segmented_whatever_stage_is_shown(ctx, stardist):
    given = {"background": "top_hat", "radius": 40}
    corrected, _drawn = ask(ctx, **AS_IS, settings=given)
    for stage, shown in (("raw", "Raw"), ("flatfield", "Flat-field only")):
        seen, drawn = ask(ctx, **AS_IS, settings={**given, "stage": stage})
        assert len(stardist) == 1, "the same pixels as before"
        assert drawn["as_a_run"]["other"]["analyze_background"] == "top_hat"
        assert f"segmented the corrected frame (you are viewing {shown})" in drawn["read_out"]
        assert (seen != corrected).any()


@pytest.mark.parametrize("bounds, kept, out", [
    ({"qc_min": 400}, [520, 880], 1), ({"qc_max": 600}, [320, 520], 1), ({"qc_min": 400, "qc_max": 600}, [520, 520], 2)], ids=str)
def test_the_size_bounds_leave_cells_out_and_say_how_many(ctx, bounds, kept, out):
    drawn = ask(ctx, settings=bounds)[1]
    assert (drawn["cells"]["found"], drawn["cells"]["left_out_by_qc"], drawn["cells"]["kept"]) == (3, out, 3 - out)
    assert ends(drawn["cells"]["area_px"])[::2] == kept
    assert {k: v for k, v in drawn["as_a_run"]["other"].items() if "qc" in k} == {
        "analyze_qc_remove_debris": True, "analyze_qc_min_area": bounds.get("qc_min", 0), "analyze_qc_max_area": bounds.get("qc_max", 0)}
    assert any("leaves out those outside the size bounds as a filter" in note for note in drawn["notes"])


def test_without_a_recorded_pixel_size_nothing_is_given_in_micrometres(qtbot, tmp_path):
    ctx = opened(qtbot, build_field_image_dataset(tmp_path / "plate", scale_um=None))
    drawn = ask(ctx)[1]
    assert drawn["image"]["pixel_size_um"] is None
    assert (drawn["cells"]["diameter_um"], drawn["cells"]["area_um2"]) == (None, None)
    assert ends(drawn["cells"]["area_px"]) == [320, 520, 880]
    assert drawn["notes"] == ["The size of a pixel is not recorded for this image, so sizes are in pixels only."]


def test_a_shrunk_picture_keeps_every_outline_and_a_small_image_is_enlarged_evenly(ctx):
    rgb, drawn = ask(ctx, max_px=100)
    assert drawn["picture"] == {"size_px": [100, 67], "picture_px_per_image_px": 0.6944}
    left = rgb[8:20, 14]                       # the left side of the first blob, at column 20 of the image
    assert (left == 255).all()
    big, drawn = ask(ctx, max_px=300)
    assert drawn["picture"] == {"size_px": [288, 192], "picture_px_per_image_px": 2.0}
    np.testing.assert_array_equal(big[::2, ::2], ask(ctx, **AS_IS)[0])
    plain = ask(ctx, **AS_IS, settings={"overlay": False})[0]
    assert tuple(plain[10, 20]) != WHITE


def test_the_binary_picture_and_its_settings(ctx):
    rgb, _drawn = ask(ctx, **AS_IS, settings={"binary": True, "colors": False, "threshold": 2700, "background": "none"})
    # The mean of each blob in the raw image: only those above the threshold are filled.
    raw = raw_of("A01", "DAPI", "1", 24.0)
    assert (rgb[60, 100] == 255).all() == (raw[50:70, 90:116].mean() > 2700)
    assert (rgb[20, 30] == 255).all() == (raw[10:30, 20:64].mean() > 2700)
    assert tuple(rgb[0, 0]) == (0, 0, 0)
    assert len({tuple(p) for p in rgb.reshape(-1, 3)}) == 2, "one of them is filled and one is not"


# ── the outlines a run saved ────────────────────────────────────────────────

def test_with_live_stardist_off_the_runs_own_outlines_are_shown(ctx, stardist):
    _rgb, drawn = ask(ctx, settings={"seg_live": False})
    assert (drawn["cells"]["found"], drawn["method"], drawn["stardist"], drawn["as_a_run"], stardist) == (4, None, None, None, [])
    assert drawn["notes"] == ["Live StarDist is off, so nothing was segmented: the outlines are those the dataset's own run "
                              "saved, and the correction set here did not change them."]


# ── one image file ──────────────────────────────────────────────────────────

@pytest.fixture
def loose(tmp_path):
    folder = tmp_path / "raw" / "in" / "A01"
    folder.mkdir(parents=True)
    path = folder / "one.tif"
    path.write_bytes(tif(raw_of("B02", "DAPI", "2", 48.0)))
    return path


def test_an_image_nobody_analysed_is_segmented_with_no_dataset(qtbot, loose, plate, stardist):
    ctx, _window = minimal_shell(qtbot)
    _rgb, drawn = ask(ctx, image=str(loose))
    assert drawn["frame"] == {"image": str(loose), "shown": "one.tif"}
    assert (drawn["cells"]["found"], drawn["image"]["pixel_size_um"], drawn["the_run_found"]) == (2, None, None)
    assert "segmentation_channel" not in drawn["as_a_run"]
    assert drawn["notes"] == ["The size of a pixel is not recorded for this image, so sizes are in pixels only.",
                              "as_a_run names no segmentation_channel, because one image file does not say which channel it is."]
    assert stardist[0][2]["reads"] == [loose.parent]
    # A converted dataset keeps its record beside the wells.
    (loose.parent.parent / "acquisition.json").write_bytes((plate / "in" / "acquisition.json").read_bytes())
    assert ask(ctx, image=str(loose))[1]["image"]["pixel_size_um"] == 0.65
    (loose.parent.parent / "acquisition.json").write_text("{")
    assert ask(ctx, image=str(loose))[1]["image"]["pixel_size_um"] is None


@pytest.mark.parametrize("asked, says", [
    ({"well": "A01", "timepoint_h": 24}, "Leave out well, timepoint_h."),
    ({"settings": {"flatfield": "basic", "bgwell": "A01"}}, "An image file alone has no well to take a reference from."),
    ({"image": "/nowhere/x.tif"}, "There is no file /nowhere/x.tif.")])
def test_what_one_file_cannot_do_is_refused(ctx, loose, asked, says):
    assert says in refusal(ctx, **{"image": str(loose), **asked})


def test_a_file_that_is_no_image_is_refused_in_the_pages_words(ctx, tmp_path):
    (tmp_path / "x.tif").write_text("no image")
    assert refusal(ctx, image=str(tmp_path / "x.tif")) == "Could not read x.tif."


# ── a correction made from another well ─────────────────────────────────────

def test_the_reference_is_built_as_the_page_builds_it(ctx, stardist):
    from process_microscopy import correct_single_frame
    from review.features.image_browser.playground.worker import build_reference_fields

    drawn = ask(ctx, settings={"background": "empty_well", "bgwell": "B02"})[1]
    _ff, field = build_reference_fields(ctx, "B02", "dapi", flatfield_mode="none", background_method="empty_well")
    want = correct_single_frame(raw_of("A01", "DAPI", "1", 24.0), background_method="empty_well", bg_field=field)
    np.testing.assert_allclose(np.load(stardist[-1][1]["frames"][0]["frame"]), want)
    assert drawn["as_a_run"]["other"]["analyze_background_well"] == "B02"
    assert "analyze_tophat_radius_nir" not in drawn["as_a_run"]["other"]
    assert any(note.startswith("The reference was made here from the first 30 images") for note in drawn["notes"])


@pytest.mark.parametrize("given, says", [
    ({"background": "empty_well"}, "Name it with bgwell."),
    ({"flatfield": "basic", "bgwell": "H12"}, "no usable DAPI frames in well H12")])
def test_a_reference_that_cannot_be_made_is_refused_and_not_left_out(ctx, stardist, given, says):
    assert says in refusal(ctx, settings=given)
    assert stardist == []


def test_a_reference_that_takes_too_long_is_refused(ctx, monkeypatch):
    from review.features.image_browser.playground import _agent_page

    monkeypatch.setattr(_agent_page, "REFERENCE_LIMIT_S", -1.0)
    assert refusal(ctx, settings={"background": "empty_well", "bgwell": "B02"}).startswith(
        "Reading the reference well took too long: ")


# ── refusals ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("asked, says", [
    ({"well": "C07"}, "Unknown well 'C07'. Available: A01, B02."),
    ({"fov": "9"}, "Unknown field '9'. Available: 1, 2."),
    ({"timepoint_h": 7}, "Unknown timepoint 7.0. Available: 24.0, 48.0."),
    ({"channel": "rfp"}, "Unknown channel 'rfp'. Available: dapi, gfp."),
    ({"method": "cellpose"}, "cellpose cannot be tried on one field"),
    ({"method": "otsu"}, "Unknown method 'otsu'. Available: stardist_nuclei."),
    ({"max_px": 99}, "max_px must be from 100 to 2000, not 99."),
    ({"max_px": 2001}, "max_px must be from 100 to 2000, not 2001."),
    ({"settings": {"seg_prob": 1.5}}, "Probability must be between 0 and 1, or auto for the model's own."),
    ({"settings": {"seg_nms": 1.2}}, "Overlap (NMS) must be between 0 and 1"),
    ({"settings": {"seg_nms": "much"}}, "seg_nms takes a number from 0 to 1, or auto, not 'much'."),
    ({"settings": {"seg_prob": -0.5}}, "seg_prob takes a number from 0 to 1, or auto, not '-0.5'."),
    ({"settings": {"lut_max": "bright"}}, "lut_max takes a number, or auto, not 'bright'."),
    ({"settings": {"lut_min": 900, "lut_max": 900}}, "lut_max must be above lut_min, and 900 is not above 900."),
    ({"settings": {"background": "top_hat", "radius": 0}}, "radius must be above 0, not 0."),
    ({"settings": {"background": "top_hat", "radius": 12.5}}, "radius"),
    ({"settings": {"qc_min": -1}}, "qc_min cannot be below 0, and is -1."),
    ({"settings": {"background": "none", "radius": 30}}, "radius"),
    ({"settings": {"seg_live": False, "seg_prob": 0.3}}, "seg_live is off, so nothing is segmented."),
    ({"settings": {"threshold": 5}}, "it is for the binary picture, and binary is off."),
    ({"settings": {"binary": True, "lut_min": 5}}, "binary is on"),
    ({"settings": {"stage": "raw", "seg_live": False, "background": "top_hat"}}, "Raw runs no correction."),
    ({"settings": {"channel": "GFP"}}, "channel is set by the request's own channel"),
    ({"settings": {"side_views": True}}, "side views draw cuts"),
    ({"settings": {"diameter": 30}}, "Unknown setting of Playground 'diameter'."),
], ids=str)
def test_what_cannot_be_done_is_refused_by_name(ctx, stardist, asked, says):
    assert says in refusal(ctx, **asked)
    assert stardist == [], "nothing was segmented for it"


def test_a_field_with_no_image_is_refused(qtbot, tmp_path):
    from tests.fixtures.field_image_dataset import edit_archive, name_of

    root = build_field_image_dataset(tmp_path / "plate")
    edit_archive(root / "in" / "B02.zip", {f"{name_of('B02', 'DAPI', '2', 48.0)}.tif": None})
    ctx = opened(qtbot, root)
    assert refusal(ctx, well="B02", fov="2", timepoint_h=48) == "No raw image for the selected frame."


# ── StarDist itself ─────────────────────────────────────────────────────────

def test_without_stardist_the_answer_says_what_to_install(ctx, stardist, monkeypatch):
    from services import frame_preview

    monkeypatch.setattr(frame_preview, "missing_stardist_deps", lambda: ["stardist", "tensorflow"])
    said = refusal(ctx)
    assert "(stardist, tensorflow missing)" in said and "requirements.txt" in said and stardist == []


def test_a_missing_model_is_downloaded_as_the_page_does_and_said_while_it_is(ctx, stardist, tmp_path, monkeypatch):
    import shutil

    shutil.rmtree(tmp_path / "keras")
    stages = []
    monkeypatch.setattr(_Job, "progress", lambda _self, **how: stages.append(how["stage"]))
    assert ask(ctx)[1]["cells"]["found"] == 3 and "downloading the StarDist model" in stages


def test_a_job_that_failed_is_said_and_not_begun_again(ctx, stardist, monkeypatch):
    monkeypatch.setattr(tries, "run", lambda *_a: None)          # it ends and nothing is found
    begun = {"kind": tries.KIND, "instructions": {"frames": []}}
    monkeypatch.setattr(tries.jobs, "asked", lambda _id: begun)
    going = answer(ctx)["going"]
    with pytest.raises(Refused, match="is not segmenting what this request asks for"):
        answer(ctx, job_id=going["job_id"])
    begun["instructions"] = stardist[0][1]
    monkeypatch.setattr(tries.jobs, "status", lambda _id: {"state": "failed", "progress": None, "error": "No memory."})
    with pytest.raises(Refused, match='did not finish .job segmentation-try-1 is "failed".: No memory.'):
        answer(ctx, job_id=going["job_id"])
    monkeypatch.setattr(tries.jobs, "status", lambda _id: {"state": "running", "progress": {"stage": "segmenting"}, "error": None})
    assert answer(ctx, job_id=going["job_id"]) == {"going": {"job_id": "segmentation-try-1", "state": "running", "stage": "segmenting"}}
    assert len(stardist) == 1


def test_the_same_try_is_segmented_once_and_another_is_not_taken_for_it(ctx, stardist):
    first = ask(ctx)[1]
    again = answer(ctx)["drawn"]
    assert again["stardist"]["segmented_by_an_earlier_request"] and not first["stardist"]["segmented_by_an_earlier_request"]
    assert again["cells"] == first["cells"] and len(stardist) == 1
    answer(ctx, settings={"lut_max": 2000, "qc_min": 400})       # what is only drawn, or filtered, segments nothing
    assert len(stardist) == 1
    for asked in ({"settings": {"seg_prob": 0.4}}, {"settings": {"seg_nms": 0.4}}, {"settings": {"background": "fov_median"}}, {"fov": "2"}):
        assert "going" in answer(ctx, **asked), asked
    assert len(stardist) == 5


def test_earlier_results_are_cleared_away_but_not_those_in_use(tmp_path, monkeypatch):
    import os

    folder = tries._folder()
    folder.mkdir(parents=True)
    for age, name in enumerate(("new.npz", "old.npz", "older.npz", "old.npy", "needed.npy")):
        (folder / name).write_bytes(b"x")
        os.utime(folder / name, (1000 - age, 1000 - age))
    (folder / "young.npy").write_bytes(b"x")
    monkeypatch.setattr(tries, "KEEP", 1)
    monkeypatch.setattr(tries.jobs, "every", lambda: ["a", "b"])
    begun = {"kind": tries.KIND, "instructions": {"frames": [{"frame": str(folder / "needed.npy"), "found": str(folder / "older.npz")}]}}
    monkeypatch.setattr(tries.jobs, "read", lambda path: begun if path.parent.name == "a" else None)
    monkeypatch.setattr(tries.jobs, "state", lambda _id: "running")
    tries._clear_away()
    assert sorted(p.name for p in folder.iterdir()) == ["needed.npy", "new.npz", "older.npz", "young.npy"]


# ── nothing is left behind ──────────────────────────────────────────────────

def test_a_request_starts_from_the_page_as_it_opens_and_leaves_it_as_it_was(ctx):
    page, runtime = ctx.state.playground, ctx.runtime.playground
    page.well, page.seg_prob_text, page.threshold = "B02", "0.9", 5.0
    runtime.frame_key, runtime.raw_id = ("a", "key"), 7
    ctx.state.image_view.z_view = ZView("plane", 2)
    before = {**vars(page)}
    selected = set(ctx.state.selection.selected_wells)
    first = ask(ctx)[1]
    ask(ctx, well="B02", fov="2", settings={"seg_prob": 0.2, "background": "top_hat", "radius": 9, "binary": True})
    refusal(ctx, settings={"seg_prob": 7})
    assert ctx.state.playground is page and vars(page) == before
    assert (runtime.frame_key, runtime.raw_id, ctx.state.image_view.z_view) == (("a", "key"), 7, ZView("plane", 2))
    assert ctx.state.selection.selected_wells == selected
    last = answer(ctx)["drawn"]
    assert last["settings_in_force"] == first["settings_in_force"] and last["as_a_run"] == first["as_a_run"]
    assert last["cells"] == first["cells"]


# ── what can be set ─────────────────────────────────────────────────────────

def listed(ctx, **asked) -> dict:
    return ctx.features.query("agent.list_settings", ctx, read_params(ListSettings, {"kind": "Playground", **asked}))


def test_every_setting_of_the_page_is_listed_with_what_it_takes(ctx):
    groups = {g["group"]: [s["name"] for s in g["settings"]] for g in listed(ctx)["groups"]}
    assert groups == {
        "Stage": ["stage"], "Correction": ["flatfield", "background", "radius", "fft_small", "mesh_ratio", "mesh_sigma", "bgwell"],
        "Segmentation": ["seg_live", "seg_prob", "seg_nms"], "LUT": ["lut_min", "lut_max", "colormap"],
        "Threshold": ["threshold", "qc_min", "qc_max"], "Toggles": ["binary", "colors", "overlay"]}
    assert listed(ctx)["set_by_a_field"] == {"channel": "channel", "timepoint": "timepoint_h", "fov": "fov"}
    rows = {s["name"]: s for s in listed(ctx, group="Correction", settings={"background": "robust_mesh"})["settings"]}
    assert (rows["radius"]["value"], rows["radius"]["default"], rows["background"]["default"]) == ("92", "92", "robust_mesh")
    assert "not_now" not in rows["radius"] and rows["fft_small"]["not_now"]
    assert "top_hat" in rows["background"]["choices"]
    chosen = listed(ctx, group="Correction", settings={"background": "top_hat", "radius": 31})
    rows = {s["name"]: s for s in chosen["settings"]}
    assert (rows["background"]["value"], rows["background"]["default"], rows["radius"]["value"]) == ("top_hat", "robust_mesh", "31")
    assert chosen["settings_in_force"]["background"] == "top_hat" and rows["mesh_ratio"]["not_now"]
    with pytest.raises(Refused, match="do not depend on a channel"):
        listed(ctx, channel="gfp")


def test_the_color_map_asked_for_is_the_pictures(ctx):
    def drawn(cmap):
        picture, said = ask(ctx, settings={"seg_live": False, "colormap": cmap})
        return picture[..., :3].astype(int), said["settings_in_force"]["colormap"]

    (grey, grey_said), (viridis, viridis_said) = drawn("Greys"), drawn("viridis")
    assert (grey_said, viridis_said) == ("Greys", "viridis")
    assert (grey[..., 0] == grey[..., 2]).all() and (viridis[..., 0] != viridis[..., 2]).any()
