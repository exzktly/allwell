"""The real Bar tab builder puts *Then relative to* in its Fold change popover.

Full-app (``viewer_app``, slow lane): the fast tests drive the row through a
host widget, and this is the one that proves ``build_bar_plots_tab`` actually
builds it — CLAUDE.md §7.8 rule 3.
"""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QComboBox, QWidget

from review.features.barplot.tab_view import build_bar_plots_tab


def test_the_bar_tab_builds_the_row_into_its_fold_change_popover(viewer_app, qtbot):
    """The Fold change row is built for the inspector when it opens, with *Then relative to* below the shared controls
    on the same page; leaving deletes the page."""
    from review.core import inspector_service as svc

    parent = QWidget()
    qtbot.addWidget(parent)
    build_bar_plots_tab(viewer_app._ctx, parent)
    from review.core import inspector_panels as panels

    # Every plot page of the full app has a Fold change row: press this tab's own, as a user does.
    svc.pop(viewer_app._ctx)
    assert panels.press(viewer_app._ctx.widgets.get("_bar_fc_btn")), "the Fold change page did not open"
    page = svc.inspector(viewer_app._ctx).currentWidget()
    row = viewer_app._ctx.widgets.get_or_none("_bar_rel_row")
    assert row is not None, "the Fold change page did not build the row"
    assert row.findChild(QComboBox, "barRelVariable") is not None
    # Inside the same page as the shared control combo.
    (ctrl,) = [c for c in page.findChildren(QComboBox) if c.property("specId") == "fc_control"]
    assert ctrl.parentWidget() is row.parentWidget()
    svc.close(viewer_app._ctx)
