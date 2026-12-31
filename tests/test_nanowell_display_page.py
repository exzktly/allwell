"""The Nanowells page's one-row band and its two inspector pages, Data and Display (ARCHITECTURE.md §8, *The pages*).

Every Nanowells view's band holds Metric, Channel, the Where controls the view draws and Along x where the view has
one (QC adds Resolve), and nothing else. What changes the numbers — the Subset, Cohort, Baseline, Smoothing, the
Statistics test and the wells left out — is a section of the **Data page**, the inspector's Data tab at the desk with
no button on the band (the user's decision); how the open view draws is a section of the **Display page**. Each view
shows and hides a control as it did on the band. Driven through the real page builder in the minimal shell of
``test_nanowell_page.py``: the page is opened, the control is changed where it now sits, and the page's state is read
back — a control that moved and was wired to nothing would pass every test of where it is.

The band's geometry (one row at the desk) is ``test_nanowell_array_band_layout.py``, in the UI lane.
"""

from __future__ import annotations

from tests._nanowell_layers import open_layer

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell.sections_panel import is_offered  # noqa: E402
from widgets.summary_button import summary_of  # noqa: E402
from tests.test_nanowell_page import _loaded, page  # noqa: E402,F401

#: What each view offers on the Data page and on the Display page, by the registry name each control has always had.
_ON_DATA = {
    "distribution": ("_nw_subset_cb", "_nw_subset_edit_btn", "_nw_baseline_cb", "_nw_rim_focus_box", "_nw_cohort_box",
                     "_nw_moving_spin", "_nw_responding_edit"),
    "trajectories": ("_nw_subset_cb", "_nw_baseline_cb", "_nw_rim_focus_box", "_nw_cohort_box", "_nw_moving_spin"),
    "position": ("_nw_subset_cb", "_nw_baseline_cb", "_nw_rim_focus_box"),
    "array": ("_nw_subset_cb", "_nw_exclude_well_btn", "_nw_baseline_cb"),
    "extremes": ("_nw_exclude_well_btn", "_nw_baseline_cb"),
    "identity": ("_nw_exclude_well_btn",),
    "statistics": ("_nw_subset_cb", "_nw_stats_unit_cb", "_nw_stats_test_cb", "_nw_control_cb", "_nw_baseline_cb",
                   "_nw_moving_spin"),
    "qc": (),
}
_ON_DISPLAY = {
    "distribution": ("_nw_dist_style_seg", "_nw_goto_edit"),
    "trajectories": ("_nw_goto_edit",),
    "position": (),
    "array": ("_nw_positions_seg", "_nw_image_cb", "_nw_layers_btn", "_nw_anchor_btn", "_nw_goto_edit"),
    "extremes": ("_nw_extremes_spin", "_nw_extremes_metrics_box"),
    "identity": ("_nw_identity_mode_seg", "_nw_identity_reset_zoom_btn"),
    "statistics": (),
    "qc": ("_nw_qc_wells_seg", "_nw_qc_walk_btn", "_nw_qc_per_well_btn"),
}
#: What the band holds on Distribution, the view the user named: Metric, Channel, Timepoint (drawn at one timepoint)
#: and Along x.
_DISTRIBUTION_BAND = ("_nw_metric_cb", "_nw_channel_cb", "_nw_tp_cb", "_nw_axis_seg")


def _control_band(page):
    """The page's ``ControlBand``, in its row or held as the inspector's Data tab (``review.core.desk_data_band``),
    where its controls sit in the form's page rather than under the band."""
    from widgets.control_band import ControlBand

    metric = page.widgets.get("_nw_metric_cb")
    for band in page.window.findChildren(ControlBand):
        if any(item is metric or item.isAncestorOf(metric) for item in band.scopeItems()):
            return band
    raise AssertionError("no band holds the Metric")


def _band_of(page):
    """Where the band's controls are: its scope zone in the row, or the form's page while the band is the Data tab.
    (Its Display button's panel hangs under the band too, so the band itself is an ancestor of every control on
    the page.)"""
    band = _control_band(page)
    return band.form().host if band.form() is not None else band.scope_host


def _open_display(page, qtbot):
    """Open the Appearance tab, whose page holds the Display page at its top, as a person does: the band's group."""
    from review.core.band_fixed_actions import group_of
    qtbot.mouseClick(group_of(_control_band(page)).segment("appearance"), Qt.LeftButton)
    return svc.inspector(page)


def _open_data(page):
    """Open the Data page as a person does: the Data tab, which is the band, then its *Subset, baseline & more* row."""
    assert svc.open_tab(page, "data")
    data = page.widgets.get("_nw_data_panel")
    if not svc.is_showing(page, data):
        page.widgets.get("_nw_data_btn").click()
    assert svc.is_showing(page, data)
    return svc.inspector(page)


@pytest.mark.parametrize("view", sorted(_ON_DATA))
def test_a_view_offers_its_controls_on_its_data_and_display_pages_and_none_on_the_band(page, qtbot, view):  # noqa: F811
    _loaded(qtbot, page)
    nwc.set_view(page, view)
    band = _band_of(page)
    for key, names in (("_nw_data_panel", _ON_DATA[view]), ("_nw_display_panel", _ON_DISPLAY[view])):
        panel = page.widgets.get(key)
        for name in names:
            widget = page.widgets.get(name)
            assert panel.isAncestorOf(widget), f"{view}: {name} is not on {key}"
            assert not band.isAncestorOf(widget), f"{view}: {name} is on the band"
            assert is_offered(page, widget), f"{view}: {name} is not offered"
    inspector = _open_display(page, qtbot)
    display = page.widgets.get("_nw_display_panel")
    assert inspector.currentTab() == "appearance" and inspector.isAncestorOf(display) and display.isVisibleTo(inspector)
    # A section with no control the view offers is not shown: no eyebrow over nothing.
    for key in ("_nw_data_page", "_nw_display_page"):
        holder = page.widgets.get(key.replace("_page", "_panel"))
        for section in page.widgets.get(key).sections():
            shown = any(not group.isHidden() for group in section.groups())
            assert section.isVisibleTo(holder) == shown, (view, key, section.title)


def test_the_data_tab_is_the_band_and_its_data_page_row_opens_the_data_page(page, qtbot):  # noqa: F811
    """At the desk, as in phone layout, the inspector's Data tab is the band itself, laid out as a form, and the Data
    page is one row of it away: *Subset, baseline & more*. In the band's own row (the inspector closed) the row is not offered."""
    _loaded(qtbot, page)
    nwc.set_view(page, "distribution")
    data, settings = page.widgets.get("_nw_data_panel"), page.widgets.get("_nw_data_btn")
    assert svc.open_tab(page, "data")
    inspector = svc.inspector(page)
    assert inspector.tabWidget("data") is _band_of(page) and _band_of(page).isAncestorOf(page.widgets.get("_nw_metric_cb"))
    assert settings.isVisibleTo(inspector)
    # The row says what the page holds. Its "&" is doubled in the button's text, so it is drawn and marks no shortcut.
    assert summary_of(settings) == ("Subset, baseline & more", "")
    assert settings.text() == "Subset, baseline && more ›" and QKeySequence.mnemonic(settings.text()).isEmpty()
    qtbot.mouseClick(settings, Qt.LeftButton)
    assert svc.is_showing(page, data)
    assert inspector.title_label.text() == "Subset, baseline & more"
    assert inspector.title_label.textFormat() == Qt.PlainText and inspector.title_label.buddy() is None
    svc.close(page)
    assert not settings.isVisibleTo(_band_of(page))


def test_the_distribution_band_holds_metric_channel_timepoint_and_along_x(page, qtbot):  # noqa: F811
    """The user's list for Distribution, at one timepoint (Along x = wells), in that order; the Subset is not on it."""
    st = _loaded(qtbot, page)
    nwc.set_view(page, "distribution")
    page.widgets.get("_nw_axis_seg").setCurrentIndex(1)
    assert st.axis == "wells"
    band = _band_of(page)
    band.layout().activate()
    qtbot.wait(50)                                  # the Timepoint shown by the change is laid out on the next pass
    order = []
    for name in _DISTRIBUTION_BAND:
        widget = page.widgets.get(name)
        assert band.isAncestorOf(widget) and widget.isVisibleTo(band), name
        order.append(widget.mapTo(band, widget.rect().topLeft()).x())
    assert order == sorted(order), order
    assert not band.isAncestorOf(page.widgets.get("_nw_subset_cb"))


def test_the_bands_controls_are_on_the_band(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    nwc.set_view(page, "array")
    band = _band_of(page)
    for name in ("_nw_metric_cb", "_nw_channel_cb", "_nw_well_cb", "_nw_tp_cb", "_nw_axis_seg"):
        assert band.isAncestorOf(page.widgets.get(name)), name


def test_resolve_is_on_the_qc_band_and_nowhere_else(page, qtbot):  # noqa: F811
    """*Resolve* is the QC view's one action, so it stays on the band, one press away, while the walk's settings are
    on the Display page (the user's decision in #1375); it is offered on QC only."""
    _loaded(qtbot, page)
    nwc.set_view(page, "qc")
    panel = page.widgets.get("_nw_display_panel")
    band = _band_of(page).parentWidget()
    while type(band).__name__ != "ControlBand":
        band = band.parentWidget()
    resolve = page.widgets.get("_nw_queue_btn")
    # An action spec on the band sits in the band's action zone, beside its scope zone.
    assert any(w is resolve or w.isAncestorOf(resolve) for w in band.actions()) and not panel.isAncestorOf(resolve)
    assert resolve.isVisibleTo(page.widgets.get("_nw_metric_cb").window())
    nwc.set_view(page, "distribution")
    assert not is_offered(page, resolve)


# ── a control pressed in its new place does what it did on the band ──────────
def test_along_x_on_the_band_and_the_moving_average_and_cohort_on_the_data_page_work(page, qtbot):  # noqa: F811
    st = _loaded(qtbot, page)
    nwc.set_view(page, "distribution")
    inspector = _open_data(page)
    seg, spin = page.widgets.get("_nw_axis_seg"), page.widgets.get("_nw_moving_spin")
    assert _band_of(page).isAncestorOf(seg) and inspector.isAncestorOf(spin)
    seg.setCurrentIndex(1)
    assert st.axis == "wells"
    seg.setCurrentIndex(0)
    spin.setValue(3)
    assert st.moving == 3
    page.widgets.get("_nw_cohort_box").setChecked(True)
    assert st.cohort is True


def test_the_baseline_and_responding_threshold_are_set_on_the_data_page(page, qtbot):  # noqa: F811
    st = _loaded(qtbot, page)
    nwc.set_view(page, "distribution")
    _open_data(page)
    baseline = page.widgets.get("_nw_baseline_cb")
    baseline.setCurrentIndex(1)
    assert st.baseline == baseline.currentData() == "first_measurable"
    edit = page.widgets.get("_nw_responding_edit")
    edit.setText("1.5")
    edit.editingFinished.emit()
    column = nwc.drawn_metric_column(page)
    assert st.thresholds[column] == 1.5


def test_exclude_on_the_data_page_and_the_array_controls_on_the_display_page_work(page, qtbot):  # noqa: F811
    st = _loaded(qtbot, page)
    nwc.set_view(page, "array")
    _open_data(page)
    well = page.widgets.get("_nw_well_cb").currentData()
    page.widgets.get("_nw_exclude_well_btn").click()
    assert st.excluded_wells == [well]
    assert page.widgets.get("_nw_excluded_wells_btn").isVisibleTo(page.widgets.get("_nw_data_panel"))
    _open_display(page, qtbot)
    positions = page.widgets.get("_nw_positions_seg")
    positions.setCurrentIndex(1)
    assert st.layers.positions == "lattice"
    open_layer(page, "_nw_layer_addresses").setChecked(True)
    assert st.layers.addresses is True


def test_the_layers_row_opens_its_page_from_the_display_page(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    nwc.set_view(page, "array")
    _open_display(page, qtbot)
    layers = page.widgets.get("_nw_layers_btn")
    qtbot.mouseClick(layers, Qt.LeftButton)
    # Read without opening anything (``open_layer`` would press the row itself if the click had not): the page on
    # show holds the layer's box, which sits in the page's check list.
    box = page.widgets.get("_nw_layer_nanowells")
    shown = svc.inspector(page).currentWidget()
    assert svc.is_open(page) and shown is not None and shown.isAncestorOf(box), "pressing Layers did not show its page"


def test_the_subset_list_and_its_conditions_row_are_on_the_data_page_and_open_the_editor(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    nwc.set_view(page, "distribution")
    _open_data(page)
    data = page.widgets.get("_nw_data_panel")
    edit, start = page.widgets.get("_nw_subset_edit_btn"), page.widgets.get("_nw_subset_cb")
    assert data.isAncestorOf(edit) and data.isAncestorOf(start)
    qtbot.mouseClick(edit, Qt.LeftButton)
    assert svc.is_showing(page, page.widgets.get("_nw_subset_editor").parentWidget())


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
