"""Row T18: the track viewer's *Match figure* switch, which puts its image channel on the page's Channel.

The switch and the page's Channel list are pressed as a person presses them. The tracked dataset has images in ``GFP``
and its nuclear stain ``DAPI``; a test adds ``DAPI`` to the quantified channels so the figure can be on either.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("tifffile")

from review.core.image_channel_combo import IMAGE_CHANNEL_TIP  # noqa: E402
from tests.test_tracking_viewer import _focus, _open, clean_memo, worker  # noqa: E402, F401
from tests.test_tracking_viewer import _deliver, _focus_viewer  # noqa: E402

FOLLOWS = "Follows the Data tab's channel. Turn off Match figure to choose."
NO_IMAGE = "The figure's channel has no image. Turn off Match figure to choose."


def _page(qtbot, tmp_path, *extra, shapes=()):
    ctx, st, _ds = _open(qtbot, tmp_path)
    ctx.state.channel.fluor_channels = ["GFP", "DAPI", *extra]
    ctx.state.channel.shape_features = list(shapes)
    ctx.widgets.get("_tr_refresh_controls")()
    return ctx, st


def _figure(qtbot, ctx, label):
    """Choose *label* in the page's Channel list; the collection it starts is left to :func:`_landed`."""
    combo = ctx.widgets.get("_tr_channel_cb")
    index = combo.findText(label)
    assert index >= 0, [combo.itemText(i) for i in range(combo.count())]
    combo.setCurrentIndex(index)


def _landed(qtbot, ctx):
    st = ctx.state.feature_slice("tracking")
    qtbot.waitUntil(lambda: st.bridge is None, timeout=10000)


def _image(viewer) -> str:
    return viewer._channel.currentData()


def _pick(viewer, channel):
    viewer._channel.setCurrentIndex(viewer._channel.findData(channel))


@pytest.fixture
def loads(monkeypatch):
    """The image channel of every load of the track's frames, from now on."""
    from review.features.tracking import viewer_view

    seen: list[str] = []
    real = viewer_view.TrackViewer._start_load
    monkeypatch.setattr(viewer_view.TrackViewer, "_start_load",
                        lambda self: (seen.append(self._channel_name()), real(self))[1])
    return seen


def test_the_switch_starts_off_and_the_picture_then_ignores_the_figure(qtbot, tmp_path, loads):
    ctx, st = _page(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert viewer._match.text() == "Match figure" and not viewer._match.isChecked() and st.viewer_match_channel is False
    assert viewer._channel.isEnabled() and viewer._channel.toolTip() == IMAGE_CHANNEL_TIP and _image(viewer) == "GFP"
    del loads[:]
    _figure(qtbot, ctx, "DAPI")
    _landed(qtbot, ctx)
    assert (st.channel, _image(viewer), loads) == ("DAPI", "GFP", [])


def test_on_the_picture_takes_the_figures_channel_and_follows_it_with_one_load_each_time(qtbot, tmp_path, loads):
    ctx, st = _page(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _pick(viewer, "DAPI")
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    del loads[:]
    viewer._match.click()
    assert st.viewer_match_channel is True and viewer._match.isChecked()
    assert (_image(viewer), loads) == ("GFP", ["GFP"])
    assert not viewer._channel.isEnabled() and viewer._channel.toolTip() == FOLLOWS
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    viewer._brightness.committed.emit(5.0, 50.0)                 # a range typed against GFP's pixels
    assert viewer.display_range() == (5.0, 50.0)
    del loads[:]
    _figure(qtbot, ctx, "DAPI")
    assert (_image(viewer), loads) == ("DAPI", ["DAPI"])         # at once, before the figure's wells are collected
    _landed(qtbot, ctx)
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    assert loads == ["DAPI"] and st.channel == "DAPI"            # the landing loads nothing again, and nothing writes back
    assert viewer.display_range() != (5.0, 50.0) and "the range you set" not in viewer._brightness.sentence()


def test_turned_off_again_the_list_opens_keeps_the_channel_and_is_the_persons_again(qtbot, tmp_path, loads):
    ctx, st = _page(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._match.click()
    del loads[:]
    viewer._match.click()
    assert st.viewer_match_channel is False and viewer._channel.isEnabled()
    assert viewer._channel.toolTip() == IMAGE_CHANNEL_TIP and (_image(viewer), loads) == ("GFP", [])
    _figure(qtbot, ctx, "DAPI")
    _landed(qtbot, ctx)
    assert (_image(viewer), loads) == ("GFP", [])
    _pick(viewer, "DAPI")
    assert loads == ["DAPI"]


def test_a_shape_feature_keeps_the_last_channel_and_the_tooltip_says_it_has_no_image(qtbot, tmp_path, loads):
    from review.core.channel_state_controller import shape_column_label

    ctx, st = _page(qtbot, tmp_path, shapes=["area_um2"])
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._match.click()
    _figure(qtbot, ctx, "DAPI")
    _figure(qtbot, ctx, "GFP")                                   # not the first of the list, which a fallback would take
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    del loads[:]
    _figure(qtbot, ctx, shape_column_label("area_um2"))
    _landed(qtbot, ctx)
    assert st.channel == shape_column_label("area_um2")
    assert (_image(viewer), loads, viewer.frame_text()) == ("GFP", [], "")
    assert not viewer._channel.isEnabled() and viewer._channel.toolTip() == NO_IMAGE
    ctx.state.channel.fluor_channels = ["GFP", "DAPI", "mCherry"]     # the dataset's channels change under it
    ctx.widgets.get("_tr_refresh_controls")()
    assert viewer._channel.findData("mCherry") >= 0 and (_image(viewer), loads) == ("GFP", [])
    _figure(qtbot, ctx, "DAPI")
    assert (_image(viewer), loads, viewer._channel.toolTip()) == ("DAPI", ["DAPI"], FOLLOWS)


def test_a_measured_channel_with_no_images_says_so_in_place_of_the_picture(qtbot, tmp_path):
    ctx, _st = _page(qtbot, tmp_path, "mCherry")
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._match.click()
    _figure(qtbot, ctx, "MCHERRY")
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    assert _image(viewer) == "mCherry" and not viewer._frame.has_image()
    assert "mCherry" in viewer.frame_text() and "No image was found" in viewer.frame_text()


def test_a_saved_plot_brings_the_switch_back_and_one_saved_before_it_opens_with_it_off(qtbot, tmp_path, loads):
    from review.features.tracking.view_state_io import apply_tracking, snapshot_tracking

    ctx, st = _page(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._match.click()
    block = json.loads(json.dumps(snapshot_tracking(ctx)))
    assert block["viewer_match_channel"] is True
    viewer._match.click()
    _pick(viewer, "DAPI")
    del loads[:]
    apply_tracking(ctx, block)
    assert viewer._match.isChecked() and (_image(viewer), loads) == ("GFP", ["GFP"])
    _landed(qtbot, ctx)
    assert loads == ["GFP"]
    old = {k: v for k, v in block.items() if k != "viewer_match_channel"}
    apply_tracking(ctx, old)
    _landed(qtbot, ctx)
    assert not viewer._match.isChecked() and viewer._channel.isEnabled() and st.viewer_match_channel is False
    assert viewer._channel.toolTip() == IMAGE_CHANNEL_TIP and loads == ["GFP"]


def test_a_saved_channel_this_dataset_lacks_leaves_the_picture_on_the_channel_the_figure_falls_back_to(qtbot, tmp_path):
    from review.features.tracking.view_state_io import apply_tracking, snapshot_tracking

    ctx, _st = _page(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _pick(viewer, "DAPI")
    block = dict(snapshot_tracking(ctx), channel="TEXASRED", viewer_match_channel=True)
    apply_tracking(ctx, block)
    _landed(qtbot, ctx)
    assert ctx.widgets.get("_tr_channel_cb").currentText() == "GFP"
    assert _image(viewer) == "GFP" and viewer._channel.toolTip() == FOLLOWS


@pytest.mark.parametrize("where", ["popped out", "another tab"])
def test_the_picture_follows_while_the_viewer_is_not_the_tab_on_show(qtbot, tmp_path, loads, where):
    from review.core import inspector_service

    ctx, _st = _page(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._match.click()
    if where == "popped out":
        viewer._pop_btn.click()
        assert viewer.popped_out()
    else:
        assert inspector_service.inspector(ctx).showTab("data")
        assert not viewer.isVisible()
    del loads[:]
    _figure(qtbot, ctx, "DAPI")
    _landed(qtbot, ctx)
    assert (_image(viewer), loads) == ("DAPI", ["DAPI"])
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)


def test_a_change_while_frames_are_loading_drops_the_old_channels_batch(qtbot, tmp_path, worker):
    ctx, _st = _page(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    viewer._match.click()
    stale = len(worker)
    assert stale == 1 and viewer.loaded_count() == 0
    _figure(qtbot, ctx, "DAPI")
    assert _image(viewer) == "DAPI" and len(worker) == stale + 1
    _deliver(worker, 0)                                          # GFP's frames, late
    assert viewer.loaded_count() == 0
    _deliver(worker, len(worker) - 1)
    assert viewer.loaded_count() > 0
    _landed(qtbot, ctx)


@pytest.fixture
def phone():
    from core import phone_layout

    phone_layout.set_on(False)
    yield phone_layout
    phone_layout.set_on(False)


def test_on_a_phone_a_tap_on_the_grey_list_says_why_it_is_grey(qtbot, tmp_path, phone):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QToolTip

    from core import phone_layout
    from review.core.channel_state_controller import shape_column_label

    ctx, _st = _page(qtbot, tmp_path, shapes=["area_um2"])
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._match.click()
    phone_layout.set_on(True)
    for figure, said in (("DAPI", FOLLOWS), (shape_column_label("area_um2"), NO_IMAGE)):
        _figure(qtbot, ctx, figure)
        _landed(qtbot, ctx)
        QToolTip.hideText()
        qtbot.waitUntil(lambda: not QToolTip.isVisible())
        QTest.mouseClick(viewer._channel, Qt.LeftButton)
        assert QToolTip.text() == said and QToolTip.isVisible()
    viewer._match.click()                                        # off: nothing to say, and nothing is said
    assert not viewer._channel.property("disabledReason")


def test_a_viewer_built_while_the_switch_is_on_shows_it_and_reads_the_figures_channel_once(qtbot, tmp_path, loads):
    ctx, st = _page(qtbot, tmp_path)
    _figure(qtbot, ctx, "DAPI")
    _landed(qtbot, ctx)
    st.viewer_match_channel = True                               # as a saved plot leaves it, no viewer built yet
    assert ctx.widgets.get_or_none("_tr_viewer") is None
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert viewer._match.isChecked() and not viewer._channel.isEnabled() and viewer._channel.toolTip() == FOLLOWS
    assert (_image(viewer), loads) == ("DAPI", ["DAPI"])


def test_a_range_typed_while_the_frames_load_does_not_reach_the_next_channel(qtbot, tmp_path, worker, monkeypatch):
    from review.features.tracking import viewer_view
    from tests._brightness_typing import type_box

    monkeypatch.setattr(viewer_view, "LOAD_BATCH", 1)            # one frame a job, so some are still on their way
    ctx, _st = _page(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 6)
    viewer._match.click()
    _deliver(worker, 0)                                          # GFP's first frame: the boxes can be typed in
    assert viewer.loaded_count() == 1 and viewer._brightness.low.isEnabled()
    type_box(viewer._brightness.low, "300")
    assert viewer._brightness._waiting                           # no range in force yet to take the other end from
    _figure(qtbot, ctx, "DAPI")
    _landed(qtbot, ctx)
    done = 1
    while done < len(worker):
        _deliver(worker, done)
        done += 1
    qtbot.wait(20)
    assert viewer.loaded_count() == 4 and viewer._brightness.low.text() != "300"
    assert "the range you set" not in viewer._brightness.sentence()


@pytest.mark.parametrize("how", ["mouse", "keyboard"])
def test_choosing_the_figures_channel_takes_the_keyboard_from_a_brightness_box(qtbot, tmp_path, how):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    ctx, _st = _page(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._match.click()
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    ctx.window.activateWindow()
    box = viewer._brightness.low
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, "300")
    assert box.hasFocus()
    combo = ctx.widgets.get("_tr_channel_cb")
    if how == "mouse":
        assert ctx.window.isActiveWindow()
        QTest.mouseClick(combo, Qt.LeftButton)
        view = combo.view()
        qtbot.waitUntil(view.isVisible)
        assert QApplication.focusWidget() is not box             # opening the list takes the keyboard already
        qtbot.wait(QApplication.doubleClickInterval() + 50)      # an earlier release is taken as the opening click's
        index = combo.model().index(combo.findText("DAPI"), 0)
        QTest.mouseMove(view.viewport(), view.visualRect(index).center())
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.visualRect(index).center())
    else:
        QTest.keyClick(box, Qt.Key_Tab)
        combo.setFocus(Qt.TabFocusReason)
        QTest.keyClick(combo, Qt.Key_Up if combo.currentIndex() else Qt.Key_Down)
    assert combo.currentText() == "DAPI" and QApplication.focusWidget() is not box
    _landed(qtbot, ctx)
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    window = viewer.display_range()
    assert box.text() == f"{window[0]:.0f}" != "300"
