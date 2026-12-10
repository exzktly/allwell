"""Statistics packs its results under the groups and shows a group's count whole (design tracker P18).

* The results area is a stretch-1 wrapper; its spare height used to go to the tables' wrapper, leaving a band of
  empty page between *Comparison groups* and *Full report*. It goes below the report now.
* A group card's count ("(1 solo well)") was cut to "(1 solo w…" at its own size hint, because the hint was the
  rounded integer advance and the elider measures the fractional one.

Layout and appearance, so in ``tests/_lanes.py::UI_LANE_FILES``; the notice is behaviour and lives in
``test_stats_says_why_the_test_did_not_run.py``.
"""
from __future__ import annotations

from PySide6.QtWidgets import QApplication

from tests.test_stats_says_why_the_test_did_not_run import _page


def test_the_report_sits_directly_under_the_groups(qtbot, mini_dataset):
    from review.domain.batch_models import BarGroup
    from review.features.stats import controller as C

    ctx, _window, _frame = _page(qtbot, mini_dataset)
    # With no groups the results frame is behind the page's empty state; two groups put it on screen.
    ctx.state.stats.groups = [BarGroup(name="Ctrl", solo_wells=["A01"]), BarGroup(name="Drug", solo_wells=["A02"])]
    C.stats_refresh_group_list(ctx)
    QApplication.processEvents()
    report = ctx.widgets.get("_stats_report_section")
    res_frame = ctx.widgets.get("_stats_res_frame")
    assert res_frame.isVisible() and report.isVisible(), "the results are not on screen, so nothing is measured"
    # The report starts where the tables end: the rows above it are no taller than they ask to be, so the page's
    # spare height lies below the report, not in a band between the groups and it. (Before the fix the tables'
    # wrapper took the spare height — 545 px for a 0 px request on a 1640 x 980 window.)
    lay = res_frame.layout()
    slack = lay.spacing() + 1
    for i in range(lay.indexOf(report)):
        w = lay.itemAt(i).widget()
        if w is not None and w.isVisible():
            assert w.height() <= w.sizeHint().height() + slack, (
                f"{w.height() - w.sizeHint().height()} px of empty page between the results and the report")


def test_a_group_count_shows_in_full_at_its_own_size(qtbot):
    from ui import theme
    from review.features.stats.group_card_view import ElidingLabel

    QApplication.instance().setStyleSheet(theme.qss())
    lab = ElidingLabel("  (1 solo well)")
    lab.setProperty("textRole", "help")
    qtbot.addWidget(lab)
    lab.show()
    lab.resize(lab.sizeHint())
    QApplication.processEvents()
    assert lab.text() == "  (1 solo well)", f"cut to {lab.text()!r} at its own size hint ({lab.width()} px)"
