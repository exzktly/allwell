"""Opening a dataset within the save delay writes the one being left under its own run's settings.

Driven through ``load_controller.load_path``, the real ``pipeline_info.json`` reader and the real save paths.
"""

from __future__ import annotations

import json
from functools import partial

import pytest

pytest.importorskip("PySide6")

from review.core import load_controller  # noqa: E402
from review.domain.viewer_state import read_pipeline_info  # noqa: E402
from review.features.qc import controller as qc  # noqa: E402
from pipeline.zstack_record import FOCUS_CUT_STAMP_KEY  # noqa: E402
from review.persistence import _doc  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import build_shell  # noqa: E402


@pytest.fixture
def shell(qtbot, monkeypatch):
    ctx, window, said = build_shell(qtbot, monkeypatch)
    window._read_pipeline_info = partial(read_pipeline_info, check_parent=True)
    window._load_directory = partial(load_controller.load_directory, ctx)
    monkeypatch.setattr(load_controller.QMessageBox, "warning", lambda *_a: None)
    return ctx, window, said


def _z(root, handling):
    path = root / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["z"] = {"handling": handling, "planes_total": 5}
    info["smfish_tokens"] = [f"{handling}dots"]
    path.write_text(json.dumps(info))
    return root


def _section(root):
    return json.loads((root / _doc.PERSISTENCE_FILENAME).read_text())["qc_params"]


def _set_a_focus_cut(ctx):
    ctx.state.qc.params = qc.get_qc_params(ctx).with_updates(focus_min=0.09)
    ctx.persistence.schedule_save("qc_params")          # what the panel's control does: 500 ms behind


def _identity(ctx):
    ds = ctx.state.dataset
    return ds.data_dir, ds.in_dir, ds.pipeline_info, set(ctx.state.channel.smfish_channels)


def test_a_cut_set_just_before_another_dataset_is_opened_is_stamped_with_its_own_z_setting(shell, tmp_path):
    ctx, _window, _said = shell
    x = _z(build_mini_dataset(tmp_path / "x"), "max")
    y = _z(build_mini_dataset(tmp_path / "y"), "middle")
    load_controller.load_path(ctx, x)
    _set_a_focus_cut(ctx)

    load_controller.load_path(ctx, y)

    assert ctx.state.dataset.pipeline_info["z"]["handling"] == "middle"
    assert (_section(x)["focus_min"], _section(x)[FOCUS_CUT_STAMP_KEY]["handling"]) == (0.09, "max")
    load_controller.load_path(ctx, x)
    assert (ctx.state.qc.params.focus_min, ctx.state.qc.focus_cut_reset_from) == (0.09, None)
    assert _section(x)["focus_min"] == 0.09


@pytest.mark.parametrize("layout", ["a plain folder", "in and out"])
def test_a_folder_with_no_wells_leaves_the_open_dataset_as_it_was(shell, tmp_path, layout):
    ctx, _window, _said = shell
    x = _z(build_mini_dataset(tmp_path / "x"), "max")
    empty = tmp_path / "empty"
    out = empty / "out" if layout == "in and out" else empty
    out.mkdir(parents=True)
    (empty / "in").mkdir(exist_ok=True)
    (out / "pipeline_info.json").write_text(json.dumps(
        {"fluor_tokens": ["red"], "smfish_tokens": ["reddots"], "z": {"handling": "middle", "planes_total": 5}}))
    load_controller.load_path(ctx, x)
    ctx.state.channel.smfish_channels = {"x_dots"}
    before = _identity(ctx)

    load_controller.load_path(ctx, empty)

    assert _identity(ctx) == before
    _set_a_focus_cut(ctx)
    ctx.persistence.flush_all()
    assert _section(x)[FOCUS_CUT_STAMP_KEY]["handling"] == "max"


def test_a_load_that_stops_after_the_switch_holds_the_new_folder_s_own_facts(shell, tmp_path, monkeypatch):
    ctx, _window, _said = shell
    x = _z(build_mini_dataset(tmp_path / "x"), "max")
    y = _z(build_mini_dataset(tmp_path / "y"), "middle")
    load_controller.load_path(ctx, x)

    def _stop(*_a, **_k):
        raise RuntimeError("injected")

    monkeypatch.setattr(load_controller, "_open_wells", _stop)
    with pytest.raises(RuntimeError, match="injected"):
        load_controller.load_path(ctx, y)

    assert ctx.state.dataset.pipeline_info["z"]["handling"] == "middle"
    assert set(ctx.state.channel.smfish_channels) == {"middledots"}


@pytest.mark.parametrize("layout", ["a plain folder", "in and out"])
def test_a_folder_with_no_wells_is_not_remembered_as_a_recent_dataset(shell, tmp_path, monkeypatch, layout):
    ctx, _window, _said = shell
    x = _z(build_mini_dataset(tmp_path / "x"), "max")
    y = build_mini_dataset(tmp_path / "y")
    empty = tmp_path / "empty"
    (empty / "out" if layout == "in and out" else empty).mkdir(parents=True)
    (empty / "in").mkdir(exist_ok=True)
    remembered = []
    monkeypatch.setattr(load_controller, "record_open", lambda _settings, path, name, _at: remembered.append((path, name)))
    load_controller.load_path(ctx, x)

    load_controller.load_path(ctx, empty)
    assert [path for path, _name in remembered] == [x]
    load_controller.load_path(ctx, y)                          # the next folder with wells is remembered as before
    assert [path for path, _name in remembered] == [x, y]
