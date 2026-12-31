"""Segmentation's FOV and Timepoint pickers, with nothing to offer, are empty and disabled and say so (review row
F11c). They held one "—" item, which could be chosen and was read back as a sentinel."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def test_no_well_leaves_the_pickers_empty_and_disabled(qtbot):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.image_browser.review_image import display_view
    from review.features.preview.panel_view import build_review_image_panel
    from review.core.ui_helpers import set_combo_values
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    build_review_image_panel(ctx, frame)
    for name in ("_review_image_fov_menu", "_review_image_tp_menu"):
        menu = ctx.widgets.get(name)
        assert menu.count() == 0 and not menu.isEnabled() and menu.placeholderText() == display_view.NONE_TO_PICK, name
    fov = ctx.widgets.get("_review_image_fov_menu")
    display_view._offer(fov, ["0", "1"], set_combo_values)
    assert fov.isEnabled() and [fov.itemText(i) for i in range(fov.count())] == ["0", "1"]
    assert fov.currentText() == "0", "filled, the picker has no value current"
    display_view._offer(fov, [], set_combo_values)
    assert fov.count() == 0 and not fov.isEnabled()
