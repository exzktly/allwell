"""The real application: leaving a dataset whose load failed changes none of its files, and what the user then sets on a
page is saved."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from review.core import load_controller  # noqa: E402
from review.persistence import _doc  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402


def _files(root) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _view(root) -> dict:
    return json.loads((root / _doc.PERSISTENCE_FILENAME).read_text())["view_state"]


def _raise(*_a, **_k):
    raise RuntimeError("injected")


def test_the_real_app_leaves_a_dataset_that_failed_to_load_as_it_was(viewer_app, tmp_path, monkeypatch):
    app = viewer_app
    x, y = build_mini_dataset(tmp_path / "x"), build_mini_dataset(tmp_path / "y")
    app._load_path(x)
    app._app_state.plot.use_fov_replicates = True
    app._app_state.plot.bar_group_mode = "timepoint" if app._app_state.plot.bar_group_mode != "timepoint" else "sample"
    app._set_selected_wells({"A02"})
    app._notebook.setCurrentByName("Image Browser")
    app._load_path(y)
    before = _files(x)

    for target, name in ((load_controller, "_open_wells"), (load_controller, "recalculate_threshold"),
                         (load_controller, "_hand_plots_to_gating_or_release"), (load_controller, "_say_loaded")):
        with monkeypatch.context() as m:
            m.setattr(target, name, _raise)
            with pytest.raises(RuntimeError, match="injected"):
                app._load_path(x)
        app._load_path(y)
        after = _files(x)
        assert after == before, f"failed in {name}: {[k for k in after if after.get(k) != before.get(k)]} " + str(
            after.get(_doc.PERSISTENCE_FILENAME))


def test_a_page_opened_and_changed_after_a_failed_load_is_saved_and_nothing_else_is(viewer_app, tmp_path, monkeypatch):
    app = viewer_app
    x, y = build_mini_dataset(tmp_path / "x"), build_mini_dataset(tmp_path / "y")
    app._load_path(x)
    app._app_state.plot.use_fov_replicates = True
    app._set_selected_wells({"A02"})
    app._load_path(y)
    before = _view(x)
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_open_wells", _raise)
        with pytest.raises(RuntimeError, match="injected"):
            app._load_path(x)

    app._app_state.plot.line_color_mode = "sentinel"
    app._load_path(y)

    after = _view(x)
    assert after["line_color_mode"] == "sentinel"
    assert after["use_fov_replicates"] is True and after["selected_wells"] == ["A02"], after
    assert after["tabs"] == before["tabs"], after["tabs"]


def test_a_page_first_built_after_a_failed_load_saves_only_what_is_changed_on_it(viewer_app, tmp_path, monkeypatch):
    app = viewer_app
    x, y = build_mini_dataset(tmp_path / "x"), build_mini_dataset(tmp_path / "y")
    saved = {"schema_version": 1, "unit_on_numbers_only": True,
             "tabs": {"Image Table": {"rows": 3, "cols": 5, "zoom": 1.5}}}
    (x / _doc.PERSISTENCE_FILENAME).write_text(json.dumps({"schema_version": 1, "view_state": saved}))
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_open_wells", _raise)
        with pytest.raises(RuntimeError, match="injected"):
            app._load_path(x)
    ctx = app._ctx
    assert "Image Table" not in ctx.state.dataset.view_at_failed_load["tabs"], "the page is already built"

    app._notebook.setCurrentByName("Image Browser")
    subtabs = ctx.runtime.image_browser.subtabs
    subtabs.setCurrentIndex([subtabs.tabText(i) for i in range(subtabs.count())].index("Image Table"))
    assert "Image Table" in ctx.state.dataset.view_at_failed_load["tabs"], "the page was not noted as it opened"
    ctx.state.image_table.zoom = 2.0
    # Left and opened again: what was set on it is not taken for how it opened.
    subtabs.setCurrentIndex(0)
    subtabs.setCurrentIndex([subtabs.tabText(i) for i in range(subtabs.count())].index("Image Table"))
    app._load_path(y)

    assert _view(x)["tabs"]["Image Table"] == {"rows": 3, "cols": 5, "zoom": 2.0}, _view(x)["tabs"]["Image Table"]
