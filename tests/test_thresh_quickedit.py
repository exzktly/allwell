"""Threshold quick-edit on Segmentation + Image Table tabs edits ThreshFracOn."""
from __future__ import annotations
import pytest
pytest.importorskip("PySide6")
from review.features.image_browser.controller import show_image_browser_subtab
from review.core.channel_state_controller import get_thresh_frac_on
from review.core.channel_state_controller import set_thresh_frac_on


def test_segmentation_threshold_stepper_edits_thresh_frac(loaded_app):
    app = loaded_app
    assert show_image_browser_subtab(app._ctx, "Segmentation")
    st = getattr(app, "_review_thresh_frac_stepper", None)
    assert st is not None, "Segmentation tab should host an ON-threshold stepper"
    ch = app._app_state.channel.active_channel
    st.setValue(123.0)  # emits valueChanged -> set_review_thresh_frac
    assert abs(get_thresh_frac_on(app._ctx, ch) - 123.0) < 1e-6


def test_image_table_threshold_stepper_edits_thresh_frac(loaded_app):
    app = loaded_app
    assert show_image_browser_subtab(app._ctx, "Image Table")
    st = getattr(app, "_image_table_thresh_frac_stepper", None)
    assert st is not None, "Image Table tab should host an ON-threshold stepper"
    ch = app._app_state.channel.active_channel
    st.setValue(77.0)
    assert abs(get_thresh_frac_on(app._ctx, ch) - 77.0) < 1e-6


def test_quick_edit_steppers_sync_on_refresh(loaded_app):
    app = loaded_app
    show_image_browser_subtab(app._ctx, "Segmentation")
    show_image_browser_subtab(app._ctx, "Image Table")
    # Set via the canonical setter, then the shared refresh should sync both.
    set_thresh_frac_on(app._ctx, 55.0)
    app._refresh_thresh_frac_quick_edit()
    assert abs(app._review_thresh_frac_stepper.value() - 55.0) < 1e-6
    assert abs(app._image_table_thresh_frac_stepper.value() - 55.0) < 1e-6
