"""The Playground's background radius follows the rule a run with a blank radius uses, until the user types one.

``pipeline.background.default_background_radius``: Robust local mesh's 60 µm in pixels when the dataset's acquisition record states
a pixel size, else 100 px. The dock is built through the page's real builder in the minimal shell (CLAUDE.md §7.8 rule 3).
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def _record_beside(dataset, pixel) -> None:
    """The acquisition record a run's ``in`` folder holds, where Review looks for it: the dataset's own ``in`` folder."""
    from tests.test_zstack_volume import _record
    from util.acquisition_record import write_record

    write_record(dataset, _record(step=1.0, pixel=pixel, planes=1))


def _dock(qtbot, mini_dataset, monkeypatch, *, pixel):
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.features.image_browser.playground import controller as ctl
    from review.features.image_browser.playground.tab_view import build_playground_tab
    from tests._minimal_shell import load_dataset, minimal_shell
    if pixel is not None:
        _record_beside(mini_dataset, pixel)
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, mini_dataset)
    frame = QWidget()
    QHBoxLayout(frame)
    window.setCentralWidget(frame)
    monkeypatch.setattr(ctl, "playground_on_change", lambda c: None)
    build_playground_tab(ctx, frame)
    return ctx, ctl


def _radius_a_default_run_uses(ctx) -> int:
    """What ``resolve_background_radius`` settles for a blank radius, at the dock's method and the dataset's record."""
    from types import SimpleNamespace

    from pipeline.zstack_volume import resolve_background_radius

    args = SimpleNamespace(background=ctx.state.playground.background_method, tophat_radius_nir=None,
                           tophat_radius_fluor=None, pixel_size_um=None, z_step_um=None)
    resolve_background_radius(args, ctx.state.dataset.data_dir / "in")
    return args.tophat_radius_nir


def test_the_dock_opens_on_the_radius_a_default_run_uses_with_a_recorded_pixel_size(qtbot, mini_dataset, monkeypatch):
    ctx, ctl = _dock(qtbot, mini_dataset, monkeypatch, pixel=0.202)
    st = ctx.state.playground
    assert st.background_method == "robust_mesh" and st.radius == 297 == _radius_a_default_run_uses(ctx)
    assert ctx.widgets.get("_playground_radius_edit").text() == "297"


def test_without_a_pixel_size_the_radius_is_a_hundred_pixels_and_a_typed_one_is_kept(qtbot, mini_dataset, monkeypatch):
    ctx, ctl = _dock(qtbot, mini_dataset, monkeypatch, pixel=None)
    st = ctx.state.playground
    assert st.radius == 100 == _radius_a_default_run_uses(ctx)
    edit = ctx.widgets.get("_playground_radius_edit")
    edit.setText("40")
    edit.editingFinished.emit()
    assert st.radius == 40 and st.radius_typed
    bg = ctx.widgets.get("_playground_bg_cb")
    bg.setCurrentIndex(bg.findText("sliding_disk"))
    bg.setCurrentIndex(bg.findText("robust_mesh"))
    assert st.radius == 40, "a typed radius is not replaced by the default"


def test_the_default_radius_follows_the_method_and_the_dataset_loaded(qtbot, mini_dataset, monkeypatch):
    ctx, ctl = _dock(qtbot, mini_dataset, monkeypatch, pixel=0.202)
    st, bg = ctx.state.playground, ctx.widgets.get("_playground_bg_cb")
    bg.setCurrentIndex(bg.findText("sliding_disk"))
    assert st.radius == 100 == _radius_a_default_run_uses(ctx), "only Robust local mesh is scaled"
    bg.setCurrentIndex(bg.findText("robust_mesh"))
    assert st.radius == 297
    # another dataset, recording another pixel size: the registry's load hook settles it
    _record_beside(mini_dataset, 0.65)
    from review.features.registry import _loaded_playground

    _loaded_playground(ctx)
    assert st.radius == 92 == _radius_a_default_run_uses(ctx)
    assert ctx.widgets.get("_playground_radius_edit").text() == "92"
