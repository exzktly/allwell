"""Row C2: the track viewer outlines each cell by its link state, says so in words, and has a legend.

Built through the page's own calls on the tracked fixture (see ``tests/test_tracking_viewer.py``). The script: nucleus 7
is track 7's cell at timepoint indices 0 to 5, so its frame at index 5 has no daughter and is not the field's last
(index 11); at index 0 it has no parent and is exempt. Track ids are looked up by nucleus, not assumed.
"""

from __future__ import annotations

import pytest

from review.features.tracking import link_state_compute as ls
from tests.test_tracking_viewer import _focus, _open

pytest.importorskip("tifffile")


def _track_of(st, nucleus):
    cells = st.data["A01"].cells
    return int(cells[(cells["nucleus_id"] == nucleus) & (cells["fov"].astype(str) == "1")]["track_id"].iloc[0])


def _hex(image, x, y):
    c = image.pixelColor(x, y)
    return f"#{c.red():02X}{c.green():02X}{c.blue():02X}"


def _outline_pixels(viewer, index):
    """The distinct outline colours the frame at *index* is composed with, as the viewer composes it."""
    from review.features.tracking import viewer_view

    loaded = viewer._loaded[index]
    out = {}
    for state in ls.STATES:
        image = viewer_view._compose(loaded.frame, loaded.crop, loaded.mask_crop, viewer.display_range(), state)
        out[state] = {_hex(image, x, y) for x in range(image.width()) for y in range(image.height())}
    return out


def test_each_state_outlines_the_cell_in_its_own_theme_ink(qtbot, tmp_path):
    from ui import theme

    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", _track_of(st, 7), frames=6)
    pixels = _outline_pixels(viewer, 0)
    inks = {ls.NEITHER: theme.Colors.track_linked, ls.NO_PARENT: theme.Colors.track_no_parent,
            ls.NO_DAUGHTER: theme.Colors.track_no_daughter, ls.BOTH: theme.Colors.track_no_parent_no_daughter}
    for state, ink in inks.items():
        assert ink.upper() in pixels[state], state
        assert all(other.upper() not in pixels[state] for s, other in inks.items() if s != state), state


def test_the_frame_under_the_scrubber_is_outlined_and_named_by_the_field_s_ends(qtbot, tmp_path):
    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", _track_of(st, 7), frames=6)
    viewer.set_position(0)
    assert viewer.current_state() == ls.NEITHER                                   # the field's first: no parent is fine
    assert viewer._frame._caption.count("No ") == 0
    viewer.set_position(5)
    assert viewer.current_state() == ls.NO_DAUGHTER
    assert viewer._frame._caption.endswith(" · No daughter")
    assert viewer._frame.toolTip() == f"No daughter. {ls.MEANINGS[ls.NO_DAUGHTER]}"
    assert viewer._thumbs[5].toolTip().splitlines()[-1] == f"No daughter. {ls.MEANINGS[ls.NO_DAUGHTER]}"


def test_the_legend_names_every_state_with_its_swatch_in_that_ink(qtbot, tmp_path):
    from PySide6.QtWidgets import QLabel

    from review.features.tracking import viewer_view

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = viewer_view.TrackViewer(ctx.window, ctx)
    qtbot.addWidget(viewer)
    legend = viewer.legend()
    assert legend.objectName() == viewer_view.LEGEND_NAME
    words = [lbl.text() for lbl in legend.findChildren(QLabel) if lbl.pixmap().isNull()]
    assert words == [ls.WORDS[s] for s in ls.STATES]
    swatches = [lbl.pixmap().toImage() for lbl in legend.findChildren(QLabel) if not lbl.pixmap().isNull()]
    assert [_hex(img, 1, 1) for img in swatches] == [viewer_view.link_ink(s).upper() for s in ls.STATES]


def _colours(image):
    return {_hex(image, x, y) for x in range(image.width()) for y in range(image.height())}


def test_the_picture_the_viewer_shows_and_its_thumbnail_carry_the_state_s_ink(qtbot, tmp_path):
    """What reached the screen, not what ``_compose`` can do: the frame label's own image and the filmstrip tile."""
    from ui import theme

    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", _track_of(st, 7), frames=6)
    viewer.set_position(5)
    shown = _colours(viewer._frame._image)
    assert theme.Colors.track_no_daughter.upper() in shown and theme.Colors.track_linked.upper() not in shown
    tile = _colours(viewer._thumbs[5].icon().pixmap(viewer._thumbs[5].iconSize()).toImage())
    # the tile is scaled and smoothed, so its outline is looked for by hue: red (R at least 48 over G and B), which neither the grey
    # crop nor the grey linked ink is
    rgb = [(int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)) for h in tile]
    assert any(r - max(g, b) >= 0x30 for r, g, b in rgb), sorted(rgb, key=lambda c: max(c[1], c[2]) - c[0])[:8]
    viewer.set_position(2)                                     # linked both ways: the ordinary outline
    assert theme.Colors.track_linked.upper() in _colours(viewer._frame._image)


def test_a_mother_where_she_divides_is_outlined_in_the_division_ink_and_the_legend_names_it(qtbot, tmp_path):
    """Row U78 in Review's track viewer (V3 finding W1): nucleus 2 is track 2's cell at indices 0 to 3 and divides into 3
    and 4, which appear at index 4, so at index 3 the mother is in the division state. The picture the viewer shows there
    carries ``track_division``; at index 2, before she divides, it does not and the Linked grey is there; and the legend's Division
    entry has its swatch in that ink. The editor's half is ``tests/test_tracking_editor_division_ink.py``."""
    from PySide6.QtWidgets import QLabel

    from ui import theme

    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", _track_of(st, 2), frames=4)
    division, linked = theme.Colors.track_division.upper(), theme.Colors.track_linked.upper()
    viewer.set_position(3)
    assert viewer.current_state() == ls.DIVISION
    assert viewer._frame._caption.endswith(" · Division"), viewer._frame._caption
    shown = _colours(viewer._frame._image)
    assert division in shown                                    # a neighbour in the crop may be linked, so its grey may be there too
    viewer.set_position(2)                                      # before the division: linked both ways
    shown = _colours(viewer._frame._image)
    assert linked in shown and division not in shown
    entries = {}
    for entry in viewer.legend().children():
        labels = [c for c in entry.children() if isinstance(c, QLabel)] if hasattr(entry, "children") else []
        words = [lbl.text() for lbl in labels if lbl.pixmap().isNull()]
        swatches = [lbl.pixmap().toImage() for lbl in labels if not lbl.pixmap().isNull()]
        if words and swatches:
            entries[words[0]] = _hex(swatches[0], 1, 1)
    assert entries.get("Division") == division, entries
