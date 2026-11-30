"""A page built for the inspector sets its names and widths on the widgets it just built (tracker row V4).

An owned page is deleted when it leaves, but "deleted" is ``deleteLater``: until the event loop runs, the binder still
holds the previous opening's controls, and ``binder.widget(spec_id)`` answers with the first it finds — the dying copy. Three
builders took the widget they set a name or a width on from there, so the page the user then saw was unnamed and unsized.
Each case opens the row, leaves, and opens it again *without* letting the loop run, which is exactly the window.

The edit that breaks them: take the widget from ``binder.widget(...)`` again instead of ``render_rows``'s return value.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QComboBox, QPushButton  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from tests._fold_change_page import open_row, spec_widget  # noqa: E402


def _reopen(ctx, title: str):
    open_row(ctx, title)
    svc.pop(ctx)                                  # leaves: the page is queued for deletion, not yet deleted
    return open_row(ctx, title)


def test_the_fold_change_page_names_and_sizes_the_widgets_of_this_opening(qtbot, mini_dataset):
    from tests._minimal_shell import build_page
    from ui import theme

    ctx, _window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    page = _reopen(ctx, "Fold change")
    assert page.findChild(QPushButton, "FoldChangePairsRow") is not None, "the row of this opening was left unnamed"
    assert spec_widget(page, "fc_control").minimumWidth() >= theme.Metrics.combo_min_w


def test_the_multivariate_features_list_is_named_on_this_opening(qtbot, mini_dataset):
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Multivariate", mini_dataset)
    page = _reopen(ctx, "Features")
    assert spec_widget(page, "features").objectName() == "MvFeatureList"


def test_the_bar_relative_to_combos_are_named_on_this_opening(qtbot, mini_dataset):
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Bar Plots", mini_dataset)
    page = _reopen(ctx, "Fold change")
    assert page.findChild(QComboBox, "barRelVariable") is not None
    assert page.findChild(QComboBox, "barRelValue") is not None
