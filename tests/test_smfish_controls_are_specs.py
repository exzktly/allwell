"""smFISH's Channel, FOV, Timepoint and Threshold (band) and LUT range and Show overlays (Display page) are rendered from
specs (``review/features/smfish/controls.py``), driven through the real page builder in the minimal shell (CLAUDE.md
§7.8 rule 3).

The band's choices lived only in their widgets: the scan, the loader, the preview and Apply global threshold each read
a combo's text or a box's text. They are ``SmfishState`` fields now, so what is asserted is that the user's choice
reaches the state and what those readers see, that a restored threshold reaches the box, and that a page with no smFISH
data greys its controls and says why.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def page(qtbot, mini_dataset_smfish):
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "smFISH", mini_dataset_smfish)
    return ctx


def test_every_spec_is_rendered_once(page):
    from review.features.smfish.controls import SPECS

    assert sorted(b.spec.id for b in page.widgets.get("_smfish_binder").controls()) == sorted(s.id for s in SPECS)


def test_the_threshold_the_user_types_is_the_one_the_preview_reads(page):
    from review.features.smfish import tab_view

    box = page.widgets.get("_smfish_threshold_edit")
    assert box.text() == "1500" and page.state.smfish.threshold == "1500"
    box.setText("1750")
    box.editingFinished.emit()
    assert page.state.smfish.threshold == "1750"
    assert tab_view._smfish_get_threshold(page) == 1750.0, "the box was typed in and the preview kept reading 1500"
    box.setText("abc")                                  # not a number: the last one that parsed stands
    box.editingFinished.emit()
    assert tab_view._smfish_get_threshold(page) == 1750.0


def test_the_lut_range_and_the_overlay_switch_reach_the_state(page):
    low, high = page.widgets.get("_smfish_lut_min_edit"), page.widgets.get("_smfish_lut_max_edit")
    low.setText("10")
    low.editingFinished.emit()
    high.setText("900")
    high.editingFinished.emit()
    assert (page.state.smfish.lut_min, page.state.smfish.lut_max) == ("10", "900")
    switch = page.widgets.get("_smfish_overlay_btn")
    assert page.state.smfish.show_overlays is True and switch.isChecked()
    switch.setChecked(False)
    assert page.state.smfish.show_overlays is False


def test_the_saved_threshold_of_the_chosen_channel_is_restored_into_the_box(page):
    from review.features.smfish import tab_view

    sm = page.state.smfish
    page.runtime.smfish.thresholds_saved = {"mcherry": 800.0}      # the fixture's smFISH channel
    tab_view.smfish_sync_from_app(page)
    assert sm.channel_options == ["mcherry"] and sm.channel == "mcherry"
    assert sm.threshold == "800.0" and page.widgets.get("_smfish_threshold_edit").text() == "800.0"


def test_a_dataset_with_no_smfish_data_greys_the_controls_and_says_why(qtbot, mini_dataset):
    from review.features.smfish import tab_view
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "smFISH", mini_dataset)
    tab_view.smfish_sync_from_app(ctx)
    channel = ctx.widgets.get("_smfish_channel_cb")
    assert not channel.isEnabled() and channel.toolTip().endswith(tab_view._NO_DATA_REASON)
    assert not ctx.widgets.get("_smfish_threshold_edit").isEnabled()


def test_reopening_lands_on_the_channel_whose_threshold_was_applied(page):
    """A reported bug: after applying a global threshold, closing and reopening the app, the threshold box showed the
    1500 default. The channel combo was set to the first channel blindly, and when the threshold had been applied to a
    different one, nothing was found to restore. ``smfish_sync_from_app`` now prefers the first channel, in combo
    order, that has a saved threshold, matched without regard to case (the combo may show ``MCherry`` where the saved
    block is lower-cased).

    The fixture's sidecar is rewritten to list a second smFISH channel ahead of the applied one, so that choosing the
    first channel — the bug — and choosing the saved one give different answers."""
    import json

    from review.features.smfish import tab_view

    info_path = page.state.dataset.data_dir / "pipeline_info.json"
    info = json.loads(info_path.read_text())
    info["smfish_tokens"] = ["gfp", "MCherry"]
    info_path.write_text(json.dumps(info))
    page.runtime.smfish.thresholds_saved = {"mcherry": 800.0}

    tab_view.smfish_sync_from_app(page)

    sm = page.state.smfish
    assert sm.channel_options == ["gfp", "MCherry"]
    assert sm.channel == "MCherry", f"reopened on {sm.channel!r}, not the channel the threshold was applied to"
    assert page.widgets.get("_smfish_threshold_edit").text() == "800.0"


def test_a_missing_pair_is_said_once_on_the_canvas(page):
    """UX review U11: with no smFISH/mask pair for the frame, the status line under the band and the canvas both said
    so, in two wordings, one under the other. The canvas says it; the status line is cleared, so it cannot keep the
    previous frame's "Loaded …" beside a canvas saying nothing loaded either."""
    from review.features.smfish import tab_view

    ctx = page
    ctx.state.selection.selected_wells = {"A01"}
    status = ctx.runtime.smfish.status_label
    status.setText("Loaded A01, field 1, 0 h.")        # the last frame's line, which must not survive

    tab_view._smfish_load_selected_images(ctx)

    assert [t.get_text() for t in ctx.runtime.smfish.ax_img.texts] == [
        "No smFISH/mask pair found for the current well / FOV / timepoint."]
    assert status.text() == "", status.text()


def test_the_lut_slider_spans_the_frame_and_letting_go_draws_it_on_the_dragged_range(page, qtbot):
    """Design tracker P3: under LUT min / max on the Display page, a slider spans the frame on screen; a drag fills the
    fields as it goes, and letting go writes both limits and draws the frame on them."""
    import numpy as np
    from PySide6.QtCore import QPoint, Qt

    from review.features.smfish import tab_view

    rng = np.random.default_rng(3)
    img = rng.uniform(100.0, 2000.0, size=(32, 32))                     # the frame a load would hand the redraw
    page.runtime.smfish.current_log_img, page.runtime.smfish.current_labels = img, np.ones((32, 32), dtype=int)
    page.runtime.smfish.current_sorted_vals = np.sort(img.ravel())
    slider = page.widgets.get("_smfish_lut_slider")
    assert not slider.isEnabled() or slider.extent() != (float(img.min()), float(img.max()))
    tab_view._smfish_redraw(page)
    finite = np.asarray(img, dtype="float64")[np.isfinite(img)]
    assert slider.isEnabled() and slider.extent() == (float(finite.min()), float(finite.max()))

    slider.resize(300, slider.height())
    left, right = slider._track()
    y = slider.height() // 2
    qtbot.mousePress(slider, Qt.LeftButton, pos=QPoint(round(right), y))
    qtbot.mouseMove(slider, QPoint(round(left + 0.5 * (right - left)), y))
    low, high = slider.values()
    assert high < finite.max() and page.widgets.get("_smfish_lut_max_edit").text() == f"{high:g}"
    assert page.state.smfish.lut_max != f"{high:g}"                     # nothing written until release
    qtbot.mouseRelease(slider, Qt.LeftButton, pos=QPoint(round(left + 0.5 * (right - left)), y))
    assert (page.state.smfish.lut_min, page.state.smfish.lut_max) == (f"{low:g}", f"{high:g}")
    clim = page.runtime.smfish.ax_img.images[0].get_clim()
    assert (float(f"{clim[0]:g}"), float(f"{clim[1]:g}")) == (float(f"{low:g}"), float(f"{high:g}"))
