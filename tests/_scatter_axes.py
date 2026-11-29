"""Open a Scatter page's Axes panel, as a user does.

The Axes page holds only specs (``review/features/scatter/_axes_page.py``), so it is built for the inspector when its row
is pressed and deleted when it leaves: its pickers (``_scatter_ch_x_cb`` … ``_scatter_cells_nw_x_cb``) exist only while it
is on show. A test that reads or drives one opens the page first and uses the widgets it returns for as long as it stays
open.
"""

from __future__ import annotations


def open_axes(ctx, mode: str = "cells"):
    """Press the *mode*'s ("cells" or "aggregate") Axes row, leaving any page open first; return *ctx*'s registry, whose
    pickers are now there."""
    from review.core import inspector_panels, inspector_service

    button = ctx.widgets.get("_scatter_axes_btn" if mode == "cells" else "_scatter_agg_axes_btn")
    # The row is pressed in a window on screen, as a user presses it: the inspector opens in the window's column, and a
    # fixture that never showed its window has no column to open.
    window = ctx.window
    if window is not None and getattr(window, "_h_pane", None) is None:
        # The splitter the app's pages sit in, which the desk inspector docks into (``inspector_service.desk_dock``;
        # ``tests._minimal_shell.build_page`` builds it): a bare minimal shell has none, so its page is put in one.
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QSplitter

        page = window.takeCentralWidget()
        split = QSplitter(Qt.Horizontal)
        if page is not None:
            split.addWidget(page)
        window.setCentralWidget(split)
        window._h_pane = split
    if window is not None and not window.isVisible():
        window.show()
    inspector_service.pop(ctx)
    assert inspector_panels.press(button), "the Axes page did not open"
    return ctx.widgets
