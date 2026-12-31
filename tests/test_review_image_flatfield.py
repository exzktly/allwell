"""Segmentation-tab flat-field validation view: the Raw / Flat-field / Corrected
source control, the on-the-fly flat-field recompute, and source switching.
"""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.features.image_browser.review_image import controller as C
from review.features.image_browser.review_image.display_view import set_review_image_source


def _set_flatfield_mode(app, mode, background_well=""):
    info = dict(app._app_state.dataset.pipeline_info or {})
    info["qc_options"] = {"flatfield": mode, "background_well": background_well}
    app._app_state.dataset.pipeline_info = info


def _build_segmentation_panel(app):
    """Build the Segmentation control strip and open its Stage page, which holds the Stage control.

    Tab bodies build lazily, so ``loaded_app`` alone has no Segmentation page; and the Stage page holds only specs,
    so it is built for the inspector when its row is pressed (``inspector_panels.make_spec_panel``) — the control
    exists only while the page is on show.
    """
    from review.core import inspector_panels
    from review.features.image_browser.controller import show_image_browser_subtab
    assert show_image_browser_subtab(app._ctx, "Segmentation")
    assert inspector_panels.press(app._ctx.widgets.get("_review_image_stage_btn")), "the Stage page did not open"
    return app._ctx.widgets.get("_review_image_binder").widget("stage")


def test_source_segmented_control_built(loaded_app):
    seg = _build_segmentation_panel(loaded_app)
    assert seg is not None
    data = [seg._data[i] for i in range(seg.count())]
    assert data == ["raw", "flatfield", "corrected"]
    # Default stage is the saved final image.
    assert loaded_app._app_state.review_image.image_source == "corrected"


def test_flatfield_field_for_gaussian_and_none(loaded_app):
    app = loaded_app
    arr = (np.random.default_rng(0).random((48, 48)).astype(np.float32) * 100)
    _set_flatfield_mode(app, "gaussian")
    # A8 D4: flatfield_field_for is ctx-native — pass the app's context.
    field = C.flatfield_field_for(app._ctx, "GFP", arr)
    assert field is not None and field.shape == arr.shape
    assert abs(float(field.mean()) - 1.0) < 1e-2          # mean-1 field
    _set_flatfield_mode(app, "none")
    assert C.flatfield_field_for(app._ctx, "GFP", arr) is None  # identity → no-op


def test_choosing_a_stage_updates_state_and_control_and_clears_lut(loaded_app):
    app = loaded_app
    seg = _build_segmentation_panel(app)
    chan = str(app._app_state.channel.active_image_channel or "").lower()
    app._app_state.image_view.lut_by_channel[chan] = (10.0, 200.0)

    # Chosen through the control, as a user chooses it: the binder writes the state through the renderer's setter.
    seg.setCurrentByData("flatfield")
    assert app._app_state.review_image.image_source == "flatfield"
    assert seg.currentData() == "flatfield"
    # Switching stages drops the active channel's cached LUT (ranges differ).
    assert chan not in app._app_state.image_view.lut_by_channel

    seg.setCurrentByData("corrected")
    assert app._app_state.review_image.image_source == "corrected"
    assert seg.currentData() == "corrected"

    set_review_image_source(app._ctx, "bogus")  # invalid → ignored
    assert app._app_state.review_image.image_source == "corrected"


def test_flatfield_cache_invalidated_on_dataset_caches_clear(loaded_app):
    app = loaded_app
    app._app_state.review_image.flatfield_field_cache[("gfp", "basic")] = object()
    app._app_state.review_image.clear_caches()
    assert app._app_state.review_image.flatfield_field_cache == {}


def test_the_redraw_repaints_when_the_flat_field_lands_and_does_not_cache_the_pending_frame(loaded_app, monkeypatch):
    """The page's redraw hands ``flatfield_field_async`` the callback that repaints it, and a frame drawn without the field
    is not cached as the flat-field frame (it would be served again once the field exists)."""
    from review.features.image_browser.review_image import display_view

    app = loaded_app
    ctx = app._ctx
    _build_segmentation_panel(app)
    _set_flatfield_mode(app, "basic")
    display_view.set_review_image_source(ctx, "flatfield")
    import types as _types

    from review.features.image_browser.review_image.display_view import ZFrame
    ref = _types.SimpleNamespace(name="A01_GFP_F001_0.tif", full_path_str="/x/A01_GFP_F001_0.tif")
    monkeypatch.setattr(display_view, "_resolve_review_fov_tp", lambda *a, **k: ("F001", "F001", "0", "0"))
    monkeypatch.setattr(display_view, "review_resolve_image_refs", lambda *a, **k: (ref, None))
    monkeypatch.setattr(display_view, "z_frame", lambda *a, **k: ZFrame(None, 1, None, None, False, False))
    monkeypatch.setattr(display_view, "_decode_frame", lambda *a, **k: (np.full((16, 16), 5.0, np.float32), ""))
    asked = []
    # The redraw passes (…, on_ready, owner): the page's image waits under its own owner, so a second ask from it while
    # the build is pending replaces its waiter rather than adding one. A 2-D dataset passes no stack: its Gaussian field, were
    # it one, would be the frame's own, not a whole-volume stack's (Q209).
    stack_refs = []
    monkeypatch.setattr(display_view, "flatfield_field_async",
                        lambda *a, stack_ref=None: stack_refs.append(stack_ref) or asked.append(a[-2:]) or (None, True))
    app._app_state.review_image.frame_cache = None
    display_view.refresh_review_image_ctx(ctx)
    assert asked, "the redraw never asked for the flat-field"
    assert app._app_state.review_image.frame_cache is None, "the frame drawn without the field was cached as the flat-field's"
    refreshed = []
    monkeypatch.setattr(display_view, "refresh_review_image_ctx", lambda c: refreshed.append(c))
    on_ready, owner = asked[-1]
    assert owner == "page.xy" and stack_refs[-1] is None
    on_ready()
    assert refreshed == [ctx]
