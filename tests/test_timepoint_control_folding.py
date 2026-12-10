"""Every Timepoint control folds its label into the control itself.

Companion to ``test_thresh_frac_quick_edit.py::test_channel_and_property_combos_fold_their_own_label``,
which covers Plotting's page-level Channel/Property combos — this covers every
per-tab Timepoint control across Review, both the plain-combo kind
(``widgets.labeled_combo.LabeledComboBox``, painting its own "Timepoint: …"
prefix — Heat Map included, unified from a ``StyledSlider`` to a combo like
every sibling tab) and the checkbox-menu multi-select kind (Bar Plots /
Scatter Cells / Scatter Agg, whose picker is a summary: its caption
"Timepoints", drawn above it by the band, and its value inside it, worded by
``core.ui_helpers.multiselect_button_text`` — never a separate count label).

Regression: before this, every one of these paired a plain ``QLabel``
("Timepoint" / "Timepoints") with its combo, slider, or button through
``ControlBand.add_scope(label, widget)`` — two widgets per control, the
pattern the Channel/Property fold already moved away from.

The design language (PR #1375, row D14: "labels above every band control
(``ControlBand.add_scope``, a 64 px band)") then put a band control's label
back outside it, *above* it, as the band group's caption — and the combos
there are built with ``widgets.labeled_combo.unlabelled``, which paints no
prefix. So a combo now carries its name in exactly one of two ways: it paints
"Timepoint: …" itself and has no caption, or it paints no prefix and its band
group has exactly one caption naming it. What this file guards is that the
word is shown **once** — never twice (prefix *and* caption) and never zero
times (no prefix and no caption) — which is the defect the fold was for.
"""

from __future__ import annotations

from widgets.control_band import SummaryGroup  # noqa: E402
from widgets.summary_button import summary_of  # noqa: E402



import pytest


# ── multiselect_button_text: Qt-free, pure ───────────────────────────────────

def test_multiselect_button_text_all_selected():
    from review.core.ui_helpers import multiselect_button_text
    assert multiselect_button_text("Timepoints", {"1": True, "2": True}) == \
        "Timepoints: all 2"


def test_multiselect_button_text_partial():
    from review.core.ui_helpers import multiselect_button_text
    assert multiselect_button_text("Timepoints", {"1": True, "2": False, "3": True}) == \
        "Timepoints: 2 of 3"


def test_multiselect_button_text_empty():
    from review.core.ui_helpers import multiselect_button_text
    assert multiselect_button_text("Timepoints", {}) == "Timepoints: none"


def test_multiselect_button_text_none_selected():
    from review.core.ui_helpers import multiselect_button_text
    assert multiselect_button_text("Timepoints", {"1": False, "2": False}) == \
        "Timepoints: 0 of 2"


# ── structural: every tab's Timepoint control folds its label ───────────────

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QLabel, QWidget  # noqa: E402


def _named_once(parent, cb, text: str) -> None:
    """*cb*'s name *text* is on screen exactly once: painted as its own prefix with no caption, or as the one caption
    of the band group that holds it (``ControlBand.add_scope(text, cb)``) with no prefix painted — and no other
    *text* label stranded in the tab body *parent*.

    The caption is looked for around *cb* itself, not inside *parent*: a Plotting leaf's band controls (Heat Map,
    Distribution) are rendered into the Plotting page's shared band, so they never sit in the body the builder
    was handed."""
    own = [lbl for lbl in cb.window().findChildren(QLabel)
           if lbl.text() == text and lbl.parentWidget() is not None and lbl.parentWidget().isAncestorOf(cb)]
    if cb.labelShown():
        assert not own, f"{text!r} is painted inside the combo and also captioned above it"
    else:
        assert len(own) == 1, (
            f"the combo paints no {text!r} prefix, so its band group must caption it exactly once; "
            f"found {len(own)} caption(s)")
    stray = [lbl for lbl in parent.findChildren(QLabel) if lbl.text() == text and lbl not in own]
    assert not stray, f"found {len(stray)} stranded {text!r} label(s) that caption nothing"


def _no_sibling_label(ctrl_widget, forbidden_texts) -> None:
    found = {lbl.text() for lbl in ctrl_widget.findChildren(QLabel)}
    hit = found & set(forbidden_texts)
    assert not hit, f"found stranded caption label(s) {hit} beside a folded control"


def test_combo_based_timepoint_controls_use_labeled_combo(viewer_app, qtbot):
    from widgets.labeled_combo import LabeledComboBox

    app = viewer_app
    checks = [
        ("review.features.stats.tab_view", "build_stats_tab", "_stats_tp_cb"),
        ("review.features.spatial.tab_view", "build_spatial_tab", "_sp_tp_cb"),
        ("review.features.multivariate.tab_view", "build_multivariate_tab", "_mv_tp_cb"),
        ("review.features.distribution.tab_view", "build_distribution_tab", "_distribution_tp_cb"),
        ("review.features.smfish.tab_view", "build_smfish_tab", "_smfish_tp_cb"),
        ("review.features.review_csv.tab_view", "build_review_csv_tab", "_review_tp_cb"),
        ("review.features.preview.panel_view", "build_review_image_panel", "_review_image_tp_menu"),
        ("review.features.heatmap.tab_view", "build_heatmap_tab", "_heatmap_tp_cb"),
    ]
    import importlib
    for module_name, fn_name, attr in checks:
        mod = importlib.import_module(module_name)
        builder = getattr(mod, fn_name)
        parent = QWidget()
        qtbot.addWidget(parent)
        builder(app._ctx, parent)
        if attr == "_heatmap_tp_cb":
            # The builder ends with a queued matplotlib draw_idle; let it
            # settle while the canvas is still alive (see
            # test_heatmap_widget_registry_a8.py) or pytest-qt's post-test
            # processEvents fires it against a deleted C++ object.
            qtbot.wait(1)
        cb = app._ctx.widgets.get_or_none(attr)
        assert cb is not None, f"{attr} was not registered by {fn_name}"
        assert isinstance(cb, LabeledComboBox), f"{attr} is a {type(cb)}, not LabeledComboBox"
        assert cb.label() == "Timepoint"
        _named_once(parent, cb, "Timepoint")
        forbidden = {"Timepoints"}
        if attr == "_review_image_tp_menu":
            # The review-image band also hosts the Delete scope popover, whose
            # three CheckableDropdowns each print their own noun. Its Wells and
            # FOVs rows are the same shape as its Timepoints one, so they are
            # named here too — only the Timepoints caption was ever guarded,
            # which is how all three shipped with the word printed twice.
            forbidden |= {"Wells", "FOVs"}
        _no_sibling_label(parent, forbidden)


def test_multiselect_timepoint_buttons_have_no_sibling_label(viewer_app, qtbot):
    from review.features.barplot.tab_view import build_bar_plots_tab
    from review.features.scatter.cells_tab_view import build_scatter_cells_tab
    from review.features.scatter.agg_tab_view import build_scatter_agg_tab

    app = viewer_app
    for builder, btn_attr, label_attr in (
        (build_bar_plots_tab, "_bar_tp_button", "_bar_tp_label"),
        (build_scatter_cells_tab, "_scatter_tp_button", "_scatter_tp_label"),
        (build_scatter_agg_tab, "_scatter_agg_tp_button", "_scatter_agg_tp_label"),
    ):
        parent = QWidget()
        qtbot.addWidget(parent)
        builder(app._ctx, parent)
        btn = app._ctx.widgets.get_or_none(btn_attr)
        assert btn is not None, f"{btn_attr} was not registered"
        # The word once: as the summary's caption, which the band draws above the button, never in the button's
        # text as well (design tracker P12), and never as a stranded label beside it.
        face = btn.faceButton() if callable(getattr(btn, "faceButton", None)) else btn
        assert summary_of(face)[0] == "Timepoints" and "Timepoints" not in btn.text(), btn.text()
        # The old count label is gone entirely, not just hidden.
        assert app._ctx.widgets.get_or_none(label_attr) is None
        stranded = [lbl for lbl in parent.findChildren(QLabel)
                    if lbl.text() == "Timepoints" and not isinstance(lbl.parentWidget(), SummaryGroup)]
        assert not stranded, "a 'Timepoints' label beside the picker as well as its caption"
