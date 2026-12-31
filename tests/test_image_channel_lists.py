"""The *Image channel* list of the Scatter cell viewer and of the track viewer.

Each entry reads in capitals, as the figure's *Channel* does, and holds the dataset's own spelling as its data; the crops, the
brightness window and the image files are asked for by that spelling. Both datasets here name a channel ``gfp``, so what is
read on screen and what is asked for differ.
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QLabel  # noqa: E402

from tests.test_scatter_cell_popup import _open as open_cell  # noqa: E402
from tests.test_scatter_cell_popup import plate_ctx  # noqa: E402, F401
from tests.test_tracking_viewer import _focus, _open  # noqa: E402

TIP = "Which channel's image is shown here. The figure's own channel is set in the Data tab."


def _entries(combo) -> list[tuple[str, str]]:
    return [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]


def _choose(combo, name: str) -> None:
    combo.setCurrentIndex(combo.findData(name))
    assert combo.currentData() == name


def _caption(field) -> str:
    return field.parentWidget().findChild(QLabel).text()


def test_the_cell_viewers_list_reads_in_capitals_and_asks_by_the_datasets_name(qtbot, plate_ctx):  # noqa: F811
    viewer = open_cell(qtbot, plate_ctx, "A01", 2)
    combo = viewer._channel_dropdown
    assert _entries(combo) == [("DAPI", "dapi"), ("GFP", "gfp")]
    assert (_caption(combo), _caption(viewer._source_dropdown)) == ("Image channel", "Image source")
    assert combo.toolTip() == TIP

    _choose(combo, "gfp")
    assert float(viewer._lut_max_edit.text()) == 900.0                     # GFP's own pixels, not DAPI's 3000
    viewer._lut_max_edit.setText("2000")
    viewer._on_lut_typed()
    assert plate_ctx.state.image_view.lut_by_channel == {"gfp": (float(viewer._lut_min_edit.text()), 2000.0)}
    viewer._on_lut_dragged(1.0, 50.0)                                      # a drag previews on the same crop
    assert viewer._lut_max_edit.text() == "50.0"
    viewer._on_lut_dropped(2.0, 60.0)
    assert plate_ctx.state.image_view.get_lut("gfp") == (2.0, 60.0)
    viewer._auto_lut()
    assert plate_ctx.state.image_view.lut_by_channel == {}

    viewer._source_dropdown.setCurrentIndex(1)                             # the cell is read again: the choice stays
    qtbot.waitUntil(lambda: viewer._img_label.text() != "Loading…", timeout=10000)
    assert (combo.currentData(), combo.currentText()) == ("gfp", "GFP")


def test_two_cell_viewer_channels_that_differ_in_case_are_both_offered_and_each_shows_its_own(qtbot, plate_ctx):  # noqa: F811
    from review.data.cell_crop import CellCrops

    viewer = open_cell(qtbot, plate_ctx, "A01", 2)
    first = viewer._crops
    shape = next(iter(first.crops.values())).shape
    crops = {"GFP": np.full(shape, 111.0), "gfp": np.full(shape, 222.0)}
    loaded = CellCrops(crops=crops, outline=first.outline)
    viewer._on_loaded(loaded)
    combo = viewer._channel_dropdown
    assert _entries(combo) == [("GFP", "GFP"), ("GFP", "gfp")]
    for name, value in (("gfp", "222.0"), ("GFP", "111.0"), ("gfp", "222.0")):
        _choose(combo, name)
        assert viewer._lut_min_edit.text() == value
    viewer._on_loaded(loaded)                                              # the next cell: still the second of the two
    assert (combo.currentIndex(), viewer._lut_min_edit.text()) == (1, "222.0")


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


def test_filling_the_list_announces_no_change_and_leaves_the_list_able_to(qtbot):
    from PySide6.QtWidgets import QComboBox

    from review.core.image_channel_combo import fill_image_channels, image_channel

    combo = QComboBox()
    qtbot.addWidget(combo)
    assert image_channel(combo) == ""
    heard: list[int] = []
    combo.currentIndexChanged.connect(heard.append)
    fill_image_channels(combo, ["dapi", "gfp"], "gfp")
    fill_image_channels(combo, ["gfp", "rfp"], "gfp")
    assert (heard, combo.count(), image_channel(combo)) == ([], 2, "gfp")
    combo.setCurrentIndex(1)                                               # a choice made on the list is still announced
    assert heard == [1]
