"""Row U64: every link-state outline in the track viewer sits on a thin dark halo, so the grey Linked ink reads on a
bright, smoothed cell.

The picture is measured as it reaches the screen: the viewer's frame label (``_FrameLabel``) is grabbed at the size it
is shown and its pixels are read. The cell is synthetic and chosen so the halo matters: a broad, smooth blob that is
bright everywhere the outline runs, where the Linked grey alone measures under 3:1 against the cell. The halo is
``ui.theme.Colors.ink_dark``; the inks themselves are not touched (``tests/test_tracking_link_inks_are_colour_blind_safe.py``).
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

SIDE = 61                 # the window's side, as film_compute.window_side gives for a cell of about 160 pixels
SHOWN = 300               # the frame label's side at the default dock width (viewer_view.FRAME_PX)


def _lum(rgb) -> np.ndarray:
    """WCAG relative luminance of an ``(..., 3)`` array of 0..255 values."""
    c = np.asarray(rgb, dtype=float) / 255.0
    lin = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return lin @ np.array([0.2126, 0.7152, 0.0722])


def _contrast(a, b) -> np.ndarray:
    hi, lo = np.maximum(a, b), np.minimum(a, b)
    return (hi + 0.05) / (lo + 0.05)


def _bright_cell():
    """A bright, smooth cell filling the window, and a disc-shaped mask of nucleus 1 well inside its bright part."""
    yy, xx = np.mgrid[:SIDE, :SIDE].astype(float)
    r2 = (yy - SIDE // 2) ** 2 + (xx - SIDE // 2) ** 2
    crop = 1000.0 + 800.0 * np.exp(-r2 / (2 * 30.0 ** 2))            # smooth, brightest at the centre
    mask = (r2 <= 15 ** 2).astype(np.int32)
    return crop, mask


def _shown(qtbot, state):
    """The frame label as the viewer fills it, grabbed: ``(pixels as an (h, w, 3) array, the picture's side)``."""
    from review.features.tracking import film_compute, viewer_view

    crop, mask = _bright_cell()
    label = viewer_view._FrameLabel()
    qtbot.addWidget(label)
    label.resize(SHOWN, SHOWN)
    size = film_compute.draw_size(SIDE, label.display_px())
    window = (900.0, 1800.0)                                           # the cell's own range: its edge draws light grey
    image = viewer_view._compose(SimpleNamespace(nucleus_id=1), crop, mask, window, state, size)
    label.set_image(image, "", None)
    grab = label.grab().toImage().convertToFormat(image.Format.Format_RGB888)
    w, h = grab.width(), grab.height()
    raw = np.frombuffer(grab.constBits(), dtype=np.uint8, count=grab.bytesPerLine() * h).reshape(h, grab.bytesPerLine())
    return raw[:, : 3 * w].reshape(h, w, 3).astype(int), size


def _rays(pixels, ink):
    """Walk out from the cell's centre along 120 rays. On each, find the outline (the run of pixels within a few levels
    of *ink*) and read what lies just past it on both sides, two pixels inside and two outside: the darkest of those is
    what the outline is read against. Returns ``(contrast of the ink with that darkest pixel, that pixel's
    luminance, the cell's luminance three to five pixels further on)`` per side of each ray that crossed an outline."""
    h, w, _ = pixels.shape
    lum = _lum(pixels)
    ink_lum = float(_lum(np.array(ink)))
    on = np.all(np.abs(pixels - np.array(ink)) <= 8, axis=-1)
    cy, cx = (h - 1) / 2.0, (w - 1) / 2.0
    against, ring, cell = [], [], []
    for angle in np.linspace(0, 2 * np.pi, 120, endpoint=False):
        # 20 to 110 display pixels out in half-pixel steps, so no pixel is stepped over: the outline runs at about 75,
        # and the cell is bright the whole way
        pts = [(int(np.floor(cy + r * np.sin(angle) + 0.5)), int(np.floor(cx + r * np.cos(angle) + 0.5)))
               for r in np.arange(20, 110, 0.5)]
        hit = [i for i, (y, x) in enumerate(pts) if on[y, x]]
        if not hit:
            continue
        hit = [i for i in hit if i - hit[0] == hit.index(i)]            # the first run the ray crosses: the outline
        for near, far in ((range(hit[-1] + 1, hit[-1] + 5), range(hit[-1] + 10, hit[-1] + 16)),      # outside
                          (range(hit[0] - 4, hit[0]), range(hit[0] - 15, hit[0] - 9))):              # inside
            darkest = min(float(lum[pts[i]]) for i in near)
            against.append(float(_contrast(ink_lum, darkest)))
            ring.append(darkest)
            cell.append(float(np.median([lum[pts[i]] for i in far])))
    return np.array(against), np.array(ring), np.array(cell)


def test_the_linked_outline_reads_on_a_bright_cell_through_a_dark_halo(qtbot):
    from review.features.tracking import link_state_compute as ls
    from review.features.tracking import viewer_view
    from ui import theme

    pixels, size = _shown(qtbot, ls.NEITHER)
    assert size == SHOWN                                               # drawn at the size shown, not smoothed up
    ink = viewer_view._rgb(theme.Colors.track_linked)
    against, ring, cell = _rays(pixels, ink)
    assert against.size >= 200, against.size                           # the outline reached the screen on every ray

    # The fixture is a case where the halo matters: the cell around the outline is bright, and the Linked grey alone
    # is under 3:1 against it.
    alone = _contrast(_lum(np.array(ink)), cell)
    assert np.median(alone) < 3.0, np.median(alone)

    # Just past the outline, on both sides, lies a dark ring: ink_dark, not the cell.
    dark = float(_lum(np.array(viewer_view._rgb(theme.Colors.ink_dark))))
    assert np.percentile(ring, 90) <= dark + 0.01, np.percentile(ring, 90)
    # The outline reads against it at 3:1 or more on every ray, and the ring against the bright cell beyond it too.
    assert against.min() >= 3.0, (against.min(), float(np.median(alone)))
    assert _contrast(ring, cell).min() >= 3.0, _contrast(ring, cell).min()


def test_every_state_s_outline_has_the_halo(qtbot):
    from review.features.tracking import link_state_compute as ls
    from review.features.tracking import viewer_view

    for state in ls.STATES:
        pixels, _size = _shown(qtbot, state)
        against, _ring, _cell = _rays(pixels, viewer_view._rgb(viewer_view.link_ink(state)))
        assert against.size >= 200 and against.min() >= 3.0, (state, against.size, against.min())


def test_the_halo_is_one_picture_pixel_on_each_side_of_the_outline():
    from review.features.tracking import film_compute

    edge = np.zeros((7, 7), dtype=bool)
    edge[3, 2:5] = True
    line, halo = film_compute.outline_and_halo(edge, 21)
    assert line.shape == (21, 21) and line[9:12, 6:15].all() and line.sum() == 27
    assert halo[8, 5:16].all() and halo[12, 5:16].all() and halo[9:12, 5].all() and halo[9:12, 15].all()
    assert halo.sum() == 11 * 5 - 27 and not (halo & line).any()


def test_the_viewer_draws_the_frame_on_show_at_the_size_it_is_shown(qtbot, tmp_path):
    """Through the real viewer: the frame under the scrubber is drawn at its label's size, its outline on ink_dark."""
    from review.features.tracking import film_compute, viewer_view
    from tests.test_tracking_viewer import _focus, _open
    from ui import theme

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    shown = viewer._frame._image
    assert shown.width() == film_compute.draw_size(viewer._side, viewer._frame.display_px()) > viewer._side
    image = shown.convertToFormat(shown.Format.Format_RGB888)
    w, h = image.width(), image.height()
    raw = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.bytesPerLine() * h).reshape(h, image.bytesPerLine())
    pixels = raw[:, : 3 * w].reshape(h, w, 3)
    # Where the outline and its halo fall, worked out from the frame's own mask at the size drawn (not from the colours,
    # which the grey crop can share with the Linked ink).
    from review.data.cell_crop import outline

    loaded = viewer._loaded[viewer.position()]
    line, halo = film_compute.outline_and_halo(outline(loaded.mask_crop, loaded.frame.nucleus_id), w)
    assert line.sum() > 50 and halo.sum() > 50, (line.sum(), halo.sum())
    ink = viewer_view.link_ink(viewer.state_of(loaded.frame) or "linked")          # the frame's own link state's ink
    assert np.all(pixels[line] == viewer_view._rgb(ink))
    assert np.all(pixels[halo] == viewer_view._rgb(theme.Colors.ink_dark)), np.unique(pixels[halo], axis=0)[:8]
