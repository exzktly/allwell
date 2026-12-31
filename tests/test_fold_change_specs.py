"""The plain Fold change controls (operators, Order, render choice) are specs on the shared plot state.

Built through the real installer on the same stand-in context ``test_fold_change_editor_opens`` uses: each control is
driven as a user drives it and the state the plots read is asserted, not the widget.
"""

from __future__ import annotations

from tests.test_fold_change_editor_opens import installed, shown  # noqa: F401  (the fixtures)


def _combo(ctx, name):
    widget = ctx.widgets.get_or_none(name)
    assert widget is not None, name
    return widget


def test_the_operators_and_the_order_write_the_plot_state(installed):  # noqa: F811
    ctx, _parent = installed
    plot = ctx.state.plot
    op_ctrl, op_t0, order = (_combo(ctx, f"_fc_{n}_combo_bar") for n in ("op_ctrl", "op_t0", "order"))
    assert (op_ctrl.currentText(), op_t0.currentText(), order.currentText()) == (
        "Ratio (÷)", "Ratio (÷)", "Control first")
    op_ctrl.setCurrentIndex(op_ctrl.findData("subtract"))
    assert (plot.fc_op_ctrl, plot.fc_op_t0) == ("subtract", "ratio"), "each axis has its own operator"
    op_t0.setCurrentIndex(op_t0.findData("subtract"))
    order.setCurrentIndex(order.findData("t0_first"))
    assert (plot.fc_op_t0, plot.fc_order) == ("subtract", "t0_first")
    assert order.currentText() == "Baseline first"


def test_a_state_set_elsewhere_reaches_the_combos_through_the_sync(installed):  # noqa: F811
    from review.core.fold_change_controls_view import _sync_widgets_to_state
    from review.core.scope_registry import register_default_scopes
    from review.features.registry import build_feature_registry

    register_default_scopes(features=build_feature_registry())     # 'bar' is the feature's own scope
    ctx, _parent = installed
    ctx.state.plot.fc_op_t0, ctx.state.plot.fc_order = "subtract", "t0_first"
    _sync_widgets_to_state(ctx)
    assert _combo(ctx, "_fc_op_t0_combo_bar").currentText() == "Subtract (−)"
    assert _combo(ctx, "_fc_order_combo_bar").currentText() == "Baseline first"


def test_the_render_choice_appears_with_per_sample_mode_and_writes_the_state(installed):  # noqa: F811
    from review.core.fold_change_controls_view import set_fold_change_state
    from review.core.scope_registry import register_default_scopes
    from review.features.registry import build_feature_registry

    register_default_scopes(features=build_feature_registry())     # 'bar' is the feature's own scope
    ctx, parent = installed
    parent.show()
    render = _combo(ctx, "_fc_render_combo_bar")
    assert not render.isVisibleTo(parent), "hidden until per-sample controls are on"
    set_fold_change_state(ctx, vs_control_on=True, control_mode="per_member", initiating_scope="")
    assert render.isVisibleTo(parent)
    render.setCurrentIndex(render.findData("hidden"))
    assert ctx.state.plot.fc_control_render == "hidden"


# ── the Control and Baseline choices, the summary and the per-sample row ─────

def _entries(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def test_the_control_choice_draws_a_real_separator_and_writes_the_reference(installed):  # noqa: F811
    """Pressed as a user presses it: the combo's own change. The reference reaches ``fc_control`` (not its text), *No
    control* clears it, and the rule between the per-sample entry and the members is a separator row, never a choice.

    Wrong implementations: a blank, selectable entry in place of the rule; a write of the text; *No control* leaving
    the stored control (or ``fc_vs_control_on``) behind."""
    from PySide6.QtCore import Qt

    from review.domain.control_ref import ControlRef

    ctx, _parent = installed
    combo = _combo(ctx, "_fc_ctrl_combo_bar")
    assert _entries(combo)[:5] == ["No control", "Per-sample control…", "", "CTRL", "DRUG"]
    assert combo.itemData(2, Qt.AccessibleDescriptionRole) == "separator"
    combo.setCurrentIndex(_entries(combo).index("DRUG"))
    assert ctx.state.plot.fc_control == ControlRef.for_replicate_set("DRUG")
    assert ctx.state.plot.fc_vs_control_on is True and ctx.state.plot.fc_control_mode == "single"
    combo.setCurrentIndex(0)
    assert ctx.state.plot.fc_control is None and ctx.state.plot.fc_vs_control_on is False


def test_a_stored_control_that_matches_nothing_stays_on_offer_under_a_label_saying_so(installed):  # noqa: F811
    from review.core import fold_change_specs as fcs
    from review.domain.control_ref import ControlRef

    ctx, _parent = installed
    ctx.state.plot.fc_control = ControlRef.for_replicate_set("GONE")
    ctx.state.plot.fc_vs_control_on = True
    options = fcs.control_options(ctx, "bar")
    assert options[-1].value == ControlRef.for_replicate_set("GONE")
    assert options[-1].label == "GONE — not in current selections"
    assert fcs.control_value(ctx) == ControlRef.for_replicate_set("GONE")


def test_the_baseline_choice_lists_the_dataset_s_timepoints_when_its_popup_opens(installed):  # noqa: F811
    """The timepoint cache is usually filled after the panel is built, and nothing fires when it is. Wrong
    implementation: a list read once at build, which keeps offering only *No baseline* and *earliest*."""
    ctx, _parent = installed
    combo = _combo(ctx, "_fc_baseline_combo_bar")
    assert _entries(combo)[0] == "No baseline" and len(_entries(combo)) == 2
    ctx.state.dataset.measured_timepoints_cache = [0.0, 24.0]
    combo.popupAboutToShow.emit()
    assert _entries(combo)[2:] == ["0 h", "24 h"]
    combo.setCurrentIndex(_entries(combo).index("24 h"))
    assert ctx.state.plot.fc_vs_t0_on is True and ctx.state.plot.fc_baseline_tp == "24"
    combo.setCurrentIndex(0)
    assert ctx.state.plot.fc_vs_t0_on is False and ctx.state.plot.fc_baseline_tp == ""
    combo.setCurrentIndex(1)                                 # earliest: on, with no timepoint named
    assert ctx.state.plot.fc_vs_t0_on is True and ctx.state.plot.fc_baseline_tp == ""


def test_the_control_choice_re_lists_the_wells_when_its_popup_opens(installed):  # noqa: F811
    """The entries follow the selections and the dataset's wells, which are not plot state."""
    ctx, _parent = installed
    combo = _combo(ctx, "_fc_ctrl_combo_bar")
    assert "NEW" not in _entries(combo)
    ctx.state.selection.selections.append({"id": 9, "name": "NEW", "wells": ["B01"], "source": "rep_set"})
    combo.popupAboutToShow.emit()
    assert "NEW" in _entries(combo)


def test_the_summary_line_follows_the_binder_and_its_link_presses_the_same_intent(installed, shown):  # noqa: F811
    """Built by the page, not a spec: filled by the binder's refresh (also the initiating page's own), hidden until
    per-sample mode is on, and its link opens the editor as the row and the entry do."""
    ctx, _parent = installed
    summary = ctx.widgets.get_or_none("_fc_summary_label_bar")
    assert summary.isHidden()
    _combo(ctx, "_fc_ctrl_combo_bar").setCurrentIndex(1)          # the per-sample entry, on this very page
    assert not summary.isHidden() and "Edit…" in summary.text(), "the initiating page's own summary stayed hidden"
    shown.clear()
    summary.linkActivated.emit("#edit")
    assert len(shown) == 1
    ctx.state.plot.fc_control_mode = "single"
    ctx.widgets.get_or_none("_fc_binder_bar").refresh()
    assert summary.isHidden()


def test_the_line_pages_fold_change_page_is_built_for_the_inspector_and_chooses_through_its_real_combo(
        qtbot, mini_dataset):
    """Pressed through a real page: the row builds the page, the Control combo's own change reaches the plot state and
    opens the editor for the per-sample entry, and leaving deletes the page (it is owned, not lent).

    Wrong implementations: a page built once and lent (it would outlive the pop), and an entry that turns the mode on
    and opens nothing — the shipped defect this file's sibling exists for."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QComboBox, QToolButton

    from domain.selections_format import make_selection
    from review.core import inspector_panels as panels
    from review.core import inspector_service as svc
    from review.core import fold_change_controls_view as view
    from review.domain.control_ref import ControlRef
    from tests._minimal_shell import build_page

    ctx, window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    wells = sorted(ctx.state.dataset.well_paths)
    ctx.state.selection.selections = [make_selection(name="Treated", wells=wells[:2])]
    (row,) = [b for b in window.findChildren(QToolButton)
              if (p := panels.panel_of(b)) is not None and p.title == "Fold change"]
    assert panels.press(row)
    page = svc.inspector(ctx).currentWidget()

    def combo(spec_id):
        (found,) = [c for c in page.findChildren(QComboBox) if c.property("specId") == spec_id]
        return found

    control = combo("fc_control")
    control.setCurrentIndex([control.itemText(i) for i in range(control.count())].index("Treated"))
    assert ctx.state.plot.fc_control == ControlRef.for_replicate_set("Treated")
    control.setCurrentIndex(next(i for i in range(control.count()) if control.itemData(i) is view.PER_SAMPLE))
    assert ctx.state.plot.fc_control_mode == "per_member"
    assert ctx.widgets.get_or_none("_fc_pairing_window_line") is not None, "per-sample mode on and no editor"
    svc.pop(ctx)
    svc.pop(ctx)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(control), "the Fold change page was lent, not built for the inspector"


def test_the_installer_the_docstring_calls_unused_has_no_production_caller():
    """``install_fold_change_controls`` says no page uses it (tracker row V5). Only tests build the Fold change controls
    through it; every page declares its page with ``make_fold_change_panel``. A page that starts calling it makes that
    docstring, and ARCHITECTURE's paragraph, wrong. The edit that breaks it: call the installer from a page builder."""
    import ast

    from tests._repo_scan import parse_source, python_sources, rel

    callers = []
    for path in python_sources():
        for node in ast.walk(parse_source(path)):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", getattr(node.func, "attr", ""))
                if name == "install_fold_change_controls":
                    callers.append(f"{rel(path)}:{node.lineno}")
    assert callers == [], callers
    from review.core.fold_change_controls_view import install_fold_change_controls

    assert "No page uses this" in (install_fold_change_controls.__doc__ or "")
