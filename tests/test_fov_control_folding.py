"""Every FOV control folds its label into the control itself.

Companion to ``test_timepoint_control_folding.py`` — the same
``widgets.labeled_combo.LabeledComboBox`` fold applied to the three FOV
combos across Review (Segmentation preview, smFISH, Review CSV), painting
their own "FOV: F03" prefix instead of sitting beside a separate "FOV"
``QLabel``.

Regression: before this, every one of these paired a plain ``QLabel``("FOV")
with its combo through ``ControlBand.add_scope("FOV", combo)`` — two widgets
per control, the pattern the Channel/Property/Timepoint folds already moved
away from.

The design language (PR #1375, row D14: "labels above every band control")
then put the label back outside the combo, above it, as its band group's
caption, with the combo built by ``widgets.labeled_combo.unlabelled`` so it
paints no prefix. The rule this file holds is unchanged in substance: "FOV"
is shown exactly once per control — painted by the combo or captioning its
band group, never both and never neither
(``test_timepoint_control_folding._named_once``).
"""

from __future__ import annotations



import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QWidget  # noqa: E402

from tests.test_timepoint_control_folding import _named_once  # noqa: E402


def test_fov_combos_use_labeled_combo_with_no_sibling_label(viewer_app, qtbot):
    from widgets.labeled_combo import LabeledComboBox

    app = viewer_app
    checks = [
        ("review.features.smfish.tab_view", "build_smfish_tab", "_smfish_fov_cb"),
        ("review.features.review_csv.tab_view", "build_review_csv_tab", "_review_fov_cb"),
        ("review.features.preview.panel_view", "build_review_image_panel", "_review_image_fov_menu"),
    ]
    import importlib
    for module_name, fn_name, attr in checks:
        mod = importlib.import_module(module_name)
        builder = getattr(mod, fn_name)
        parent = QWidget()
        qtbot.addWidget(parent)
        builder(app._ctx, parent)
        cb = app._ctx.widgets.get_or_none(attr)
        assert cb is not None, f"{attr} was not registered by {fn_name}"
        assert isinstance(cb, LabeledComboBox), f"{attr} is a {type(cb)}, not LabeledComboBox"
        assert cb.label() == "FOV"
        _named_once(parent, cb, "FOV")


def test_review_csv_fov_combo_has_no_fixed_width(viewer_app, qtbot):
    """Regression: ``_review_fov_cb`` carried a stale ``setFixedWidth(120)``
    from before it was self-sizing — that floor would fight
    LabeledComboBox's shrink-to-painted-content sizing the same way the
    Channel/Property/Timepoint combos' old floors did."""
    from review.features.review_csv.tab_view import build_review_csv_tab

    app = viewer_app
    parent = QWidget()
    qtbot.addWidget(parent)
    build_review_csv_tab(app._ctx, parent)
    cb = app._ctx.widgets.get_or_none("_review_fov_cb")
    assert cb is not None
    assert cb.minimumWidth() == 0
    assert cb.maximumWidth() >= 16777215  # Qt's default QWIDGETSIZE_MAX
