"""Row K3 in the real ``ReviewApp``: a first visit to the lazy Tracking page, and the jumps into Segmentation.

Two defects only the whole app shows, both older than row K3 and found by pressing its buttons in the real window:

* The Tracking page is built when a person first chooses it, and it then has to collect the selected wells' tracks.
  ``tr_on_activate`` did not, on that first visit, so the page stayed empty (and a Show track from Scatter set a focus
  that nothing ever drew) until it was left and chosen again.
* Segmentation's jump to a cell read the field combo through a name nothing registers, so a jump to field ``002`` left
  the menu on ``1`` and the cell was reported as not in the segmentation shown.

Full-app (the ``viewer_app`` fixture, auto-marked ``slow``): run it alone,
``scripts/test.sh tests/test_tracking_first_visit_app.py -m ""``. J13's dataset (with images) has track 6 =
nucleus 3 of field ``001`` of ``A01`` at ``02h00m`` to ``03h30m``.
"""

from __future__ import annotations

import pytest

from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")


@pytest.fixture
def tracked_app(viewer_app, tmp_path):
    """A ``ReviewApp`` with a tracked dataset (two fields, images) loaded, ``A01`` selected and GFP chosen on the page's
    state; the Tracking page has never been opened."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001", "002"), gap_fov=None, copies={},
                               with_images=True)
    viewer_app._load_path(ds.out_dir)
    ctx = viewer_app._ctx
    ctx.state.dataset.in_dir = ds.in_dir
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    ctx.state.selection.selected_wells = {"A01"}
    viewer_app.show()
    assert "Tracking" in viewer_app._centre_pending_builders           # nobody has opened it
    return viewer_app


def test_the_first_visit_to_the_tracking_page_collects_the_selected_wells(qtbot, tracked_app):
    ctx = tracked_app._ctx
    st = ctx.state.feature_slice("tracking")
    assert tracked_app._notebook.setCurrentByName("Tracking")
    qtbot.waitUntil(lambda: st.data is not None and "A01" in st.data and st.bridge is None, timeout=8000)
    assert len(st.data["A01"].cells) > 0


def test_show_track_from_scatter_into_a_page_nobody_has_opened_lands_on_the_track(qtbot, tracked_app):
    from review.data.data_loading import get_rows
    from review.features.scatter.cell_viewer_view import open_scatter_cell_viewer

    ctx = tracked_app._ctx
    rows = get_rows(ctx, "A01")
    hit = rows[(rows["timepoint"].astype(str) == "02h30m") & (rows["nucleus_id"].astype(int) == 3)
               & (rows["fov"].astype(str).str.lstrip("0") == "1")]
    open_scatter_cell_viewer(ctx, "A01", "", "3", int(rows.index.get_loc(hit.index[0])))
    viewer = ctx.runtime.scatter.cell_viewer
    qtbot.waitUntil(lambda: viewer._img_label.text() != "Loading…", timeout=10000)
    # Offered: on the row, or in its ⋯ menu where the inspector is too narrow for both buttons on one line.
    btn = viewer._show_track_btn
    assert btn.isVisibleTo(viewer) or btn in viewer._jump_row.hidden_items()
    viewer._show_track_btn.click()
    qtbot.waitUntil(lambda: ctx.widgets.get_or_none("_tr_viewer") is not None
                    and ctx.widgets.get("_tr_viewer").focused_track() == ("A01", 6), timeout=8000)
    assert ctx.widgets.get("_tr_viewer").current_timepoint() == "02h30m"


@pytest.mark.parametrize("fov", ["002", "2"])
def test_a_jump_to_field_002_switches_the_field_menu_and_outlines_the_cell(qtbot, tracked_app, fov):
    from review.core.cell_focus import focused_cell

    ctx = tracked_app._ctx
    sent = []
    real = ctx.notify.set_status
    ctx.notify.set_status = lambda text, *a, **k: (sent.append(text), real(text, *a, **k))[1]
    assert ctx.features.query("image_browser.show_cell", ctx, "A01", fov, "02h30m", "3", default=False) is True
    menu = ctx.widgets.get("_review_image_fov_menu")
    assert menu.currentText() == "2"
    assert focused_cell(ctx).nucleus_id == 3
    assert [t for t in sent if "is not in the segmentation shown" in t] == []
