"""The track viewer's pick through the real window: Split View, the Review pane hidden, and Segmentation and back.

Only the whole app has the order these depend on: ``tab_controller.on_tab_change`` syncs the inspector and then runs the
activation of every pane on screen, the unfocused one included, which is how following a track once made the other pane
of Split View impossible to focus. One app, walked in one test, because an app is never reclaimed in-process. Full-app
(auto-marked ``slow``): run it alone, ``scripts/test.sh tests/test_tracking_pick_split_view_app.py -m ""``.
"""

from __future__ import annotations

import pytest

from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")


def test_the_track_viewer_stays_tracking_s_across_panes_and_pages(qtbot, viewer_app, tmp_path):
    from PySide6.QtWidgets import QWidget

    from review.core import band_fixed_actions as bfa
    from review.core import inspector_service as svc
    from review.core import split_view
    from review.core.cell_focus import focus_cell
    from review.core.tab_controller import on_tab_change
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, with_images=True)
    viewer_app._load_path(ds.out_dir)
    ctx = viewer_app._ctx
    ctx.state.dataset.in_dir = ds.in_dir
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    ctx.state.selection.selected_wells = {"A01"}
    viewer_app.show()
    viewer_app._notebook.setCurrentByName("Tracking")
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=15000)
    insp = svc.inspector(ctx)

    def focus_elsewhere(track, position):
        cells = st.data["A01"].cells
        row = cells[cells["track_id"] == track].sort_values("index").iloc[position]
        focus_cell(ctx, "A01", str(row["fov"]), str(row["timepoint"]), int(row["nucleus_id"]))
        assert st.focus == ("A01", track)

    def detail_button():                                                # as it stands: nothing here refreshes it
        return bfa.group_of(svc._page_actions[0](ctx)).segment("detail").isEnabled()

    # Split View: the other pane takes the focus and the inspector, and a track followed there never takes them back.
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    assert insp.tabWidget("detail") is viewer
    split_view.enter_split(ctx, "Tracking", "Multivariate")
    split_view.focus_split(ctx, "Multivariate")
    assert (ctx.runtime.split.focused, svc.host(ctx).leaf) == ("Multivariate", "Multivariate")
    assert insp.tabWidget("detail") is None
    for track, position in ((6, 2), (1, 0)):                            # another frame, another track
        focus_elsewhere(track, position)
        on_tab_change(ctx)
        assert (ctx.runtime.split.focused, svc.host(ctx).leaf) == ("Multivariate", "Multivariate")
        assert viewer.focused_track() == ("A01", track) and insp.tabWidget("detail") is None
    split_view.focus_split(ctx, "Tracking")
    assert ctx.runtime.split.focused == "Tracking" and insp.tabWidget("detail") is viewer
    viewer.pop_out()                                                    # closed while the other pane has the focus
    split_view.focus_split(ctx, "Multivariate")
    viewer._popout.close()
    assert ctx.runtime.split.focused == "Multivariate" and insp.tabWidget("detail") is None
    split_view.exit_split(ctx)
    viewer_app._notebook.setCurrentByName("Tracking")
    on_tab_change(ctx)
    assert insp.tabWidget("detail") is viewer

    # The Review pane hidden (Analyze or Datasets on screen) while the pop-out closes: no page change follows its return.
    viewer.pop_out()
    assert insp.tabWidget("detail") is None and not detail_button()
    stack = viewer_app._central_pane_stack
    here, away = stack.currentIndex(), stack.addWidget(QWidget())
    stack.setCurrentIndex(away)
    viewer._popout.close()
    stack.setCurrentIndex(here)
    assert insp.tabWidget("detail") is viewer and detail_button()

    # Segmentation and back: the viewer is on the focus made there, and a closed inspector stays closed.
    svc.close(ctx)
    viewer_app._notebook.setCurrentByName("Image Browser")
    focus_elsewhere(6, 1)
    viewer_app._notebook.setCurrentByName("Tracking")
    assert not svc.is_open(ctx) and viewer.focused_track() == ("A01", 6) and detail_button()
    assert svc.open_tab(ctx, "detail") and insp.currentWidget() is viewer
