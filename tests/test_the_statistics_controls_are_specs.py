"""The error band's SEM / SD choice and the per-FOV spread switch are specs, held by every page's binder.

(``review/core/statistics_specs.py``, rendered by ``review/core/statistics_panel.py`` and Batch Export's Plot form.)

* **What they are.** A segmented control labelled *SEM* and *SD* and a switch labelled *Spread across FOVs*, with the
  tooltips the hand-built buttons had; neither is ever greyed (the FOV switch's tooltip says what replicate sets do).
* **One setting, every page.** Writing either through any binder's store flips the shared state through
  ``plot_toggles`` and every other followed binder shows it; so does a state set elsewhere (a restored view) followed
  by ``refresh_fov_btn_state``. ``tests/test_data_controls_are_not_on_display.py`` presses the real Statistics rows.
* **Batch Export's rows** are the same specs on the panel's binder, keeping their captions *Error band* and *Points*.
* **No bank.** Nothing builds the controls by hand or keeps a list of their buttons: the guard below reads the tree.
"""

from __future__ import annotations

import ast

import pytest

pytest.importorskip("PySide6")

from tests._repo_scan import parse_source, python_sources, rel  # noqa: E402

#: The one module that spells the switch's label: everything else renders its specs.
OWNER = "review/core/statistics_specs.py"
FOV_LABEL = "Spread across FOVs"


# ── the specs ────────────────────────────────────────────────────────────────

def test_the_specs_carry_the_labels_and_tooltips_the_buttons_had():
    from review.core import statistics_specs as ss

    spread, fov = ss.specs()
    assert [(o.value, o.label) for o in spread.options_for(None)] == [(True, "SEM"), (False, "SD")]
    assert spread.label == "Error band" and spread.kind == "segmented"
    assert spread.tooltip == "The error band: the standard error of the mean, or the standard deviation."
    assert fov.label == FOV_LABEL and fov.kind == "switch"
    assert fov.tooltip.startswith("Compute error bands across per-FOV means.\n")
    assert fov.tooltip.endswith("Pairs with the SEM / SD choice.")
    assert [s.id for s in ss.specs(with_fov=False)] == ["stat_spread"]
    assert spread.place.group == fov.place.group != "", "the two sit in one row on a Statistics page"
    assert {s.place.group for s in ss.specs(grouped=False)} == {""}
    assert spread.disabled(None) is None
    assert ss.FOV_DISABLED_REASON == "Turn off replicate sets to choose per-FOV spread"


def test_writing_a_path_flips_the_state_once_and_a_write_of_the_value_in_force_does_nothing(monkeypatch):
    from types import SimpleNamespace

    from review.core import plot_toggles, statistics_specs as ss

    calls = []
    monkeypatch.setattr(plot_toggles, "toggle_sem", lambda ctx: calls.append("sem"))
    monkeypatch.setattr(plot_toggles, "toggle_fov_replicates", lambda ctx: calls.append("fov"))
    ctx = SimpleNamespace(state=SimpleNamespace(plot=SimpleNamespace(use_sem=True, use_fov_replicates=False)))

    ss.write(ctx, ss.SPREAD_PATH, True)
    ss.write(ctx, ss.FOV_PATH, False)
    assert calls == []
    ss.write(ctx, ss.SPREAD_PATH, False)
    ss.write(ctx, ss.FOV_PATH, True)
    assert calls == ["sem", "fov"]
    assert ss.read(ctx, ss.SPREAD_PATH) is True and ss.read(ctx, ss.FOV_PATH) is False
    with pytest.raises(KeyError):
        ss.read(ctx, "stat.other")


# ── greyed while replicate sets are active ───────────────────────────────────

def test_the_fov_switch_is_greyed_with_its_reason_while_replicate_sets_are_active(qtbot, mini_dataset):
    """Pressed through a real page's Statistics row: enabled with no set, greyed with the reason with one, enabled
    again once it is removed. The stored value is not touched by the greying.

    The fixture separates the right predicate (``plot_replicate_sets``, the answer Bar's Pool uses) from the obvious
    wrong ones: a *hidden* set is a selection but not an active set, so "any selection" greys the switch here and
    the right rule does not."""
    from PySide6.QtWidgets import QApplication, QToolButton, QWidget

    from domain.selections_format import make_selection
    from review.core import inspector_panels as panels
    from review.core import inspector_service as svc
    from review.core import selection_controller as sc
    from review.core import statistics_specs as ss
    from tests._minimal_shell import build_page

    ctx, window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    (row,) = [b for b in window.findChildren(QToolButton)
              if (p := panels.panel_of(b)) is not None and p.title == "Statistics"]
    wells = sorted(ctx.state.dataset.well_paths)[:2]
    ctx.state.selection.selections = []
    ctx.state.plot.use_fov_replicates = True
    assert panels.press(row)

    def switch():
        page = svc.inspector(ctx).currentWidget()
        (found,) = [w for w in page.findChildren(QWidget)
                    if w.property("specId") == "stat_fov"]
        return found

    assert switch().isEnabled(), "greyed with no replicate set"

    # A hidden set is a selection, not an active set: still enabled.
    ctx.state.selection.selections = [make_selection(name="Treated", wells=wells, hidden=True)]
    sc.invalidate_stats_cache(ctx)
    QApplication.processEvents()
    assert switch().isEnabled(), "greyed by a hidden set: the rule is 'any selection', not 'a set is active'"

    ctx.state.selection.selections = [make_selection(name="Treated", wells=wells)]
    sc.invalidate_stats_cache(ctx)
    QApplication.processEvents()
    assert not switch().isEnabled()
    assert ss.FOV_DISABLED_REASON in switch().toolTip() and switch().toolTip().endswith(ss.FOV_DISABLED_REASON)
    assert ctx.state.plot.use_fov_replicates is True, "greying the switch changed the stored value"

    ctx.state.selection.selections = []
    sc.invalidate_stats_cache(ctx)
    QApplication.processEvents()
    assert switch().isEnabled()
    assert ctx.state.plot.use_fov_replicates is True
    svc.close(ctx)


# ── Batch Export's rows ──────────────────────────────────────────────────────

def _panel(qtbot, name):
    from review.features import batch_export
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    # As ReviewApp sets them: a change of the error band repaints the plot pages' empty states, which read the window.
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    panel = getattr(batch_export, name)(ctx, None, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    return panel


def _by_spec(panel, spec_id):
    from PySide6.QtWidgets import QWidget

    (found,) = [w for w in panel.findChildren(QWidget) if w.property("specId") == spec_id]
    return found


@pytest.mark.parametrize("name", ["BatchExportPanel", "BarBatchExportPanel"])
def test_batch_exports_error_band_and_points_rows_are_the_shared_specs(qtbot, name):
    """Written through the panel's own controls they reach the plot state the run reads, and written there (a plot
    page, a restored view) they are shown by the panel's controls.

    Wrong implementation: controls on a batch-owned state, or built by hand and never re-read."""
    from PySide6.QtWidgets import QApplication, QLabel

    from review.core import plot_toggles

    panel = _panel(qtbot, name)
    ctx = panel._ctx
    labels = {w.text() for w in panel.findChildren(QLabel)}
    assert {"Error band", "Points"} <= labels
    seg, switch = _by_spec(panel, "stat_spread"), _by_spec(panel, "stat_fov")
    assert switch.text() == FOV_LABEL
    assert seg.toolTip().startswith("The spread used by line/bar batch exports")

    ctx.state.plot.use_sem, ctx.state.plot.use_fov_replicates = True, False
    plot_toggles.refresh_fov_btn_state(ctx)
    assert seg.currentData() is True and not switch.isChecked()

    seg.setCurrentByData(False)                                   # SD, chosen in the panel
    QApplication.processEvents()
    assert ctx.state.plot.use_sem is False
    switch.click()                                                # per FOV, chosen in the panel
    QApplication.processEvents()
    assert ctx.state.plot.use_fov_replicates is True

    ctx.state.plot.use_sem, ctx.state.plot.use_fov_replicates = True, False      # changed elsewhere
    plot_toggles.refresh_fov_btn_state(ctx)
    assert seg.currentData() is True and not switch.isChecked()


# ── no bank of buttons, no hand-built copy ───────────────────────────────────

def _bank_uses(path, tree) -> list[str]:
    """``<x>.sem.btns`` / ``<x>.fov.btns`` (and ``.btn``): the list of buttons the controls used to be kept in."""
    out = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and node.attr in {"btns", "btn"}
                and isinstance(node.value, ast.Attribute) and node.value.attr in {"sem", "fov"}):
            out.append(f"{rel(path)}:{node.lineno}")
    return out


def _hand_built_copies(path, tree) -> list[str]:
    """The switch's own label written outside the module that owns the specs: a control built by hand."""
    if rel(path) == OWNER:
        return []
    return [f"{rel(path)}:{node.lineno}" for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and node.value == FOV_LABEL]


def test_nothing_keeps_a_bank_of_statistics_buttons():
    offenders = []
    for path in python_sources():
        offenders.extend(_bank_uses(path, parse_source(path)))
    assert not offenders, (
        "The SEM / SD choice and the FOV switch are specs on each page's binder (review/core/statistics_specs.py); "
        "there is no list of their buttons to read or append to:\n  " + "\n  ".join(offenders))


def test_nothing_builds_the_per_fov_switch_by_hand():
    offenders = []
    for path in python_sources():
        offenders.extend(_hand_built_copies(path, parse_source(path)))
    assert not offenders, (
        f"{FOV_LABEL!r} is the label of a spec (review/core/statistics_specs.py); render it, do not build a "
        "second switch:\n  " + "\n  ".join(offenders))


def test_the_fov_switch_follows_a_group_by_change(qtbot, mini_dataset):
    """Group by changes ``plot_replicate_sets``' answer, so the greying has to be re-read with it (tracker row V2). The
    page is open while the choice is made, as a user has it; wrong implementation: a switch that keeps the greying of the
    grouping it replaced, because ``set_group_by_variable`` never reached ``refresh_fov_btn_state``.

    The edit that breaks it: delete the ``refresh_fov_switch`` call in ``set_group_by_variable`` (or in the reset)."""
    from review.core import inspector_service as svc
    from review.core.group_by_controller import set_group_by_variable
    from tests._fold_change_page import open_row, spec_widget
    from tests._minimal_shell import build_page
    from tests.test_nanowell_page_variables import _vset

    ctx, _window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    ctx.state.selection.selections = []
    ctx.state.selection.variables = _vset()
    switch = spec_widget(open_row(ctx, "Statistics"), "stat_fov")
    assert switch.isEnabled(), "premise: no replicate set, no greying"
    set_group_by_variable(ctx, "line")
    assert not switch.isEnabled(), "grouping by a variable makes replicate sets active, which greys the switch"
    set_group_by_variable(ctx, "")
    assert switch.isEnabled(), "the greying outlived the grouping that caused it"
    svc.close(ctx)


def test_resetting_the_sample_variables_takes_the_fov_greying_with_the_grouping(qtbot, mini_dataset):
    """The reset clears the grouping, so it re-reads the switch too (tracker row V2). The edit that breaks it: delete the
    ``refresh_fov_switch`` call in ``reset_scopes._clear_sample_variables``."""
    from review.core import inspector_service as svc
    from review.core.group_by_controller import set_group_by_variable
    from review.persistence import reset_scopes
    from tests._fold_change_page import open_row, spec_widget
    from tests._minimal_shell import build_page
    from tests.test_nanowell_page_variables import _vset

    ctx, _window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    ctx.state.selection.selections = []
    ctx.state.selection.variables = _vset()
    switch = spec_widget(open_row(ctx, "Statistics"), "stat_fov")
    set_group_by_variable(ctx, "line")
    assert not switch.isEnabled()
    reset_scopes._clear_sample_variables(ctx)
    assert ctx.state.plot.group_by_variable == "" and switch.isEnabled(), "a reset left the greying behind"
    svc.close(ctx)
