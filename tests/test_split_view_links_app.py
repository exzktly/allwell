"""Links and clicks between pages while Split View is on, through the real window.

Only the whole app has what these depend on: both pages out of the notebook, the focus watcher, and the page change that
redraws the pane it turns to. Full-app (auto-marked ``slow``): ``scripts/test.sh tests/test_split_view_links_app.py -m ""``.
"""

from __future__ import annotations

import logging

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("tifffile")

from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402
from tests.test_nanowell_page import _write_nanowell_dataset  # noqa: E402
from tests.test_nanowell_page_app import _open  # noqa: E402


def test_scatter_s_link_and_the_first_click_on_distribution_work_across_panes(viewer_app, qtbot, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from review.core import split_view
    from review.features.nanowell import controller as nwc
    from tests.test_nanowell_page_on_a_phone import _press_point

    viewer_app._load_path(_write_nanowell_dataset(tmp_path))
    viewer_app.resize(1600, 950)
    viewer_app.show()
    ctx, st = _open(viewer_app, qtbot)
    split = ctx.runtime.split

    def settled():
        qtbot.waitUntil(lambda: not st.computing and not nwc.load_queued(ctx), timeout=30000)
        qtbot.wait(100)

    split_view.enter_split(ctx, "Plotting", "Nanowells")
    settled()
    assert split.focused == "Plotting"
    assert ctx.features.query("nanowell.show_nanowell", ctx, "A01", 0, 0, default=False) is True
    settled()
    assert split.active and split.focused == "Nanowells" and st.selected_sites == [["A01", 0, 0]]

    # The first click on the pane not in use: pressed and released through the window, as a mouse does, with the time a
    # hand takes between them, which is when the pane used to be redrawn under the pointer.
    nwc.set_view(ctx, "distribution")
    nwc.clear_selection(ctx)
    canvas = ctx.widgets.get("_nw_canvas")
    canvas.clearFocus()
    split_view.focus_split(ctx, "Plotting")
    settled()
    point, site = _press_point(ctx, "distribution")
    window = canvas.window().windowHandle()
    at = canvas.mapTo(canvas.window(), point)
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, at)
    qtbot.wait(250)
    assert split.focused == "Plotting"                                   # still held: nothing redrawn under it
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, at)
    qtbot.waitUntil(lambda: split.focused == "Nanowells", timeout=5000)
    assert st.selected_sites == [site]
    split_view.exit_split(ctx)


def test_show_in_review_csv_leaves_split_view_for_the_cell_s_row(viewer_app, qtbot, tmp_path):
    from review.core import split_view
    from review.core.tab_controller import current_centre_tab
    from review.features.image_browser.review_image.controller import select_review_csv_row_for_cell

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, with_images=True)
    viewer_app._load_path(ds.out_dir)
    ctx = viewer_app._ctx
    ctx.state.dataset.in_dir = ds.in_dir
    ctx.state.selection.selected_wells = {"A01"}
    ctx.state.preview.selected_well = "A01"
    viewer_app.show()
    split_view.enter_split(ctx, "Image Browser", "Statistics")
    select_review_csv_row_for_cell(ctx, "001", "0h", "1", logging.getLogger("test"))
    qtbot.wait(200)
    assert not ctx.runtime.split.active and current_centre_tab(ctx) == "Review CSV"
    assert viewer_app._notebook.currentName() == "Review CSV" and viewer_app._notebook.isVisible()
