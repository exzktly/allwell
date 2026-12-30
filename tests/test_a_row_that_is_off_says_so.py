"""Every row of the Data tab reads its value, *off* included: **Color & split** and **Fold change** never read a bare ›.

Each value is read off the button the page's real builder made. Bar Plots, Line Graphs and Response Curves are built in
one window over one state, so a change made through one tab's control is read back on the other two tabs' rows.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QToolButton, QWidget

from tests import _layout_checks as lc
from tests._fold_change_page import spec_widget
from tests._minimal_shell import build_page, load_dataset
from tests._summary_text import as_read
from tests.fixtures.mini_dataset import build_mini_dataset
from tests.test_nanowell_page_variables import _vset

PAGES = ("Bar Plots", "Line Graphs", "Response Curves")


@pytest.fixture(autouse=True)
def _scopes_of_its_own(monkeypatch):
    """The fold-change scopes a test registers are dropped after it."""
    from review.domain import fold_change_scopes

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
    assert _read(rows) == _all("vs Untreated vehic…, 24 h")
    _pick(ctx, bar, "fc_baseline", "earliest (each member's first tp)")
    assert _read(rows) == _all("vs Untreated vehic…, earliest (each…")
    _pick(ctx, response, "fc_baseline", "No baseline")
    _pick(ctx, response, "fc_control", "No control")
    assert _read(rows) == _all("Off")


def test_per_sample_mode_reads_as_that_and_off_again_as_off(qtbot, tmp_path, monkeypatch):
    from review.core import fold_change_controls_view as view

    monkeypatch.setattr(view, "open_per_sample_editor", lambda ctx, scope: None)
    ctx, rows = _three_pages(qtbot, tmp_path)
    bar, line, _response = (rows[name] for name in PAGES)
    _pick(ctx, line, "fc_baseline", "24 h")
    _pick(ctx, bar, "fc_control", "Per-sample control…")
    assert _read(rows) == _all("Per sample")
    view.set_fold_change_state(ctx, vs_control_on=False, clear_control=True, control_mode="single")
    assert _read(rows) == _all("vs 24 h")


def test_the_rows_follow_a_saved_view_and_a_newly_loaded_dataset(qtbot, tmp_path):
    from review.domain.control_ref import ControlRef
    from review.persistence import view_state

    ctx, rows = _three_pages(qtbot, tmp_path)
    view_state.restore(ctx, {"fold_change": {"vs_control_on": True, "control": ControlRef.for_well("A02").to_storage()}})
    assert _read(rows) == _all("vs A02")

    # Loading another plate turns the setting off without going through the panels' sync.
    ctx.state.plot.reset_for_new_dataset()
    load_dataset(ctx, build_mini_dataset(tmp_path / "other"))
    ctx.bus.dataset_loaded.emit(ctx.state.dataset)
    assert _read(rows) == _all("Off")


def _decorated_page(qtbot, tmp_path):
    from review.core import decoration_specs
    from review.core.group_by_controller import decoration_summary
    from review.core.plotting_band import plotting_binder
    from review.core.ui_helpers import PLOTTING_BAND_KEY

    ctx, window, _frame, _bands = build_page(qtbot, "Bar Plots", build_mini_dataset(tmp_path / "mini"))
    band = ctx.widgets.get(PLOTTING_BAND_KEY)
    row = decoration_specs.make_row(                     # as ``centre_view`` builds it
        ctx, band, plotting_binder(ctx), title="Color & split", note_name="_plotting_decorate_note",
        summary=lambda: decoration_summary(ctx), tooltip="")
    band.add_action(row)
    return ctx, window, band, row


def test_color_and_split_says_no_variables_then_off_then_what_it_colors_by(qtbot, tmp_path):
    from review.core import group_by_controller
    from review.persistence import view_state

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
    assert row.text() == "vs Untreated vehic…, earliest (each… ›"
    assert row.width() >= row.sizeHint().width()
    assert lc.clipped_text(ctx.window) == []
