"""Image Browser › Segmentation's Stage and overlay switches are rendered from specs
(``review/features/preview/controls.py``), driven through the real panel builder in the minimal shell (CLAUDE.md §7.8
rule 3): the user's choice reaches ``ReviewImageState`` and redraws, and a state written elsewhere reaches the control.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def panel(qtbot, monkeypatch):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.preview import controls, panel_view
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    redraws: list[str] = []
    monkeypatch.setattr(controls, "refresh_review_image_ctx", lambda c: redraws.append("redraw"))
    monkeypatch.setattr(controls, "set_review_image_source", lambda c, mode: redraws.append(f"source:{mode}"))
    panel_view.build_review_image_panel(ctx, frame)
    return ctx, redraws, frame, window


@pytest.mark.parametrize("name,field", [
    ("outline", "show_outline"), ("binary", "binary_mask"), ("layers", "show_exclusion_layers"),
])
def test_each_overlay_switch_writes_its_own_field_and_redraws(panel, name, field):
    ctx, redraws, _frame, _window = panel
    st = ctx.state.review_image
    switch = ctx.widgets.get("_review_image_binder").widget(name)
    others = {f: getattr(st, f) for f in ("show_outline", "binary_mask", "show_exclusion_layers") if f != field}
    before = getattr(st, field)
    switch.setChecked(not before)
    assert getattr(st, field) is (not before)
    assert {f: getattr(st, f) for f in others} == others, "a switch wrote a field that is not its own"
    assert st.preserve_view_on_refresh and redraws == ["redraw"]


def test_the_stage_is_chosen_through_the_renderer_and_read_from_the_state(panel):
    ctx, redraws, _frame, _window = panel
    seg = ctx.runtime.review_image.source_seg
    assert seg.currentData() == "corrected"
    seg.setCurrentByData("raw")
    assert redraws == ["source:raw"]                      # the renderer's own setter drops the stale brightness
    ctx.state.review_image.image_source = "flatfield"     # set elsewhere
    ctx.widgets.get("_review_image_binder").refresh()
    assert seg.currentData() == "flatfield"
    assert ctx.widgets.get("_review_image_stage_btn").text().startswith("Stage: Flat-field")


def test_the_renderers_own_refreshers_still_find_the_switches(panel):
    ctx, _redraws, _frame, _window = panel
    rt = ctx.runtime.review_image
    binder = ctx.widgets.get("_review_image_binder")
    assert (rt.outline_btn, rt.binary_btn, rt.layers_btn) == tuple(
        binder.widget(n) for n in ("outline", "binary", "layers"))
