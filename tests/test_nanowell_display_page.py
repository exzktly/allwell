"""The Nanowells page's one-row band and its Display page (design language §6, tracker row D16).

Every Nanowells view's band holds Metric, Channel, the Subset and the Where controls the view draws, and nothing
else; every other control is a line of a section of the Display page — the inspector's Display tab — which the view
shows and hides as it showed and hid the control on the band. Driven through the real page builder in the minimal
shell of ``test_nanowell_page.py``: the Display button is pressed, the control is changed where it now sits, and the
page's state is read back — a control that moved and was wired to nothing would pass every test of where it is.

The band's geometry (one row at the desk) is ``test_nanowell_array_band_layout.py``, in the UI lane.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell.display_panel import is_offered  # noqa: E402
from tests.test_nanowell_page import _loaded, page  # noqa: E402,F401

#: What each view offers on the Display page — a control of the view itself and one of the shared sections — by the
#: registry name it has always had.
_ON_THE_PAGE = {
    "distribution": ("_nw_axis_seg", "_nw_dist_style_seg", "_nw_baseline_cb", "_nw_rim_focus_box", "_nw_cohort_box",
                     "_nw_moving_spin", "_nw_responding_edit", "_nw_goto_edit", "_nw_subset_edit_btn"),
    "trajectories": ("_nw_baseline_cb", "_nw_rim_focus_box", "_nw_cohort_box", "_nw_moving_spin", "_nw_goto_edit"),
    "position": ("_nw_baseline_cb", "_nw_rim_focus_box"),
    "array": ("_nw_positions_seg", "_nw_image_cb", "_nw_layers_btn", "_nw_anchor_btn", "_nw_exclude_well_btn",
              "_nw_baseline_cb", "_nw_goto_edit"),
    "extremes": ("_nw_extremes_spin", "_nw_extremes_metrics_box", "_nw_exclude_well_btn", "_nw_baseline_cb"),
    "identity": ("_nw_identity_mode_seg", "_nw_identity_reset_zoom_btn", "_nw_exclude_well_btn"),
    "statistics": ("_nw_stats_unit_cb", "_nw_stats_test_cb", "_nw_control_cb", "_nw_baseline_cb", "_nw_moving_spin"),
    "qc": ("_nw_qc_wells_seg", "_nw_qc_walk_btn", "_nw_qc_per_well_btn"),
}
#: The controls the band holds.
_ON_THE_BAND = ("_nw_metric_cb", "_nw_channel_cb", "_nw_subset_cb", "_nw_well_cb", "_nw_tp_cb")


def _band_of(page):
    """The band's scope zone: where its controls flow. (Its Display button's panel hangs under the band too, so the
    band itself is an ancestor of every control on the page.)"""
    widget = page.widgets.get("_nw_metric_cb")
    while widget is not None and type(widget).__name__ != "ControlBand":
        widget = widget.parentWidget()
    return widget.scope_host


def _open_display(page, qtbot):
    qtbot.mouseClick(page.widgets.get("_nw_display_btn"), Qt.LeftButton)
    return svc.inspector(page)


@pytest.mark.parametrize("view", sorted(_ON_THE_PAGE))
def test_a_view_offers_its_controls_on_the_display_page_and_none_on_the_band(page, qtbot, view):  # noqa: F811
    _loaded(qtbot, page)
    nwc.set_view(page, view)
    band = _band_of(page)
    panel = page.widgets.get("_nw_display_panel")
    for name in _ON_THE_PAGE[view]:
        widget = page.widgets.get(name)
        assert panel.isAncestorOf(widget), f"{view}: {name} is not on the Display page"
        assert not band.isAncestorOf(widget), f"{view}: {name} is on the band"
        assert is_offered(page, widget), f"{view}: {name} is not offered"
    inspector = _open_display(page, qtbot)
    assert svc.is_showing(page, panel) and inspector.isAncestorOf(panel)
    # A section with no control the view offers is not shown: no eyebrow over nothing.
    for section in page.widgets.get("_nw_display_page").sections():
        shown = any(not group.isHidden() for group in section.groups())
        assert section.isVisibleTo(panel) == shown, (view, section.title)


def test_a_control_a_view_does_not_use_is_not_offered_on_the_page(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    for view, hidden in (("distribution", ("_nw_positions_seg", "_nw_image_cb", "_nw_stats_test_cb",
                                           "_nw_extremes_spin", "_nw_identity_mode_seg", "_nw_qc_wells_seg")),
                         ("qc", ("_nw_axis_seg", "_nw_baseline_cb", "_nw_rim_focus_box", "_nw_moving_spin",
                                 "_nw_subset_edit_btn")),
                         ("identity", ("_nw_baseline_cb", "_nw_subset_edit_btn", "_nw_axis_seg"))):
        nwc.set_view(page, view)
        for name in hidden:
            assert not is_offered(page, page.widgets.get(name)), (view, name)


def test_the_bands_controls_are_on_the_band(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    nwc.set_view(page, "array")
    band = _band_of(page)
    for name in _ON_THE_BAND:
        assert band.isAncestorOf(page.widgets.get(name)), name


def test_resolve_is_on_the_qc_band_and_nowhere_else(page, qtbot):  # noqa: F811
    """*Resolve* is the QC view's one action, so it stays on the band, one press away, while the walk's settings are
    on the Display page (the user's decision on row D16); it is offered on QC only."""
    _loaded(qtbot, page)
    nwc.set_view(page, "qc")
    band, panel = _band_of(page), page.widgets.get("_nw_display_panel")
    resolve = page.widgets.get("_nw_queue_btn")
    assert band.isAncestorOf(resolve) and not panel.isAncestorOf(resolve)
    assert resolve.isVisibleTo(page.widgets.get("_nw_metric_cb").window())
    nwc.set_view(page, "distribution")
    assert not is_offered(page, resolve)


# ── a control pressed in its new place does what it did on the band ──────────
def test_along_x_and_the_moving_average_are_changed_on_the_display_page(page, qtbot):  # noqa: F811
    st = _loaded(qtbot, page)
    nwc.set_view(page, "distribution")
    inspector = _open_display(page, qtbot)
    seg, spin = page.widgets.get("_nw_axis_seg"), page.widgets.get("_nw_moving_spin")
    assert inspector.isAncestorOf(seg) and inspector.isAncestorOf(spin)
    seg.setCurrentIndex(1)
    assert st.axis == "wells"
    spin.setValue(3)
    assert st.moving == 3
    page.widgets.get("_nw_cohort_box").setChecked(True)
    assert st.cohort is True


def test_the_baseline_and_responding_threshold_are_read_into_the_display_page(page, qtbot):  # noqa: F811
    st = _loaded(qtbot, page)
    nwc.set_view(page, "distribution")
    baseline = page.widgets.get("_nw_baseline_cb")
    baseline.setCurrentIndex(1)
    assert st.baseline == baseline.currentData() == "first_measurable"
    edit = page.widgets.get("_nw_responding_edit")
    edit.setText("1.5")
    edit.editingFinished.emit()
    column = nwc.drawn_metric_column(page)
    assert st.thresholds[column] == 1.5


def test_exclude_and_the_array_controls_work_from_the_display_page(page, qtbot):  # noqa: F811
    st = _loaded(qtbot, page)
    nwc.set_view(page, "array")
    _open_display(page, qtbot)
    well = page.widgets.get("_nw_well_cb").currentData()
    page.widgets.get("_nw_exclude_well_btn").click()
    assert st.excluded_wells == [well]
    assert page.widgets.get("_nw_excluded_wells_btn").isVisibleTo(page.widgets.get("_nw_display_panel"))
    positions = page.widgets.get("_nw_positions_seg")
    positions.setCurrentIndex(1)
    assert st.layers.positions == "lattice"
    page.widgets.get("_nw_layer_addresses").setChecked(True)
    assert st.layers.addresses is True


def test_the_layers_row_opens_its_page_from_the_display_page(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    nwc.set_view(page, "array")
    _open_display(page, qtbot)
    layers = page.widgets.get("_nw_layers_btn")
    qtbot.mouseClick(layers, Qt.LeftButton)
    assert svc.is_showing(page, page.widgets.get("_nw_layer_nanowells").parentWidget())


def test_the_subset_conditions_row_is_on_the_display_page_and_opens_the_editor(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    nwc.set_view(page, "distribution")
    _open_display(page, qtbot)
    edit = page.widgets.get("_nw_subset_edit_btn")
    assert page.widgets.get("_nw_display_panel").isAncestorOf(edit)
    qtbot.mouseClick(edit, Qt.LeftButton)
    assert svc.is_showing(page, page.widgets.get("_nw_subset_editor").parentWidget())
    # Choosing Custom subset… on the band's list opens the same page.
    start = page.widgets.get("_nw_subset_cb")
    assert _band_of(page).isAncestorOf(start)


def test_extremes_identity_statistics_and_qc_controls_work_from_the_display_page(page, qtbot):  # noqa: F811
    st = _loaded(qtbot, page)
    nwc.set_view(page, "extremes")
    page.widgets.get("_nw_extremes_spin").setValue(4)
    assert st.extremes_n == 4
    nwc.set_view(page, "identity")
    seg = page.widgets.get("_nw_identity_mode_seg")
    seg.setCurrentIndex(1)
    assert st.identity_mode != "distance"
    nwc.set_view(page, "statistics")
    test = page.widgets.get("_nw_stats_test_cb")
    other = next(i for i in range(test.count()) if test.itemData(i) != st.stats_test)
    test.setCurrentIndex(other)
    assert st.stats_test == test.itemData(other)
    nwc.set_view(page, "qc")
    wells = page.widgets.get("_nw_qc_wells_seg")
    wells.setCurrentIndex(1)
    assert st.qc_wells != "needing"
