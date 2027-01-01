"""Image Browser › Segmentation's Stage and overlay switches are rendered from specs
(``review/features/preview/controls.py``), driven through the real panel builder in the minimal shell (CLAUDE.md §7.8
rule 3): the user's choice reaches ``ReviewImageState`` and redraws, and a state written elsewhere reaches the control.
"""

from __future__ import annotations

from tests._summary_text import as_read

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
    # In the splitter the desk inspector docks beside (``app_shell_view``), so the Stage page can open.
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QSplitter

    split = QSplitter(Qt.Horizontal)
    split.addWidget(frame)
    window.setCentralWidget(split)
    window._h_pane = split
    redraws: list[str] = []
    monkeypatch.setattr(controls, "refresh_review_image_ctx", lambda c: redraws.append("redraw"))
    monkeypatch.setattr(controls, "set_review_image_source", lambda c, mode: redraws.append(f"source:{mode}"))
    panel_view.build_review_image_panel(ctx, frame)
    window.resize(1400, 900)
    window.show()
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


def test_the_band_says_the_well_on_show_is_a_well(panel):
    from review.features.image_browser.review_image import display_view

    ctx, _redraws, _frame, _window = panel
    label = ctx.widgets.get("_review_image_well_lbl")
    assert label.text() == "No well selected"
    display_view.update_preview_ctx(ctx, "measurements_A1")     # a well as the page is handed one: the token is read out of it
    assert label.text() == "Well A01"
    display_view.update_preview_ctx(ctx, None)
    assert label.text() == "No well selected"


def test_the_stage_is_chosen_through_the_renderer_and_read_from_the_state(panel):
    ctx, redraws, _frame, _window = panel
    # The Stage page holds only this spec, so it is built when its row is pressed (``inspector_panels.make_spec_panel``).
    from review.core import inspector_panels

    assert inspector_panels.press(ctx.widgets.get("_review_image_stage_btn")), "the Stage page did not open"
    seg = ctx.widgets.get("_review_image_binder").widget("stage")
    assert seg.currentData() == "corrected"
    seg.setCurrentByData("raw")
    assert redraws == ["source:raw"]                      # the renderer's own setter drops the stale brightness
    ctx.state.review_image.image_source = "flatfield"     # set elsewhere
    ctx.widgets.get("_review_image_binder").refresh()
    assert seg.currentData() == "flatfield"
    assert as_read(ctx.widgets.get("_review_image_stage_btn")).startswith("Stage: Flat-field")
    # The page is the inspector's own: deleted when it leaves, not handed back to the band to outlive it.
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent

    from review.core import inspector_service

    inspector_service.pop(ctx)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(seg), "the Stage page outlived its leaving"


def test_the_renderers_own_refreshers_still_find_the_switches(panel):
    ctx, _redraws, _frame, _window = panel
    rt = ctx.runtime.review_image
    binder = ctx.widgets.get("_review_image_binder")
    assert (rt.outline_btn, rt.binary_btn, rt.layers_btn) == tuple(
        binder.widget(n) for n in ("outline", "binary", "layers"))
