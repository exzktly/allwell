"""Statistics shows a run that could not go ahead as a notice (design tracker P18).

* A run that cannot go ahead (too few groups, one solo well with FOV mode off, KS with three groups, ...) used to
  put its reason as plain text in the report's bordered box, where it read as a result. It is an attention
  notice above the results now, and the next run hides it.

The notice test presses the real *Run test* button on the real page (CLAUDE.md §7.6): the refusal path is the
one a user reaches by pressing it with fewer than two groups.
"""
from __future__ import annotations

from PySide6.QtWidgets import QApplication, QPushButton

from tests._minimal_shell import build_page


def _page(qtbot, mini_dataset):
    from review.features.stats import controller as C

    ctx, window, frame, _bands = build_page(qtbot, "Statistics", mini_dataset, size=(1640, 980))

    def _never(*_a, **_k):
        raise AssertionError("a declined run reached the measurement")

    # The runner ReviewApp installs (review/runtime_app.py: runtime.stats.run -> stats_run_shim); the minimal shell
    # installs none. The two collaborators the shim reads off the window are reached only by a run that goes ahead.
    window._stats_collect_group_values = _never
    window._stats_draw_ks_cdf = _never
    ctx.runtime.stats.run = lambda: C.stats_run_shim(ctx)
    window.show()
    QApplication.processEvents()
    return ctx, window, frame


def _run_button(ctx) -> QPushButton:
    btn = ctx.widgets.get("_stats_run_btn")
    assert btn is not None and btn.isEnabled()
    return btn


def test_pressing_run_test_with_too_few_groups_shows_the_reason_as_a_notice(qtbot, mini_dataset):
    ctx, _window, _frame = _page(qtbot, mini_dataset)
    notice = ctx.widgets.get("_stats_refusal_notice")
    assert not notice.isVisible(), "the notice is shown before any run"

    ctx.state.stats.groups = []
    _run_button(ctx).click()
    QApplication.processEvents()

    assert notice.isVisible(), "a run that declined showed no notice"
    assert notice.lead() == "The test did not run."
    assert notice.text() == "Define at least 2 non-empty groups to run a test."


def test_the_next_run_hides_the_notice(qtbot, mini_dataset):
    from review.features.stats import controller as C

    ctx, _window, _frame = _page(qtbot, mini_dataset)
    notice = ctx.widgets.get("_stats_refusal_notice")
    C._stats_refuse(ctx, "Invalid timepoint.")
    assert notice.isVisible()

    # A run starts by hiding the previous run's reason; with no groups it declines again for its own reason, so the
    # notice shows the new reason, never the old one.
    ctx.state.stats.groups = []
    _run_button(ctx).click()
    QApplication.processEvents()
    assert notice.text() == "Define at least 2 non-empty groups to run a test."
