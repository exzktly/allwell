"""Linking a whole-volume run with a model that takes volumes.

Trackastra 0.5.3 ships ``general_2d`` for 2-D data only (it raises ``ValueError: Expected 2D data, got 3D data`` on a
volume, measured on ``Fluo-N3DH-CHO`` by the ``m6`` case of ``pipeline/zstack_measure.py``) and ``ctc`` for 2-D and 3-D. A whole-volume run links with
``ctc`` whatever model the person chose, and says so. Trackastra is stubbed here (as ``tests/test_track_step.py`` stubs it),
so the stubs cannot tell whether ``ctc`` uses Z: the last test does, and runs only where Trackastra and its ``ctc``
weights are present.
"""

from __future__ import annotations

import json
import subprocess
import sys
import types

import numpy as np
import pandas as pd
import pytest

from pipeline import track_tables as tt
from pipeline import tracking as trk
from services.remote_conda import (
    _TRACK_MARKER_PY, TRACK_VOLUME, TRACK_VOLUME_SELFTEST_MODE, _conda_env_guard, tracking_need,
)
from tests import _track_well_fixture as wf

GENERAL_2D_ONLY = "The General 2D model links 2-D images only, so a whole volume is linked in 3-D with the Cell Tracking Challenge model."
CTC_NOTE = "A whole volume is linked in 3-D with the Cell Tracking Challenge model."


# the stand-in Trackastra and Torch ------------------------------------------------------------------------------------


@pytest.fixture
def trackastra(tmp_path, monkeypatch):
    """Weights for both models on disk and stand-in ``torch`` and ``trackastra.model`` modules. Returns the list of
    ``(model, images, labels)`` each ``track`` call received."""
    root = tmp_path / "weights"
    monkeypatch.setenv(trk.WEIGHTS_ENV, str(root))
    for model in trk.MODELS:
        for name in trk.REQUIRED_WEIGHT_FILES:
            (root / model).mkdir(parents=True, exist_ok=True)
            (root / model / name).write_bytes(b"w")
    monkeypatch.setattr(trk, "_LOADED_MODELS", {})
    calls: list[tuple] = []

    class Graph:
        nodes: dict = {}

        def edges(self, data=False):
            return []

    class Trackastra:
        @staticmethod
        def from_pretrained(name, device="cuda", download_dir=None):
            class Model:
                def track(self, images, labels, mode="greedy", progbar_class=None):
                    calls.append((name, images, labels))
                    return Graph(), labels
            return Model()

    package, model = types.ModuleType("trackastra"), types.ModuleType("trackastra.model")
    model.Trackastra = Trackastra
    package.model = model
    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(is_available=lambda: False)
    for name, module in (("torch", torch), ("trackastra", package), ("trackastra.model", model)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(trk, "graph_to_edges", lambda graph: trk._empty_edges())
    return calls


def _volume(frames=2, depth=5, size=16):
    return np.zeros((frames, depth, size, size), np.float32), np.zeros((frames, depth, size, size), np.int32)


def test_a_volume_model_receives_the_four_dimensional_stack(trackastra):
    images, labels = _volume()
    trk.link_stack(images, labels, mode="greedy", model="ctc", device="cpu")
    assert [(name, i.shape, l.shape) for name, i, l in trackastra] == [("ctc", (2, 5, 16, 16), (2, 5, 16, 16))]


def test_a_2d_model_is_refused_on_a_volume(trackastra):
    images, labels = _volume()
    with pytest.raises(tt.TrackingRefused) as refused:
        trk.link_stack(images, labels, mode="greedy", model="general_2d", device="cpu")
    assert str(refused.value) == "The General 2D model links 2-D images only and cannot link a whole volume."
    assert trackastra == []                                                  # refused before the model was asked


def test_a_2d_model_still_links_2d_frames(trackastra):
    trk.link_stack(np.zeros((2, 16, 16), np.float32), np.zeros((2, 16, 16), np.int32), mode="greedy",
                   model="general_2d", device="cpu")
    assert [(name, i.shape) for name, i, _ in trackastra] == [("general_2d", (2, 16, 16))]


def test_every_linking_mode_takes_a_volume(trackastra, monkeypatch):
    """The modes work on the graph of scored candidate edges (Trackastra 0.5.3 ``track_greedy``, ``build_graph``), which
    has no dimension of its own, so the model decides whether a volume links and no mode is refused."""
    images, labels = _volume()
    for mode in trk.MODES:
        monkeypatch.setitem(sys.modules, "motile", types.ModuleType("motile"))      # mode ilp imports it
        trk.link_stack(images, labels, mode=mode, model="ctc", device="cpu")
    assert [name for name, _, _ in trackastra] == ["ctc"] * len(trk.MODES)


# the step -------------------------------------------------------------------------------------------------------------


def _record(tracks):
    return json.loads(next(tracks.rglob("*record*.json")).read_text())


@pytest.mark.parametrize("asked, note", [("general_2d", GENERAL_2D_ONLY), ("ctc", CTC_NOTE)])
def test_a_whole_volume_run_is_linked_with_ctc_and_the_log_says_so(tmp_path, monkeypatch, capsys, asked, note):
    linker = wf.install_stubs(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well", stack_planes=5, label_planes=5, label_extent=(1, 3))
    code = trk.main(wf.argv(in_zip, out_zip, tmp_path / "tracks", "--z_handling", "volume", "--model", asked))
    assert code == 0
    assert set(linker.models) == {"ctc"} and linker.calls                    # every call, whatever was asked
    assert all(len(shape) == 4 for *_, shape in linker.calls)                # linked as (T, Z, Y, X)
    record = _record(tmp_path / "tracks")
    assert record["provenance"]["model"] == "ctc"                            # the record names the model that linked
    assert {e["status"] for e in record["fields"].values()} == {"tracked"}
    assert note in capsys.readouterr().err.splitlines()


def test_a_2d_run_keeps_the_model_it_was_given_and_says_nothing_about_volumes(tmp_path, monkeypatch, capsys):
    linker = wf.install_stubs(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well")
    assert trk.main(wf.argv(in_zip, out_zip, tmp_path / "tracks", "--model", "general_2d")) == 0
    assert set(linker.models) == {"general_2d"}
    assert "whole volume" not in capsys.readouterr().err


def test_a_volume_run_asked_for_either_model_reuses_the_ctc_links(tmp_path, monkeypatch):
    """The reuse key holds the model that linked, so a volume run asked for ``general_2d`` and one asked for ``ctc`` are the
    same run (both link with ``ctc``): the second carries the first's links instead of linking again."""
    linker = wf.install_stubs(monkeypatch)
    in_zip, out_zip = wf.build_well(tmp_path / "well", stack_planes=5, label_planes=5, label_extent=(1, 3))
    args = (in_zip, out_zip, tmp_path / "tracks", "--z_handling", "volume")
    assert trk.main(wf.argv(*args, "--model", "general_2d")) == 0
    first = len(linker.calls)
    assert first > 0
    assert trk.main(wf.argv(*args, "--model", "ctc")) == 0
    assert len(linker.calls) == first


# the command line -----------------------------------------------------------------------------------------------------


def test_the_cli_accepts_whole_volume_with_tracking_and_keeps_the_chosen_model():
    from pipeline.cli_args import build_parser, tracking_options_from_args, z_options_from_args

    def refuse(message):
        raise AssertionError(message)

    args = build_parser().parse_args(["--input_dir", "a", "--output_dir", "b", "--z_handling", "volume", "--track", "greedy",
                                      "--track_model", "general_2d"])
    z_options_from_args(args, refuse)
    options = tracking_options_from_args(args, refuse)
    assert options["model"] == "general_2d" and options["z"]["handling"] == "volume"


def test_the_run_info_block_names_the_model_that_links_a_volume():
    from pipeline.tracking_launch import tracking_block_from_options

    def block(model, handling):
        options = {"mode": "greedy", "model": model, "drift": True, "interval_min": None, "z": {"handling": handling}}
        return tracking_block_from_options(options)["model"]

    assert [block("general_2d", "volume"), block("ctc", "volume")] == ["ctc", "ctc"]
    assert [block("general_2d", "max"), block("ctc", None)] == ["general_2d", "ctc"]


# the self-test --------------------------------------------------------------------------------------------------------


def test_the_3d_frames_move_every_ball_and_relabel_it():
    images, labels, expected = trk.selftest_frames_3d()
    assert images.shape == labels.shape == (2, 5, 128, 128) and labels.dtype == np.int32
    assert not labels[:, 0].any() and not labels[:, 4].any()                   # the balls hold planes 1 to 3 only
    assert all(nxt != prev for nxt, prev in expected.items())
    assert (labels[0, 1:4] == labels[0, 1]).all()                              # the same footprint on each of its planes


def test_the_self_test_links_the_3d_frames(monkeypatch):
    """The stand-in is a nearest-centroid linker in 3-D, as the 2-D self-test's is in 2-D."""
    seen = []

    def nearest(images, labels, **kwargs):
        seen.append((images.shape, kwargs["model"]))
        cells = trk.cell_centroids(labels)
        rows = []
        for _, now in cells[cells["t"] == 1].iterrows():
            before = cells[cells["t"] == 0]
            dist = np.sqrt((before["row"] - now["row"]) ** 2 + (before["col"] - now["col"]) ** 2 + (before["z"] - now["z"]) ** 2)
            rows.append((0, int(before["nucleus_id"].iloc[int(np.argmin(dist.to_numpy()))]), 1, int(now["nucleus_id"]), 1.0))
        return pd.DataFrame(rows, columns=list(trk.EDGE_COLUMNS))

    monkeypatch.setattr(trk, "linked", nearest)
    assert trk.self_test((trk.SELFTEST_VOLUME_MODE,)) == {"volume": "ok"}
    assert seen == [((2, 5, 128, 128), "ctc")]


def test_the_self_test_names_a_volume_that_would_not_link(monkeypatch):
    def refuse(images, labels, **kwargs):
        raise trk.TrackingUnavailable("no weights for ctc")

    monkeypatch.setattr(trk, "linked", refuse)
    assert trk.self_test((trk.SELFTEST_VOLUME_MODE,)) == {"volume": "TrackingUnavailable: no weights for ctc"}


def test_the_marker_written_by_the_command_holds_the_volume_case(monkeypatch, tmp_path):
    monkeypatch.setattr(trk, "linked", lambda images, labels, **kw: _perfect(images, labels))
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(trk, "linker_versions", lambda: {"trackastra": "0.5.3", "motile": "0.4.0", "torch": "2.4.1"})
    assert trk._run_self_test() == 0
    marker = json.loads((tmp_path / trk.SELFTEST_MARKER_NAME).read_text())
    assert marker["modes"] == {"greedy": "ok", "ilp": "ok", "volume": "ok"}
    assert TRACK_VOLUME_SELFTEST_MODE == trk.SELFTEST_VOLUME_MODE


def _perfect(images, labels):
    """The links the self-test's frames hold, whatever their dimension."""
    _images, _labels, expected = trk.selftest_frames()
    rows = [(0, prev, 1, nxt, 1.0) for nxt, prev in expected.items()]
    return pd.DataFrame(rows, columns=list(trk.EDGE_COLUMNS))


# readiness ------------------------------------------------------------------------------------------------------------


def _check(tmp_path, modes, *args):
    marker = tmp_path / "marker.json"
    marker.write_text(json.dumps({"modes": modes, "versions": {}}))
    done = subprocess.run([sys.executable, "-c", _TRACK_MARKER_PY, str(marker), *args], capture_output=True, text=True)
    return done.returncode, done.stdout.strip()


def test_readiness_needs_the_volume_case(tmp_path):
    ready = {"greedy": "ok", "ilp": "ok", "volume": "ok"}
    assert _check(tmp_path, ready, "modes", "=volume") == (0, "")
    assert _check(tmp_path, {"greedy": "ok", "ilp": "ok"}, "modes", "=volume") == (
        1, "the tracking self-test has no 3-D case; run Bootstrap")
    assert _check(tmp_path, {**ready, "volume": "TrackingUnavailable: no weights"}, "modes", "=volume")[0] == 1


def test_a_2d_run_does_not_ask_for_the_volume_case(tmp_path):
    """The 2-D readiness call is the one it always was: no mode is named, so a marker without the 3-D case passes it."""
    assert _check(tmp_path, {"greedy": "ok", "ilp": "ok"}, "modes") == (0, "")


@pytest.mark.parametrize("argv, need", [
    (["--track", "greedy"], True),
    (["--track", "greedy", "--z_handling", "volume"], TRACK_VOLUME),
    (["--track=greedy", "--z_handling=volume"], TRACK_VOLUME),
    (["--track", "greedy", "--z_handling", "max"], True),
    (["--z_handling", "volume"], False),
    ([], False),
])
def test_which_runs_need_the_volume_case(argv, need):
    assert tracking_need(argv) == need
    assert (tracking_need(argv) is True) == (need is True)                      # True stays True, never the word


def test_the_launch_guard_asks_for_the_volume_case_only_for_a_volume_run():
    selector = ("name", "allwell")
    assert 'aw_track_env_ready "$_aw_tp" volume;' in _conda_env_guard(selector, track=TRACK_VOLUME)
    assert 'aw_track_env_ready "$_aw_tp" "";' in _conda_env_guard(selector, track=True)
    assert "aw_track_env_ready" not in _conda_env_guard(selector)


# Z is used ------------------------------------------------------------------------------------------------------------


def test_two_cells_overlapping_in_xy_but_apart_in_z_stay_two_tracks(tmp_path):
    """Needs Trackastra and the ``ctc`` weights (``python -m pipeline.tracking --fetch_weights``): the stubs above cannot say
    whether the model reads Z, because the ``m6`` measurement linked a projection and a volume of the same cells
    and found equal counts for both. Two discs share one XY footprint, one on planes 1-4 and one on planes 8-11 of twelve,
    and swap labels at every frame, so the pairing the model returns is the Z order or nothing."""
    pytest.importorskip("trackastra", reason="Trackastra is not installed here; this test has not been run")
    pytest.importorskip("torch", reason="Torch is not installed here; this test has not been run")
    try:
        trk.weights_path("ctc")
    except trk.TrackingUnavailable as err:
        pytest.skip(f"the ctc weights are not on this host ({err}); this test has not been run")
    rows, cols = np.mgrid[0:64, 0:64]
    disc = (rows - 32) ** 2 + (cols - 32) ** 2 <= 8 ** 2
    labels = np.zeros((3, 12, 64, 64), np.int32)
    for t in range(3):
        low, high = (1, 2) if t % 2 == 0 else (2, 1)           # labels swap at each frame; Z position does not
        labels[t, 1:5][:, disc] = low
        labels[t, 8:12][:, disc] = high
    images = np.where(labels > 0, 1000.0, 100.0).astype(np.float32)
    edges = trk.link_stack(images, labels, mode="greedy", model="ctc", device="cpu")
    found = sorted(tuple(int(v) for v in row) for row in edges[["t_prev", "id_prev", "t_next", "id_next"]].to_numpy())
    # low cell: id 1 at frame 0, 2 at frame 1, 1 at frame 2; high cell: 2, 1, 2
    assert found == [(0, 1, 1, 2), (0, 2, 1, 1), (1, 1, 2, 2), (1, 2, 2, 1)]
