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
    assert spread.disabled(None) is None and fov.disabled(None) is None, "neither Statistics control is ever greyed"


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


# ── live while replicate sets are active ─────────────────────────────────────

def test_the_fov_switch_stays_live_while_replicate_sets_are_active(qtbot, mini_dataset, monkeypatch):
    """With replicate sets active the switch still means something — Line Graphs computes each set's spread across
    the FOVs of its wells — so it is never greyed (tracker row V1, the user's decision). Driven through a real page's
    Statistics row with a visible set and then with a Group-by grouping, the two ways sets become active; the switch
    is pressed, and the press must reach the per-set computation Line Graphs runs.

    Wrong implementations this separates: greying the switch on active sets (it fails ``isEnabled``), or a switch that
    is live but whose value Line ignores while sets are active (``compute_rep_per_fov_stats`` is never called)."""
    from PySide6.QtWidgets import QApplication

    from domain.selections_format import make_selection
    from review.core import inspector_service as svc
    from review.core import selection_controller as sc
    from review.core.group_by_controller import set_group_by_variable
    from review.features.lineplot import controller as line
    from tests._fold_change_page import open_row, spec_widget
    from tests._minimal_shell import build_page
    from tests.test_nanowell_page_variables import _vset

    ctx, _window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    wells = sorted(ctx.state.dataset.well_paths)[:2]
    ctx.state.plot.use_fov_replicates = False
    ctx.state.selection.selections = [make_selection(name="Treated", wells=wells)]
    sc.invalidate_stats_cache(ctx)
    QApplication.processEvents()
    switch = spec_widget(open_row(ctx, "Statistics"), "stat_fov")
    assert switch.isEnabled(), "greyed while a replicate set is active"
    assert switch.toolTip().startswith("Compute error bands across per-FOV means.")

    switch.click()
    QApplication.processEvents()
    assert ctx.state.plot.use_fov_replicates is True, "the press did not reach the state"

    calls = []
    real = line.compute_rep_per_fov_stats
    monkeypatch.setattr(line, "compute_rep_per_fov_stats",
                        lambda *a, **kw: (calls.append(1), real(*a, **kw))[1])
    line.collect_line_series(ctx, threshold=0.0, use_sem=True, include_cdf=False)
    assert calls, "Line Graphs ignored the switch while a replicate set was active"

    ctx.state.selection.selections = []
    ctx.state.selection.variables = _vset()
    set_group_by_variable(ctx, "line")
    QApplication.processEvents()
    switch = spec_widget(open_row(ctx, "Statistics"), "stat_fov")
    assert switch.isEnabled(), "greyed while a Group-by grouping is active"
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


@pytest.mark.parametrize("name", ["LineBatchExportPanel", "BarBatchExportPanel"])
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
