"""The track viewer's *Image channel* list (the Scatter cell viewer's is in ``test_image_channel_lists.py``).

The tracked dataset here names its channels ``dapi`` and ``gfp``, so what is read on screen, in capitals, and what the images
are asked for differ.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QLabel  # noqa: E402

from tests.test_image_channel_lists import TIP, _caption, _choose, _entries  # noqa: E402
from tests.test_tracking_viewer import _focus, _open  # noqa: E402


def _track_viewer(qtbot, tmp_path, **kwargs):
    ctx, st, _ds = _open(qtbot, tmp_path, **kwargs)
    return ctx, st, _focus(qtbot, ctx, "A01", 6, frames=4)


def test_the_track_viewers_list_reads_in_capitals_and_asks_by_the_datasets_name(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import _film_load

    ctx, _st, viewer = _track_viewer(qtbot, tmp_path)
    combo = viewer._channel
    assert _entries(combo) == [("DAPI", "dapi"), ("GFP", "gfp")]
    assert (_caption(combo), _caption(viewer._source)) == ("Image channel", "Image source")
    assert combo.toolTip() == TIP
    assert combo.currentData() == "gfp"                                    # the page's own channel, which it spells "GFP"

    asked: list[str] = []
    real = _film_load.load_frames

    def load_frames(c, cache, well, frames, channel, *args, **kwargs):
        asked.append(channel)
        return real(c, cache, well, frames, channel, *args, **kwargs)

    monkeypatch.setattr(_film_load, "load_frames", load_frames)
    _choose(combo, "dapi")
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    _choose(combo, "gfp")
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    assert asked and set(asked) <= {"dapi", "gfp"} and "dapi" in asked

    opened: list[str] = []
    real_query = ctx.features.query

    def query(name, *args, **kwargs):
        if name == "image_browser.show_cell":
            return True
        if name == "view_3d.open":
            opened.append(args[1])
            return True
        return real_query(name, *args, **kwargs)

    monkeypatch.setattr(ctx.features, "query", query)
    viewer.open_in_3d()
    assert opened == ["gfp"]


def test_the_track_viewers_choice_outlasts_a_rebuilt_list(qtbot, tmp_path):
    ctx, _st, viewer = _track_viewer(qtbot, tmp_path)
    combo = viewer._channel
    _choose(combo, "dapi")
    ctx.state.channel.fluor_channels = ["cfp", "dapi", "gfp"]
    viewer.set_track("A01", 7)
    assert _entries(combo) == [("CFP", "cfp"), ("DAPI", "dapi"), ("GFP", "gfp")]
    assert (combo.currentIndex(), combo.currentData()) == (1, "dapi")
    ctx.state.dataset.pipeline_info["nuclear_token"] = ""                  # the choice is offered no longer: the page's own
    ctx.state.channel.fluor_channels = ["cfp", "gfp"]
    viewer.set_track("A01", 6)
    assert (combo.currentIndex(), combo.currentData()) == (1, "gfp")


@pytest.mark.parametrize("width", [280, 360, 640])
def test_the_track_viewers_two_captions_are_whole_at_each_inspector_width(qtbot, tmp_path, qapp, width):
    from PySide6.QtCore import QPoint, QRect

    _ctx, _st, viewer = _track_viewer(qtbot, tmp_path)
    viewer.setParent(None)
    viewer.resize(width, 900)
    viewer.show()
    qtbot.addWidget(viewer)
    for _ in range(5):
        qapp.processEvents()
    assert viewer.width() == width
    for field in (viewer._channel, viewer._source):
        caption = field.parentWidget().findChild(QLabel)
        assert caption.width() >= caption.sizeHint().width()
        for part in (caption, field):
            assert viewer.rect().contains(QRect(part.mapTo(viewer, QPoint(0, 0)), part.size())), (width, part)
