"""Plotting › Response Curves' X, Fit Model, Top, Bottom and Compare EC50 to are rendered from specs
(``review/features/response/controls.py``), driven through the real page builder in the minimal shell (CLAUDE.md §7.8
rule 3).

X used to live in its combo box (the slice mirrored it, kept in step by the redraw); the fit's three fields were
seeded when the popover was built and never read the slice again. They are bound to ``ResponseState`` now, so what is
asserted is that a user's choice reaches the state *and* the figure, that a restored view reaches the control, and
that a greyed control says why. Each fixture is built so the wrong implementation shows something else: two Number
variables whose axes carry different labels, two series so the comparison can be on offer.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.domain import sample_variables as sv  # noqa: E402


def _number(vid, name, unit, values):
    return sv.Variable(id=vid, name=name, kind=sv.NUMBER, unit=unit,
                       values=tuple(sv.VariableValue(f"{vid}{i}", f"{v:g}", v) for i, v in enumerate(values)))


@pytest.fixture
def page(qtbot, mini_dataset):
    from domain.selections_format import make_selection
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Response Curves", mini_dataset)
    wells = ["A01", "A02", "B01", "B02"]
    line = sv.Variable(id="cl", name="Cell line", kind=sv.TEXT, unit="",
                       values=(sv.VariableValue("hela", "HeLa", None), sv.VariableValue("u2os", "U2OS", None)))
    ctx.state.selection.variables = sv.VariableSet(
        variables=(_number("dose", "Dose", "µM", (1.0, 10.0)), _number("dens", "Density", "cells/well", (100.0, 200.0)),
                   line),
        assignments={"dose": dict(zip(wells, ("dose0", "dose1", "dose0", "dose1"))),
                     "dens": dict(zip(wells, ("dens0", "dens1", "dens0", "dens1"))),
                     "cl": dict(zip(wells, ("hela", "hela", "u2os", "u2os")))})
    ctx.state.selection.selections = [make_selection(name=w, wells=[w]) for w in wells]
    ctx.state.selection.selected_wells = set(wells)
    return ctx


def _redraw(ctx):
    from review.features.response import controller as rc

    rc.redraw_response(ctx)


def _open(ctx, row: str, name: str):
    """Press *row* as a user does and return the control *name* on its page. The Curves and Fit pages hold only specs,
    so each is built for the inspector when it opens (``inspector_panels.make_spec_panel``) and its controls exist
    only while it is on show; the page already on show is reused, so two controls of one page are the same page's."""
    import shiboken6

    from review.core import inspector_panels

    widget = ctx.widgets.get_or_none(name)
    if widget is None or not shiboken6.isValid(widget) or not widget.isVisibleTo(ctx.window):
        assert inspector_panels.press(ctx.widgets.get(row)), f"{row} did not open"
        widget = ctx.widgets.get(name)
    return widget


def test_every_spec_is_rendered_once(page):
    """Built, the page renders its band and lent panels; each spec page renders its own specs once when opened."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent

    from review.core import inspector_panels as panels
    from review.core import inspector_service
    from review.core.fold_change_specs import specs_for
    from review.features.response.controls import SPECS

    binder = page.widgets.get("_response_binder")

    def live():
        return sorted(b.spec.id for b in binder.controls() if shiboken6.isValid(b.widget))

    fold_change = sorted(s.id for s in specs_for("response").values())
    on_pages = {"_response_curves_btn": ["series", "x"], "_response_fit_btn": ["compare", "fit_bottom", "fit_model",
                                                                               "fit_top"],
                "_response_fc_btn": fold_change}
    every = sorted([s.id for s in SPECS] + fold_change)
    built = live()
    assert built == sorted(set(every) - {i for ids in on_pages.values() for i in ids})
    for row, ids in on_pages.items():
        assert panels.press(page.widgets.get(row)), f"{row} did not open"
        assert live() == sorted(built + ids), row
        inspector_service.pop(page)
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        binder.refresh()
        assert live() == built, f"{row}'s page outlived its leaving"


def test_choosing_x_reaches_the_slice_and_the_figure(page):
    x = _open(page, "_response_curves_btn", "_response_x_cb")
    ax = page.widgets.get("_response_ax")
    _redraw(page)
    assert [x.itemData(i) for i in range(x.count())] == ["dose", "dens"], "only the Number variables are offered"
    assert page.state.feature_slice("response").x_variable_id == "dose" and ax.get_xlabel() == "Dose (µM)"

    x.setCurrentIndex(x.findData("dens"))

    assert page.state.feature_slice("response").x_variable_id == "dens"
    assert ax.get_xlabel() == "Density (cells/well)", "the choice reached the state but not the figure"


def test_a_restored_x_reaches_the_control_and_an_unknown_one_changes_nothing(page):
    from review.features.response import view_state_io as io

    x = _open(page, "_response_curves_btn", "_response_x_cb")
    _redraw(page)
    io.apply_response(page, {"x_variable_id": "dens"})
    assert page.state.feature_slice("response").x_variable_id == "dens" and x.currentData() == "dens"
    io.apply_response(page, {"x_variable_id": "ghost"})              # a variable this plate does not have
    assert page.state.feature_slice("response").x_variable_id == "dens" and x.currentData() == "dens"


def test_x_is_greyed_with_no_number_variable_and_says_where_to_make_one(page):
    from review.features.response import controller as rc

    x = _open(page, "_response_curves_btn", "_response_x_cb")
    page.state.selection.variables = sv.VariableSet()
    _redraw(page)
    assert not x.isEnabled() and x.currentText() == rc.NO_VARIABLE_HINT
    assert x.toolTip().endswith(rc.NO_VARIABLE_HINT)


def test_the_fit_controls_write_the_slice_and_a_restore_moves_them(page):
    from review.features.response import view_state_io as io

    st = page.state.feature_slice("response")
    model = _open(page, "_response_fit_btn", "_response_fit_cb")
    top = _open(page, "_response_fit_btn", "_response_fit_top")
    bottom = _open(page, "_response_fit_btn", "_response_fit_bottom")
    _redraw(page)
    assert model.currentData() == "none" and top.text() == "" and bottom.text() == ""

    model.setCurrentIndex(model.findData("4pl"))
    top.setText("100")
    top.editingFinished.emit()
    assert (st.fit_model, st.fit_top, st.fit_bottom) == ("4pl", 100.0, None)

    io.apply_response(page, {"fit_model": "hill", "fit_bottom": 0.0})
    assert (model.currentData(), top.text(), bottom.text()) == ("hill", "", "0"), \
        "the restore left a control showing the state that was replaced"
    assert (st.fit_model, st.fit_top, st.fit_bottom) == ("hill", None, 0.0)


def test_an_unreadable_plateau_frees_it_and_the_field_says_so(page):
    st = page.state.feature_slice("response")
    top = _open(page, "_response_fit_btn", "_response_fit_top")
    _redraw(page)
    top.setText("100")
    top.editingFinished.emit()
    assert st.fit_top == 100.0

    top.setText("1OO")
    top.editingFinished.emit()

    assert st.fit_top is None and top.text() == "", "the field kept a value the figure was not fitted to"


def test_compare_is_greyed_without_a_fit_or_a_second_series_and_says_why(page):
    from review.features.response import controller as rc
    from review.features.response.controls import NO_FIT_REASON, ONE_SERIES_REASON

    st = page.state.feature_slice("response")
    compare = _open(page, "_response_fit_btn", "_response_compare_cb")
    model = _open(page, "_response_fit_btn", "_response_fit_cb")
    _redraw(page)
    assert not compare.isEnabled() and compare.toolTip().endswith(NO_FIT_REASON)

    model.setCurrentIndex(model.findData("4pl"))
    assert not compare.isEnabled() and compare.toolTip().endswith(ONE_SERIES_REASON), \
        "one curve was drawn, so there is nothing to compare it with"

    st.series_variable_ids = ["cl"]
    _redraw(page)
    assert compare.isEnabled()
    assert [compare.itemText(i) for i in range(compare.count())] == ["None", "HeLa", "U2OS"]

    compare.setCurrentIndex(compare.findText("U2OS"))
    assert st.compare_series_id == "u2os" and compare.currentText() == "U2OS"
    assert rc.compare_series_id(page) == "u2os"

    st.series_variable_ids = []                       # the reference is no longer drawn: the list reads None
    _redraw(page)
    assert compare.currentText() == "None" and st.compare_series_id == "u2os", \
        "the stored choice is kept (the series may come back) while the control agrees with the figure"


def test_a_redraw_after_the_curves_page_left_repaints_the_row_and_touches_no_deleted_picker(page):
    """The Series picker lives on the Curves page, deleted when it leaves; the redraw that repaints the series control
    must find nothing there rather than raise on the picker that went with its page, and the Curves row keeps reading
    the state."""
    from PySide6.QtCore import QCoreApplication, QEvent

    from review.core import inspector_service
    from review.features.response import controller as rc

    _open(page, "_response_curves_btn", "_response_series_btn")
    inspector_service.pop(page)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    page.state.feature_slice("response").series_variable_ids = ["cl"]
    rc.refresh_series_control(page)
    _redraw(page)
    assert "Cell li" in page.widgets.get("_response_curves_btn").text()
