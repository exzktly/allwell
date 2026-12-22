"""Row K3: in and out of the track viewer.

*Out*: the viewer's real *Open in Segmentation* hands the cell under the scrubber to ``image_browser.show_cell``. *In*:
``tracking.track_of`` and ``tracking.show_track`` are called from Scatter's cell viewer, whose *Show track* button is
pressed here (the real control, in a shell that holds the real Tracking page), and which never imports the Tracking
package.

The numbers are J13's script (``tests/fixtures/tracked_dataset.py``): in well ``A01``, field ``001``, track 6 is nucleus 3 at
timepoint indices 4 to 7 (``02h00m`` to ``03h30m``), so position 1 of track 6 is ``("001", "02h30m", 3)``.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from tests._minimal_shell import build_page, load_dataset, minimal_shell
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

CELL = ("A01", "001", "02h30m", 3)


@pytest.fixture(autouse=True)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield
    track_store.clear_memo()


def _configure(ctx, wells):
    from review.data.metric_labels import METRIC_KEY_TO_LABEL

    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    ctx.state.selection.selected_wells = set(wells)
    return st


def _prune(monkeypatch, name):
    """The registry a build without feature *name* would have, for the shells built after this."""
    from review.core.feature_registry import FeatureRegistry
    from review.features.registry import build_feature_registry as real

    monkeypatch.setattr("review.features.registry.build_feature_registry",
                        lambda: FeatureRegistry(d for d in real().all() if d.name != name))


def _page(qtbot, tmp_path, *, in_dir=True, ops=None, **kwargs):
    """``(ctx, st, ds)``: the Tracking page built on J13's dataset with images, ``A01`` selected and collected."""
    from review.features.tracking import controller

    kwargs.setdefault("fovs", ("001",))
    kwargs.setdefault("gap_fov", None)
    kwargs.setdefault("copies", {})
    kwargs.setdefault("wells", ("A01", "A02"))
    ds = build_tracked_dataset(tmp_path / "ds", with_images=True, **kwargs)
    if ops:
        from tests.test_tracking_viewer import _write_ops

        _write_ops(ds, ops)
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    if in_dir:
        ctx.state.dataset.in_dir = ds.in_dir
    st = _configure(ctx, ("A01",))
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    return ctx, st, ds


def _spy_query(ctx, monkeypatch, answers=None):
    """Record the two calls this row makes through ``features.query`` as ``(key, args after ctx)`` and answer them from
    *answers* (key -> value), else ``True``; every other query is the real one."""
    calls = []
    real = ctx.features.query
    answers = answers or {}

    def query(key, *args, default=None, **kwargs):
        if key in ("image_browser.show_cell", "tracking.show_track", "view_3d.open"):
            calls.append((key, args[1:]))
            return answers.get(key, True)
        return real(key, *args, default=default, **kwargs)

    monkeypatch.setattr(ctx.features, "query", query)
    return calls


def _focus(qtbot, ctx, track, *, frames=4):
    from review.features.tracking import controller

    controller.set_focus(ctx, "A01", track)
    viewer = ctx.widgets.get("_tr_viewer")
    qtbot.waitUntil(lambda: viewer.loaded_count() == frames, timeout=10000)
    return viewer


# ── in: track_of ────────────────────────────────────────────────────────────────────────────────────────────


def test_track_of_names_the_track_of_a_cell_and_none_for_a_nucleus_that_is_not_there(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, _st, _ds = _page(qtbot, tmp_path)
    assert controller.track_of(ctx, "A01", "001", "02h30m", 3) == 6
    assert controller.track_of(ctx, "A01", "001", "02h30m", 99) is None


# ── out: Open in Segmentation ───────────────────────────────────────────────────────────────────────────────


def test_open_in_segmentation_sends_the_cell_under_the_scrubber_not_the_track_s_first(qtbot, tmp_path, monkeypatch):
    ctx, _st, _ds = _page(qtbot, tmp_path)
    calls = _spy_query(ctx, monkeypatch)
    viewer = _focus(qtbot, ctx, 6)
    viewer.set_position(1)
    assert viewer.current_cell() == ("001", "02h30m", 3)
    assert viewer._open_btn.isEnabled()
    assert viewer._open_btn.toolTip() == ("Open this timepoint's whole field in Image Browser → Segmentation, "
                                          "with the cell outlined")
    viewer._open_btn.click()
    assert calls == [("image_browser.show_cell", ("A01", "001", "02h30m", "3"))]


def test_a_service_that_declines_leaves_the_sentence_on_the_status_line(qtbot, tmp_path, monkeypatch):
    ctx, _st, _ds = _page(qtbot, tmp_path)
    _spy_query(ctx, monkeypatch, {"image_browser.show_cell": False})
    sent = []
    ctx.notify.set_status = sent.append
    viewer = _focus(qtbot, ctx, 6)
    viewer._open_btn.click()
    assert sent == ["The cell could not be opened in Segmentation."]


def test_without_the_segmentation_service_the_button_does_not_exist(qtbot, tmp_path, monkeypatch):
    _prune(monkeypatch, "Image Browser")
    ctx, _st, _ds = _page(qtbot, tmp_path)
    assert ctx.features.service("image_browser.show_cell") is None
    viewer = _focus(qtbot, ctx, 6)
    assert viewer._open_btn is None
    assert "Open in Segmentation" not in {b.text() for b in viewer.findChildren(type(viewer._pop_btn))}


# ── out: Open in 3-D view ───────────────────────────────────────────────────────────────────────────────────


def test_open_in_3d_puts_segmentation_on_the_cell_s_field_then_opens_the_3d_view(qtbot, tmp_path, monkeypatch):
    ctx, _st, _ds = _page(qtbot, tmp_path)
    calls = _spy_query(ctx, monkeypatch)
    viewer = _focus(qtbot, ctx, 6)
    viewer.set_position(1)
    btn = viewer._open_3d_btn
    assert btn.text() == "Open in 3-D view" and btn.isEnabled()
    btn.click()
    # The 3-D view opens on what Segmentation shows, so Segmentation is put on the cell first: the order is the feature.
    # ... and the 3-D view is told the film's channel, so it opens on the picture the user was looking at.
    assert viewer._channel_name() == "gfp"
    assert calls == [("image_browser.show_cell", ("A01", "001", "02h30m", "3")), ("view_3d.open", ("gfp",))]
    from review.features.tracking import viewer_view

    assert (btn.text(), btn.toolTip()) == (viewer_view.OPEN_3D_BUTTON, viewer_view.OPEN_3D_TIP)
    assert "Segmentation" in btn.toolTip(), "the tooltip says the button switches the Segmentation page"


def test_open_in_3d_says_when_the_cell_could_not_be_opened(qtbot, tmp_path, monkeypatch):
    ctx, _st, _ds = _page(qtbot, tmp_path)
    calls = _spy_query(ctx, monkeypatch, {"image_browser.show_cell": False})
    sent = []
    ctx.notify.set_status = sent.append
    viewer = _focus(qtbot, ctx, 6)
    viewer._open_3d_btn.click()
    assert sent == ["The cell could not be opened in the 3-D view."]
    assert [c[0] for c in calls] == ["image_browser.show_cell"]      # nothing opened on a field Segmentation never reached


def test_without_the_3d_view_there_is_no_3d_button(qtbot, tmp_path, monkeypatch):
    _prune(monkeypatch, "3-D View")
    ctx, _st, _ds = _page(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, 6)
    assert viewer._open_btn is not None and viewer._open_3d_btn is None
    assert "Open in 3-D view" not in {b.text() for b in viewer.findChildren(type(viewer._pop_btn))}


def _offered(viewer) -> bool:
    """Whether the page offers the 3-D button: on the row, or moved into its ⋯ menu by a row too narrow for it (which the
    row decides from widths, so a test must not read "hidden" as "withdrawn")."""
    btn = viewer._open_3d_btn
    return not btn.isHidden() or btn in viewer._actions.hidden_items()


def test_the_3d_button_is_not_offered_in_phone_layout(qtbot, tmp_path, monkeypatch):
    from core import phone_layout

    ctx, _st, _ds = _page(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, 6)
    assert _offered(viewer)
    phone_layout.set_on(True)
    try:
        viewer.set_position(1)
        viewer._update_open_button()
        assert not _offered(viewer)
    finally:
        phone_layout.set_on(False)


def test_a_switch_of_layout_alone_withdraws_and_offers_the_3d_button(qtbot, tmp_path):
    from core import phone_layout

    ctx, _st, _ds = _page(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, 6)
    assert _offered(viewer)
    try:
        phone_layout.set_on(True)                # nothing else happens: no scrub, no reload, no call to the viewer
        assert not _offered(viewer)
        phone_layout.set_on(False)
        assert _offered(viewer) and viewer._open_3d_btn.isEnabled()
    finally:
        phone_layout.set_on(False)


def test_the_button_is_disabled_at_a_gap_and_comes_back_on_a_cell(qtbot, tmp_path, monkeypatch):
    link = {"id": "a" * 32, "op": "link", "parent": ["002", "02h30m", 1], "child": ["002", "03h30m", 1],
            "frames_of": [("002", "02h30m"), ("002", "03h30m")], "source": "app", "written_at": "2026-12-06T19:18:53Z"}
    ctx, st, _ds = _page(qtbot, tmp_path, fovs=("001", "002"), gap_fov="002", gap_index=6, ops=[link])
    calls = _spy_query(ctx, monkeypatch)
    cells = st.data["A01"].cells
    track = int(cells[(cells["fov"] == "2") & (cells["nucleus_id"] == 1) & (cells["timepoint"] == "00h00m")]
                ["track_id"].iloc[0])
    viewer = _focus(qtbot, ctx, track, frames=11)
    gap = viewer._frames.index(None)
    viewer.set_position(gap)
    assert viewer.current_cell() is None and not viewer._open_btn.isEnabled()
    assert viewer._open_btn.toolTip() == "There is no cell at this frame to open."
    assert not viewer._open_3d_btn.isEnabled()          # no cell under the scrubber: nothing to open in 3-D either
    viewer._open_btn.click()                           # a disabled button does nothing, and neither does the method
    viewer.open_in_segmentation()
    viewer._open_3d_btn.click()
    viewer.open_in_3d()
    assert calls == []
    viewer.set_position(gap - 1)
    assert viewer._open_btn.isEnabled() and viewer._open_3d_btn.isEnabled()
    viewer.set_position(gap + 1)
    assert viewer._open_btn.isEnabled() and viewer._open_3d_btn.isEnabled()


def test_the_button_is_disabled_when_the_images_are_missing(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import controller

    ctx, _st, _ds = _page(qtbot, tmp_path, in_dir=False)
    calls = _spy_query(ctx, monkeypatch)
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    assert viewer.current_cell() == ("001", "02h00m", 3)
    assert not viewer._open_btn.isEnabled()
    assert viewer._open_btn.toolTip() == "The images are not available, so there is no field to open."
    assert not viewer._open_3d_btn.isEnabled()
    viewer._open_btn.click()
    viewer._open_3d_btn.click()
    assert calls == []


# ── in: show_track ──────────────────────────────────────────────────────────────────────────────────────────


def test_show_track_switches_the_notebook_and_focuses_the_track_at_the_cell_s_timepoint(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, _ds = _page(qtbot, tmp_path)
    shown = []
    ctx.window._notebook = SimpleNamespace(setCurrentByName=shown.append)
    assert controller.show_track(ctx, *CELL) is True
    assert shown == ["Tracking"]
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")
    viewer = ctx.widgets.get("_tr_viewer")
    assert (viewer.focused_track(), viewer.current_timepoint()) == (("A01", 6), "02h30m")


def test_show_track_for_a_well_that_is_not_selected_changes_nothing_and_says_so(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, _ds = _page(qtbot, tmp_path)
    shown, sent = [], []
    ctx.window._notebook = SimpleNamespace(setCurrentByName=shown.append)
    ctx.notify.set_status = sent.append
    assert controller.show_track(ctx, "A02", "001", "02h30m", 3) is False
    assert (shown, st.focus, sent) == ([], None, ["Select A02 on the plate to see its track."])
    assert ctx.state.selection.selected_wells == {"A01"}


def test_show_track_reaches_a_tracking_page_nobody_has_opened(qtbot, tmp_path):
    """The page is lazy: nothing is built, so the focus waits in the state and the viewer appears when the page is
    built and its tracks are collected."""
    from PySide6.QtWidgets import QWidget

    from review.features.tracking import controller

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, with_images=True)
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, ds.out_dir)
    ctx.state.dataset.in_dir = ds.in_dir
    st = _configure(ctx, ("A01",))
    shown = []
    window._notebook = SimpleNamespace(setCurrentByName=shown.append)
    assert ctx.widgets.get_or_none("_tr_canvas") is None
    assert controller.show_track(ctx, *CELL) is True
    assert (shown, st.focus, st.frame) == (["Tracking"], ("A01", 6), "02h30m")
    early = ctx.widgets.get_or_none("_tr_viewer")
    assert early is None or early.focused_track() is None           # nothing to show until the tracks are collected
    frame = QWidget(window)
    window.setCentralWidget(frame)
    ctx.features.get("Tracking").build(ctx, frame)
    window.resize(1400, 900)
    window.show()
    qtbot.waitExposed(window)
    controller.tr_on_activate(ctx)
    qtbot.waitUntil(lambda: ctx.widgets.get_or_none("_tr_viewer") is not None
                    and ctx.widgets.get("_tr_viewer").focused_track() == ("A01", 6), timeout=10000)
    assert ctx.widgets.get("_tr_viewer").current_timepoint() == "02h30m"


# ── in: Scatter's Show track ────────────────────────────────────────────────────────────────────────────────


def _scatter_row(ctx, well, fov, timepoint, nucleus_id) -> int:
    from domain.image_identity import normalize_fov
    from review.data.data_loading import get_rows

    rows = get_rows(ctx, well)
    hit = ((rows["fov"].astype(str).map(normalize_fov) == normalize_fov(fov))
           & (rows["timepoint"].astype(str) == timepoint) & (rows["nucleus_id"].astype(int) == nucleus_id))
    return int(np.flatnonzero(hit.to_numpy())[0])


def _scatter_viewer(qtbot, ctx, cell=CELL):
    from review.features.scatter.cell_viewer_view import open_scatter_cell_viewer

    well, fov, timepoint, nucleus_id = cell
    open_scatter_cell_viewer(ctx, well, "", str(nucleus_id), _scatter_row(ctx, well, fov, timepoint, nucleus_id))
    viewer = ctx.runtime.scatter.cell_viewer
    qtbot.waitUntil(lambda: viewer._img_label.text() != "Loading…", timeout=10000)
    return viewer


def _scatter_shell(qtbot, tmp_path, *, delete=None):
    """A minimal shell holding J13's dataset with images, set up as ``test_scatter_cell_popup.plate_ctx`` sets its plate
    up; *delete* is a ``(fov, timepoint, nucleus_id)`` of ``A01`` removed from its track by a delete correction, which
    leaves the well tracked and that one cell in no track (a links file with a row missing would make the whole well
    unreadable, and the test could not tell "this cell is in a track" from "this well has tracks")."""
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02"), fovs=("001",), gap_fov=None,
                               copies={}, with_images=True)
    if delete is not None:
        from tests.test_tracking_viewer import _write_ops

        fov, timepoint, nucleus = delete
        _write_ops(ds, [{"id": "d" * 32, "op": "delete", "cell": [fov, timepoint, nucleus],
                         "frames_of": [(fov, timepoint)], "source": "app", "written_at": "2026-12-06T19:18:53Z"}])
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, ds.out_dir)
    ctx.state.dataset.data_dir = ds.out_dir
    ctx.state.dataset.in_dir = ds.in_dir
    return ctx


def test_scatter_s_show_track_is_offered_for_a_tracked_cell_and_calls_the_service_with_its_address(
        qtbot, tmp_path, monkeypatch):
    ctx = _scatter_shell(qtbot, tmp_path)
    calls = _spy_query(ctx, monkeypatch)
    viewer = _scatter_viewer(qtbot, ctx)
    button = viewer._show_track_btn
    assert button is not None and button.isVisibleTo(viewer)
    button.click()
    # The address carries the row's own field, which J13's CSV writes as a number: "1" (track_of reads "001" the same).
    assert viewer.address.fov == "1"
    assert calls == [("tracking.show_track", ("A01", "1", "02h30m", 3))]


def test_scatter_s_show_track_follows_the_cell_not_the_well(qtbot, tmp_path):
    ctx = _scatter_shell(qtbot, tmp_path, delete=("001", "02h30m", 3))
    viewer = _scatter_viewer(qtbot, ctx)
    assert viewer._show_track_btn is not None and not viewer._show_track_btn.isVisibleTo(viewer)
    # The same well, the same nucleus, the neighbouring timepoint: still in track 6, so the button is back.
    other = _scatter_viewer(qtbot, ctx, ("A01", "001", "02h00m", 3))
    assert other is viewer and viewer._show_track_btn.isVisibleTo(viewer)


def test_scatter_builds_without_the_tracking_feature_and_has_no_show_track_button(qtbot, tmp_path, monkeypatch):
    _prune(monkeypatch, "Tracking")
    ctx = _scatter_shell(qtbot, tmp_path)
    assert ctx.features.service("tracking.show_track") is None
    viewer = _scatter_viewer(qtbot, ctx)
    assert viewer._show_track_btn is None
    assert viewer._show_in_seg_btn.isEnabled()


def test_pressing_scatter_s_show_track_lands_on_the_tracking_page_with_the_viewer_on_the_track(qtbot, tmp_path):
    """The whole path, nothing replaced but the notebook (the minimal shell has none): the real Scatter control, the real
    service, the built page."""
    ctx, st, _ds = _page(qtbot, tmp_path)
    shown = []
    ctx.window._notebook = SimpleNamespace(setCurrentByName=shown.append)
    viewer = _scatter_viewer(qtbot, ctx)
    assert viewer._show_track_btn.isVisibleTo(viewer)
    viewer._show_track_btn.click()
    assert shown == ["Tracking"]
    track_viewer = ctx.widgets.get("_tr_viewer")
    qtbot.waitUntil(lambda: track_viewer.loaded_count() == 4, timeout=10000)
    assert track_viewer.focused_track() == ("A01", 6)
    assert track_viewer.current_cell() == ("001", "02h30m", 3)
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")
