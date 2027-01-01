"""Every row of the Data tab reads its value, *off* included: **Color & split** and **Fold change** never read a bare ›.

Each value is read off the button the page's real builder made. Bar Plots, Line Graphs and Response Curves are built in
one window over one state, so a change made through one tab's control is read back on the other two tabs' rows.
"""

from __future__ import annotations

import weakref
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QToolButton, QWidget

from tests import _layout_checks as lc
from tests._fold_change_page import spec_widget
from tests._minimal_shell import build_page, load_dataset
from tests._summary_text import as_read
from tests.fixtures.mini_dataset import build_mini_dataset
from tests.test_nanowell_page_variables import _vset
from ui import theme

PAGES = ("Bar Plots", "Line Graphs", "Response Curves")


@pytest.fixture(autouse=True)
def _scopes_of_its_own(monkeypatch):
    """The fold-change scopes a test registers are dropped after it."""
    from review.core import fold_change_scopes

    monkeypatch.setattr(fold_change_scopes, "_REGISTERED_SCOPES", {})


def _three_pages(qtbot, tmp_path):
    """``(ctx, rows)``: the three tabs of one window, and each tab's *Fold change* row, as its own builder made it."""
    ctx, _window, frame, _bands = build_page(qtbot, PAGES[0], build_mini_dataset(tmp_path / "mini"))
    rows = {PAGES[0]: _row(ctx, "Fold change", ())}
    for name in PAGES[1:]:
        other = QWidget(frame.parentWidget())
        frame.parentWidget().layout().addWidget(other)
        ctx.features.get(name).build(ctx, other)
        rows[name] = _row(ctx, "Fold change", rows.values())
    from review.core.scope_registry import register_default_scopes
    from review.features.barplot.controller import ordered_bar_keys

    register_default_scopes(features=ctx.features)      # the tabs a change is synced to, as ``bus_wiring`` registers them
    ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)    # as the app's window installs it
    QApplication.processEvents()
    return ctx, rows


def _row(ctx, title, taken):
    """The one row titled *title* that is not among *taken*."""
    from review.core import inspector_panels

    (found,) = [b for b in ctx.window.findChildren(QToolButton)
                if (p := inspector_panels.panel_of(b)) is not None and p.title == title and b not in taken]
    return found


def _pick(ctx, row, spec_id, value_text):
    """Open *row*'s page and choose *value_text* in the control *spec_id*, as a user does. The page is left open: leaving
    it re-reads every row, which would hide a row that the change itself did not reach."""
    from review.core import inspector_panels, inspector_service

    inspector_service.pop(ctx)
    assert inspector_panels.press(row)
    combo = spec_widget(inspector_service.inspector(ctx).currentWidget(), spec_id)
    assert isinstance(combo, QComboBox)
    if combo.findText(value_text) < 0:
        combo.showPopup()           # the lists are read again as they open
        combo.hidePopup()
    index = combo.findText(value_text)
    assert index >= 0, [combo.itemText(i) for i in range(combo.count())]
    combo.setCurrentIndex(index)


def _read(rows):
    return {name: as_read(row) for name, row in rows.items()}


def _all(value):
    return {name: f"Fold change: {value} ›" for name in PAGES}


def test_each_fold_change_value_reaches_the_rows_of_all_three_tabs(qtbot, tmp_path):
    from domain.selections_format import make_selection

    ctx, rows = _three_pages(qtbot, tmp_path)
    ctx.state.selection.selections = [make_selection(name="DMSO", wells=["A01"]),
                                      make_selection(name="Untreated vehicle control", wells=["A02"])]
    bar, line, response = (rows[name] for name in PAGES)

    assert _read(rows) == _all("Off")
    _pick(ctx, line, "fc_control", "DMSO")
    assert _read(rows) == _all("vs DMSO")
    _pick(ctx, response, "fc_baseline", "24 h")
    assert _read(rows) == _all("vs DMSO, 24 h")
    _pick(ctx, bar, "fc_control", "No control")
    assert _read(rows) == _all("vs 24 h")
    _pick(ctx, line, "fc_control", "Untreated vehicle control")
    assert _read(rows) == _all("vs Untre…, 24 h")          # cut shorter beside a baseline
    _pick(ctx, bar, "fc_baseline", "earliest (each member's first tp)")
    assert _read(rows) == _all("vs Untre…, earliest")
    _pick(ctx, response, "fc_baseline", "No baseline")
    assert _read(rows) == _all("vs Untreated vehic…")
    _pick(ctx, response, "fc_control", "No control")
    assert _read(rows) == _all("Off")


def test_per_sample_mode_names_the_baseline_beside_it(qtbot, tmp_path, monkeypatch):
    from review.core import fold_change_controls_view as view

    monkeypatch.setattr(view, "open_per_sample_editor", lambda ctx, scope: None)
    ctx, rows = _three_pages(qtbot, tmp_path)
    bar, line, _response = (rows[name] for name in PAGES)
    _pick(ctx, bar, "fc_control", "Per-sample control…")
    assert _read(rows) == _all("Per sample")
    _pick(ctx, line, "fc_baseline", "24 h")
    assert _read(rows) == _all("Per sample, 24 h")
    _pick(ctx, line, "fc_baseline", "earliest (each member's first tp)")
    assert _read(rows) == _all("Per sample, earliest")
    view.set_fold_change_state(ctx, vs_control_on=False, clear_control=True, control_mode="single")
    assert _read(rows) == _all("vs earliest")


def _bars(ctx):
    """What the Bar tab draws at 48 h, by member: the numbers the row's words are held to."""
    from review.features.barplot.collect import collect_bar_items

    return {item.key: item.mean for item in collect_bar_items(ctx, 48.0)[1]}


def test_the_row_names_the_baseline_the_numbers_use(qtbot, tmp_path):
    """A stored timepoint the dataset does not list: the calculation takes each member's earliest point, and the row
    and the page's own list say *earliest*, not the timepoint nothing was divided by."""
    from review.core import inspector_panels, inspector_service
    from review.core import view_state_controller as view_state

    ctx, rows = _three_pages(qtbot, tmp_path)
    ctx.state.selection.selected_wells = {"A01", "A02"}
    ctx.runtime.barplot.well_display_label = str        # as the app's window installs it

    def restored(tp):
        view_state.restore(ctx, {"fold_change": {"vs_t0_on": True, "baseline_tp": tp}})
        inspector_service.pop(ctx)
        assert inspector_panels.press(rows["Bar Plots"])
        combo = spec_widget(inspector_service.inspector(ctx).currentWidget(), "fc_baseline")
        return _bars(ctx), _read(rows), combo.currentText()

    earliest, at_24, unlisted = restored(""), restored("24"), restored("6")
    assert earliest[0].keys() == {"A01", "A02"} and at_24[0] != earliest[0]
    assert earliest[1:] == (_all("vs earliest"), "earliest (each member's first tp)")
    assert at_24[1:] == (_all("vs 24 h"), "24 h")
    assert ctx.state.plot.fc_baseline_tp == "6"
    assert unlisted == earliest
    assert restored("24.0") == at_24            # the same hour, written another way


def test_a_baseline_that_is_no_whole_hour_reads_whole(qtbot, tmp_path):
    from review.core import fold_change_controls_view as view

    ctx, rows = _three_pages(qtbot, tmp_path)
    ctx.state.dataset.measured_timepoints_cache = [0.0, 24.0, 128.5]
    view.set_fold_change_state(ctx, vs_t0_on=True, baseline_tp="128.5")
    assert _read(rows) == _all("vs 128.5 h")


def test_the_rows_follow_a_saved_view_and_a_newly_loaded_dataset(qtbot, tmp_path):
    from review.domain.control_ref import ControlRef
    from review.core import view_state_controller as view_state

    ctx, rows = _three_pages(qtbot, tmp_path)
    view_state.restore(ctx, {"fold_change": {"vs_control_on": True, "control": ControlRef.for_well("A02").to_storage()}})
    assert _read(rows) == _all("vs A02")

    # Loading another plate turns the setting off without going through the panels' sync.
    ctx.state.plot.reset_for_new_dataset()
    load_dataset(ctx, build_mini_dataset(tmp_path / "other"))
    assert as_read(rows["Bar Plots"]) == as_read(rows["Line Graphs"]) == "Fold change: vs A02 ›"
    ctx.bus.dataset_loaded.emit(ctx.state.dataset)
    assert _read(rows) == _all("Off")


def test_an_axis_turned_off_or_left_without_a_control_names_none(qtbot, tmp_path):
    """An agent turns the control off without clearing it (``features/agent/_settings_extra``); and an axis left on with
    no control stored has no name to give."""
    from review.core import fold_change_controls_view as view
    from review.domain.control_ref import ControlRef

    ctx, rows = _three_pages(qtbot, tmp_path)
    view.set_fold_change_state(ctx, vs_control_on=True, control=ControlRef.for_well("A02"))
    view.set_fold_change_state(ctx, vs_control_on=False)
    assert ctx.state.plot.fc_control == ControlRef.for_well("A02")
    assert _read(rows) == _all("Off")
    view.set_fold_change_state(ctx, vs_control_on=True, clear_control=True, vs_t0_on=True, baseline_tp="24")
    assert _read(rows) == _all("vs 24 h")


def _group_edits(ctx):
    """Give the shell what a group edit runs through: the app's own ``rebuild_all``, over a window with no plot shown."""
    from review.core.selection_controller import rebuild_all

    win = ctx.window
    win._invalidate_stats_cache = win._groups_centre_refresh = win._refresh_sidebar_map = lambda: None
    win._is_tab_visible = lambda _name: False
    object.__setattr__(ctx, "coordinator", SimpleNamespace(rebuild_all=lambda: rebuild_all(ctx)))
    object.__setattr__(ctx, "persistence", SimpleNamespace(schedule_save=lambda _domain: None))


def _another_window_s_row(qtbot):
    """A panel row of a second window, counting on ``reads`` how often its value is read."""
    from review.core import inspector_panels

    window = QWidget()
    qtbot.addWidget(window)
    counted = SimpleNamespace(reads=0, window=window)

    def value():
        counted.reads += 1
        return ""

    counted.row = inspector_panels.make_spec_panel(
        "Fold change", window, lambda _panel, _layout: None, ctx=SimpleNamespace(window=window), tab="data",
        summary=value)
    return counted


def test_renaming_hiding_and_deleting_the_control_reach_the_rows_without_a_page_change(qtbot, tmp_path):
    from domain.selections_format import make_selection
    from review.core.selection_controller import sel_delete, sel_rename, sel_set_hidden

    ctx, rows = _three_pages(qtbot, tmp_path)
    _group_edits(ctx)
    group = make_selection(name="DMSO", wells=["A01"])
    ctx.state.selection.selections = [group]
    _pick(ctx, rows["Line Graphs"], "fc_control", "DMSO")

    sel_rename(ctx, group["id"], "Vehicle")
    assert _read(rows) == _all("vs Vehicle")
    sel_set_hidden(ctx, group["id"], True)          # off the list of choices, still what the figure divides by
    assert _read(rows) == _all("vs Vehicle")
    other = _another_window_s_row(qtbot)
    sel_delete(ctx, group["id"])
    assert other.reads == 1                         # as it was built: a group edit is this window's alone
    assert _read(rows) == _all("vs Vehic… (missing)")


def _in_the_inspector(qtbot, tmp_path, monkeypatch, width):
    """``shown(control, wells, baseline)``: what the Bar tab's row reads and whether it is drawn whole, as ``(value,
    whole)``, the Data tab opened afresh at *width* px with that setting. In the face the app registers at boot, which
    is narrower than the test machine's. The tab's row, its › included, is inside the inspector each time and as wide as
    it is with the setting off: a value that widens its own row would fit it by pushing the › off the edge."""
    from domain.selections_format import make_selection
    from review.core import fold_change_controls_view as view, inspector_service
    from review.domain.control_ref import ControlRef
    from startup.app_fonts import register_qt_fonts
    from widgets import list_row

    family, _mono = register_qt_fonts()
    assert family, "the bundled UI face did not register"
    monkeypatch.setattr(theme.Typography, "family", family)
    monkeypatch.setattr(inspector_service.InspectorHost, "_desk_width", lambda _self: width)
    ctx, rows = _three_pages(qtbot, tmp_path)
    ctx.window.setStyleSheet(theme.qss())
    _add_color_and_split(ctx)               # the Data tab's longest caption, so its column is the app's
    row = rows["Bar Plots"]

    def opened():
        inspector_service.close(ctx)
        assert inspector_service.open_tab(ctx, "data")
        qtbot.wait(100)
        inspector = inspector_service.inspector(ctx)
        assert 0 <= width - inspector.width() <= 2 and row.font().family() == family      # the dock's own edge
        assert row.mapTo(inspector, row.rect().topRight()).x() < inspector.width()
        return row.width()

    off = opened()

    def shown(control, wells, baseline):
        ctx.state.selection.selections = [make_selection(name=control, wells=wells)] if wells else []
        view.set_fold_change_state(ctx, vs_control_on=True, control=ControlRef.for_replicate_set(control),
                                   vs_t0_on=baseline is not None, baseline_tp=baseline or "")
        assert opened() == off
        value = list_row.painter_of(row).parts(row)[1]
        metrics = row.fontMetrics()
        room = row.width() - theme.Spacing.xs - metrics.horizontalAdvance(list_row.CHEVRON) - theme.Spacing.sm
        return value, metrics.elidedText(value, Qt.ElideRight, room) == value

    return shown


def test_what_the_row_of_the_narrowest_inspector_shows_whole(qtbot, tmp_path, monkeypatch):
    from review.core import inspector_service

    shown = _in_the_inspector(qtbot, tmp_path, monkeypatch, inspector_service.MIN_WIDTH)
    assert shown("Untreated vehicle control", ["A02"], "") == ("vs Untre…, earliest", True)
    assert shown("DMSO 10 µM", ["A02"], "") == ("vs DMSO…, earliest", True)
    assert shown("Untreated vehicle control", ["A02"], None) == ("vs Untreated vehic…", True)
    assert shown("Vehicle control, plate 2", [], None) == ("vs Vehic… (missing)", True)
    # The one two-part value too long for it, cut rather than let widen the page.
    assert shown("Vehicle control, plate 2", [], "") == ("vs Vehic… (missing), earliest", False)


def test_a_missing_control_beside_a_baseline_is_whole_at_the_inspector_s_own_width(qtbot, tmp_path, monkeypatch):
    shown = _in_the_inspector(qtbot, tmp_path, monkeypatch, theme.Metrics.dock_w)
    assert shown("Vehicle control, plate 2", [], "") == ("vs Vehic… (missing), earliest", True)


def test_reset_view_leaves_no_row_showing_a_setting_it_turned_off(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from review.core import group_by_controller
    from review.core.reset_scopes_view import prompt_reset_view

    ctx, window, _band, row = _decorated_page(qtbot, tmp_path)
    ctx.state.selection.variables = _vset()
    group_by_controller.refresh_decoration_combos(ctx)
    name = ctx.state.selection.variables.variables[0].name
    _pick(ctx, row, "decor_split_by", name)
    assert as_read(row) == f"Color & split: none · {name} ›"

    object.__setattr__(ctx, "notify", SimpleNamespace(set_status=lambda _text: None))
    object.__setattr__(ctx, "persistence", SimpleNamespace(save=lambda *_a: None))
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.Yes)
    assert prompt_reset_view(ctx)
    assert ctx.state.plot.split_by_variable == ""
    assert as_read(row) == "Color & split: Off ›"


def test_the_bus_is_handed_no_hold_on_the_row(qtbot):
    """The row's button leads back to the context, which owns the bus, and Qt's hold on a connected function is one the
    collector cannot see: a slot holding the button would keep the whole window."""
    from review.core import fold_change_controls_view as view
    from review.core.plot_state import PlotState
    from review.core.widget_registry import WidgetRegistry

    slots: list = []
    parent = QWidget()
    qtbot.addWidget(parent)
    ctx = SimpleNamespace(window=parent, widgets=WidgetRegistry(parent, store={}),
                          state=SimpleNamespace(plot=PlotState()),
                          bus=SimpleNamespace(dataset_loaded=SimpleNamespace(connect=slots.append)))
    view.make_fold_change_panel(ctx, parent, scope="line")
    (slot,) = slots
    held = [cell.cell_contents for cell in slot.__closure__]
    assert any(isinstance(h, weakref.ReferenceType) for h in held)
    assert not any(isinstance(h, QToolButton) for h in held)


def _add_color_and_split(ctx):
    from review.core import decoration_specs
    from review.core.group_by_controller import decoration_summary
    from review.core.plotting_band import plotting_binder
    from review.core.ui_helpers import PLOTTING_BAND_KEY

    band = ctx.widgets.get(PLOTTING_BAND_KEY)
    row = decoration_specs.make_row(                     # as ``centre_view`` builds it
        ctx, band, plotting_binder(ctx), title="Color & split", note_name="_plotting_decorate_note",
        summary=lambda: decoration_summary(ctx), tooltip="")
    band.add_action(row)
    return band, row


def _decorated_page(qtbot, tmp_path):
    ctx, window, _frame, _bands = build_page(qtbot, "Bar Plots", build_mini_dataset(tmp_path / "mini"))
    return (ctx, window, *_add_color_and_split(ctx))


def test_color_and_split_says_no_variables_then_off_then_what_it_colors_by(qtbot, tmp_path):
    from review.core import group_by_controller
    from review.core import view_state_controller as view_state

    ctx, window, band, row = _decorated_page(qtbot, tmp_path)
    assert as_read(row) == "Color & split: No variables ›"

    ctx.state.selection.variables = _vset()
    group_by_controller.refresh_decoration_combos(ctx)
    assert as_read(row) == "Color & split: Off ›"
    name = ctx.state.selection.variables.variables[0].name

    _pick(ctx, row, "decor_colour_by", name)
    assert as_read(row) == f"Color & split: {name} · none ›"
    _pick(ctx, row, "decor_colour_by", "Plate colors")
    _pick(ctx, row, "decor_split_by", name)
    assert as_read(row) == f"Color & split: none · {name} ›"

    view_state.restore(ctx, {"colour_by_variable": "", "split_by_variable": ""})
    assert as_read(row) == "Color & split: Off ›"

    # The band above the plot, the inspector closed, shows the same value, under its caption, and it fits.
    from review.core import inspector_service

    inspector_service.close(ctx)
    QApplication.processEvents()
    assert row.isVisibleTo(window) and row.text() == "Off ›"
    assert row.width() >= row.sizeHint().width()
    assert lc.clipped_text(window) == []


def test_the_fold_change_row_on_the_band_shows_its_value_and_fits(qtbot, tmp_path):
    from domain.selections_format import make_selection
    from review.core import inspector_service

    ctx, rows = _three_pages(qtbot, tmp_path)
    ctx.state.selection.selections = [make_selection(name="Untreated vehicle control", wells=["A02"])]
    _pick(ctx, rows["Bar Plots"], "fc_control", "Untreated vehicle control")
    _pick(ctx, rows["Bar Plots"], "fc_baseline", "earliest (each member's first tp)")
    inspector_service.close(ctx)
    QApplication.processEvents()

    row = rows["Bar Plots"]
    assert row.isVisibleTo(ctx.window)
    assert row.text() == "vs Untre…, earliest ›"
    assert row.width() >= row.sizeHint().width()
    assert lc.clipped_text(ctx.window) == []
