"""Image Browser › Playground's controls dock is rendered from specs
(``review/features/image_browser/playground/controls.py``), built through the page's real builder in the minimal shell
(CLAUDE.md §7.8 rule 3): a control writes its state and re-renders, a row a method does not take is hidden, a control a
stage ignores is greyed and says why.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def dock(qtbot, mini_dataset, monkeypatch):
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.features.image_browser.playground import controller as ctl
    from review.features.image_browser.playground.tab_view import build_playground_tab
    from tests._minimal_shell import load_dataset, minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, mini_dataset)
    frame = QWidget()
    QHBoxLayout(frame)
    window.setCentralWidget(frame)
    renders: list[str] = []
    monkeypatch.setattr(ctl, "playground_on_change", lambda c: renders.append("render"))
    build_playground_tab(ctx, frame)
    window.show()
    qtbot.waitExposed(window)
    return ctx, renders, frame, window


def _w(ctx, name):
    return ctx.widgets.get(name)


def test_a_frame_choice_writes_the_state_and_renders(dock):
    ctx, renders, _frame, _window = dock
    st = ctx.state.playground
    combo = _w(ctx, "_playground_tp_cb")
    if combo.count() <= 1:  # seen once, only in a full lane: say what the page was given, so the next one names its cause
        from review.data.dataset_dims import timepoint_options
        info = ctx.state.dataset.pipeline_info or {}
        pytest.fail("the mini dataset needs several timepoints; the combo holds "
                    f"{[combo.itemText(i) for i in range(combo.count())]}, the dataset's options are "
                    f"{timepoint_options(ctx)}, pipeline_info lists {info.get('available_timepoints')!r}, "
                    f"the store holds {ctx.widgets.get('_playground_binder').store.frame_options!r}")
    combo.setCurrentIndex(combo.count() - 1)
    assert st.timepoint == combo.currentData() and renders == ["render"]   # the token; the item reads "48 h"


def test_a_loose_image_greys_the_dataset_selectors_and_says_why(dock):
    from review.features.image_browser.playground import controller as ctl
    from review.features.image_browser.playground.controls import LOOSE_IMAGE, NO_LOOSE_IMAGE

    ctx, _renders, _frame, window = dock
    buttons = {b.text(): b for b in window.findChildren(type(_w(ctx, "_playground_sweep_btn")))}
    assert not buttons["Use dataset"].isEnabled() and buttons["Use dataset"].toolTip().endswith(NO_LOOSE_IMAGE)
    ctx.state.playground.loose_image_path = "/somewhere/frame.tif"
    ctl.refresh_controls(ctx)
    for name in ("_playground_chan_cb", "_playground_tp_cb", "_playground_fov_cb"):
        assert not _w(ctx, name).isEnabled() and _w(ctx, name).toolTip().endswith(LOOSE_IMAGE)
    assert buttons["Use dataset"].isEnabled()


def test_the_method_decides_which_parameter_rows_are_offered(dock):
    ctx, _renders, _frame, window = dock
    bg = _w(ctx, "_playground_bg_cb")
    assert bg.currentText() == "robust_mesh"             # the method a run uses by default, which the dock opens on
    shown = lambda *names: [_w(ctx, n).isVisibleTo(window) for n in names]       # noqa: E731
    assert shown("_playground_radius_edit", "_playground_mesh_sigma_edit", "_playground_fft_small_edit") == [
        True, True, False]                              # opened on robust_mesh: the radius and the mesh sigma
    bg.setCurrentIndex(bg.findText("sliding_disk"))
    assert shown("_playground_radius_edit", "_playground_mesh_sigma_edit", "_playground_fft_small_edit") == [
        True, False, False]
    bg.setCurrentIndex(bg.findText("fft_bandpass"))
    assert shown("_playground_radius_edit", "_playground_mesh_sigma_edit", "_playground_fft_small_edit") == [
        True, False, True]


def test_a_stage_that_ignores_a_control_greys_it_with_the_reason(dock):
    from review.features.image_browser.playground.controls import NOT_AT_FLATFIELD, NOT_AT_RAW

    ctx, _renders, _frame, _window = dock
    seg = _w(ctx, "_playground_source_seg")
    seg.setCurrentByData("flatfield")
    assert _w(ctx, "_playground_ff_cb").isEnabled()
    assert not _w(ctx, "_playground_bg_cb").isEnabled() and _w(ctx, "_playground_bg_cb").toolTip().endswith(NOT_AT_FLATFIELD)
    seg.setCurrentByData("raw")
    assert not _w(ctx, "_playground_ff_cb").isEnabled() and _w(ctx, "_playground_ff_cb").toolTip().endswith(NOT_AT_RAW)
    assert not _w(ctx, "_playground_radius_edit").isEnabled()
    seg.setCurrentByData("corrected")
    assert _w(ctx, "_playground_bg_cb").isEnabled() and _w(ctx, "_playground_radius_edit").isEnabled()


def test_each_stage_keeps_the_lut_range_typed_for_it(dock):
    ctx, _renders, _frame, _window = dock
    seg = _w(ctx, "_playground_source_seg")
    seg.setCurrentByData("raw")
    lo, hi = _w(ctx, "_playground_lmin_entry"), _w(ctx, "_playground_lmax_entry")
    lo.setText("10")
    lo.editingFinished.emit()
    hi.setText("800")
    hi.editingFinished.emit()
    seg.setCurrentByData("corrected")
    assert (lo.text(), hi.text()) == ("auto", "auto")
    seg.setCurrentByData("raw")
    assert (lo.text(), hi.text()) == ("10", "800")
    assert (ctx.state.playground.lut_min_text, ctx.state.playground.lut_max_text) == ("10", "800")


def test_a_parameter_field_writes_its_number_and_a_non_number_changes_nothing(dock):
    ctx, renders, _frame, _window = dock
    st = ctx.state.playground
    edit = _w(ctx, "_playground_radius_edit")
    edit.setText("12")
    edit.editingFinished.emit()
    assert st.radius == 12 and renders == ["render"]
    edit.setText("wide")
    edit.editingFinished.emit()
    assert st.radius == 12 and edit.text() == "12" and renders == ["render"]


def test_an_out_of_range_threshold_stays_typed_and_is_reported_not_used(dock):
    ctx, _renders, _frame, _window = dock
    st = ctx.state.playground
    edit = _w(ctx, "_playground_seg_prob_edit")
    edit.setText("0.4")
    edit.editingFinished.emit()
    assert st.seg_prob_thresh == 0.4 and st.seg_param_error == ""
    edit.setText("2")
    edit.editingFinished.emit()
    assert st.seg_prob_thresh is None and "Probability" in st.seg_param_error
    assert edit.text() == "2", "the refused entry vanished from the box that says it is refused"
    edit.setText("auto")
    edit.editingFinished.emit()
    assert st.seg_prob_thresh is None and st.seg_param_error == ""


def test_the_toggles_write_their_own_field(dock):
    ctx, _renders, _frame, _window = dock
    st = ctx.state.playground
    before = (st.binary_mask, st.binary_label_colors, st.show_overlay)
    _w(ctx, "_playground_binary_cb").setChecked(not before[0])
    assert (st.binary_mask, st.binary_label_colors, st.show_overlay) == (not before[0], before[1], before[2])


def test_a_frame_that_cannot_load_is_said_on_the_canvas_and_timepoints_read_in_hours(qtbot, mini_dataset):
    """UX review U11: a frame the dataset holds no image for left the canvas blank, its reason written only to the
    status line at the foot of the scrolled dock, beside Channel / Timepoint / FOV all looking set. The canvas says
    it now, and the Timepoint list names its timepoints the way every page does ("0 h", not "0h")."""
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.features.image_browser.playground import controller as ctl
    from review.features.image_browser.playground.tab_view import build_playground_tab
    from tests._minimal_shell import load_dataset, minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, mini_dataset)
    frame = QWidget()
    QHBoxLayout(frame)
    window.setCentralWidget(frame)
    build_playground_tab(ctx, frame)
    window.show()
    qtbot.waitExposed(window)
    ctx.state.selection.selected_wells = {"A01"}
    ctl.playground_activate(ctx)

    tp = _w(ctx, "_playground_tp_cb")
    texts = [tp.itemText(i) for i in range(tp.count())]
    assert texts and all(t.endswith(" h") for t in texts), texts

    ctl.playground_on_change(ctx)
    label = window._playground_image_label
    assert ctx.state.playground.raw_arr is None, "the fixture has an image after all: this measures nothing"
    assert label.text() == "No raw image for the selected frame.", label.text()

    # A resize, a zoom or a pan re-blits the canvas with no frame; each kept clearing the message, so the canvas went
    # blank again the moment the window moved — the symptom the message is there to end.
    from review.features.image_browser.playground.canvas_view import render_playground_display

    window._playground_image_canvas.resize(window._playground_image_canvas.width() + 40,
                                           window._playground_image_canvas.height())
    render_playground_display(ctx)
    assert label.text() == "No raw image for the selected frame.", label.text()
    # Its colour is the theme's, not an inline sheet that a theme switch would leave behind.
    assert label.property("textRole") == "help" and not label.styleSheet()


def test_the_lut_slider_spans_the_frame_drawn_and_a_drag_sets_both_limits_with_one_redraw(dock, qtbot):
    """Design tracker P3: under LUT min / max, a slider spans the frame on screen once it is drawn (every exit of a
    redraw goes through ``_set_frame_status``); a drag writes numbers into both fields as it goes, and letting go
    applies the pair with one redraw, not one per field."""
    import numpy as np
    from PySide6.QtCore import QPoint, Qt

    from review.features.image_browser.playground import controller as ctl

    ctx, renders, _frame, _window = dock
    st = ctx.state.playground
    slider = _w(ctx, "_playground_lut_slider")
    assert not slider.isEnabled()                                      # no frame yet: nothing to drag along
    st.display_arr = np.array([[0.0, 500.0], [1000.0, np.nan]], dtype=np.float32)
    ctl._set_frame_status(ctx, "drawn")
    assert slider.isEnabled() and slider.extent() == (0.0, 1000.0) and slider.values() == (0.0, 1000.0)

    renders.clear()
    slider.resize(300, slider.height())
    left, right = slider._track()
    y = slider.height() // 2
    qtbot.mousePress(slider, Qt.LeftButton, pos=QPoint(round(right), y))
    qtbot.mouseMove(slider, QPoint(round(left + 0.4 * (right - left)), y))
    low, high = slider.values()
    assert high < 1000.0 and _w(ctx, "_playground_lmax_entry").text() == f"{high:g}" and renders == []
    qtbot.mouseRelease(slider, Qt.LeftButton, pos=QPoint(round(left + 0.4 * (right - left)), y))
    assert (st.lut_min_text, st.lut_max_text) == (f"{low:g}", f"{high:g}") and renders == ["render"]
    assert st.lut_by_source[st.source] == (f"{low:g}", f"{high:g}")
