"""A band's panel buttons, pressed for real, show their panels in the inspector.

Every page that used to drop a popover from its band is built here through the
registry's own builder, and the **real button is clicked**. Three things are
asserted at the boundary each time (CLAUDE.md §7.4 #1, §7.6 #1): the inspector
is open on that panel; a control inside the panel, when changed, reaches the
state the plot is drawn from; and no more than one surface is open.

Asserting only that the button is offered is the mistake §7.6 documents, so the
file's first test fails on a page whose buttons press nothing.
"""

from __future__ import annotations

from tests._summary_text import as_read

import pytest
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QToolButton

from review.core import inspector_panels as panels
from review.core import inspector_service as svc
from tests import _surface_checks as surf
from tests._minimal_shell import build_page

#: page -> the titles of the panel buttons its band shows, with the tab each belongs to. A page's display options
#: are no button of the band: they are the top of its Appearance tab, opened by the band's tab group
#: (``band_fixed_actions``), which the tests below press.
#: The error band's statistic and replicate unit are the Data tab's
#: Statistics row (``review/core/statistics_panel.py``), so a page whose
#: Display held only those has no Display panel of its own.
PANELS = {
    "Bar Plots": [("Fold change", "data", False), ("Statistics", "data", False)],
    "Line Graphs": [("Fold change", "data", False), ("Statistics", "data", False)],
    "Response Curves": [("Curves", "data", False), ("Fit", "data", False), ("Fold change", "data", False),
                        ("Statistics", "data", False)],
    "Heat Map": [("Layout", "data", False), ("Statistics", "data", False)],
    "Distribution": [("Replicates", "data", False)],
    "Multivariate": [("Features", "data", False)],
    "Spatial": [],
    "smFISH": [],
}


def _buttons(ctx, window) -> list[QToolButton]:
    """The panel buttons on screen, in the order the row holds them."""
    found = [b for b in window.findChildren(QToolButton)
             if panels.panel_of(b) is not None and b.isVisibleTo(window)]
    # Row by row, then left to right: with a wider font (DejaVu Sans on the CI
    # runner) the band wraps, and x alone then put a second-row button first.
    def at(b):
        p = b.mapTo(window, b.rect().topLeft())
        return (p.y(), p.x())
    return sorted(found, key=at)


@pytest.mark.parametrize("name", sorted(PANELS))
def test_each_panel_button_opens_its_panel_in_the_inspector(name, qtbot, mini_dataset):
    ctx, window, _frame, _bands = build_page(qtbot, name, mini_dataset)
    buttons = _buttons(ctx, window)
    # Which panels, on which tab — not their order on screen, which depends on
    # how the band wraps at the runner's font (DejaVu Sans on CI).
    assert sorted((panels.panel_of(b).title, panels.panel_of(b).tab, panels.panel_of(b).root)
                  for b in buttons) == sorted(PANELS[name])
    insp = svc.inspector(ctx)
    for b in buttons:
        panel = panels.panel_of(b)
        svc.close(ctx)                      # each press starts from a closed inspector
        b.click()
        QApplication.processEvents()
        assert svc.is_open(ctx), f"{name}: pressing {panel.title!r} opened nothing"
        assert insp.currentTab() == panel.tab
        shown = insp.tabWidget(panel.tab) if panel.root else insp.currentWidget()
        assert shown is panel.content, f"{name}: the inspector is not on {panel.title!r}"
        assert panel.content.isVisibleTo(window)
        assert surf.depth(window) <= 1, surf.describe(surf.open_transients(window))
        # Pressing the same button again leaves: a row's page is popped, and a
        # tab's own button closes the inspector.
        b.click()
        QApplication.processEvents()
        if panel.root:
            assert not svc.is_open(ctx)
        assert insp.currentWidget() is not panel.content or not svc.is_open(ctx)
        assert panel.root or not insp.holds(panel.content)
    svc.close(ctx)
    assert not any(insp.holds(panels.panel_of(b).content) for b in buttons)


def test_a_row_reads_its_value_and_ends_in_a_chevron(qtbot, mini_dataset):
    ctx, window, _frame, _bands = build_page(qtbot, "Multivariate", mini_dataset)
    (features,) = [b for b in _buttons(ctx, window) if panels.panel_of(b).title == "Features"]
    assert features.text().endswith("›") and "▾" not in features.text()
    assert features.menu() is None


def test_multivariate_features_is_the_one_multi_select_and_a_tick_reaches_the_matrix(qtbot, mini_dataset):
    """The Features page is ``widgets.multi_select.MultiSelect`` — families as
    captions, a tick per column — not a list of its own. A tick reaches
    ``feature_cols`` (the columns the matrix is built from) and the row's
    count; All is one change."""
    from widgets.multi_select import MultiSelect

    ctx, window, _frame, _bands = build_page(qtbot, "Multivariate", mini_dataset)
    (features,) = [b for b in _buttons(ctx, window) if panels.panel_of(b).title == "Features"]
    st = ctx.state.feature_slice("multivariate")
    features.click()
    from tests._fold_change_page import spec_widget

    picker = spec_widget(svc.inspector(ctx).currentWidget(), "features")     # a spec, built when the row opens
    assert isinstance(picker, MultiSelect) and svc.inspector(ctx).isAncestorOf(picker)
    assert picker.headings(), "the columns are not captioned by family"
    boxes, keys = picker.boxes(), picker.keys()
    assert len(boxes) >= 3
    # A saved choice is shown ticked when the page is filled — the second column, so "none" and "the first" differ.
    st.feature_cols = [keys[1]]
    from review.features.multivariate import controller as mvc

    mvc.mv_refresh_inputs(ctx)
    boxes, keys = picker.boxes(), picker.keys()
    assert [b.isChecked() for b in boxes] == [i == 1 for i in range(len(boxes))]
    before = list(st.feature_cols)
    target = next(i for i, k in enumerate(keys) if k not in before)
    boxes[target].setChecked(True)
    assert st.feature_cols == [k for k in keys if k in before or k == keys[target]]
    assert as_read(features) == f"Features: {len(st.feature_cols)} of {len(keys)} ›"
    picker.none_button.click()
    assert st.feature_cols == [] and as_read(features) == "Features: None ›"
    picker.all_button.click()
    assert st.feature_cols == keys and as_read(features) == "Features: All ›"


# ── a control inside the page reaches the state the plot is drawn from ────────

def _appearance(bands):
    """The band's tab group's Appearance segment: what opens the page's display options and its figure's style."""
    from review.core.band_fixed_actions import group_of
    return group_of(bands[0]).segment("appearance")


def test_bar_display_s_grouping_toggle_inside_the_inspector_changes_the_bar_state(qtbot, mini_dataset):
    """The page's own display control, pressed where the user now finds it: the top of the Appearance tab."""
    ctx, window, _frame, bands = build_page(qtbot, "Bar Plots", mini_dataset)
    _appearance(bands).click()
    QApplication.processEvents()
    insp = svc.inspector(ctx)
    grouping = ctx.widgets.get("_bar_group_mode_btn")
    assert insp.isAncestorOf(grouping) and grouping.isVisibleTo(window)
    # A choice of two, so a segmented control (design language, #1375): choosing the other segment changes the state.
    before = ctx.state.plot.bar_group_mode or "well"
    other = "timepoint" if before == "well" else "well"
    grouping.setCurrentByData(other)
    QApplication.processEvents()
    assert ctx.state.plot.bar_group_mode == other
    assert surf.depth(window) == 0, "the desk inspector is a column, not a surface over the page"


def test_line_fold_change_inside_the_inspector_writes_the_shared_fold_change_state(qtbot, mini_dataset):
    """Fold change is a Data page; choosing a baseline in it reaches
    ``state.plot.fc_vs_t0_on`` exactly as the popover's combo did — and the
    row behind it then reads the choice."""
    from review.core.fold_change_controls_view import _EARLIEST_LABEL
    ctx, window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    fold = next(b for b in _buttons(ctx, window) if panels.panel_of(b).title == "Fold change")
    fold.click()
    QApplication.processEvents()
    content = panels.panel_of(fold).content
    baseline = next(c for c in content.findChildren(QComboBox) if c.property("specId") == "fc_baseline")
    assert baseline.isVisibleTo(window), "the Fold change page does not show its baseline control"
    assert ctx.state.plot.fc_vs_t0_on is False
    baseline.setCurrentIndex(baseline.findText(_EARLIEST_LABEL))
    QApplication.processEvents()
    assert ctx.state.plot.fc_vs_t0_on is True
    assert svc.inspector(ctx).currentWidget() is content, "changing a control left the page"


def test_a_page_change_gives_the_appearance_page_back(qtbot, mini_dataset, monkeypatch):
    ctx, _window, _frame, bands = build_page(qtbot, "Heat Map", mini_dataset)
    _appearance(bands).click()
    insp = svc.inspector(ctx)
    page = insp.tabWidget("appearance")
    assert page is not None and insp.holds(page)
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Bar Plots")
    # Another page is on screen: the page goes, not only its band — the open inspector holds the band as its Data tab
    # and has hidden it already (``desk_data_band``), so a hidden band alone still reads as the page on screen's.
    bands[0].parentWidget().hide()
    svc.sync(ctx)
    assert not insp.holds(page)


# ── Appearance: the page's display options and its figure's style, one page ─

def test_appearance_is_one_page_of_the_display_options_and_the_style_and_the_lit_segment_closes_it(
        qtbot, mini_dataset):
    """Wrong implementations: two pages (the display options on one tab, the style on another), the display options
    missing from the style panel, a segment that does not light, or a lit segment that does not close."""
    from review.core.band_fixed_actions import group_of
    from review.features.export.properties_view import ExportStyleSidebar
    ctx, window, _frame, bands = build_page(qtbot, "Bar Plots", mini_dataset)
    appearance = _appearance(bands)
    appearance.click()
    QApplication.processEvents()
    insp = svc.inspector(ctx)
    panel = insp.tabWidget("appearance")
    assert svc.is_open(ctx) and insp.currentTab() == "appearance"
    assert [k for k, _t in insp.tabs()] == ["data", "appearance", "detail"]
    assert isinstance(panel, ExportStyleSidebar) and panel.isVisibleTo(window)
    assert panel.isAncestorOf(ctx.widgets.get("_bar_group_mode_btn")), "the display options are not on the page"
    assert panel.width() <= insp.width(), "the panel is wider than the inspector that shows it"
    assert group_of(bands[0]).current() == "appearance"
    assert surf.depth(window) == 0
    appearance.click()
    QApplication.processEvents()
    assert not svc.is_open(ctx) and group_of(bands[0]).current() is None
    assert not insp.holds(panel) and panel.isHidden()


def test_a_style_control_changed_on_its_page_restyles_the_figure(qtbot, mini_dataset):
    """Appearance › Grid › Show grid, pressed through the real rows: the assertion
    is on the figure's own grid lines, not on the switch."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from widgets.collapsible_section import CollapsibleSection
    from widgets.toggle_switch import ToggleSwitch
    ctx, window, _frame, bands = build_page(qtbot, "Bar Plots", mini_dataset)
    fig = ctx.widgets.get("_bar_fig")

    def grid_on() -> bool:
        return any(line.get_visible() for ax in fig.axes for line in ax.get_xgridlines() + ax.get_ygridlines())

    _appearance(bands).click()
    QApplication.processEvents()
    insp = svc.inspector(ctx)
    panel = insp.tabWidget("appearance")
    grid = next(sec for sec in panel.findChildren(CollapsibleSection) if sec.titleText() == "Grid")
    assert grid.isVisibleTo(window) and not grid.body().isVisibleTo(window)
    QTest.mouseClick(grid._header, Qt.LeftButton, pos=QPoint(8, 8))
    QApplication.processEvents()
    assert insp.currentWidget() is grid.body() and insp.depth() == 1
    assert insp.title_label.text() == "Grid" and insp.crumb_label.text() == "Appearance"
    switch = next(t for t in grid.body().findChildren(ToggleSwitch) if t.text() == "Show grid")
    assert switch.isVisibleTo(window)
    before = grid_on()
    switch.setChecked(not switch.isChecked())
    QApplication.processEvents()
    assert grid_on() is (not before), "the figure did not restyle while the Grid page was open"
    insp.back_button.click()
    assert insp.currentWidget() is panel and grid.body().isHidden()
    svc.close(ctx)


# ── picking several: one page, applied as a box is ticked ─────────────────────

def test_bar_timepoints_is_a_multi_select_page_and_a_tick_reaches_the_bar_state(qtbot, mini_dataset):
    """The Timepoints button, pressed for real: a page of the inspector, not
    a menu of checkboxes — and unticking a box changes
    ``state.bar.tp_selections`` at once, with the button reading the count."""
    from widgets.multi_select import MultiSelect
    ctx, window, _frame, _bands = build_page(qtbot, "Bar Plots", mini_dataset)
    button = ctx.widgets.get("_bar_tp_button")
    # Seeded out of numeric order, so "sorted as numbers" and "as given" differ.
    ctx.state.bar.tp_selections.clear()
    ctx.state.bar.tp_selections.update({"24": True, "0": True, "6": True})
    sels = ctx.state.bar.tp_selections
    button.click()
    QApplication.processEvents()
    insp = svc.inspector(ctx)
    picker = insp.currentWidget()
    assert isinstance(picker, MultiSelect) and picker.isVisibleTo(window)
    assert insp.title_label.text() == "Timepoints"
    assert surf.depth(window) == 0, "a menu or popup opened as well: " + surf.describe(surf.open_transients(window))
    order = sorted(sels, key=float)
    assert picker.keys() == order and picker.checked() == order
    picker.boxes()[0].click()
    QApplication.processEvents()
    assert sels[order[0]] is False and all(sels[tp] for tp in order[1:])
    picker.none_button.click()
    assert not any(sels.values())
    button.click()                                     # the button is a toggle
    QApplication.processEvents()
    assert not insp.holds(picker), "a second press on the button did not leave the page"


# ── Per-sample control: a row you can see, opening a full-height page ─────────

def test_per_sample_control_is_a_row_of_fold_change_and_opens_a_page_over_it(qtbot, mini_dataset):
    """The four-level chain — a popover, its Control combo, the dialog one
    combo entry opened, a menu inside the dialog — is two pages of one
    inspector. Pressed for real: the Fold change button, then the row."""
    from PySide6.QtWidgets import QDialog, QPushButton
    ctx, window, _frame, _bands = build_page(qtbot, "Bar Plots", mini_dataset)
    # The shell wires the bar tab's drag order; the minimal one does not, and
    # the editor lists the plotted members in that order.
    ctx.state.selection.selected_wells = {"A01", "A02"}
    ctx.runtime.barplot.current_keys = lambda: ["A01", "A02"]
    fold = next(b for b in _buttons(ctx, window) if panels.panel_of(b).title == "Fold change")
    fold.click()
    QApplication.processEvents()
    insp = svc.inspector(ctx)
    row = panels.panel_of(fold).content.findChild(QPushButton, "FoldChangePairsRow")
    assert row is not None and row.isVisibleTo(window), "the row is not on the Fold change page"
    sizes: list[str] = []
    insp.sizeWanted.connect(sizes.append)
    row.click()
    QApplication.processEvents()
    editor = ctx.widgets.get("_fc_pairing_window_bar")
    assert ctx.state.plot.fc_control_mode == "per_member"
    assert insp.currentWidget() is editor and editor.isVisibleTo(window)
    assert insp.title_label.text() == "Per-sample control"
    assert insp.crumb_label.text() == "Data › Fold change"
    assert sizes and sizes[-1] == "full", "the editor did not ask for the inspector's full height"
    assert not isinstance(editor, QDialog) and not editor.isWindow()
    assert surf.depth(window) == 0, surf.describe(surf.open_transients(window))
    insp.back_button.click()
    assert insp.currentWidget() is panels.panel_of(fold).content, "Back did not return to Fold change"
    svc.close(ctx)
    assert editor.isHidden() and editor.parentWidget() is window


def test_smfish_display_holds_the_frame_s_drawing_controls_and_the_overlay_switch_reaches_the_state(qtbot, mini_dataset):
    """smFISH's band keeps what is shown on one row; the LUT range, the overlays and the frame's CDF are on its
    Appearance page (ARCHITECTURE.md §8, *The page skeleton*, #1375). Pressed where the user now finds them."""
    ctx, window, _frame, bands = build_page(qtbot, "smFISH", mini_dataset)
    _appearance(bands).click()
    QApplication.processEvents()
    insp = svc.inspector(ctx)
    display = ctx.widgets.get("_smfish_display_btn")
    for name in ("_smfish_lut_min_edit", "_smfish_lut_max_edit", "_smfish_overlay_btn"):
        widget = ctx.widgets.get(name)
        assert insp.isAncestorOf(widget) and widget.isVisibleTo(window), f"{name} is not on the Display page"
    cdf = [w for w in panels.panel_of(display).content.findChildren(QAbstractButton) if w.text() == "This frame CDF"]
    assert len(cdf) == 1 and cdf[0].isVisibleTo(window), "This frame CDF is not on the Display page"
    switch = ctx.widgets.get("_smfish_overlay_btn")
    before = bool(ctx.state.smfish.show_overlays)
    switch.click()
    QApplication.processEvents()
    assert bool(ctx.state.smfish.show_overlays) is (not before)


@pytest.mark.parametrize("name, moved", [("Spatial", "_sp_recompute_btn")])
def test_a_map_page_s_display_page_holds_what_left_its_band(qtbot, mini_dataset, name, moved):
    """Spatial's Recompute left the band for the Display page (the user's decision, #1375); pressed
    where the user now finds it."""
    ctx, window, _frame, bands = build_page(qtbot, name, mini_dataset)
    _appearance(bands).click()
    QApplication.processEvents()
    widget = ctx.widgets.get(moved)
    assert svc.inspector(ctx).isAncestorOf(widget) and widget.isVisibleTo(window), f"{moved} is not on Appearance"
    _appearance(bands).click()
    QApplication.processEvents()
    assert not svc.is_open(ctx)


def test_an_ampersand_in_a_panel_s_title_is_drawn_as_written(qtbot):
    """A button reads a lone "&" as the mark of its shortcut letter: "Color & split" was drawn "Colour _split", the
    ampersand dropped and the space under it underlined. The button doubles it, and a phone form's label, a QLabel,
    reads it back single."""
    from PySide6.QtWidgets import QWidget

    from review.core import inspector_panels as panels
    from widgets.control_band import ControlBand

    host = QWidget()
    qtbot.addWidget(host)
    band = ControlBand(host)
    button, _content, _layout = panels.make_popover_button("Color & split", band, tab="data")
    band.add_action(button)
    assert button.text() == "Color && split ›"
    band.setForm(True)
    from PySide6.QtWidgets import QLabel

    assert "Color & split" in [label.text() for label in band.findChildren(QLabel)]


def test_multivariate_s_standardize_is_on_its_features_page(qtbot, mini_dataset):
    """Standardize changes the numbers the matrix is built from, so it is a Data choice on the Features page beside
    the columns it standardizes (#1375), not a Display option; pressed there, it reaches the state."""
    ctx, window, _frame, _bands = build_page(qtbot, "Multivariate", mini_dataset)
    from review.features.multivariate import state as mv_state

    bar = ctx.widgets.get("_mv_mode_bar")                                      # Correlation does not standardize
    bar.setCurrentIndex(next(i for i in range(bar.count()) if bar.tabData(i) == mv_state.MODE_DIMRED))
    QApplication.processEvents()
    (features,) = [b for b in _buttons(ctx, window) if panels.panel_of(b).title == "Features"]
    features.click()
    QApplication.processEvents()
    std = ctx.widgets.get("_mv_standardize_cb")
    insp = svc.inspector(ctx)
    assert insp.isAncestorOf(std) and std.isVisibleTo(window) and insp.currentTab() == "data"
    assert std.isEnabled(), "premise: the chosen mode offers Standardize"
    before = bool(ctx.state.feature_slice("multivariate").standardize)
    std.click()
    QApplication.processEvents()
    assert bool(ctx.state.feature_slice("multivariate").standardize) is (not before)
    svc.close(ctx)


def test_multivariate_s_modes_are_its_tabs(qtbot, mini_dataset):
    """The four modes are views of the page, so they are tabs, not a segmented control on the band, and the mode is
    written by a tab (#1385 review row F11a, the user's choice; "Dim. Reduction" now reads in sentence case)."""
    from review.features.multivariate import state as mv_state
    from widgets.segmented_control import SegmentedControl

    ctx, window, _frame, bands = build_page(qtbot, "Multivariate", mini_dataset)
    bar = ctx.widgets.get("_mv_mode_bar")
    assert [bar.tabText(i) for i in range(bar.count())] == ["Correlation", "Dimension reduction", "Clustering",
                                                           "Faceting"]
    assert not any(isinstance(w, SegmentedControl) and w.count() == 4
                   for band in bands for w in band.findChildren(SegmentedControl)), "the modes are still on the band"
    bar.setCurrentIndex(2)
    assert ctx.state.feature_slice("multivariate").mode == mv_state.MODE_CLUSTERING
    ctx.state.feature_slice("multivariate").mode = mv_state.MODE_FACET
    from review.features.multivariate.controller import refresh_controls
    refresh_controls(ctx)                                   # a restore writes the state, then re-reads the controls
    assert bar.tabData(bar.currentIndex()) == mv_state.MODE_FACET
